"""
Notification delivery with HONEST, provider-confirmed status reporting.

Providers (environment variables / backend/.env):
  SMS    - Twilio REST API:  TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM
  E-mail - SMTP:             SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM, SMTP_TLS (1)

Status life-cycle of every row in `notifications`:
  accepted     - Twilio accepted the message (queued); delivery NOT yet confirmed
  sent         - handed on: Twilio reports it sent to the carrier, or the SMTP server accepted the e-mail
                 (SMTP gives no delivery receipts, so e-mail never goes beyond "sent")
  delivered    - Twilio's delivery receipt (status callback) confirmed delivery to the handset
  undelivered  - Twilio reports the carrier could not deliver it
  failed       - the provider returned an error; critical alerts are retried automatically
  no_provider  - no provider configured for the contact's channel; kept in the outbox, NOT delivered
  no_channel   - the contact has no phone / e-mail for the chosen channel

Delivery receipts: when AURA_PUBLIC_URL is an https URL Twilio can reach, every SMS asks Twilio to
POST status updates to /api/notify/twilio-status (signature-verified) so rows move to delivered /
undelivered. Without a public URL, SMS rows stay at "accepted".

Retries: failed rows of critical kinds (sos, checkin, deviation, journey, risk) are retried by the
background worker up to MAX_ATTEMPTS with back-off (30 s, 2 min).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import httpx

from .db import now_iso, row, rows

REACHED = ("accepted", "sent", "delivered")          # handed to a provider (or better)
FINAL_BAD = ("failed", "undelivered", "no_provider", "no_channel")
RETRY_KINDS = ("sos", "checkin", "deviation", "journey", "risk")
MAX_ATTEMPTS = 3
BACKOFF_S = [30, 120]
TWILIO_STATUS = {"queued": "accepted", "accepted": "accepted", "scheduled": "accepted", "sending": "accepted",
                 "sent": "sent", "delivered": "delivered", "read": "delivered",
                 "undelivered": "undelivered", "failed": "failed", "canceled": "failed"}


def sms_configured() -> bool:
    return all(os.getenv(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM"))


def email_configured() -> bool:
    return all(os.getenv(k) for k in ("SMTP_HOST", "SMTP_FROM"))


def providers_status() -> dict:
    from .config import PUBLIC_URL
    return {"sms": "twilio" if sms_configured() else None, "email": "smtp" if email_configured() else None,
            "sms_delivery_receipts": bool(sms_configured() and PUBLIC_URL.startswith("https://"))}


def status_callback_url():
    from .config import PUBLIC_URL
    return f"{PUBLIC_URL}/api/notify/twilio-status" if PUBLIC_URL.startswith("https://") else None


def _send_sms(to: str, body: str):
    """Returns (status, provider_ref)."""
    sid, tok, frm = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"], os.environ["TWILIO_FROM"]
    to = to.replace(" ", "").replace("-", "")
    if not to.startswith("+"):
        to = os.getenv("AURA_DEFAULT_COUNTRY_CODE", "+91") + to.lstrip("0")
    data = {"To": to, "From": frm, "Body": body[:1500]}
    cb = status_callback_url()
    if cb:
        data["StatusCallback"] = cb
    r = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", data=data, auth=(sid, tok), timeout=12)
    if r.status_code >= 300:
        raise RuntimeError(f"Twilio {r.status_code}: {r.text[:200]}")
    j = r.json()
    return TWILIO_STATUS.get(j.get("status", "queued"), "accepted"), j.get("sid")


def _send_email(to: str, subject: str, body: str):
    msg = EmailMessage()
    msg["From"] = os.environ["SMTP_FROM"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", 587))
    with smtplib.SMTP(host, port, timeout=12) as s:
        if os.getenv("SMTP_TLS", "1") == "1":
            s.starttls(context=ssl.create_default_context())
        if os.getenv("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
        refused = s.send_message(msg)
    if refused:
        raise RuntimeError(f"SMTP server refused recipient(s): {list(refused)}")
    return "sent", None                       # relay accepted; SMTP provides no delivery receipt


def choose_channel(contact: dict) -> tuple[str | None, str | None]:
    """Return (channel, recipient) for a contact given preference + configured providers."""
    pref = (contact.get("preferred_channel") or "auto").lower()
    phone, email = contact.get("phone"), contact.get("email")
    options = []
    if pref in ("sms", "auto") and phone:
        options.append(("sms", phone, sms_configured()))
    if pref in ("email", "auto") and email:
        options.append(("email", email, email_configured()))
    if not options:
        return None, None
    for ch, rcpt, ok in options:            # first channel whose provider is configured
        if ok:
            return ch, rcpt
    return options[0][0], options[0][1]     # nothing configured -> report the preferred one


def _attempt(channel, recipient, message, subject):
    """One delivery attempt. Returns (status, provider, provider_ref, error)."""
    if channel == "sms":
        if not sms_configured():
            return "no_provider", None, None, None
        try:
            st, ref = _send_sms(recipient, message)
            return st, "twilio", ref, None
        except Exception as e:  # noqa: BLE001
            return "failed", "twilio", None, str(e)[:300]
    if channel == "email":
        if not email_configured():
            return "no_provider", None, None, None
        try:
            st, ref = _send_email(recipient, subject, message)
            return st, "smtp", ref, None
        except Exception as e:  # noqa: BLE001
            return "failed", "smtp", None, str(e)[:300]
    return "no_channel", None, None, None


def _next_retry(kind, attempts, status, base=None):
    if status != "failed" or kind not in RETRY_KINDS or attempts >= MAX_ATTEMPTS:
        return None
    delay = BACKOFF_S[min(attempts - 1, len(BACKOFF_S) - 1)]
    return ((base or datetime.now(timezone.utc)) + timedelta(seconds=delay)).isoformat(timespec="seconds")


def deliver(con, user: dict, contact: dict | None, message: str, *, kind: str = "system",
            ref_type: str | None = None, ref_id: int | None = None,
            subject: str = "AURA-SHIELD safety alert", recipient_override: tuple[str, str] | None = None) -> dict:
    """Attempt delivery and record the outcome. Returns the notification row as a dict."""
    if recipient_override:
        channel, recipient = recipient_override
    elif contact:
        channel, recipient = choose_channel(contact)
    else:
        channel, recipient = None, None
    status, provider, ref, error = _attempt(channel, recipient, message, subject)
    sent_at = now_iso() if status in REACHED else None
    nxt = _next_retry(kind, 1, status)
    cur = con.execute(
        "INSERT INTO notifications(user_id, contact_id, contact_name, channel, message, status, created_at,"
        " kind, ref_type, ref_id, recipient, provider, error, sent_at, provider_ref, attempts, next_retry_at,"
        " subject, status_updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (user["id"], contact["id"] if contact else None, contact["name"] if contact else "You",
         channel, message, status, now_iso(), kind, ref_type, ref_id, recipient, provider, error, sent_at,
         ref, 1, nxt, subject, now_iso()))
    return {"id": cur.lastrowid, "contact_id": contact["id"] if contact else None,
            "contact_name": contact["name"] if contact else "You", "channel": channel,
            "recipient": recipient, "status": status, "provider": provider, "error": error,
            "attempts": 1, "will_retry": bool(nxt)}


def retry_tick(con, now=None) -> int:
    """Retry failed critical notifications whose back-off has elapsed. Returns number retried."""
    now = now or datetime.now(timezone.utc)
    now_s = now.isoformat(timespec="seconds")
    done = 0
    for n in rows(con.execute("SELECT * FROM notifications WHERE status='failed' AND next_retry_at IS NOT NULL"
                              " AND next_retry_at <= ? AND attempts < ?", (now_s, MAX_ATTEMPTS)).fetchall()):
        # claim the row first so two workers can never retry it twice
        claimed = con.execute("UPDATE notifications SET next_retry_at=NULL WHERE id=? AND next_retry_at IS NOT NULL",
                              (n["id"],)).rowcount
        if not claimed:
            continue
        status, provider, ref, error = _attempt(n["channel"], n["recipient"], n["message"],
                                                n.get("subject") or "AURA-SHIELD safety alert")
        attempts = n["attempts"] + 1
        con.execute("UPDATE notifications SET status=?, provider=?, provider_ref=?, error=?, attempts=?, next_retry_at=?,"
                    " sent_at=COALESCE(sent_at, ?), status_updated_at=? WHERE id=?",
                    (status, provider or n["provider"], ref, error, attempts, _next_retry(n["kind"], attempts, status, now),
                     now_iso() if status in REACHED else None, now_iso(), n["id"]))
        done += 1
    return done


# ---------------------------------------------------------------- Twilio delivery receipts
def twilio_signature_valid(url: str, params: dict, signature: str | None) -> bool:
    tok = os.getenv("TWILIO_AUTH_TOKEN")
    if not tok or not signature:
        return False
    payload = url + "".join(k + params[k] for k in sorted(params))
    expected = base64.b64encode(hmac.new(tok.encode(), payload.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(expected, signature)


def apply_twilio_status(con, sid: str, twilio_status: str, error_code: str | None = None) -> str:
    """Returns "applied", "stale" (older than what we already know - ignored) or "unknown"."""
    st = TWILIO_STATUS.get((twilio_status or "").lower())
    if not st or not sid:
        return "unknown"
    n = row(con.execute("SELECT id, status FROM notifications WHERE provider='twilio' AND provider_ref=?"
                        " ORDER BY id DESC LIMIT 1", (sid,)).fetchone())
    if not n:
        return "unknown"
    order = {"accepted": 1, "sent": 2, "delivered": 3, "undelivered": 3, "failed": 3}
    if order.get(st, 0) < order.get(n["status"], 0):          # callbacks can arrive out of order
        return "stale"
    con.execute("UPDATE notifications SET status=?, error=COALESCE(?, error), status_updated_at=?,"
                " delivered_at=CASE WHEN ?='delivered' THEN ? ELSE delivered_at END WHERE id=?",
                (st, f"Twilio error {error_code}" if error_code else None, now_iso(), st, now_iso(), n["id"]))
    return "applied"


def summarize(results: list[dict]) -> dict:
    s = {"total": len(results), "accepted": 0, "sent": 0, "delivered": 0, "undelivered": 0, "failed": 0,
         "no_provider": 0, "no_channel": 0}
    for r in results:
        s[r["status"]] = s.get(r["status"], 0) + 1
    s["reached"] = s["accepted"] + s["sent"] + s["delivered"]   # handed to a provider; only "delivered" is confirmed
    s["delivered_any"] = s["delivered"] > 0
    s["pending_retry"] = sum(1 for r in results if r.get("will_retry") or r.get("next_retry_at"))
    return s
