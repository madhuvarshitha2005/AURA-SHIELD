"""
Background scheduler (runs inside the API process every WORKER_INTERVAL_S seconds).

Reliability rules:
  * every job runs in its OWN transaction and is wrapped in try/except, so one failing job (or one bad
    row - see the per-row savepoints) never stops check-in escalation or the other jobs;
  * every state transition is a compare-and-set UPDATE (... WHERE status=<old>), and notifications are
    sent only by the caller that won the transition, so running several API processes cannot send
    duplicate alerts.

Jobs:
  * smart check-in timers: reminder -> overdue -> grace -> escalate (checkins.tick)
  * journey check-ins: missed -> remind -> notify contacts -> automatic SOS
  * retries of failed critical notifications (notify.retry_tick)
  * Web Push delivery (push.push_tick)
  * automatic expiry of Follow-Me / emergency share links, stale journeys
  * privacy-aware retention
"""
from __future__ import annotations

import asyncio
from datetime import timedelta

from . import checkins, notify, push
from .config import ESCALATION_GRACE_MIN, PING_RETENTION_HOURS, SOS_AUTO_MIN, WORKER_INTERVAL_S
from .db import get_db, jload, parse_iso, row, rows
from .services import (add_alert, create_emergency, delivery_text, iso, location_text, notify_contacts,
                       share_link, utcnow)

STALE_JOURNEY_HOURS = 3     # after expected arrival + this, sharing stops and the journey is marked expired
last_run: dict = {}         # job -> {"at": iso, "ok": bool, "result"/"error": ...} (exposed by /api/health)


def journey_tick(con, now):
    for j in rows(con.execute("SELECT * FROM journeys WHERE status IN ('active','escalated')"
                              " AND next_checkin_due IS NOT NULL").fetchall()):
        late_min = (now - parse_iso(j["next_checkin_due"])).total_seconds() / 60
        if late_min < 0:
            continue
        con.execute("SAVEPOINT jt")
        try:
            user = row(con.execute("SELECT * FROM users WHERE id=?", (j["user_id"],)).fetchone())
            lvl = j["escalation_level"]
            due = j["next_checkin_due"]
            cas = lambda new, old: con.execute(  # noqa: E731
                "UPDATE journeys SET escalation_level=?, missed_checkins=missed_checkins+? WHERE id=? AND escalation_level=?"
                " AND next_checkin_due=?", (new, 1 if new == 1 else 0, j["id"], old, due)).rowcount == 1
            if lvl < 1:
                if cas(1, lvl):
                    add_alert(con, user["id"], j["id"], "missed_checkin", 1,
                              f"Journey check-in missed. Tap 'I'm safe' within {ESCALATION_GRACE_MIN:g} min or your "
                              "contacts will be alerted.")
            elif lvl < 2 and late_min >= ESCALATION_GRACE_MIN:
                if cas(2, lvl):
                    res = notify_contacts(con, user, f"AURA-SHIELD: {user['name']} missed a journey check-in."
                                          f"{location_text(user, j['last_lat'], j['last_lon'], j['last_seen_at'], con=con)} "
                                          f"Live: {share_link(j['share_token'])}", "checkin", "journey", j["id"],
                                          jload(j.get("contact_ids")))
                    add_alert(con, user["id"], j["id"], "missed_checkin_escalated", 2,
                              f"No response - contacts: {delivery_text(res)}.")
            elif lvl < 3 and late_min >= SOS_AUTO_MIN:
                if cas(3, lvl):
                    create_emergency(con, user, j["last_lat"], j["last_lon"], j.get("last_accuracy_m"),
                                     "checkin_missed", j["id"])
            con.execute("RELEASE jt")
        except Exception as e:  # noqa: BLE001
            con.execute("ROLLBACK TO jt"); con.execute("RELEASE jt")
            print(f"journey {j['id']} tick failed:", repr(e))


def expiry_tick(con, now):
    n = iso(now)
    for j in rows(con.execute("SELECT id, user_id FROM journeys WHERE share_active=1 AND share_expires_at IS NOT NULL"
                              " AND share_expires_at < ?", (n,)).fetchall()):
        if con.execute("UPDATE journeys SET share_active=0 WHERE id=? AND share_active=1", (j["id"],)).rowcount:
            add_alert(con, j["user_id"], j["id"], "share_expired", 0, "Follow-Me link expired automatically.")
    cutoff = iso(now - timedelta(hours=STALE_JOURNEY_HOURS))
    for j in rows(con.execute("SELECT id, user_id FROM journeys WHERE status='active' AND expected_end_at IS NOT NULL"
                              " AND expected_end_at < ? AND escalation_level=0", (cutoff,)).fetchall()):
        if con.execute("UPDATE journeys SET status='expired', ended_at=?, share_active=0, next_checkin_due=NULL"
                       " WHERE id=? AND status='active'", (n, j["id"])).rowcount:
            add_alert(con, j["user_id"], j["id"], "journey_expired", 1,
                      "Journey closed automatically long after the expected arrival - sharing stopped.")
    con.execute("UPDATE emergency_events SET share_token=NULL WHERE share_expires_at < ? AND share_token IS NOT NULL", (n,))


def retention_tick(con, now):
    cutoff = iso(now - timedelta(hours=PING_RETENTION_HOURS))
    con.execute("DELETE FROM pings WHERE journey_id IN (SELECT id FROM journeys WHERE status IN"
                " ('completed','cancelled','expired') AND ended_at < ?)", (cutoff,))
    for u in rows(con.execute("SELECT id, retention_days FROM users").fetchall()):
        old = iso(now - timedelta(days=int(u["retention_days"] or 30)))
        uid = u["id"]
        con.execute("DELETE FROM risk_assessments WHERE user_id=? AND created_at < ?", (uid, old))
        con.execute("DELETE FROM risk_alerts WHERE user_id=? AND created_at < ?", (uid, old))
        con.execute("DELETE FROM push_outbox WHERE user_id=? AND created_at < ?", (uid, old))
        con.execute("UPDATE alerts SET lat=NULL, lon=NULL WHERE user_id=? AND created_at < ? AND lat IS NOT NULL", (uid, old))
        con.execute("UPDATE emergency_events SET lat=NULL, lon=NULL WHERE user_id=? AND created_at < ? AND status!='active'",
                    (uid, old))
        con.execute("UPDATE journeys SET route_json='[]', last_lat=NULL, last_lon=NULL, origin_lat=NULL, origin_lon=NULL"
                    " WHERE user_id=? AND started_at < ? AND status NOT IN ('active','escalated')", (uid, old))
        con.execute("UPDATE users SET last_lat=NULL, last_lon=NULL WHERE id=? AND last_loc_at < ?", (uid, old))


JOBS = [
    ("checkins", lambda con, now: checkins.tick(con, now)),
    ("journeys", journey_tick),
    ("notification_retries", lambda con, now: notify.retry_tick(con, now)),
    ("push", lambda con, now: push.push_tick(con)),
    ("expiry", expiry_tick),
    ("retention", retention_tick),
]


def run_once(now=None):
    now = now or utcnow()
    result = {}
    for name, job in JOBS:
        try:
            with get_db() as con:                  # own transaction per job
                result[name] = job(con, now)
            last_run[name] = {"at": iso(utcnow()), "ok": True}
        except Exception as e:  # noqa: BLE001
            last_run[name] = {"at": iso(utcnow()), "ok": False, "error": repr(e)[:200]}
            print(f"background job '{name}' failed:", repr(e))
    return result.get("checkins") or {}


async def worker_loop():
    while True:
        try:
            await asyncio.to_thread(run_once)
        except Exception as e:  # noqa: BLE001
            print("background worker error:", e)
        await asyncio.sleep(WORKER_INTERVAL_S)
