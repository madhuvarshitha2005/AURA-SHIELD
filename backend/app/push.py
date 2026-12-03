"""
Web Push (VAPID) - alerts that reach the user even when the AURA-SHIELD tab is closed.

* VAPID keys come from AURA_VAPID_PRIVATE_KEY_FILE / are generated once into backend/.vapid_private.pem
  (no external account needed; browsers deliver through their own push services, e.g. FCM for Chrome).
* Every user-facing alert with level >= 1 (check-in reminders, overdue prompts, escalations, risk-area
  entries, deviations) is queued in push_outbox inside the same transaction as the alert, and the
  background worker sends it. Status per row: pending -> sent (push service accepted) | failed (retried
  up to 3 times) | no_subscription. Expired subscriptions (HTTP 404/410) are removed.
* Push services only confirm ACCEPTANCE, not display, so rows are "sent", never "delivered".
"""
from __future__ import annotations

import base64
import json
import os

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .config import BASE
from .db import get_db, now_iso, rows
from .security import current_user

router = APIRouter(prefix="/api/push", tags=["push"])
KEY_FILE = os.getenv("AURA_VAPID_PRIVATE_KEY_FILE", str(BASE / ".vapid_private.pem"))
VAPID_SUB = os.getenv("AURA_VAPID_SUBJECT", "mailto:admin@aura-shield.local")
MAX_ATTEMPTS = 3
_vapid = None


def vapid():
    global _vapid
    if _vapid is None:
        from py_vapid import Vapid01
        if os.path.exists(KEY_FILE):
            _vapid = Vapid01.from_file(KEY_FILE)
        else:
            _vapid = Vapid01()
            _vapid.generate_keys()
            _vapid.save_key(KEY_FILE)
    return _vapid


def public_key_b64() -> str:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    raw = vapid().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class Keys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class SubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000, pattern=r"^https://")
    keys: Keys


class EndpointIn(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000)


def available() -> bool:
    try:
        import pywebpush  # noqa: F401
        import py_vapid  # noqa: F401
        return True
    except ImportError:
        return False


@router.get("/public-key")
def get_public_key():
    if not available():
        return {"enabled": False, "public_key": None, "reason": "pywebpush is not installed on the server"}
    return {"enabled": True, "public_key": public_key_b64()}


@router.post("/subscribe", status_code=201)
def subscribe(body: SubscriptionIn, ua: str | None = None, user=Depends(current_user)):
    with get_db() as con:
        con.execute("INSERT INTO push_subscriptions(user_id, endpoint, p256dh, auth, user_agent, created_at) VALUES (?,?,?,?,?,?)"
                    " ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id, p256dh=excluded.p256dh,"
                    " auth=excluded.auth, failures=0",
                    (user["id"], body.endpoint, body.keys.p256dh, body.keys.auth, (ua or "")[:200], now_iso()))
        n = con.execute("SELECT COUNT(*) FROM push_subscriptions WHERE user_id=?", (user["id"],)).fetchone()[0]
    return {"ok": True, "devices": n}


@router.post("/unsubscribe")
def unsubscribe(body: EndpointIn, user=Depends(current_user)):
    with get_db() as con:
        n = con.execute("DELETE FROM push_subscriptions WHERE endpoint=? AND user_id=?", (body.endpoint, user["id"])).rowcount
    return {"ok": True, "removed": n}


@router.get("/status")
def status(user=Depends(current_user)):
    with get_db() as con:
        subs = con.execute("SELECT COUNT(*) FROM push_subscriptions WHERE user_id=?", (user["id"],)).fetchone()[0]
        recent = rows(con.execute("SELECT id, title, status, attempts, error, created_at, sent_at FROM push_outbox"
                                  " WHERE user_id=? ORDER BY id DESC LIMIT 20", (user["id"],)).fetchall())
    return {"devices": subs, "recent": recent}


@router.post("/test")
def test_push(user=Depends(current_user)):
    with get_db() as con:
        enqueue(con, user["id"], None, "AURA-SHIELD test", "Push notifications are working on this device.", "/settings")
        out = push_tick(con, user_id=user["id"])
    return {"queued": True, **out}


# ---------------------------------------------------------------- queue + worker
def enqueue(con, user_id, alert_id, title, body, url="/"):
    con.execute("INSERT INTO push_outbox(user_id, alert_id, title, body, url, created_at) VALUES (?,?,?,?,?,?)",
                (user_id, alert_id, title[:120], body[:400], url, now_iso()))


def _send(sub, payload):
    from pywebpush import WebPushException, webpush
    try:
        webpush(subscription_info={"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
                data=json.dumps(payload), vapid_private_key=vapid(), vapid_claims={"sub": VAPID_SUB}, ttl=3600,
                timeout=10)
        return "ok", None
    except WebPushException as e:
        code = getattr(e.response, "status_code", None)
        return ("gone" if code in (404, 410) else "error"), f"push service {code or ''}: {str(e)[:160]}"
    except Exception as e:  # noqa: BLE001
        return "error", str(e)[:160]


def push_tick(con, user_id=None) -> dict:
    q = "SELECT * FROM push_outbox WHERE status='pending' AND attempts < ?" + (" AND user_id=?" if user_id else "") + " ORDER BY id LIMIT 50"
    args = [MAX_ATTEMPTS] + ([user_id] if user_id else [])
    out = {"sent": 0, "failed": 0, "no_subscription": 0}
    for m in rows(con.execute(q, args).fetchall()):
        # claim (prevents double sends if two workers run)
        if not con.execute("UPDATE push_outbox SET attempts=attempts+1 WHERE id=? AND status='pending' AND attempts=?",
                           (m["id"], m["attempts"])).rowcount:
            continue
        subs = rows(con.execute("SELECT * FROM push_subscriptions WHERE user_id=?", (m["user_id"],)).fetchall())
        if not subs:
            con.execute("UPDATE push_outbox SET status='no_subscription' WHERE id=?", (m["id"],))
            out["no_subscription"] += 1
            continue
        ok, errs = 0, []
        for s in subs:
            res, err = _send(s, {"title": m["title"], "body": m["body"], "url": m["url"] or "/", "tag": f"aura-{m['alert_id'] or m['id']}"})
            if res == "ok":
                ok += 1
                con.execute("UPDATE push_subscriptions SET last_ok_at=?, failures=0 WHERE id=?", (now_iso(), s["id"]))
            elif res == "gone":
                con.execute("DELETE FROM push_subscriptions WHERE id=?", (s["id"],))
                errs.append(err)
            else:
                con.execute("UPDATE push_subscriptions SET failures=failures+1 WHERE id=?", (s["id"],))
                errs.append(err)
        if ok:
            con.execute("UPDATE push_outbox SET status='sent', sent_at=?, error=? WHERE id=?",
                        (now_iso(), "; ".join(errs) or None, m["id"]))
            out["sent"] += 1
        else:
            final = m["attempts"] + 1 >= MAX_ATTEMPTS
            con.execute("UPDATE push_outbox SET status=?, error=? WHERE id=?",
                        ("failed" if final else "pending", "; ".join(errs)[:400], m["id"]))
            out["failed"] += 1
    return out
