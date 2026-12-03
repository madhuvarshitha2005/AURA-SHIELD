"""
Safety workflows: trusted contacts, Follow-Me journeys (route deviation, arrival detection,
high-risk-zone entry), emergency SOS, public token-gated share views, alerts and the
notification outbox.

Endpoint names from v1 are preserved; the v2 spec names are added as aliases.
"""
from __future__ import annotations

import json
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query

from . import notify
from .config import (ARRIVAL_RADIUS_M, DEVIATION_ESCALATE_PINGS, DEVIATION_SNOOZE_MIN, DEVIATION_THRESHOLD_M,
                     DEVIATION_WARN_PINGS, HELPLINES, MAX_USABLE_ACCURACY_M)
from .db import audit, get_db, jload, now_iso, parse_iso, row, rows
from .risk_engine import engine
from .routing import progress_along_route, route_length_m
from .geo import area_label
from .schemas import BatteryIn, ContactIn, DeviationIn, JourneyStartIn, LocationIn, PingIn, SOSIn
from .security import current_user
from .services import (add_alert, create_emergency, delivery_text, emergency_status, evaluate_risk_zone,
                       fresh_user, iso, location_text, new_token, notify_contacts, resolve_emergency,
                       share_link, shared_coords, update_last_location, utcnow)

router = APIRouter(prefix="/api", tags=["safety"])
SPEED_MPS = {"walk": 1.3, "drive": 6.5}
STALE_FIX_S = 120          # GPS fixes older than this are stored but never used for deviation / zone alerts


# ================================================================ contacts
def _contact(con, cid, uid):
    c = row(con.execute("SELECT * FROM contacts WHERE id=? AND user_id=?", (cid, uid)).fetchone())
    if not c:
        raise HTTPException(404, "Contact not found")
    return c


@router.get("/contacts", tags=["contacts"])
def list_contacts(user=Depends(current_user)):
    with get_db() as con:
        return rows(con.execute("SELECT * FROM contacts WHERE user_id=? ORDER BY id", (user["id"],)).fetchall())


@router.get("/contacts/{cid}", tags=["contacts"])
def get_contact(cid: int, user=Depends(current_user)):
    with get_db() as con:
        c = _contact(con, cid, user["id"])
        c["recent_notifications"] = rows(con.execute(
            "SELECT id, kind, channel, status, error, created_at, message FROM notifications"
            " WHERE user_id=? AND contact_id=? ORDER BY id DESC LIMIT 20", (user["id"], cid)).fetchall())
        return c


@router.post("/contacts", status_code=201, tags=["contacts"])
def add_contact(body: ContactIn, user=Depends(current_user)):
    if not body.phone and not body.email:
        raise HTTPException(422, "Provide a phone number or e-mail for the contact")
    with get_db() as con:
        dup = con.execute("SELECT name FROM contacts WHERE user_id=? AND ((phone IS NOT NULL AND REPLACE(REPLACE(phone,' ',''),'-','')=?)"
                          " OR (email IS NOT NULL AND LOWER(email)=?))",
                          (user["id"], (body.phone or "").replace(" ", "").replace("-", "") or "\x00",
                           (body.email or "").lower() or "\x00")).fetchone()
        if dup:
            raise HTTPException(409, f"{dup[0]} already uses this phone number or e-mail")
        n = con.execute("SELECT COUNT(*) FROM contacts WHERE user_id=?", (user["id"],)).fetchone()[0]
        if n >= 10:
            raise HTTPException(400, "Maximum of 10 trusted contacts")
        cur = con.execute(
            "INSERT INTO contacts(user_id,name,phone,email,relation,can_view_location,notify_on_sos,notify_on_journey,"
            "notify_on_checkin,notify_on_risk,preferred_channel,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (user["id"], body.name.strip(), body.phone, body.email, body.relation, int(body.can_view_location),
             int(body.notify_on_sos), int(body.notify_on_journey), int(body.notify_on_checkin),
             int(body.notify_on_risk), body.preferred_channel, now_iso(), now_iso()))
        audit(con, user["id"], "contact_add", body.name)
        return row(con.execute("SELECT * FROM contacts WHERE id=?", (cur.lastrowid,)).fetchone())


@router.put("/contacts/{cid}", tags=["contacts"])
def update_contact(cid: int, body: ContactIn, user=Depends(current_user)):
    if not body.phone and not body.email:
        raise HTTPException(422, "Provide a phone number or e-mail for the contact")
    with get_db() as con:
        _contact(con, cid, user["id"])
        con.execute("UPDATE contacts SET name=?,phone=?,email=?,relation=?,can_view_location=?,notify_on_sos=?,"
                    "notify_on_journey=?,notify_on_checkin=?,notify_on_risk=?,preferred_channel=?,updated_at=?"
                    " WHERE id=? AND user_id=?",
                    (body.name.strip(), body.phone, body.email, body.relation, int(body.can_view_location),
                     int(body.notify_on_sos), int(body.notify_on_journey), int(body.notify_on_checkin),
                     int(body.notify_on_risk), body.preferred_channel, now_iso(), cid, user["id"]))
        audit(con, user["id"], "contact_update", str(cid))
        return row(con.execute("SELECT * FROM contacts WHERE id=?", (cid,)).fetchone())


@router.delete("/contacts/{cid}", status_code=204, tags=["contacts"])
def delete_contact(cid: int, user=Depends(current_user)):
    with get_db() as con:
        r = con.execute("DELETE FROM contacts WHERE id=? AND user_id=?", (cid, user["id"]))
        if r.rowcount == 0:
            raise HTTPException(404, "Contact not found")
        audit(con, user["id"], "contact_delete", str(cid))


@router.post("/contacts/{cid}/test", tags=["contacts"])
def test_contact(cid: int, user=Depends(current_user)):
    """Send a real test message through the configured provider and report the true outcome."""
    with get_db() as con:
        c = _contact(con, cid, user["id"])
        res = notify.deliver(con, user, c, f"AURA-SHIELD test: {user['name']} added you as a trusted contact. "
                             "No action is needed.", kind="test", ref_type="contact", ref_id=cid,
                             subject="AURA-SHIELD test notification")
        return {"notification": res, "delivered": res["status"] == "delivered",
                "reached_provider": res["status"] in notify.REACHED,
                "providers": notify.providers_status()}


# ================================================================ journeys
def _journey(con, jid, user_id):
    j = row(con.execute("SELECT * FROM journeys WHERE id=? AND user_id=?", (jid, user_id)).fetchone())
    if not j:
        raise HTTPException(404, "Journey not found")
    return j


def _share_live(j) -> bool:
    if not j.get("share_active") or j["status"] not in ("active", "escalated"):
        return False
    exp = j.get("share_expires_at")
    return not exp or parse_iso(exp) > utcnow()


def _public_journey(con, j, full=True):
    j = dict(j)
    j["route"] = jload(j.pop("route_json"), [])
    j["route_risk"] = jload(j.pop("route_risk_json"))
    j["contact_ids"] = jload(j.get("contact_ids"))
    live = _share_live(j)
    j["share_url"] = share_link(j["share_token"]) if live else None
    j["share_status"] = "active" if live else ("expired" if j.get("share_active") else "off")
    j.pop("share_token", None)
    if full:
        j["alerts"] = rows(con.execute("SELECT * FROM alerts WHERE journey_id=? ORDER BY id DESC LIMIT 30",
                                       (j["id"],)).fetchall())
        pts = rows(con.execute("SELECT lat, lon, source, device_at, accuracy_m FROM pings WHERE journey_id=? ORDER BY id",
                               (j["id"],)).fetchall())
        j["track"] = [[p["lat"], p["lon"]] for p in pts]
        j["track_points"] = pts[-200:]
        j["simulated_points"] = sum(1 for p in pts if p["source"] == "simulated")
        if j["contact_ids"] is not None:
            ids = j["contact_ids"] or [-1]
            q = f"SELECT id, name, relation FROM contacts WHERE user_id=? AND id IN ({','.join('?' * len(ids))})"
            j["contacts"] = rows(con.execute(q, (j["user_id"], *ids)).fetchall())
    return j


@router.post("/journeys", status_code=201, tags=["journeys"])
@router.post("/journeys/start", status_code=201, tags=["journeys"])
def start_journey(body: JourneyStartIn, user=Depends(current_user)):
    with get_db() as con:
        u = fresh_user(con, user["id"])
        active = con.execute("SELECT id FROM journeys WHERE user_id=? AND status IN ('active','escalated')",
                             (user["id"],)).fetchone()
        if active:
            raise HTTPException(409, f"Journey {active[0]} is already active - end it first")
        if body.contact_ids:
            own = {r[0] for r in con.execute("SELECT id FROM contacts WHERE user_id=?", (user["id"],))}
            if not set(body.contact_ids) <= own:
                raise HTTPException(403, "One or more selected contacts do not belong to you")
        now = utcnow()
        total = body.distance_m or route_length_m(body.route)
        dur = body.expected_duration_min or max(1, total / SPEED_MPS[body.mode] / 60)
        exp_min = body.share_expiry_min or max(int(u.get("share_default_expiry_min") or 120), int(dur * 2) + 30)
        cur = con.execute(
            "INSERT INTO journeys(user_id,origin_lat,origin_lon,dest_lat,dest_lon,dest_name,mode,route_json,route_risk_json,"
            "status,started_at,expected_end_at,checkin_interval_min,next_checkin_due,share_token,last_lat,last_lon,"
            "last_seen_at,contact_ids,share_expires_at,eta_at,total_distance_m,remaining_m,deviation_threshold_m)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (user["id"], body.origin.lat, body.origin.lon, body.destination.lat, body.destination.lon,
             body.destination_name, body.mode, json.dumps(body.route), json.dumps(body.route_risk),
             "active", iso(now), iso(now + timedelta(minutes=dur)), body.checkin_interval_min,
             iso(now + timedelta(minutes=body.checkin_interval_min)), new_token(),
             body.origin.lat, body.origin.lon, iso(now),
             json.dumps(body.contact_ids) if body.contact_ids is not None else None,
             iso(now + timedelta(minutes=exp_min)), iso(now + timedelta(minutes=dur)), round(total), round(total),
             body.deviation_threshold_m or DEVIATION_THRESHOLD_M))
        jid = cur.lastrowid
        j = _journey(con, jid, user["id"])
        update_last_location(con, u, body.origin.lat, body.origin.lon)
        res = notify_contacts(con, u, f"AURA-SHIELD: {u['name']} started a journey to "
                              f"{body.destination_name or 'their destination'} (ETA ~{round(dur)} min). "
                              f"Follow live (link expires automatically): {share_link(j['share_token'])}",
                              "journey", "journey", jid, body.contact_ids)
        add_alert(con, user["id"], jid, "journey_started", 0,
                  f"Follow-Me sharing on - contacts: {delivery_text(res)}.", ref_type="journey", ref_id=jid)
        audit(con, user["id"], "journey_start", str(jid))
        out = _public_journey(con, j)
        out["notifications"] = res
        out["delivery"] = notify.summarize(res)
        return out


@router.get("/journeys/active", tags=["journeys"])
def active_journey(user=Depends(current_user)):
    with get_db() as con:
        j = row(con.execute("SELECT * FROM journeys WHERE user_id=? AND status IN ('active','escalated')"
                            " ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone())
        return _public_journey(con, j) if j else None


@router.get("/journeys", tags=["journeys"])
def journey_history(limit: int = Query(50, ge=1, le=200), user=Depends(current_user)):
    with get_db() as con:
        return rows(con.execute(
            "SELECT id,dest_name,mode,status,started_at,ended_at,expected_end_at,missed_checkins,escalation_level,"
            "last_risk_level,total_distance_m,progress_pct FROM journeys WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user["id"], limit)).fetchall())


@router.get("/journeys/{jid}", tags=["journeys"])
def get_journey(jid: int, user=Depends(current_user)):
    with get_db() as con:
        return _public_journey(con, _journey(con, jid, user["id"]))


@router.post("/journeys/{jid}/ping", tags=["journeys"])
@router.post("/journeys/{jid}/location", tags=["journeys"])
def ping(jid: int, body: PingIn, user=Depends(current_user)):
    eng = engine()
    with get_db() as con:
        u = fresh_user(con, user["id"])
        j = _journey(con, jid, user["id"])
        if j["status"] not in ("active", "escalated"):
            raise HTTPException(409, "Journey is not active")
        route = jload(j["route_json"], [])
        dev, along, total = progress_along_route(body.lat, body.lon, route)
        thr = j.get("deviation_threshold_m") or DEVIATION_THRESHOLD_M
        acc = body.accuracy_m
        events = []
        now = utcnow()

        # ---- device timestamp: reject future fixes, never act on outdated ones ------------
        device_at, stale = None, False
        if body.recorded_at:
            try:
                device_at = parse_iso(body.recorded_at)
            except ValueError:
                raise HTTPException(422, "recorded_at must be an ISO-8601 timestamp")
            if (device_at - now).total_seconds() > 120:
                raise HTTPException(422, "recorded_at is in the future - check the device clock")
            stale = (now - device_at).total_seconds() > STALE_FIX_S
        if stale:
            con.execute("INSERT INTO pings(journey_id, lat, lon, at, risk_level, deviation_m, device_at, accuracy_m, source)"
                        " VALUES (?,?,?,?,?,?,?,?,?)", (jid, body.lat, body.lon, now_iso(), None, round(dev, 1),
                                                       iso(device_at), acc, body.source))
            return {"stale": True, "risk_level": j["last_risk_level"], "deviation_m": round(dev, 1),
                    "progress_pct": j["progress_pct"], "eta_at": j["eta_at"], "near_destination": False,
                    "events": [{"type": "stale_location", "message": "Received an outdated GPS reading - it was "
                                "stored but not used for alerts. Waiting for a fresh fix."}]}

        # ---- route deviation (GPS-noise aware) --------------------------------------------
        usable = acc is None or acc <= MAX_USABLE_ACCURACY_M
        effective_dev = max(0.0, dev - (acc or 0))          # only count deviation beyond the fix's uncertainty
        snoozed = j.get("deviation_snooze_until") and parse_iso(j["deviation_snooze_until"]) > now
        off_now = usable and effective_dev > thr
        off = (j["off_route_count"] + 1) if off_now else (j["off_route_count"] if not usable else 0)
        if snoozed:
            off = 0                                          # user said "I'm OK" recently
        if off_now and not snoozed:
            if off == DEVIATION_WARN_PINGS:
                add_alert(con, user["id"], jid, "deviation", 1,
                          f"You are about {dev:.0f} m away from your planned route.", body.lat, body.lon)
                events.append({"type": "deviation", "requires_response": True, "deviation_m": round(dev),
                               "message": f"You seem to be {dev:.0f} m off your planned route. Are you OK? "
                                          f"If you don't respond, your contacts will be told."})
            elif off == DEVIATION_ESCALATE_PINGS:
                add_alert(con, user["id"], jid, "deviation_escalated", 2,
                          "Still off route with no response - trusted contacts notified.", body.lat, body.lon)
                res = notify_contacts(con, u, ("[TEST - simulated location] " if body.source == "simulated" else "")
                                      + f"AURA-SHIELD: {u['name']} has left their planned route by about "
                                      f"{dev:.0f} m and has not confirmed they are OK."
                                      f"{location_text(u, body.lat, body.lon, now_iso(), con=con)} "
                                      f"Live: {share_link(j['share_token'])}",
                                      "deviation", "journey", jid, jload(j.get("contact_ids")))
                events.append({"type": "deviation_escalated", "delivery": notify.summarize(res),
                               "message": f"Persistent deviation - contacts: {delivery_text(res)}."})
        if not usable:
            events.append({"type": "low_accuracy", "message": f"GPS accuracy is low ({acc:.0f} m) - "
                           "deviation checks paused until the signal improves."})

        # ---- high-risk zone entry --------------------------------------------------------
        zone = evaluate_risk_zone(con, u, body.lat, body.lon, "journey", jid)
        if zone:
            events.append(zone)
        level, score = eng.cell_risk(body.lat, body.lon, eng.slot_for())

        # ---- progress, ETA, arrival -------------------------------------------------------
        remaining = max(0.0, total - along) if total else None
        d_dest = progress_along_route(body.lat, body.lon, [[j["dest_lat"], j["dest_lon"]]] * 2)[0]
        near = d_dest <= max(ARRIVAL_RADIUS_M, min(acc or 0, MAX_USABLE_ACCURACY_M))
        pct = 100.0 if near else (round(min(99.0, along / total * 100), 1) if total else 0.0)
        eta = iso(now + timedelta(seconds=(remaining or 0) / SPEED_MPS.get(j["mode"], 1.3)))
        arrival_prompt = near and not j.get("arrival_prompted_at")
        if arrival_prompt:
            add_alert(con, user["id"], jid, "arrival_detected", 0, "You're near your destination - confirm arrival.")
            events.append({"type": "arrival", "requires_response": True,
                           "message": "You've reached your destination area. Confirm you've arrived safely?"})

        con.execute("UPDATE journeys SET last_lat=?, last_lon=?, last_seen_at=?, last_risk_level=?, deviation_m=?,"
                    " off_route_count=?, last_accuracy_m=?, progress_pct=?, remaining_m=?, eta_at=?,"
                    " arrival_prompted_at=COALESCE(arrival_prompted_at, ?) WHERE id=?",
                    (body.lat, body.lon, now_iso(), level, round(dev, 1), off, acc, pct,
                     round(remaining) if remaining is not None else None, eta,
                     now_iso() if near else None, jid))
        con.execute("INSERT INTO pings(journey_id, lat, lon, at, risk_level, deviation_m, device_at, accuracy_m, source)"
                    " VALUES (?,?,?,?,?,?,?,?,?)", (jid, body.lat, body.lon, now_iso(), level, round(dev, 1),
                                                   iso(device_at) if device_at else None, acc, body.source))
        if body.source == "gps":                         # simulated test positions never become "last known location"
            update_last_location(con, u, body.lat, body.lon, acc, force=True)   # active journey = explicit sharing
        con.execute("UPDATE journeys SET last_source=? WHERE id=?", (body.source, jid))
        return {"stale": False, "risk_level": level, "risk_score": score, "deviation_m": round(dev, 1),
                "effective_deviation_m": round(effective_dev, 1), "threshold_m": thr,
                "off_route": bool(off_now), "gps_usable": usable, "progress_pct": pct,
                "remaining_m": round(remaining) if remaining is not None else None, "eta_at": eta,
                "near_destination": near, "distance_to_destination_m": round(d_dest), "events": events}


@router.post("/journeys/{jid}/deviation", tags=["journeys"])
def deviation_response(jid: int, body: DeviationIn, user=Depends(current_user)):
    """User answers a deviation prompt: 'acknowledge' (I'm OK), 'need_help' (SOS) or 'report'."""
    with get_db() as con:
        j = _journey(con, jid, user["id"])
        if j["status"] not in ("active", "escalated"):
            raise HTTPException(409, "Journey is not active")
        if body.action == "acknowledge":
            until = iso(utcnow() + timedelta(minutes=DEVIATION_SNOOZE_MIN))
            con.execute("UPDATE journeys SET off_route_count=0, deviation_snooze_until=? WHERE id=?", (until, jid))
            add_alert(con, user["id"], jid, "deviation_ack", 0, "You confirmed you're OK after a route change.")
            return {"ok": True, "snoozed_until": until}
        if body.action == "need_help":
            lat = body.lat if body.lat is not None else j["last_lat"]
            lon = body.lon if body.lon is not None else j["last_lon"]
            return {"ok": True, "emergency": create_emergency(con, user, lat, lon, None, "deviation", jid)}
        add_alert(con, user["id"], jid, "deviation", 1, "Route deviation reported by the app.", body.lat, body.lon)
        return {"ok": True}


LOW_BATTERY = 0.15


@router.post("/journeys/{jid}/battery", tags=["journeys"])
def journey_battery(jid: int, body: BatteryIn, user=Depends(current_user)):
    """Low-battery safeguard: the first time the phone reports <= 15 % (and not charging) during an active
    journey, the journey's contacts get the live link and last location BEFORE the phone dies. Once per journey."""
    with get_db() as con:
        j = _journey(con, jid, user["id"])
        con.execute("UPDATE journeys SET battery_level=? WHERE id=?", (body.level, jid))
        if j["status"] not in ("active", "escalated") or body.charging or body.level > LOW_BATTERY:
            return {"alerted": False, "reason": "not_low" if body.level > LOW_BATTERY or body.charging else "journey_not_active"}
        # compare-and-set: concurrent reports from two tabs can't alert twice
        if not con.execute("UPDATE journeys SET battery_alert_at=? WHERE id=? AND battery_alert_at IS NULL",
                           (now_iso(), jid)).rowcount:
            return {"alerted": False, "reason": "already_alerted"}
        u = fresh_user(con, user["id"])
        pct = round(body.level * 100)
        live = f" Live: {share_link(j['share_token'])}" if _share_live(j) else ""
        res = notify_contacts(con, u, f"AURA-SHIELD: {u['name']}'s phone battery is at {pct}% during a journey to "
                              f"{j.get('dest_name') or 'their destination'}. If it switches off, this is the last "
                              f"known position.{location_text(u, j.get("last_lat"), j.get("last_lon"), j.get("last_seen_at"), con=con)}"
                              f"{live}", "journey", "journey", jid, jload(j.get("contact_ids")))
        add_alert(con, user["id"], jid, "low_battery", 1,
                  f"Battery {pct}% - low-battery alert with your live link to contacts: {delivery_text(res)}.")
        return {"alerted": True, "level": body.level, "delivery": notify.summarize(res), "delivery_text": delivery_text(res)}


@router.post("/journeys/{jid}/checkin", tags=["journeys"])
def journey_checkin(jid: int, user=Depends(current_user)):
    with get_db() as con:
        j = _journey(con, jid, user["id"])
        if j["status"] not in ("active", "escalated"):
            raise HTTPException(409, "Journey is not active")
        nxt = iso(utcnow() + timedelta(minutes=j["checkin_interval_min"]))
        con.execute("UPDATE journeys SET next_checkin_due=?, escalation_level=0, status='active' WHERE id=?", (nxt, jid))
        con.execute("UPDATE alerts SET resolved=1 WHERE journey_id=? AND type LIKE 'missed_checkin%'", (jid,))
        add_alert(con, user["id"], jid, "checkin", 0, "Checked in - I'm safe.")
        res = []
        if j["escalation_level"] >= 2:
            res = notify_contacts(con, user, f"AURA-SHIELD update: {user['name']} checked in and is safe.",
                                  "checkin", "journey", jid, jload(j.get("contact_ids")))
        return {"next_checkin_due": nxt, "delivery": notify.summarize(res) if res else None}


def _end(con, user, j, status):
    jid = j["id"]
    con.execute("UPDATE journeys SET status=?, ended_at=?, share_active=0, next_checkin_due=NULL,"
                " progress_pct=CASE WHEN ?='completed' THEN 100 ELSE progress_pct END WHERE id=?",
                (status, now_iso(), status, jid))
    con.execute("UPDATE alerts SET resolved=1 WHERE journey_id=?", (jid,))
    con.execute("UPDATE checkins SET status='completed', completed_at=?, updated_at=? WHERE journey_id=?"
                " AND status IN ('active','overdue')", (now_iso(), now_iso(), jid))
    res = []
    if j["status"] in ("active", "escalated"):
        res = notify_contacts(con, user, f"AURA-SHIELD: {user['name']} has "
                              f"{'arrived safely' if status == 'completed' else 'ended the journey'}. "
                              "Live sharing has stopped.", "journey", "journey", jid, jload(j.get("contact_ids")))
    add_alert(con, user["id"], jid, "journey_" + status, 0,
              ("Arrived - " if status == "completed" else "Journey ended - ") + "location sharing stopped.")
    audit(con, user["id"], "journey_end", f"{jid}:{status}")
    return {"ok": True, "status": status, "sharing": "stopped", "delivery": notify.summarize(res)}


@router.post("/journeys/{jid}/end", tags=["journeys"])
def end_journey(jid: int, status: str = "completed", user=Depends(current_user)):
    if status not in ("completed", "cancelled"):
        raise HTTPException(422, "status must be completed or cancelled")
    with get_db() as con:
        return _end(con, user, _journey(con, jid, user["id"]), status)


@router.post("/journeys/{jid}/complete", tags=["journeys"])
def complete_journey(jid: int, user=Depends(current_user)):
    with get_db() as con:
        j = _journey(con, jid, user["id"])
        if j["status"] not in ("active", "escalated"):
            raise HTTPException(409, "Journey is not active")
        return _end(con, user, j, "completed")


@router.post("/journeys/{jid}/share/revoke", tags=["journeys"])
def revoke_share(jid: int, user=Depends(current_user)):
    with get_db() as con:
        _journey(con, jid, user["id"])
        con.execute("UPDATE journeys SET share_active=0 WHERE id=?", (jid,))
        audit(con, user["id"], "share_revoke", str(jid))
        return {"ok": True}


@router.post("/journeys/{jid}/share/enable", tags=["journeys"])
def enable_share(jid: int, user=Depends(current_user)):
    with get_db() as con:
        u = fresh_user(con, user["id"])
        j = _journey(con, jid, user["id"])
        if j["status"] not in ("active", "escalated"):
            raise HTTPException(409, "Journey is not active")
        token = new_token()                                 # new token, old links stop working
        exp = iso(utcnow() + timedelta(minutes=int(u.get("share_default_expiry_min") or 120)))
        con.execute("UPDATE journeys SET share_active=1, share_token=?, share_expires_at=? WHERE id=?", (token, exp, jid))
        return {"share_url": share_link(token), "share_expires_at": exp}


# ================================================================ public share view (no auth, token-gated)
@router.get("/share/{token}", tags=["share"])
def shared_view(token: str):
    if len(token) < 16:
        raise HTTPException(404, "This live link has expired or was turned off by the user.")
    with get_db() as con:
        j = row(con.execute("SELECT * FROM journeys WHERE share_token=?", (token,)).fetchone())
        if j:
            if not _share_live(j):
                raise HTTPException(404, "This live link has expired or was turned off by the user.")
            u = row(con.execute("SELECT * FROM users WHERE id=?", (j["user_id"],)).fetchone())
            lat, lon = shared_coords(u, j["last_lat"], j["last_lon"])
            alerts = rows(con.execute("SELECT type, level, message, created_at FROM alerts WHERE journey_id=? AND level>0"
                                      " ORDER BY id DESC LIMIT 10", (j["id"],)).fetchall())
            return {"kind": "journey", "name": u["name"].split()[0], "status": j["status"],
                    "escalation_level": j["escalation_level"],
                    "last_location": {"lat": lat, "lon": lon, "at": j["last_seen_at"]},
                    "area": area_label(j["last_lat"], j["last_lon"], con=con) if lat is not None else None,
                    "precision": u["share_precision"], "destination": j["dest_name"],
                    "location_source": j.get("last_source") or "gps",
                    "destination_point": [j["dest_lat"], j["dest_lon"]], "progress_pct": j.get("progress_pct"),
                    "eta_at": j.get("eta_at"), "route": jload(j["route_json"], []), "risk_level": j["last_risk_level"],
                    "next_checkin_due": j["next_checkin_due"], "expires_at": j.get("share_expires_at"),
                    "alerts": alerts, "helplines": HELPLINES}
        e = row(con.execute("SELECT * FROM emergency_events WHERE share_token=?", (token,)).fetchone())
        if not e or e["status"] != "active" or (e["share_expires_at"] and parse_iso(e["share_expires_at"]) <= utcnow()):
            raise HTTPException(404, "This live link has expired or was turned off by the user.")
        u = row(con.execute("SELECT * FROM users WHERE id=?", (e["user_id"],)).fetchone())
        lat, lon, at = e["lat"], e["lon"], e["location_at"]
        if u.get("last_loc_at") and (not at or u["last_loc_at"] >= at):     # live updates during the emergency
            lat, lon, at = u["last_lat"], u["last_lon"], u["last_loc_at"]
        lat, lon = shared_coords(u, lat, lon) if u.get("share_location_in_alerts", 1) else (None, None)
        return {"kind": "emergency", "name": u["name"].split()[0], "status": "escalated", "escalation_level": 3,
                "last_location": {"lat": lat, "lon": lon, "at": at} if lat is not None else None,
                "area": area_label(lat, lon, con=con) if lat is not None else None,
                "precision": u["share_precision"], "started_at": e["created_at"], "expires_at": e["share_expires_at"],
                "note": e["note"], "helplines": HELPLINES, "route": [], "alerts": []}


# ================================================================ emergency SOS
@router.post("/sos", tags=["emergency"])
@router.post("/emergency/sos", tags=["emergency"])
def sos(body: SOSIn, user=Depends(current_user)):
    with get_db() as con:
        if body.journey_id is not None:
            _journey(con, body.journey_id, user["id"])
        rec = None
        if body.recorded_at:
            try:
                rec = iso(parse_iso(body.recorded_at.replace("Z", "+00:00")))
            except ValueError:
                raise HTTPException(422, "recorded_at must be an ISO-8601 timestamp")
        return create_emergency(con, user, body.lat, body.lon, body.accuracy_m,
                                "silent" if body.silent else body.trigger, body.journey_id, body.note, body.silent,
                                body.location_source, rec)


@router.post("/sos/cancel", tags=["emergency"])
def sos_cancel(user=Depends(current_user)):
    with get_db() as con:
        r = resolve_emergency(con, user)
        r["ok"] = True
        r["contacts_notified"] = r["delivery"]["reached"]
        return r


@router.get("/emergency/history", tags=["emergency"])
def emergency_history(user=Depends(current_user)):
    with get_db() as con:
        evs = rows(con.execute("SELECT id, trigger, status, lat, lon, location_source, created_at, resolved_at, note"
                               " FROM emergency_events WHERE user_id=? ORDER BY id DESC LIMIT 100",
                               (user["id"],)).fetchall())
        for e in evs:
            ns = rows(con.execute("SELECT status FROM notifications WHERE user_id=? AND ref_type='emergency' AND ref_id=?",
                                  (user["id"], e["id"])).fetchall())
            e["delivery"] = notify.summarize(ns)
        return evs


@router.get("/emergency/active", tags=["emergency"])
def emergency_active(user=Depends(current_user)):
    with get_db() as con:
        e = con.execute("SELECT id FROM emergency_events WHERE user_id=? AND status='active' ORDER BY id DESC LIMIT 1",
                        (user["id"],)).fetchone()
        return emergency_status(con, user["id"], e[0]) if e else None


@router.get("/emergency/{eid}/status", tags=["emergency"])
def emergency_status_ep(eid: int, user=Depends(current_user)):
    with get_db() as con:
        e = emergency_status(con, user["id"], eid)
        if not e:
            raise HTTPException(404, "Emergency event not found")
        return e


@router.post("/emergency/{eid}/location", tags=["emergency"])
def emergency_location(eid: int, body: LocationIn, user=Depends(current_user)):
    with get_db() as con:
        e = row(con.execute("SELECT * FROM emergency_events WHERE id=? AND user_id=?", (eid, user["id"])).fetchone())
        if not e:
            raise HTTPException(404, "Emergency event not found")
        if e["status"] != "active":
            raise HTTPException(409, "Emergency is no longer active")
        update_last_location(con, user, body.lat, body.lon, body.accuracy_m, force=True)
        if e["lat"] is None:
            con.execute("UPDATE emergency_events SET lat=?, lon=?, accuracy_m=?, location_at=?, location_source='device'"
                        " WHERE id=?", (body.lat, body.lon, body.accuracy_m, now_iso(), eid))
        return {"ok": True}


@router.post("/emergency/{eid}/resolve", tags=["emergency"])
def emergency_resolve(eid: int, user=Depends(current_user)):
    with get_db() as con:
        if not con.execute("SELECT 1 FROM emergency_events WHERE id=? AND user_id=?", (eid, user["id"])).fetchone():
            raise HTTPException(404, "Emergency event not found")
        return resolve_emergency(con, user, eid)


# ================================================================ alerts / notifications
@router.get("/alerts", tags=["activity"])
def list_alerts(unseen: bool = False, user=Depends(current_user)):
    with get_db() as con:
        q = "SELECT * FROM alerts WHERE user_id=?" + (" AND seen=0" if unseen else "") + " ORDER BY id DESC LIMIT 100"
        return rows(con.execute(q, (user["id"],)).fetchall())


@router.post("/alerts/seen", tags=["activity"])
def mark_alerts_seen(up_to_id: int | None = None, user=Depends(current_user)):
    with get_db() as con:
        if up_to_id:
            con.execute("UPDATE alerts SET seen=1 WHERE user_id=? AND id<=?", (user["id"], up_to_id))
        else:
            con.execute("UPDATE alerts SET seen=1 WHERE user_id=?", (user["id"],))
        return {"ok": True}


@router.get("/notifications", tags=["activity"])
def list_notifications(user=Depends(current_user)):
    with get_db() as con:
        return rows(con.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100",
                                (user["id"],)).fetchall())


@router.get("/notifications/providers", tags=["activity"])
def notification_providers(user=Depends(current_user)):
    return notify.providers_status()


@router.get("/helplines", tags=["emergency"])
def helplines():
    return HELPLINES
