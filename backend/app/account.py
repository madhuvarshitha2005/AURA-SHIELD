"""
Module 1 & 9 - authentication, onboarding, profile, privacy and settings.
"""
from __future__ import annotations

import secrets
import sqlite3
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException

from . import notify
from .config import DEV_MODE, PUBLIC_URL
from .db import audit, get_db, now_iso, parse_iso, row, rows
from .schemas import (ChangePasswordIn, DeleteDataIn, ForgotIn, LoginIn, ProfileIn, RegisterIn, ResetIn,
                      RiskAlertPrefsIn, SettingsIn)
from .security import create_token, current_user, hash_password, public_user, sha256, verify_password
from .services import iso, utcnow

router = APIRouter(prefix="/api", tags=["auth"])

# ---- brute-force protection: max 8 failed logins per e-mail per 15 min (per process) ----
import time as _time
from collections import defaultdict, deque
_FAILS: dict = defaultdict(deque)
FAIL_LIMIT, FAIL_WINDOW_S = 8, 15 * 60


def _too_many(key: str) -> bool:
    q = _FAILS[key]
    while q and q[0] < _time.time() - FAIL_WINDOW_S:
        q.popleft()
    return len(q) >= FAIL_LIMIT
RESET_TTL_MIN = 30


def _session(u):
    tok, exp = create_token(u["id"], u.get("token_version") or 0)
    return {"token": tok, "expires_at": exp, "user": public_user(u)}


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn):
    with get_db() as con:
        try:
            cur = con.execute("INSERT INTO users(name,email,phone,password_hash,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                              (body.name.strip(), body.email.lower(), body.phone, hash_password(body.password),
                               now_iso(), now_iso()))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "An account with this e-mail already exists")
        audit(con, cur.lastrowid, "register")
        return _session(row(con.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()))


@router.post("/auth/login")
def login(body: LoginIn):
    key = body.email.lower()
    if _too_many(key):
        raise HTTPException(429, "Too many failed attempts. Wait 15 minutes or reset your password.")
    with get_db() as con:
        u = row(con.execute("SELECT * FROM users WHERE email=?", (key,)).fetchone())
        if not u or not verify_password(body.password, u["password_hash"]):
            _FAILS[key].append(_time.time())
            raise HTTPException(401, "Incorrect e-mail or password")
        _FAILS.pop(key, None)
        audit(con, u["id"], "login")
        return _session(u)


@router.get("/auth/profile")
@router.get("/me")
def me(user=Depends(current_user)):
    with get_db() as con:
        user["contacts_count"] = con.execute("SELECT COUNT(*) FROM contacts WHERE user_id=?", (user["id"],)).fetchone()[0]
    user["notification_providers"] = notify.providers_status()
    return user


@router.post("/auth/logout")
def logout(all_devices: bool = False, user=Depends(current_user)):
    """Tokens are stateless; the client discards its token. all_devices=true invalidates every session."""
    with get_db() as con:
        if all_devices:
            con.execute("UPDATE users SET token_version=token_version+1 WHERE id=?", (user["id"],))
        audit(con, user["id"], "logout_all" if all_devices else "logout")
    return {"ok": True, "all_devices": all_devices}


@router.post("/auth/forgot-password")
def forgot_password(body: ForgotIn):
    """Always answers the same way so the endpoint cannot be used to discover accounts."""
    generic = {"ok": True, "message": "If an account exists for this e-mail, a reset link has been sent."}
    with get_db() as con:
        u = row(con.execute("SELECT * FROM users WHERE email=?", (body.email.lower(),)).fetchone())
        if not u:
            return generic
        token = secrets.token_urlsafe(32)
        con.execute("INSERT INTO password_resets(user_id, token_hash, expires_at, created_at) VALUES (?,?,?,?)",
                    (u["id"], sha256(token), iso(utcnow() + timedelta(minutes=RESET_TTL_MIN)), now_iso()))
        link = f"{PUBLIC_URL}/reset-password?token={token}"
        res = notify.deliver(con, u, None, f"Reset your AURA-SHIELD password (valid {RESET_TTL_MIN} min): {link}\n"
                             "If you did not ask for this, ignore this e-mail.", kind="system",
                             subject="Reset your AURA-SHIELD password", recipient_override=("email", u["email"]))
        audit(con, u["id"], "password_reset_requested", res["status"])
        out = dict(generic)
        if res["status"] not in notify.REACHED:
            out["delivery"] = res["status"]
            if DEV_MODE:                     # local development only - never enable in production
                out["dev_reset_token"] = token
                out["message"] = ("No e-mail provider is configured. DEV MODE: use the reset token shown below.")
            else:
                out["message"] = ("Password reset could not be e-mailed because no e-mail provider is configured "
                                  "on this server. Please contact the administrator.")
        return out


@router.post("/auth/reset-password")
def reset_password(body: ResetIn):
    with get_db() as con:
        r = row(con.execute("SELECT * FROM password_resets WHERE token_hash=?", (sha256(body.token),)).fetchone())
        if not r or r["used_at"] or parse_iso(r["expires_at"]) < utcnow():
            raise HTTPException(400, "This reset link is invalid or has expired")
        con.execute("UPDATE users SET password_hash=?, token_version=token_version+1, updated_at=? WHERE id=?",
                    (hash_password(body.password), now_iso(), r["user_id"]))
        con.execute("UPDATE password_resets SET used_at=? WHERE id=?", (now_iso(), r["id"]))
        audit(con, r["user_id"], "password_reset")
        return {"ok": True}


@router.post("/auth/change-password")
def change_password(body: ChangePasswordIn, user=Depends(current_user)):
    with get_db() as con:
        u = row(con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())
        if not verify_password(body.current_password, u["password_hash"]):
            raise HTTPException(400, "Current password is incorrect")
        con.execute("UPDATE users SET password_hash=?, token_version=token_version+1, updated_at=? WHERE id=?",
                    (hash_password(body.new_password), now_iso(), user["id"]))
        audit(con, user["id"], "password_change")
        u = row(con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())
        return _session(u)            # other sessions are signed out, this one gets a fresh token


@router.patch("/me/profile")
def update_profile(body: ProfileIn, user=Depends(current_user)):
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"]:
        fields["name"] = fields["name"].strip()
    with get_db() as con:
        if fields:
            con.execute(f"UPDATE users SET {', '.join(f'{k}=?' for k in fields)}, updated_at=? WHERE id=?",
                        (*fields.values(), now_iso(), user["id"]))
            audit(con, user["id"], "profile", ",".join(fields))
        return public_user(row(con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()))


@router.patch("/me/settings")
def update_settings(body: SettingsIn, user=Depends(current_user)):
    fields = body.model_dump(exclude_unset=True)
    fields = {k: (int(v) if isinstance(v, bool) else v) for k, v in fields.items()}
    if "safe_phrase" in fields and fields["safe_phrase"] is not None:
        p = fields["safe_phrase"].strip()
        if p and len(p) < 6:
            raise HTTPException(422, "Safe phrase should be at least 6 characters so it isn't typed by accident")
        fields["safe_phrase"] = p or None
    with get_db() as con:
        if fields:
            con.execute(f"UPDATE users SET {', '.join(f'{k}=?' for k in fields)}, updated_at=? WHERE id=?",
                        (*fields.values(), now_iso(), user["id"]))
            if fields.get("location_consent") == 0:          # withdrawing consent erases the stored location
                con.execute("UPDATE users SET last_lat=NULL, last_lon=NULL, last_loc_at=NULL WHERE id=?", (user["id"],))
            audit(con, user["id"], "settings", ",".join(fields))
        return public_user(row(con.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()))


@router.get("/risk/alerts/preferences", tags=["risk"])
def get_alert_prefs(user=Depends(current_user)):
    return {k: user[k] for k in ("risk_alerts_enabled", "risk_alert_min_level", "risk_alert_cooldown_min",
                                 "risk_alert_notify_contacts")}


@router.post("/risk/alerts/preferences", tags=["risk"])
def set_alert_prefs(body: RiskAlertPrefsIn, user=Depends(current_user)):
    with get_db() as con:
        con.execute("UPDATE users SET risk_alerts_enabled=?, risk_alert_min_level=?, risk_alert_cooldown_min=?,"
                    " risk_alert_notify_contacts=?, updated_at=? WHERE id=?",
                    (int(body.risk_alerts_enabled), body.risk_alert_min_level, body.risk_alert_cooldown_min,
                     int(body.risk_alert_notify_contacts), now_iso(), user["id"]))
        audit(con, user["id"], "risk_alert_prefs")
    return body.model_dump()


# ---------------------------------------------------------------- privacy: export / delete
EXPORT_TABLES = ["contacts", "journeys", "checkins", "emergency_events", "alerts", "notifications",
                 "risk_assessments", "risk_alerts", "incident_reports", "assistant_conversations", "audit_log"]


@router.get("/me/export", tags=["privacy"])
def export_my_data(user=Depends(current_user)):
    with get_db() as con:
        out = {"user": user, "exported_at": now_iso()}
        for t in EXPORT_TABLES:
            out[t] = rows(con.execute(f"SELECT * FROM {t} WHERE user_id=?", (user["id"],)).fetchall())
        out["assistant_messages"] = rows(con.execute(
            "SELECT m.* FROM assistant_messages m JOIN assistant_conversations c ON c.id=m.conversation_id"
            " WHERE c.user_id=?", (user["id"],)).fetchall())
        for j in out["journeys"]:
            j.pop("share_token", None)
        for e in out["emergency_events"]:
            e.pop("share_token", None)
        return out


DELETE_SQL = {
    "journeys": ["DELETE FROM journeys WHERE user_id=? AND status NOT IN ('active','escalated')"],
    "checkins": ["DELETE FROM checkins WHERE user_id=? AND status NOT IN ('active','overdue','escalated')"],
    "emergency": ["DELETE FROM emergency_events WHERE user_id=? AND status!='active'"],
    "assistant": ["DELETE FROM assistant_conversations WHERE user_id=?"],
    "assessments": ["DELETE FROM risk_assessments WHERE user_id=?"],
    "alerts": ["DELETE FROM alerts WHERE user_id=?", "DELETE FROM risk_alerts WHERE user_id=?"],
    "notifications": ["DELETE FROM notifications WHERE user_id=?"],
    "reports": ["DELETE FROM incident_reports WHERE user_id=?"],
    "location": ["UPDATE users SET last_lat=NULL, last_lon=NULL, last_loc_at=NULL, last_zone_key=NULL,"
                 " last_zone_level=NULL WHERE id=?"],
}


@router.post("/me/delete-data", tags=["privacy"])
def delete_data(body: DeleteDataIn, user=Depends(current_user)):
    deleted = {}
    with get_db() as con:
        for cat in body.categories:
            n = 0
            for sql in DELETE_SQL[cat]:
                n += con.execute(sql, (user["id"],)).rowcount
            deleted[cat] = n
        audit(con, user["id"], "delete_data", ",".join(body.categories))
    return {"ok": True, "deleted": deleted,
            "note": "Active journeys, open check-ins and active emergencies are kept until they end."}


@router.delete("/me", status_code=204, tags=["privacy"])
def delete_my_account(user=Depends(current_user)):
    with get_db() as con:
        con.execute("DELETE FROM users WHERE id=?", (user["id"],))       # cascades to all personal data
        con.execute("DELETE FROM audit_log WHERE user_id=?", (user["id"],))
