"""
Module 2 (dashboard aggregation) and Module 8 (safety activity & history).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query

from . import notify
from .checkins import public as public_checkin
from .config import local_now
from .db import get_db, jload, parse_iso, row, rows
from .geo_features import BUCKETS, DAY_TYPES, RISK_LEVELS, split_slot
from .risk_engine import engine
from .security import current_user
from .services import iso, last_known_location, share_link, utcnow

router = APIRouter(prefix="/api", tags=["activity"])

CATEGORIES = {
    "journey": "Journeys", "checkin_completed": "Completed check-ins", "checkin_missed": "Missed check-ins",
    "sos": "SOS events", "sharing": "Location-sharing sessions", "notification": "Emergency notifications",
    "deviation": "Route deviation alerts", "risk_alert": "Geographical risk alerts",
    "assessment": "Risk assessments", "report": "Incident reports",
}


def _tz(name: str | None):
    """Client timezone (IANA name from the browser); falls back to the server's local timezone."""
    if not name:
        return local_now().tzinfo
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        raise HTTPException(422, f"Unknown timezone '{name}'")


def _local_date(at: str, tz) -> str:
    try:
        return parse_iso(at).astimezone(tz).date().isoformat()
    except (TypeError, ValueError):
        return ""


def _events(con, uid, tz=None) -> list[dict]:
    tz = tz or local_now().tzinfo
    fmt = lambda a: parse_iso(a).astimezone(tz).strftime("%d %b %H:%M %Z") if a else "?"  # noqa: E731
    ev = []
    for j in rows(con.execute("SELECT * FROM journeys WHERE user_id=? ORDER BY id DESC LIMIT 300", (uid,)).fetchall()):
        ev.append({"key": f"journey:{j['id']}", "category": "journey", "at": j["started_at"],
                   "title": f"Journey to {j['dest_name'] or 'destination'}",
                   "description": f"{j['status']} · {j['mode']} · {j['missed_checkins']} missed check-in(s)",
                   "severity": 2 if j["status"] == "escalated" else 0, "status": j["status"]})
        ev.append({"key": f"sharing:{j['id']}", "category": "sharing", "at": j["started_at"],
                   "title": "Follow-Me sharing session",
                   "description": f"Started {fmt(j['started_at'])} · "
                                  + ("active" if j["share_active"] and j["status"] in ("active", "escalated")
                                     else f"ended {fmt(j['ended_at'] or j.get('share_expires_at'))}"),
                   "severity": 0, "status": "active" if j["share_active"] else "ended"})
    for c in rows(con.execute("SELECT * FROM checkins WHERE user_id=? ORDER BY id DESC LIMIT 300", (uid,)).fetchall()):
        missed = c["status"] == "escalated" or c["overdue_at"] is not None
        cat = "checkin_missed" if missed else ("checkin_completed" if c["status"] == "completed" else None)
        if c["status"] in ("active", "overdue"):
            cat = "checkin_missed" if c["status"] == "overdue" else "checkin_completed"
        if cat is None:          # cancelled, never overdue
            cat = "checkin_completed"
        ev.append({"key": f"checkin:{c['id']}", "category": cat, "at": c["created_at"],
                   "title": f"Check-in: {c['label']}",
                   "description": f"{c['status']} · due {fmt(c['expected_at'])}"
                                  + (f" · extended {c['extended_count']}x" if c["extended_count"] else ""),
                   "severity": 3 if c["status"] == "escalated" else (2 if missed else 0), "status": c["status"]})
    for e in rows(con.execute("SELECT * FROM emergency_events WHERE user_id=? ORDER BY id DESC LIMIT 300", (uid,)).fetchall()):
        ev.append({"key": f"sos:{e['id']}", "category": "sos", "at": e["created_at"],
                   "title": f"SOS ({e['trigger'].replace('_', ' ')})",
                   "description": f"{e['status']} · location {e['location_source'] or 'unavailable'}",
                   "severity": 3, "status": e["status"]})
    for n in rows(con.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 500", (uid,)).fetchall()):
        ev.append({"key": f"notification:{n['id']}", "category": "notification", "at": n["created_at"],
                   "title": f"Notification to {n['contact_name']} ({n.get('kind') or 'alert'})",
                   "description": f"{n['channel'] or 'no channel'} · {n['status']}" + (f" · {n['error']}" if n.get("error") else ""),
                   "severity": 0 if n["status"] in notify.REACHED else 1, "status": n["status"]})
    for a in rows(con.execute("SELECT * FROM alerts WHERE user_id=? AND type LIKE 'deviation%' ORDER BY id DESC LIMIT 300",
                              (uid,)).fetchall()):
        ev.append({"key": f"alert:{a['id']}", "category": "deviation", "at": a["created_at"], "title": "Route deviation",
                   "description": a["message"], "severity": a["level"], "status": "resolved" if a["resolved"] else "open"})
    for r in rows(con.execute("SELECT * FROM risk_alerts WHERE user_id=? ORDER BY id DESC LIMIT 300", (uid,)).fetchall()):
        ev.append({"key": f"risk_alert:{r['id']}", "category": "risk_alert", "at": r["created_at"],
                   "title": f"{r['level']} risk area entered", "description": r["message"],
                   "severity": 2 if r["level"] == "Critical" else 1, "status": r["context"], "level": r["level"]})
    for a in rows(con.execute("SELECT * FROM risk_assessments WHERE user_id=? ORDER BY id DESC LIMIT 300", (uid,)).fetchall()):
        ev.append({"key": f"assessment:{a['id']}", "category": "assessment", "at": a["created_at"],
                   "title": f"Risk assessment: {a['level'] or 'Insufficient Data'}",
                   "description": f"{a['label'] or a['source']} · {a['time_bucket']}/{a['day_type']}"
                                  + (f" · score {a['score']:.0f}" if a["score"] is not None else ""),
                   "severity": RISK_LEVELS.index(a["level"]) if a["level"] else 0, "status": a["status"],
                   "level": a["level"]})
    for r in rows(con.execute("SELECT * FROM incident_reports WHERE user_id=? ORDER BY id DESC LIMIT 200", (uid,)).fetchall()):
        ev.append({"key": f"report:{r['id']}", "category": "report", "at": r["created_at"],
                   "title": f"Incident report: {r['category']}", "description": f"severity {r['severity']} · "
                   f"{r['verification_status']}", "severity": 1, "status": r["verification_status"]})
    ev.sort(key=lambda e: e["at"] or "", reverse=True)
    return ev


@router.get("/activity")
def activity(category: str | None = Query(None, max_length=200), q: str | None = Query(None, max_length=100),
             date_from: str | None = Query(None, alias="from", max_length=30),
             date_to: str | None = Query(None, alias="to", max_length=30),
             limit: int = Query(200, ge=1, le=1000), tz: str | None = Query(None, max_length=64),
             user=Depends(current_user)):
    zone = _tz(tz)
    cats = set(category.split(",")) if category else None
    if cats and not cats <= set(CATEGORIES):
        raise HTTPException(422, f"Unknown category. Use: {', '.join(CATEGORIES)}")
    for d in (date_from, date_to):
        if d:
            try:
                datetime.fromisoformat(d)
            except ValueError:
                raise HTTPException(422, "from/to must be ISO dates (YYYY-MM-DD)")
    with get_db() as con:
        ev = _events(con, user["id"], zone)
    if cats:
        ev = [e for e in ev if e["category"] in cats]
    # date filters compare the event's LOCAL calendar date in the user's timezone (not the UTC date)
    if date_from:
        ev = [e for e in ev if _local_date(e["at"], zone) >= date_from[:10]]
    if date_to:
        ev = [e for e in ev if _local_date(e["at"], zone) <= date_to[:10]]
    if q:
        ql = q.lower()
        ev = [e for e in ev if ql in (e["title"] + " " + (e["description"] or "")).lower()]
    return {"total": len(ev), "items": ev[:limit], "categories": CATEGORIES}


@router.get("/activity/stats")
def activity_stats(days: int = Query(30, ge=7, le=365), tz: str | None = Query(None, max_length=64),
                   user=Depends(current_user)):
    zone = _tz(tz)
    with get_db() as con:
        ev = _events(con, user["id"], zone)
    start = (utcnow().astimezone(zone) - timedelta(days=days - 1)).date()
    by_day = defaultdict(Counter)
    for e in ev:
        try:
            d = parse_iso(e["at"]).astimezone(zone).date()
        except (TypeError, ValueError):
            continue
        if d >= start:
            by_day[d.isoformat()][e["category"]] += 1
    series = []
    for k in range(days):
        d = (start + timedelta(days=k)).isoformat()
        series.append({"date": d, **{c: by_day[d].get(c, 0) for c in CATEGORIES}})
    totals = Counter(e["category"] for e in ev)
    levels = Counter(e.get("level") or "Insufficient Data" for e in ev if e["category"] == "assessment")
    notif = Counter(e["status"] for e in ev if e["category"] == "notification")
    return {"days": days, "series": series, "totals": {c: totals.get(c, 0) for c in CATEGORIES},
            "assessment_levels": [{"level": lv, "count": levels.get(lv, 0)} for lv in RISK_LEVELS + ["Insufficient Data"]],
            "notification_status": [{"status": s, "count": n} for s, n in notif.items()]}


@router.get("/activity/{key}")
def activity_detail(key: str, user=Depends(current_user)):
    try:
        kind, sid = key.split(":")
        oid = int(sid)
    except ValueError:
        raise HTTPException(422, "Invalid activity key")
    tables = {"journey": "journeys", "sharing": "journeys", "checkin": "checkins", "sos": "emergency_events",
              "notification": "notifications", "alert": "alerts", "risk_alert": "risk_alerts",
              "assessment": "risk_assessments", "report": "incident_reports"}
    if kind not in tables:
        raise HTTPException(404, "Unknown activity type")
    with get_db() as con:
        r = row(con.execute(f"SELECT * FROM {tables[kind]} WHERE id=? AND user_id=?", (oid, user["id"])).fetchone())
        if not r:
            raise HTTPException(404, "Not found")
        r.pop("share_token", None)
        for k in ("route_json",):
            if k in r:
                r["route_points"] = len(jload(r.pop(k), []))
        for k in ("route_risk_json", "factors_json", "contact_ids"):
            if k in r:
                r[k.replace("_json", "")] = jload(r.pop(k))
        if kind in ("journey", "sharing", "sos", "checkin"):
            ref = {"journey": "journey", "sharing": "journey", "sos": "emergency", "checkin": "checkin"}[kind]
            r["notifications"] = rows(con.execute(
                "SELECT contact_name, channel, status, error, created_at, message FROM notifications"
                " WHERE user_id=? AND ref_type=? AND ref_id=? ORDER BY id", (user["id"], ref, oid)).fetchall())
            r["delivery"] = notify.summarize(r["notifications"])
        if kind in ("journey", "sharing"):
            r["alerts"] = rows(con.execute("SELECT type, level, message, created_at FROM alerts WHERE journey_id=?"
                                           " ORDER BY id", (oid,)).fetchall())
        return {"key": key, "kind": kind, "record": r}


# ================================================================ dashboard
def next_slot_starts(now, n):
    """Start times of the next n time-of-day buckets (06:00, 12:00, 18:00, 22:00 local)."""
    out, day = [], now.replace(minute=0, second=0, microsecond=0)
    while len(out) < n:
        for h in (6, 12, 18, 22):
            t = day.replace(hour=h)
            if t > now and len(out) < n:
                out.append(t)
        day = day + timedelta(days=1)
        day = day.replace(hour=0)
    return out


@router.get("/dashboard")
def dashboard(lat: float | None = Query(None, ge=-90, le=90), lon: float | None = Query(None, ge=-180, le=180),
              user=Depends(current_user)):
    """Everything the main dashboard shows, from live data. Location is used only if provided by the
    device; otherwise the last consented location (<= 15 min old) is used."""
    eng = engine()
    with get_db() as con:
        u = row(con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())
        loc, loc_source = None, None
        if lat is not None and lon is not None:
            loc, loc_source = {"lat": lat, "lon": lon}, "device"
        else:
            lk = last_known_location(u)
            if lk:
                loc, loc_source = {"lat": lk["lat"], "lon": lk["lon"]}, f"last known ({lk['age_min']:.0f} min ago)"

        j = row(con.execute("SELECT * FROM journeys WHERE user_id=? AND status IN ('active','escalated')"
                            " ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone())
        journey = None
        if j:
            live = bool(j["share_active"]) and (not j.get("share_expires_at") or parse_iso(j["share_expires_at"]) > utcnow())
            journey = {"id": j["id"], "destination": j["dest_name"], "status": j["status"],
                       "progress_pct": j["progress_pct"], "eta_at": j["eta_at"], "next_checkin_due": j["next_checkin_due"],
                       "escalation_level": j["escalation_level"], "share_active": live,
                       "share_url": share_link(j["share_token"]) if live else None,
                       "share_expires_at": j["share_expires_at"], "last_risk_level": j["last_risk_level"]}
        c = row(con.execute("SELECT * FROM checkins WHERE user_id=? AND status IN ('active','overdue','escalated')"
                            " ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone())
        checkin = public_checkin(con, c) if c else None
        e = row(con.execute("SELECT id, trigger, created_at FROM emergency_events WHERE user_id=? AND status='active'"
                            " ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone())
        contacts = rows(con.execute("SELECT id, name, relation, phone, email, notify_on_sos, can_view_location"
                                    " FROM contacts WHERE user_id=? ORDER BY id", (user["id"],)).fetchall())
        unseen = rows(con.execute("SELECT * FROM alerts WHERE user_id=? AND seen=0 ORDER BY id DESC LIMIT 20",
                                  (user["id"],)).fetchall())
        recent = _events(con, user["id"])[:8]
        last_assess = row(con.execute("SELECT id, level, score, created_at, label, source FROM risk_assessments"
                                      " WHERE user_id=? ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone())
        week = iso(utcnow() - timedelta(days=7))
        counts = {
            "journeys_7d": con.execute("SELECT COUNT(*) FROM journeys WHERE user_id=? AND started_at>=?", (user["id"], week)).fetchone()[0],
            "checkins_7d": con.execute("SELECT COUNT(*) FROM checkins WHERE user_id=? AND created_at>=?", (user["id"], week)).fetchone()[0],
            "risk_alerts_7d": con.execute("SELECT COUNT(*) FROM risk_alerts WHERE user_id=? AND created_at>=?", (user["id"], week)).fetchone()[0],
            "sos_total": con.execute("SELECT COUNT(*) FROM emergency_events WHERE user_id=?", (user["id"],)).fetchone()[0],
        }

    risk, nearby, forecast = None, None, None
    if loc:
        risk = eng.point_risk(loc["lat"], loc["lon"])
        if risk.get("status") == "ok":
            risk = {k: risk[k] for k in ("status", "lat", "lon", "time_bucket", "day_type", "assessed_at",
                                         "prediction", "coverage", "explanation", "advice", "by_time_of_day",
                                         "by_day_type", "historical", "model_version", "city", "city_key", "data_source")}
            # predictive summary: the next three time slots at this place
            fc = []
            for dt in next_slot_starts(local_now(), 3):
                slot = eng.slot_for(dt)
                b, d = split_slot(slot)
                lv, sc = eng.cell_risk(loc["lat"], loc["lon"], slot)
                fc.append({"time_bucket": BUCKETS[b], "day_type": DAY_TYPES[d], "starts_at": dt.isoformat(timespec="minutes"),
                           "level": lv, "score": round(sc, 1) if sc is not None else None})
            forecast = fc
        nearby = {"police": eng.nearby(loc["lat"], loc["lon"], "police", 3, 5),
                  "hospital": eng.nearby(loc["lat"], loc["lon"], "hospital", 3, 5),
                  "source": eng.resources_meta["source"]}

    return {
        "user": {"id": u["id"], "name": u["name"], "first_name": u["name"].split()[0],
                 "onboarding_done": bool(u["onboarding_done"]), "location_consent": bool(u["location_consent"]),
                 "notifications_consent": bool(u["notifications_consent"])},
        "local_time": local_now().isoformat(timespec="seconds"),
        "location": {**loc, "source": loc_source} if loc else None,
        "risk": risk, "forecast": forecast, "nearby": nearby, "last_assessment": last_assess,
        "journey": journey, "checkin": checkin, "active_emergency": e,
        "contacts": contacts, "unseen_alerts": unseen, "recent_activity": recent, "counts": counts,
        "sharing": {"journey_link_active": bool(journey and journey["share_active"]),
                    "emergency_link_active": bool(e),
                    "location_consent": bool(u["location_consent"]),
                    "precision": u["share_precision"],
                    "share_location_in_alerts": bool(u["share_location_in_alerts"])},
        "model": {"ready": eng.ready, "version": eng.model_version, "reason": eng.unavailable_reason},
        "notification_providers": notify.providers_status(),
    }
