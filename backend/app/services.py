"""
Shared safety services used by journeys, check-ins, SOS, risk monitoring and the assistant.
All functions take an open DB connection so that callers control the transaction.
"""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

from . import notify
from .config import HELPLINES, PUBLIC_URL, local_now
from .db import audit, jload, now_iso, parse_iso, row, rows
from .risk_engine import LEVEL_RANK, engine

SOS_SHARE_HOURS = float(os.getenv("AURA_SOS_SHARE_HOURS", 12))
LAST_LOCATION_MAX_AGE_MIN = 15

CONTACT_FLAG = {
    "sos": "notify_on_sos",
    "journey": "notify_on_journey",
    "deviation": "notify_on_journey",
    "checkin": "notify_on_checkin",
    "risk": "notify_on_risk",
    "test": None,
}


def utcnow():
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def share_link(token: str) -> str:
    return f"{PUBLIC_URL}/share/{token}"


def new_token() -> str:
    return secrets.token_urlsafe(18)


def fresh_user(con, user_id: int) -> dict:
    return row(con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())


# ---------------------------------------------------------------- location & privacy
def shared_coords(user: dict, lat, lon):
    """Apply the user's precision preference before location leaves the app."""
    if lat is None or lon is None:
        return None, None
    if user.get("share_precision") == "approximate":
        return round(lat, 3), round(lon, 3)                 # ~100 m
    return round(lat, 5), round(lon, 5)


def location_text(user: dict, lat, lon, at: str | None = None, live_area_timeout: float | None = None, con=None) -> str:
    if not user.get("share_location_in_alerts", 1):
        return " (Location sharing in alerts is turned off by the user.)"
    la, lo = shared_coords(user, lat, lon)
    if la is None:
        return " Location: not available."
    from .geo import area_label
    area = area_label(lat, lon, live_area_timeout, con)     # e.g. "Kukatpally, Hyderabad" (never guessed)
    near = f" near {area}" if area else ""
    when = ""
    if at:
        try:
            when = f" at {parse_iso(at).astimezone(local_now().tzinfo):%H:%M %Z}"
        except ValueError:
            pass
    approx = " (approximate)" if user.get("share_precision") == "approximate" else ""
    return f" Last location{when}{near}{approx}: https://www.openstreetmap.org/?mlat={la}&mlon={lo}#map=17/{la}/{lo}"


def update_last_location(con, user: dict, lat: float, lon: float, accuracy_m: float | None = None,
                         force: bool = False) -> bool:
    """Store the latest known location only if the user consented (or an explicit action like SOS)."""
    if not force and not user.get("location_consent"):
        return False
    con.execute("UPDATE users SET last_lat=?, last_lon=?, last_loc_at=?, last_loc_accuracy_m=? WHERE id=?",
                (lat, lon, now_iso(), accuracy_m, user["id"]))
    return True


def last_known_location(user: dict, max_age_min: float = LAST_LOCATION_MAX_AGE_MIN):
    if user.get("last_lat") is None or not user.get("last_loc_at"):
        return None
    age = (utcnow() - parse_iso(user["last_loc_at"])).total_seconds() / 60
    if age > max_age_min:
        return None
    return {"lat": user["last_lat"], "lon": user["last_lon"], "at": user["last_loc_at"],
            "accuracy_m": user.get("last_loc_accuracy_m"), "age_min": round(age, 1)}


# ---------------------------------------------------------------- alerts & notifications
def add_alert(con, user_id, journey_id, type_, level, message, lat=None, lon=None, ref_type=None, ref_id=None,
              seen=False):
    cur = con.execute("INSERT INTO alerts(user_id, journey_id, type, level, message, lat, lon, created_at, ref_type, ref_id,"
                      " seen) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (user_id, journey_id, type_, level, message, lat, lon, now_iso(), ref_type, ref_id, int(seen)))
    if level >= 1 and not seen:            # queue a Web Push so the alert reaches the phone even if the app is closed
        from .push import enqueue
        url = "/checkin" if type_.startswith("checkin") else "/risk" if type_ == "high_risk_entry" else \
            "/sos" if type_ == "sos" else "/journey" if journey_id else "/"
        enqueue(con, user_id, cur.lastrowid, PUSH_TITLES.get(type_, "AURA-SHIELD alert"), message, url)
    return cur.lastrowid


PUSH_TITLES = {
    "checkin_reminder": "Check-in reminder", "checkin_overdue": "Are you safe?", "checkin_escalated": "Contacts notified",
    "missed_checkin": "Journey check-in missed", "missed_checkin_escalated": "Contacts notified",
    "deviation": "Route deviation", "deviation_escalated": "Contacts notified", "high_risk_entry": "Higher-risk area",
    "sos": "Emergency alert", "journey_expired": "Journey closed", "share_expired": "Sharing expired",
}


def contacts_for(con, user_id: int, kind: str, contact_ids: list[int] | None = None) -> list[dict]:
    cs = rows(con.execute("SELECT * FROM contacts WHERE user_id=? ORDER BY id", (user_id,)).fetchall())
    if contact_ids is not None and kind != "sos":
        wanted = set(contact_ids)
        return [c for c in cs if c["id"] in wanted]
    flag = CONTACT_FLAG.get(kind)
    out = [c for c in cs if not flag or c.get(flag)]
    if kind == "journey":
        out = [c for c in out if c.get("can_view_location")]
    return out


def notify_contacts(con, user: dict, message: str, kind: str, ref_type=None, ref_id=None,
                    contact_ids: list[int] | None = None) -> list[dict]:
    results = []
    for c in contacts_for(con, user["id"], kind, contact_ids):
        results.append(notify.deliver(con, user, c, message, kind=kind, ref_type=ref_type, ref_id=ref_id,
                                      subject=f"AURA-SHIELD: {kind.upper()} alert from {user['name']}"))
    return results


def delivery_text(results: list[dict]) -> str:
    """Human summary that never overstates delivery: only provider-confirmed messages are 'delivered'."""
    s = notify.summarize(results)
    if s["total"] == 0:
        return "no trusted contacts are set up for this alert"
    parts = []
    if s["delivered"]:
        parts.append(f"{s['delivered']} delivered (confirmed)")
    if s["accepted"] + s["sent"]:
        parts.append(f"{s['accepted'] + s['sent']} sent to the provider (delivery not yet confirmed)")
    if s["failed"]:
        parts.append(f"{s['failed']} failed" + (" – retrying" if s["pending_retry"] else ""))
    if s["undelivered"]:
        parts.append(f"{s['undelivered']} undelivered")
    if s["no_provider"]:
        parts.append(f"{s['no_provider']} not delivered (no SMS/e-mail provider configured)")
    if s["no_channel"]:
        parts.append(f"{s['no_channel']} without a phone/e-mail")
    return ", ".join(parts)


# ---------------------------------------------------------------- risk-zone monitoring
def evaluate_risk_zone(con, user: dict, lat: float, lon: float, context: str = "monitor",
                       journey_id: int | None = None) -> dict | None:
    """High-risk area ENTRY detection with duplicate prevention. Returns an alert payload or None."""
    eng = engine()
    if not eng.ready:
        return None
    key = eng.cell_key(lat, lon)
    level, score = eng.cell_risk(lat, lon, eng.slot_for())
    prev_key, prev_level = user.get("last_zone_key"), user.get("last_zone_level")
    con.execute("UPDATE users SET last_zone_key=?, last_zone_level=? WHERE id=?", (key, level, user["id"]))
    user["last_zone_key"], user["last_zone_level"] = key, level
    if not user.get("risk_alerts_enabled", 1) or level is None:
        return None
    min_rank = LEVEL_RANK.get(user.get("risk_alert_min_level") or "High", 2)
    if LEVEL_RANK[level] < min_rank:
        return None
    # entry = previous zone was below the alert threshold (or unknown) ...
    entered = prev_level is None or LEVEL_RANK.get(prev_level, -1) < min_rank or \
        (LEVEL_RANK.get(prev_level, -1) < LEVEL_RANK[level] and level == "Critical")
    if not entered and prev_key == key:
        return None
    # ... and no alert for this same cell inside the cool-down window
    cooldown = int(user.get("risk_alert_cooldown_min") or 30)
    since = iso(utcnow() - timedelta(minutes=cooldown))
    dup = con.execute("SELECT 1 FROM risk_alerts WHERE user_id=? AND cell_key=? AND created_at>=? LIMIT 1",
                      (user["id"], key, since)).fetchone()
    if dup or not entered:
        return None

    full = eng.point_risk(lat, lon)
    reasons = [f"{e['label']} ({e['value']})" for e in full.get("explanation", []) if e["impact"] > 0][:3]
    police = eng.nearby(lat, lon, "police", 2, 5)
    hospital = eng.nearby(lat, lon, "hospital", 1, 5)
    msg = f"You're entering a predicted {level.upper()} risk area ({full['time_bucket']}, {full['day_type']})."
    cur = con.execute("INSERT INTO risk_alerts(user_id, cell_key, level, score, lat, lon, message, context, created_at)"
                      " VALUES (?,?,?,?,?,?,?,?,?)",
                      (user["id"], key, level, score, lat, lon, msg, context, now_iso()))
    ra_id = cur.lastrowid
    add_alert(con, user["id"], journey_id, "high_risk_entry", 1 if level != "Critical" else 2, msg, lat, lon,
              "risk_alert", ra_id)
    notified = []
    if level == "Critical" and user.get("risk_alert_notify_contacts"):
        link = ""
        if journey_id:
            j = row(con.execute("SELECT share_token, share_active FROM journeys WHERE id=?", (journey_id,)).fetchone())
            if j and j["share_active"]:
                link = f" Live: {share_link(j['share_token'])}"
        notified = notify_contacts(con, user, f"AURA-SHIELD: {user['name']} entered a predicted critical-risk area."
                                   f"{location_text(user, lat, lon, now_iso(), con=con)}{link}", "risk", "risk_alert", ra_id)
    return {"id": ra_id, "type": "high_risk_entry", "level": level, "score": round(score, 1), "message": msg,
            "reasons": reasons, "nearest_police": police, "nearest_hospital": hospital,
            "contacts_notified": notify.summarize(notified) if notified else None,
            "disclaimer": "AI-generated prediction from historical reports - not a guarantee."}


# ---------------------------------------------------------------- emergency / SOS
DUPLICATE_SOS_WINDOW_S = 60
MANUAL_TRIGGERS = ("button", "shake", "assistant")


def create_emergency(con, user: dict, lat=None, lon=None, accuracy_m=None, trigger="button",
                     journey_id=None, note=None, silent=False, location_source="gps", recorded_at=None) -> dict:
    eng = engine()
    user = fresh_user(con, user["id"])
    # duplicate protection: a second SOS within 60 s of an active one (double tap, retry after a timeout)
    # returns the existing event instead of creating another and re-notifying everyone
    # Only presses of the same kind are merged: a deliberate press after a silent / automatic SOS is a real
    # escalation and must go out (with its own location and note).
    group = MANUAL_TRIGGERS if trigger in MANUAL_TRIGGERS else (trigger,)
    recent = row(con.execute("SELECT id FROM emergency_events WHERE user_id=? AND status='active' AND created_at>=?"
                             f" AND trigger IN ({','.join('?' * len(group))}) ORDER BY id DESC LIMIT 1",
                             (user["id"], iso(utcnow() - timedelta(seconds=DUPLICATE_SOS_WINDOW_S)), *group)).fetchone())
    if recent:
        if lat is not None:
            update_last_location(con, user, lat, lon, accuracy_m, force=True)
            # the first press had no fix but this one does -> attach it to the active event (contacts' live link updates)
            con.execute("UPDATE emergency_events SET lat=?, lon=?, accuracy_m=?, location_at=?, location_source=?"
                        " WHERE id=? AND lat IS NULL", (lat, lon, accuracy_m, recorded_at or now_iso(),
                                                       "device GPS" if location_source == "gps" else "manually chosen location",
                                                       recent["id"]))
        st = emergency_status(con, user["id"], recent["id"])
        return {"event_id": recent["id"], "status": "active", "duplicate": True, "trigger": st["trigger"],
                "created_at": st["created_at"],
                "location": {"lat": st["lat"], "lon": st["lon"], "accuracy_m": st["accuracy_m"], "at": st["location_at"],
                             "source": st["location_source"]} if st["lat"] is not None else None,
                "share_url": st["share_url"], "share_expires_at": st["share_expires_at"],
                "notifications": st["notifications"], "delivery": st["delivery"], "delivery_text": st["delivery_text"],
                "contacts_notified": st["delivery"]["reached"], "nearest_police": eng.nearby(st["lat"], st["lon"], "police", 2),
                "nearest_hospitals": eng.nearby(st["lat"], st["lon"], "hospital", 2), "helplines": HELPLINES,
                "silent": silent, "message": st["message"]}
    loc_source = ("device GPS" if location_source == "gps" else "manually chosen location") if lat is not None else None
    loc_at = (recorded_at or now_iso()) if lat is not None else None
    if lat is None:
        lk = last_known_location(user)
        if lk:
            lat, lon, accuracy_m, loc_at = lk["lat"], lk["lon"], lk["accuracy_m"], lk["at"]
            loc_source = f"last known ({lk['age_min']:.0f} min ago)"
    if lat is not None:
        update_last_location(con, user, lat, lon, accuracy_m, force=True)

    if journey_id is None:
        a = con.execute("SELECT id FROM journeys WHERE user_id=? AND status IN ('active','escalated')",
                        (user["id"],)).fetchone()
        journey_id = a[0] if a else None

    token = new_token()
    expires = iso(utcnow() + timedelta(hours=SOS_SHARE_HOURS))
    cur = con.execute(
        "INSERT INTO emergency_events(user_id, journey_id, trigger, status, lat, lon, accuracy_m, location_at,"
        " location_source, share_token, share_expires_at, note, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (user["id"], journey_id, trigger, "active", lat, lon, accuracy_m, loc_at, loc_source, token, expires,
         note, now_iso()))
    eid = cur.lastrowid
    if journey_id:
        con.execute("UPDATE journeys SET status='escalated', escalation_level=3, share_active=1 WHERE id=?", (journey_id,))

    police = eng.nearby(lat, lon, "police", 2) if lat is not None else []
    hospital = eng.nearby(lat, lon, "hospital", 2) if lat is not None else []
    reason = {"button": "SOS button", "shake": "phone-shake SOS", "silent": "silent SOS", "assistant": "assistant emergency request",
              "safe_phrase": "discreet safe phrase", "checkin_missed": "no response to safety check-ins",
              "deviation": "asked for help after a route deviation"}.get(trigger, trigger)
    msg = f"EMERGENCY ({reason}): {user['name']} needs help.{location_text(user, lat, lon, loc_at, live_area_timeout=2.0, con=con)}"
    if lat is not None and location_source == "manual":
        msg += " (location chosen manually - may not be where they are now)"
    if user.get("share_location_in_alerts", 1):
        msg += f" Live emergency link: {share_link(token)}"
    if note:
        msg += f" Note: {note}"
    if police:
        msg += f" Nearest police: {police[0]['name']} ({police[0]['distance_km']} km)."
    msg += " Call 112 if you cannot reach them."
    con.execute("UPDATE emergency_events SET message=? WHERE id=?", (msg, eid))
    results = notify_contacts(con, user, msg, "sos", "emergency", eid)
    summary = notify.summarize(results)
    add_alert(con, user["id"], journey_id, "sos", 3, f"SOS created ({reason}) - {delivery_text(results)}.",
              lat, lon, "emergency", eid, seen=silent)        # silent/discreet SOS never pops up on screen
    audit(con, user["id"], "sos", f"{eid}:{trigger}")
    return {"event_id": eid, "status": "active", "trigger": trigger, "created_at": now_iso(),
            "location": {"lat": lat, "lon": lon, "accuracy_m": accuracy_m, "at": loc_at, "source": loc_source}
            if lat is not None else None,
            "share_url": share_link(token), "share_expires_at": expires,
            "notifications": results, "delivery": summary, "delivery_text": delivery_text(results),
            "contacts_notified": summary["reached"],     # handed to a provider; see delivery for confirmations
            "nearest_police": police, "nearest_hospitals": hospital, "helplines": HELPLINES,
            "silent": silent, "message": msg}


def resolve_emergency(con, user: dict, event_id: int | None = None, note: str = "I'm safe now") -> dict:
    q = "SELECT * FROM emergency_events WHERE user_id=? AND status='active'"
    args = [user["id"]]
    if event_id:
        q += " AND id=?"
        args.append(event_id)
    evs = rows(con.execute(q, args).fetchall())
    results = []
    for e in evs:
        con.execute("UPDATE emergency_events SET status='resolved', resolved_at=?, share_expires_at=? WHERE id=?",
                    (now_iso(), now_iso(), e["id"]))
        if e["journey_id"]:
            con.execute("UPDATE journeys SET status='active', escalation_level=0 WHERE id=? AND status='escalated'",
                        (e["journey_id"],))
    con.execute("UPDATE alerts SET resolved=1 WHERE user_id=? AND type='sos'", (user["id"],))
    if evs:
        results = notify_contacts(con, user, f"Update from {user['name']} (AURA-SHIELD): {note}. The emergency alert "
                                  "was cancelled.", "sos", "emergency", evs[-1]["id"])
        audit(con, user["id"], "sos_resolve", ",".join(str(e["id"]) for e in evs))
    return {"resolved": [e["id"] for e in evs], "notifications": results,
            "delivery": notify.summarize(results), "delivery_text": delivery_text(results) if evs else None}


def emergency_status(con, user_id: int, eid: int) -> dict | None:
    e = row(con.execute("SELECT * FROM emergency_events WHERE id=? AND user_id=?", (eid, user_id)).fetchone())
    if not e:
        return None
    ns = rows(con.execute("SELECT id, contact_id, contact_name, channel, recipient, status, provider, error,"
                          " created_at, sent_at, message FROM notifications WHERE user_id=? AND ref_type='emergency'"
                          " AND ref_id=? ORDER BY id", (user_id, eid)).fetchall())
    e["share_url"] = share_link(e["share_token"]) if e["status"] == "active" else None
    e.pop("share_token", None)
    e["notifications"] = ns
    e["delivery"] = notify.summarize(ns)
    e["delivery_text"] = delivery_text(ns)
    return e


def selected_contact_ids(j: dict):
    return jload(j.get("contact_ids"))
