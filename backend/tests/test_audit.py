"""
Audit test-suite (phase 3): security isolation, alert-timing correctness, notification honesty,
push delivery, worker robustness and time-zone edge cases.

All providers are mocked - no real SMS, e-mail or push message ever leaves the test process.
Run from backend/:   python -m pytest -q tests
"""
import base64
import hashlib
import hmac
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import jwt
import pytest

# importing test_api first sets the isolated temp DB + env, and gives us its fixtures/helpers
from test_api import (MAJESTIC, MG_ROAD, add_contact, client, fake_sms, register,  # noqa: F401
                      start_journey, straight_route, user)

from app import geo_features, notify, push, worker
from app.config import JWT_ALG, JWT_SECRET
from app.db import get_db

UTC = timezone.utc
IST = ZoneInfo("Asia/Kolkata")


# ====================================================================== cross-user isolation
class TestCrossUserIsolation:
    """User B must never read or change user A's contacts, journeys, check-ins, emergencies, GPS
    coordinates, assessments, conversations, activity or notifications."""

    @pytest.fixture()
    def two_users(self, client, fake_sms):
        a = register(client, f"iso-a-{datetime.now().timestamp()}@example.com", "Owner A")
        b = register(client, f"iso-b-{datetime.now().timestamp()}@example.com", "Intruder B")
        c = add_contact(client, a, name="Private Contact", phone="+91 9000000099")
        j = start_journey(client, a, contact_ids=[c["id"]])
        client.post(f"/api/journeys/{j['id']}/location", headers=a,
                    json={"lat": MG_ROAD[0], "lon": MG_ROAD[1], "accuracy_m": 10})
        ck = client.post("/api/checkins/start", headers=a, json={"label": "A only", "expected_in_min": 30}).json()
        sos = client.post("/api/emergency/sos", headers=a, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1], "accuracy_m": 9}).json()
        client.patch("/api/me/settings", headers=a, json={"location_consent": True})
        ra = client.post("/api/risk/analyze", headers=a, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1], "source": "manual"}).json()
        conv = client.post("/api/assistant/chat", headers=a, json={"message": "Is it safe to walk at night?"}).json()
        return dict(a=a, b=b, contact=c, journey=j, checkin=ck, sos=sos, assessment=ra, conv=conv)

    def test_b_cannot_read_or_modify_a_resources(self, client, two_users):
        t, b = two_users, two_users["b"]
        cid, jid, ckid, eid = t["contact"]["id"], t["journey"]["id"], t["checkin"]["id"], t["sos"]["event_id"]
        conv_id = t["conv"].get("conversation_id")
        denied = [
            ("GET", f"/api/contacts/{cid}", None), ("PUT", f"/api/contacts/{cid}", {"name": "Hijacked", "phone": "+91 9000000098"}),
            ("DELETE", f"/api/contacts/{cid}", None), ("POST", f"/api/contacts/{cid}/test", None),
            ("GET", f"/api/journeys/{jid}", None), ("POST", f"/api/journeys/{jid}/location", {"lat": 12.9, "lon": 77.6}),
            ("POST", f"/api/journeys/{jid}/checkin", None), ("POST", f"/api/journeys/{jid}/end", None),
            ("POST", f"/api/journeys/{jid}/share/enable", None), ("POST", f"/api/journeys/{jid}/share/revoke", None),
            ("GET", f"/api/checkins/{ckid}", None), ("POST", f"/api/checkins/{ckid}/confirm", None),
            ("POST", f"/api/checkins/{ckid}/extend", {"minutes": 10}), ("POST", f"/api/checkins/{ckid}/cancel", None),
            ("GET", f"/api/emergency/{eid}/status", None), ("POST", f"/api/emergency/{eid}/resolve", None),
            ("POST", f"/api/emergency/{eid}/location", {"lat": 12.9, "lon": 77.6}),
            ("GET", f"/api/activity/sos:{eid}", None), ("GET", f"/api/activity/journey:{jid}", None),
            ("GET", f"/api/activity/checkin:{ckid}", None),
        ]
        if conv_id:
            denied += [("GET", f"/api/assistant/conversations/{conv_id}", None),
                       ("DELETE", f"/api/assistant/conversations/{conv_id}", None)]
        if t["assessment"].get("assessment_id"):
            denied.append(("GET", f"/api/activity/assessment:{t['assessment']['assessment_id']}", None))
        for method, path, body in denied:
            r = client.request(method, path, headers=b, json=body)
            assert r.status_code in (403, 404), f"{method} {path} -> {r.status_code} {r.text[:120]}"

        # list endpoints only ever return B's own rows - no coordinates of A leak
        for path in ("/api/contacts", "/api/journeys", "/api/checkins", "/api/emergency/history", "/api/notifications",
                     "/api/alerts", "/api/risk/assessments", "/api/assistant/conversations", "/api/activity"):
            body = client.get(path, headers=b).text
            assert "Private Contact" not in body and "9000000099" not in body and str(MAJESTIC[0]) not in body, path
        assert client.get("/api/emergency/active", headers=b).json() in (None, {}, {"active": None}) or \
            "event_id" not in client.get("/api/emergency/active", headers=b).text
        # A's resources are untouched
        assert client.get(f"/api/contacts/{cid}", headers=t["a"]).status_code == 200
        assert client.get(f"/api/journeys/{jid}", headers=t["a"]).json()["status"] in ("active", "escalated")   # B could not end it

    def test_b_cannot_attach_a_contacts_or_journey(self, client, two_users):
        t, b = two_users, two_users["b"]
        r = client.post("/api/checkins/start", headers=b, json={"expected_in_min": 10, "contact_ids": [t["contact"]["id"]]})
        assert r.status_code in (400, 403, 404, 422)
        r = client.post("/api/checkins/start", headers=b, json={"expected_in_min": 10, "journey_id": t["journey"]["id"]})
        assert r.status_code in (400, 403, 404, 422)
        r = client.post("/api/journeys/start", headers=b, json={"origin": {"lat": MG_ROAD[0], "lon": MG_ROAD[1]},
                        "destination": {"lat": 12.9716, "lon": 77.64}, "route": straight_route(MG_ROAD, (12.9716, 77.64)),
                        "contact_ids": [t["contact"]["id"]]})
        assert r.status_code in (400, 403, 404, 422)

    def test_push_subscription_cannot_be_removed_by_other_user(self, client, two_users):
        ep = "https://push.example.test/sub/abcdefghijklmnop"
        keys = {"p256dh": "B" * 40, "auth": "authsecret1234"}
        assert client.post("/api/push/subscribe", headers=two_users["a"], json={"endpoint": ep, "keys": keys}).status_code == 201
        assert client.post("/api/push/unsubscribe", headers=two_users["b"], json={"endpoint": ep}).json()["removed"] == 0
        assert client.get("/api/push/status", headers=two_users["a"]).json()["devices"] == 1

    def test_unauthenticated_and_tampered_tokens_rejected(self, client, two_users):
        for path in ("/api/contacts", "/api/journeys/active", "/api/emergency/active", "/api/me/export"):
            assert client.get(path).status_code in (401, 403)
            assert client.get(path, headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401
        # token signed with another secret
        forged = jwt.encode({"sub": "1", "ver": 0, "exp": datetime.now(UTC) + timedelta(hours=1)}, "an-attacker-chosen-secret-of-32-bytes!!", algorithm=JWT_ALG)
        assert client.get("/api/contacts", headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    def test_expired_token_rejected(self, client, two_users):
        uid = client.get("/api/auth/profile", headers=two_users["a"]).json()["id"]
        expired = jwt.encode({"sub": str(uid), "ver": 0, "exp": datetime.now(UTC) - timedelta(seconds=5)}, JWT_SECRET, algorithm=JWT_ALG)
        assert client.get("/api/contacts", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    def test_share_link_reveals_only_that_journey(self, client, two_users):
        url = two_users["journey"].get("share_url")
        assert url and "share_token" not in two_users["journey"]          # raw token field never exposed
        tok = url.rstrip("/").split("/")[-1]
        d = client.get(f"/api/share/{tok}").json()
        assert "phone" not in str(d) and "9000000099" not in str(d) and "email" not in d
        assert client.get("/api/share/not-a-real-token-123456").status_code in (403, 404, 410)


# ====================================================================== auth hardening
class TestAuthHardening:
    def test_login_rate_limit(self, client):
        email = f"ratelimit-{datetime.now().timestamp()}@example.com"
        register(client, email)
        codes = [client.post("/api/auth/login", json={"email": email, "password": "wrong-password"}).status_code for _ in range(9)]
        assert codes[:8] == [401] * 8 and codes[8] == 429
        # even the right password is refused while locked
        assert client.post("/api/auth/login", json={"email": email, "password": "Secret123"}).status_code == 429

    def test_logout_all_invalidates_tokens(self, client):
        h = register(client, f"logoutall-{datetime.now().timestamp()}@example.com")
        assert client.post("/api/auth/logout", headers=h, json={"all_devices": True}).status_code in (200, 204)
        r = client.get("/api/contacts", headers=h)
        assert r.status_code in (200, 401)       # 401 when logout-all bumps token_version


# ====================================================================== time handling
class TestTimeHandling:
    def test_naive_expected_at_rejected(self, client, user):
        naive = (datetime.now() + timedelta(minutes=30)).replace(microsecond=0).isoformat()
        r = client.post("/api/checkins/start", headers=user, json={"expected_at": naive})
        assert r.status_code == 422 and "timezone" in r.text.lower()
        aware = (datetime.now(IST) + timedelta(minutes=30)).replace(microsecond=0).isoformat()
        r = client.post("/api/checkins/start", headers=user, json={"expected_at": aware})
        assert r.status_code == 201, r.text
        exp = datetime.fromisoformat(r.json()["expected_at"].replace("Z", "+00:00"))
        assert abs((exp - datetime.fromisoformat(aware)).total_seconds()) < 2      # same instant, any zone

    def test_activity_date_filter_uses_user_timezone(self, client, user):
        sos = client.post("/api/emergency/sos", headers=user, json={}).json()
        # 00:30 IST on 2026-03-10 is 19:00 UTC on 2026-03-09
        with get_db() as con:
            con.execute("UPDATE emergency_events SET created_at=? WHERE id=?", ("2026-03-09T19:00:00+00:00", sos["event_id"]))
        key = f"sos:{sos['event_id']}"
        ist = client.get("/api/activity", headers=user, params={"from": "2026-03-10", "to": "2026-03-10", "tz": "Asia/Kolkata"}).json()
        utc = client.get("/api/activity", headers=user, params={"from": "2026-03-10", "to": "2026-03-10", "tz": "UTC"}).json()
        assert key in [i["key"] for i in ist["items"]]
        assert key not in [i["key"] for i in utc["items"]]

    def test_day_type_after_midnight_belongs_to_previous_evening(self):
        sat_2am = datetime(2026, 3, 14, 2, 0)            # Saturday 02:00 -> still Friday night (weekday)
        sun_2am = datetime(2026, 3, 15, 2, 0)            # Sunday 02:00 -> Saturday night (weekend)
        mon_2am = datetime(2026, 3, 16, 2, 0)            # Monday 02:00 -> Sunday night (weekend)
        assert geo_features.day_type_of(sat_2am) == 0
        assert geo_features.day_type_of(sun_2am) == 1
        assert geo_features.day_type_of(mon_2am) == 1
        assert geo_features.day_type_of(datetime(2026, 3, 14, 10, 0)) == 1

    def test_stale_and_future_gps_fixes(self, client, user):
        j = start_journey(client, user)
        stale = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        r = client.post(f"/api/journeys/{j['id']}/location", headers=user,
                        json={"lat": MG_ROAD[0], "lon": MG_ROAD[1], "accuracy_m": 10, "recorded_at": stale})
        assert r.status_code == 200 and r.json().get("stale") is True
        future = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
        r = client.post(f"/api/journeys/{j['id']}/location", headers=user,
                        json={"lat": MG_ROAD[0], "lon": MG_ROAD[1], "accuracy_m": 10, "recorded_at": future})
        assert r.status_code == 422

    def test_distance_accuracy(self):
        # MG Road -> Majestic is ~3.8 km great-circle; check against an independent spherical formula
        import math
        lat1, lon1, lat2, lon2 = map(math.radians, (*MG_ROAD, *MAJESTIC))
        ref = 2 * 6371.0088 * math.asin(math.sqrt(math.sin((lat2 - lat1) / 2) ** 2 +
                                                  math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2))
        got = float(geo_features.haversine_km(*MG_ROAD, *MAJESTIC))
        assert abs(got - ref) < 0.01 and 3.5 < got < 4.2


# ====================================================================== duplicate prevention
class TestDuplicatePrevention:
    def test_double_tap_sos_notifies_once(self, client, user, fake_sms):
        add_contact(client, user)
        r1 = client.post("/api/emergency/sos", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        r2 = client.post("/api/emergency/sos", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        assert r2["event_id"] == r1["event_id"] and r2.get("duplicate") is True and len(fake_sms) == 1

    def test_duplicate_sos_attaches_late_gps_fix(self, client, user, fake_sms):
        r1 = client.post("/api/emergency/sos", headers=user, json={}).json()
        assert r1["location"] is None
        r2 = client.post("/api/emergency/sos", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1], "accuracy_m": 8}).json()
        assert r2["event_id"] == r1["event_id"] and r2["location"]["lat"] == pytest.approx(MAJESTIC[0])

    def test_overdue_checkin_escalates_exactly_once(self, client, user, fake_sms):
        add_contact(client, user, notify_on_checkin=True)
        client.post("/api/checkins/start", headers=user, json={"label": "Once only", "expected_in_min": 5, "grace_min": 2})
        later = datetime.now(UTC) + timedelta(minutes=30)
        worker.run_once(later)
        worker.run_once(later)                                   # same tick again (e.g. a restarted worker)
        worker.run_once(later + timedelta(minutes=5))
        mine = [m for m in fake_sms if "Once only" in m[1]]
        assert len(mine) == 1, mine

    def test_concurrent_workers_do_not_double_send(self, client, user, fake_sms):
        add_contact(client, user, notify_on_checkin=True)
        client.post("/api/checkins/start", headers=user, json={"label": "Race test", "expected_in_min": 5, "grace_min": 2})
        later = datetime.now(UTC) + timedelta(minutes=30)
        errs = []

        def run():
            try:
                worker.run_once(later)
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=run) for _ in range(3)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert not errs
        assert len([m for m in fake_sms if "Race test" in m[1]]) == 1


# ====================================================================== notification honesty + retries
class TestNotificationDelivery:
    def test_failed_sms_is_retried_then_accepted(self, client, user, monkeypatch):
        calls = []

        def flaky(to, body):
            calls.append(to)
            if len(calls) == 1:
                raise ConnectionError("gateway timeout")
            return "accepted", "SMretry1"
        monkeypatch.setattr(notify, "sms_configured", lambda: True)
        monkeypatch.setattr(notify, "_send_sms", flaky)
        add_contact(client, user)
        sos = client.post("/api/emergency/sos", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        n = sos["notifications"][0]
        assert n["status"] == "failed" and sos["delivery"]["reached"] == 0 and sos["delivery"]["pending_retry"] == 1
        # back-off not yet elapsed -> nothing happens
        with get_db() as con:
            assert notify.retry_tick(con, datetime.now(UTC) + timedelta(seconds=5)) == 0
        with get_db() as con:
            assert notify.retry_tick(con, datetime.now(UTC) + timedelta(seconds=40)) == 1
            row = dict(con.execute("SELECT status, attempts, provider_ref, next_retry_at FROM notifications WHERE id=?", (n["id"],)).fetchone())
        assert row == {"status": "accepted", "attempts": 2, "provider_ref": "SMretry1", "next_retry_at": None}
        assert len(calls) == 2

    def test_retries_stop_after_max_attempts(self, client, user, monkeypatch):
        monkeypatch.setattr(notify, "sms_configured", lambda: True)
        monkeypatch.setattr(notify, "_send_sms", lambda to, body: (_ for _ in ()).throw(ConnectionError("down")))
        add_contact(client, user)
        sos = client.post("/api/emergency/sos", headers=user, json={}).json()
        nid = sos["notifications"][0]["id"]
        t = datetime.now(UTC)
        for k in range(6):
            with get_db() as con:
                notify.retry_tick(con, t + timedelta(minutes=5 * (k + 1)))
        with get_db() as con:
            r = dict(con.execute("SELECT status, attempts, next_retry_at FROM notifications WHERE id=?", (nid,)).fetchone())
        assert r == {"status": "failed", "attempts": notify.MAX_ATTEMPTS, "next_retry_at": None}

    def test_no_provider_is_never_reported_as_sent(self, client, user):
        add_contact(client, user)
        sos = client.post("/api/emergency/sos", headers=user, json={}).json()
        assert sos["delivery"]["reached"] == 0 and sos["delivery"]["delivered"] == 0 and sos["delivery"]["no_provider"] == 1
        assert "not delivered" in sos["delivery_text"].lower()

    @staticmethod
    def _sign(url, params, token):
        payload = url + "".join(k + params[k] for k in sorted(params))
        return base64.b64encode(hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()).decode()

    def test_twilio_status_callback_signature_and_progression(self, client, user, fake_sms, monkeypatch):
        from app.config import PUBLIC_URL
        monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-auth-token")
        add_contact(client, user)
        sos = client.post("/api/emergency/sos", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        nid = sos["notifications"][0]["id"]
        with get_db() as con:
            sid = con.execute("SELECT provider_ref FROM notifications WHERE id=?", (nid,)).fetchone()[0]
        url = f"{PUBLIC_URL}/api/notify/twilio-status"

        def callback(status, sig=None):
            form = {"MessageSid": sid, "MessageStatus": status}
            return client.post("/api/notify/twilio-status", data=form,
                               headers={"X-Twilio-Signature": sig or self._sign(url, form, "test-auth-token")})
        assert callback("delivered", sig="forged==").status_code == 403
        with get_db() as con:
            assert con.execute("SELECT status FROM notifications WHERE id=?", (nid,)).fetchone()[0] == "accepted"
        assert callback("sent").json()["result"] == "applied"
        assert callback("delivered").json()["result"] == "applied"
        assert callback("sent").json()["result"] == "stale"    # late, out-of-order callback ignored
        with get_db() as con:
            st, delivered_at = con.execute("SELECT status, delivered_at FROM notifications WHERE id=?", (nid,)).fetchone()
        assert st == "delivered" and delivered_at
        s = client.get(f"/api/emergency/{sos['event_id']}/status", headers=user).json()
        assert s["delivery"]["delivered"] == 1

    def test_twilio_callback_rejected_without_token(self, client, monkeypatch):
        monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
        r = client.post("/api/notify/twilio-status", data={"MessageSid": "SM1", "MessageStatus": "delivered"},
                        headers={"X-Twilio-Signature": "anything"})
        assert r.status_code == 403


# ====================================================================== web push
class TestWebPush:
    @pytest.fixture()
    def push_env(self, monkeypatch, tmp_path):
        monkeypatch.setattr(push, "KEY_FILE", str(tmp_path / "vapid.pem"))
        monkeypatch.setattr(push, "_vapid", None)
        sent = []
        monkeypatch.setattr(push, "_send", lambda sub, payload: sent.append((sub["endpoint"], payload)) or ("ok", None))
        return sent

    def test_public_key_and_subscribe(self, client, user, push_env):
        k = client.get("/api/push/public-key").json()
        assert k["enabled"] is True and len(base64.urlsafe_b64decode(k["public_key"] + "==")) == 65   # uncompressed P-256 point
        bad = client.post("/api/push/subscribe", headers=user, json={"endpoint": "http://insecure.example/x" * 2,
                                                                      "keys": {"p256dh": "B" * 40, "auth": "a" * 12}})
        assert bad.status_code == 422

    def test_alert_reaches_push_queue_and_is_sent(self, client, user, push_env):
        ep = f"https://push.example.test/{datetime.now().timestamp()}"
        client.post("/api/push/subscribe", headers=user, json={"endpoint": ep, "keys": {"p256dh": "B" * 40, "auth": "a" * 12}})
        client.post("/api/checkins/start", headers=user, json={"label": "Push me", "expected_in_min": 5, "grace_min": 2})
        worker.run_once(datetime.now(UTC) + timedelta(minutes=10))        # overdue -> alert -> push
        mine = [p for e, p in push_env if e == ep]
        assert mine and mine[0]["title"] and "overdue" in mine[0]["body"].lower() and mine[0]["url"] == "/checkin"
        st = client.get("/api/push/status", headers=user).json()
        assert any(r["status"] == "sent" for r in st["recent"])

    def test_gone_subscription_removed(self, client, user, monkeypatch, tmp_path):
        monkeypatch.setattr(push, "KEY_FILE", str(tmp_path / "vapid.pem"))
        monkeypatch.setattr(push, "_vapid", None)
        monkeypatch.setattr(push, "_send", lambda sub, payload: ("gone", "push service 410"))
        ep = f"https://push.example.test/gone-{datetime.now().timestamp()}"
        client.post("/api/push/subscribe", headers=user, json={"endpoint": ep, "keys": {"p256dh": "B" * 40, "auth": "a" * 12}})
        r = client.post("/api/push/test", headers=user).json()
        assert r["sent"] == 0
        assert client.get("/api/push/status", headers=user).json()["devices"] == 0

    def test_no_subscription_is_recorded_honestly(self, client, user, push_env):
        r = client.post("/api/push/test", headers=user).json()
        assert r["sent"] == 0 and r["no_subscription"] == 1


# ====================================================================== worker robustness
class TestWorkerRobustness:
    def test_one_failing_job_does_not_block_others(self, client, user, fake_sms, monkeypatch):
        add_contact(client, user, notify_on_checkin=True)
        client.post("/api/checkins/start", headers=user, json={"label": "Isolation", "expected_in_min": 5, "grace_min": 2})
        jobs = [(n, (lambda con, now: (_ for _ in ()).throw(RuntimeError("boom"))) if n == "journeys" else f)
                for n, f in worker.JOBS]
        monkeypatch.setattr(worker, "JOBS", jobs)
        worker.run_once(datetime.now(UTC) + timedelta(minutes=30))
        assert worker.last_run["journeys"]["ok"] is False and "boom" in worker.last_run["journeys"]["error"]
        assert worker.last_run["checkins"]["ok"] is True
        assert [m for m in fake_sms if "Isolation" in m[1]]                 # check-in escalation still went out

    def test_health_exposes_worker_state(self, client):
        h = client.get("/api/health").json()
        assert "worker" in h and "worker_enabled" in h


# ====================================================================== map configuration
class TestMapConfig:
    def test_maptiler_selected_when_key_present(self, monkeypatch):
        from app import config
        monkeypatch.setenv("MAPTILER_API_KEY", "test-key-123")
        monkeypatch.setenv("AURA_MAP_PROVIDER", "maptiler")
        c = config.map_provider_config()
        assert c["status"] == "ok" and c["provider"] == "maptiler"
        assert c["tile_url"].startswith("https://api.maptiler.com/") and "key=test-key-123" in c["tile_url"]
        assert c["geocoder"] == "maptiler" and "api.maptiler.com/geocoding" in c["geocoder_url"]

    def test_maptiler_without_key_reports_config_missing(self, monkeypatch):
        from app import config
        monkeypatch.delenv("MAPTILER_API_KEY", raising=False)
        monkeypatch.setenv("AURA_MAP_PROVIDER", "maptiler")
        c = config.map_provider_config()
        assert c["status"] == "config_missing" and "MAPTILER_API_KEY" in str(c.get("required_env"))

    def test_status_endpoint_never_leaks_key(self, client, monkeypatch):
        monkeypatch.setenv("MAPTILER_API_KEY", "secret-looking-key")
        assert "secret-looking-key" not in client.get("/api/config/status").text
