"""
Smart Check-in Timer - persistent, server-side scheduled.

Life-cycle (driven by the background worker in worker.py, not by the browser):
  active --(expected_at - reminder)--> reminder alert to the user
  active --(expected_at)-------------> overdue  (user asked "Are you safe?", grace period starts)
  overdue --(expected_at + grace)----> escalated (selected contacts notified, with latest
                                                   location + timestamp if the user allows it)
  any open state --"I'm safe"--------> completed (contacts told if they were alerted)
  active/overdue --extend------------> active with a later expected_at
  active/overdue --cancel------------> cancelled
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query

from . import notify
from .config import LOCAL_TZ
from .db import audit, get_db, jload, now_iso, parse_iso, row, rows
from .schemas import CheckinStartIn, ExtendIn
from .security import current_user
from .services import (add_alert, delivery_text, fresh_user, iso, last_known_location, location_text,
                       notify_contacts, utcnow)

router = APIRouter(prefix="/api/checkins", tags=["checkins"])
OPEN = ("active", "overdue", "escalated")


def _get(con, cid, uid):
    c = row(con.execute("SELECT * FROM checkins WHERE id=? AND user_id=?", (cid, uid)).fetchone())
    if not c:
        raise HTTPException(404, "Check-in not found")
    return c


def public(con, c):
    c = dict(c)
    c["contact_ids"] = jload(c.get("contact_ids"))
    now = utcnow()
    exp = parse_iso(c["expected_at"])
    c["seconds_remaining"] = round((exp - now).total_seconds())
    c["grace_ends_at"] = iso(exp + timedelta(minutes=c["grace_min"]))
    c["reminder_at"] = iso(exp - timedelta(minutes=c["reminder_min_before"]))
    c["notifications"] = rows(con.execute(
        "SELECT contact_name, channel, status, error, created_at FROM notifications"
        " WHERE user_id=? AND ref_type='checkin' AND ref_id=? ORDER BY id", (c["user_id"], c["id"])).fetchall())
    c["delivery"] = notify.summarize(c["notifications"])
    return c


@router.post("/start", status_code=201)
def start(body: CheckinStartIn, user=Depends(current_user)):
    with get_db() as con:
        u = fresh_user(con, user["id"])
        if con.execute("SELECT 1 FROM checkins WHERE user_id=? AND status IN ('active','overdue','escalated')",
                       (user["id"],)).fetchone():
            raise HTTPException(409, "You already have an open check-in - complete or cancel it first")
        now = utcnow()
        if body.expected_at:
            try:
                if datetime.fromisoformat(body.expected_at.replace("Z", "+00:00")).tzinfo is None:
                    raise HTTPException(422, "expected_at must include a timezone offset (e.g. 2026-11-28T21:30:00+05:30)")
                expected = parse_iso(body.expected_at.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(422, "expected_at must be an ISO-8601 timestamp")
        elif body.expected_in_min:
            expected = now + timedelta(minutes=body.expected_in_min)
        else:
            raise HTTPException(422, "Provide expected_in_min or expected_at")
        if expected <= now + timedelta(seconds=30):
            raise HTTPException(422, "Expected arrival must be in the future")
        if expected > now + timedelta(days=1):
            raise HTTPException(422, "Expected arrival must be within 24 hours")
        if body.contact_ids:
            own = {r[0] for r in con.execute("SELECT id FROM contacts WHERE user_id=?", (user["id"],))}
            if not set(body.contact_ids) <= own:
                raise HTTPException(403, "One or more selected contacts do not belong to you")
        if body.journey_id is not None and not con.execute(
                "SELECT 1 FROM journeys WHERE id=? AND user_id=?", (body.journey_id, user["id"])).fetchone():
            raise HTTPException(404, "Journey not found")
        reminder = body.reminder_min_before if body.reminder_min_before is not None else u["checkin_default_reminder_min"]
        grace = body.grace_min or u["checkin_default_grace_min"]
        cur = con.execute(
            "INSERT INTO checkins(user_id, journey_id, label, status, expected_at, reminder_min_before, grace_min,"
            " contact_ids, share_location, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (user["id"], body.journey_id, body.label or "Safety check-in", "active", iso(expected), reminder, grace,
             json.dumps(body.contact_ids) if body.contact_ids is not None else None, int(body.share_location),
             now_iso(), now_iso()))
        cid = cur.lastrowid
        add_alert(con, user["id"], body.journey_id, "checkin_started", 0,
                  f"Check-in timer set for {expected.astimezone(LOCAL_TZ):%H:%M %Z} ({body.label or 'Safety check-in'}).",
                  ref_type="checkin", ref_id=cid)
        audit(con, user["id"], "checkin_start", str(cid))
        return public(con, _get(con, cid, user["id"]))


@router.get("/active")
def active(user=Depends(current_user)):
    with get_db() as con:
        c = row(con.execute("SELECT * FROM checkins WHERE user_id=? AND status IN ('active','overdue','escalated')"
                            " ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone())
        return public(con, c) if c else None


@router.get("")
def history(limit: int = Query(50, ge=1, le=200), user=Depends(current_user)):
    with get_db() as con:
        return [public(con, c) for c in rows(con.execute(
            "SELECT * FROM checkins WHERE user_id=? ORDER BY id DESC LIMIT ?", (user["id"], limit)).fetchall())]


@router.get("/{cid}")
def get_checkin(cid: int, user=Depends(current_user)):
    with get_db() as con:
        return public(con, _get(con, cid, user["id"]))


@router.post("/{cid}/confirm")
def confirm(cid: int, user=Depends(current_user)):
    """'I'm Safe' - completes the check-in. If contacts had been alerted they get an all-clear."""
    with get_db() as con:
        c = _get(con, cid, user["id"])
        if c["status"] not in OPEN:
            raise HTTPException(409, f"Check-in is already {c['status']}")
        con.execute("UPDATE checkins SET status='completed', completed_at=?, updated_at=? WHERE id=?",
                    (now_iso(), now_iso(), cid))
        con.execute("UPDATE alerts SET resolved=1 WHERE user_id=? AND ref_type='checkin' AND ref_id=?", (user["id"], cid))
        res = []
        if c["status"] == "escalated":
            res = notify_contacts(con, user, f"AURA-SHIELD update: {user['name']} has checked in and is safe.",
                                  "checkin", "checkin", cid, jload(c.get("contact_ids")))
        add_alert(con, user["id"], c["journey_id"], "checkin_completed", 0, "Checked in - marked safe.",
                  ref_type="checkin", ref_id=cid)
        return {**public(con, _get(con, cid, user["id"])), "all_clear_sent": bool(res),
                "all_clear_text": delivery_text(res) if res else None}


@router.post("/{cid}/extend")
def extend(cid: int, body: ExtendIn, user=Depends(current_user)):
    with get_db() as con:
        c = _get(con, cid, user["id"])
        if c["status"] not in ("active", "overdue"):
            raise HTTPException(409, f"Cannot extend a check-in that is {c['status']}")
        base = max(parse_iso(c["expected_at"]), utcnow())
        new = base + timedelta(minutes=body.minutes)
        con.execute("UPDATE checkins SET expected_at=?, status='active', reminder_sent_at=NULL, overdue_at=NULL,"
                    " extended_count=extended_count+1, updated_at=? WHERE id=?", (iso(new), now_iso(), cid))
        add_alert(con, user["id"], c["journey_id"], "checkin_extended", 0,
                  f"Check-in extended by {body.minutes:g} min.", ref_type="checkin", ref_id=cid)
        return public(con, _get(con, cid, user["id"]))


@router.post("/{cid}/cancel")
def cancel(cid: int, user=Depends(current_user)):
    with get_db() as con:
        c = _get(con, cid, user["id"])
        if c["status"] not in OPEN:
            raise HTTPException(409, f"Check-in is already {c['status']}")
        con.execute("UPDATE checkins SET status='cancelled', cancelled_at=?, updated_at=? WHERE id=?",
                    (now_iso(), now_iso(), cid))
        res = []
        if c["status"] == "escalated":
            res = notify_contacts(con, user, f"AURA-SHIELD update: {user['name']} cancelled the missed check-in alert.",
                                  "checkin", "checkin", cid, jload(c.get("contact_ids")))
        add_alert(con, user["id"], c["journey_id"], "checkin_cancelled", 0, "Check-in cancelled.",
                  ref_type="checkin", ref_id=cid)
        return {**public(con, _get(con, cid, user["id"])), "delivery": notify.summarize(res) if res else None}


# ---------------------------------------------------------------- scheduler step (called by worker)
def _cas(con, sql, args) -> bool:
    """Compare-and-set: the transition only happens (and is acted on) by the one caller that wins it."""
    return con.execute(sql, args).rowcount == 1


def tick(con, now=None):
    now = now or utcnow()
    out = {"reminded": 0, "overdue": 0, "escalated": 0, "errors": 0}
    for c in rows(con.execute("SELECT * FROM checkins WHERE status IN ('active','overdue')").fetchall()):
        con.execute("SAVEPOINT ck")
        try:
            _tick_one(con, c, now, out)
            con.execute("RELEASE ck")
        except Exception as e:  # noqa: BLE001 - one bad row must never block the others
            con.execute("ROLLBACK TO ck"); con.execute("RELEASE ck")
            out["errors"] += 1
            print(f"check-in {c['id']} tick failed:", repr(e))
    return out


def _tick_one(con, c, now, out):
    exp = parse_iso(c["expected_at"])
    u = fresh_user(con, c["user_id"])
    if not u:
        return
    tz = LOCAL_TZ
    if c["status"] == "active" and not c["reminder_sent_at"] and c["reminder_min_before"] > 0 and \
            exp - timedelta(minutes=c["reminder_min_before"]) <= now < exp:
        if _cas(con, "UPDATE checkins SET reminder_sent_at=?, updated_at=? WHERE id=? AND reminder_sent_at IS NULL"
                     " AND status='active'", (now_iso(), now_iso(), c["id"])):
            mins = max(1, round((exp - now).total_seconds() / 60))
            add_alert(con, u["id"], c["journey_id"], "checkin_reminder", 1,
                      f"Reminder: your check-in '{c['label']}' is due in {mins} min (at {exp.astimezone(tz):%H:%M %Z})."
                      " Tap 'I'm Safe' when you arrive.", ref_type="checkin", ref_id=c["id"])
            out["reminded"] += 1
    if c["status"] == "active" and now >= exp:
        if _cas(con, "UPDATE checkins SET status='overdue', overdue_at=?, updated_at=? WHERE id=? AND status='active'"
                     " AND expected_at=?", (now_iso(), now_iso(), c["id"], c["expected_at"])):
            add_alert(con, u["id"], c["journey_id"], "checkin_overdue", 2,
                      f"Are you safe? Your check-in is overdue. Confirm within {c['grace_min']:g} min or your "
                      "trusted contacts will be notified.", ref_type="checkin", ref_id=c["id"])
            out["overdue"] += 1
            c["status"] = "overdue"
    if c["status"] == "overdue" and now >= exp + timedelta(minutes=c["grace_min"]):
        if not _cas(con, "UPDATE checkins SET status='escalated', escalated_at=?, updated_at=? WHERE id=? AND status='overdue'",
                    (now_iso(), now_iso(), c["id"])):
            return                                    # someone confirmed / extended / another worker escalated
        loc = ""
        if c["share_location"]:
            lk = last_known_location(u, max_age_min=24 * 60)
            loc = location_text(u, lk["lat"], lk["lon"], lk["at"], con=con) if lk else " Location: not available."
        msg = (f"AURA-SHIELD: {u['name']} missed a safety check-in ('{c['label']}') that was due at "
               f"{exp.astimezone(tz):%H:%M %Z} and has not responded.{loc} Please try to reach them; "
               "call 112 if you are worried.")
        res = notify_contacts(con, u, msg, "checkin", "checkin", c["id"], jload(c.get("contact_ids")))
        add_alert(con, u["id"], c["journey_id"], "checkin_escalated", 3,
                  f"No response to check-in - contacts: {delivery_text(res)}.", ref_type="checkin", ref_id=c["id"])
        out["escalated"] += 1
