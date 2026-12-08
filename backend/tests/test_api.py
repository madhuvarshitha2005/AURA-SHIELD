"""
AURA-SHIELD backend test suite - every module and the end-to-end workflows from the spec.

Run from backend/:   python -m pytest -q tests
External providers are replaced by fakes (SMS gateway, OSRM routing) so the tests are
deterministic; the real provider code paths are exercised with the fakes injected.
Time-based scheduling is tested by calling the worker with a simulated "now".
"""
import os
import tempfile
from datetime import datetime, timedelta, timezone

import pytest

_tmp = tempfile.mkdtemp()
os.environ["AURA_DB"] = os.path.join(_tmp, "test.db")
os.environ["AURA_DISABLE_WORKER"] = "1"
os.environ["AURA_DEV_MODE"] = "1"
os.environ["AURA_REVERSE_GEOCODING"] = "0"          # no network in tests (provider responses are mocked)
os.environ["AURA_AUTO_BUILD_CITIES"] = "0"
os.environ.pop("ANTHROPIC_API_KEY", None)
for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "SMTP_HOST", "SMTP_FROM"):
    os.environ.pop(k, None)

from fastapi.testclient import TestClient  # noqa: E402

from app import notify, routing, worker  # noqa: E402
from app.main import app  # noqa: E402

MAJESTIC = (12.9767, 77.5713)        # dense incident area (Critical in the synthetic data)
MG_ROAD = (12.9756, 77.6066)
OUTSIDE = (13.40, 77.30)             # outside dataset coverage


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def isolated_unconfigured_llm(monkeypatch):
    """Keep provider-dependent API assertions independent of backend/.env."""
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setenv("NVIDIA_MODEL", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    import app.assistant as assistant
    monkeypatch.setattr(assistant, "llm_reply", lambda *args, **kwargs: (None, "not_configured"))


def register(client, email, name="Test User"):
    r = client.post("/api/auth/register", json={"name": name, "email": email, "password": "Secret123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def user(client, request):
    import re
    import uuid
    return register(client, f"{re.sub('[^a-z0-9]', '', request.node.name.lower())[:30]}{uuid.uuid4().hex[:6]}@example.com")


def add_contact(client, h, **kw):
    body = {"name": "Asha", "phone": "+91 9000000001", "relation": "Friend", **kw}
    r = client.post("/api/contacts", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture()
def fake_sms(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "sms_configured", lambda: True)
    monkeypatch.setattr(notify, "_send_sms", lambda to, body: sent.append((to, body)) or ("accepted", f"SM{id(sent)}x{len(sent)}"))   # Twilio returns "accepted"/"queued" first
    return sent


def straight_route(a, b, n=30):
    return [[a[0] + (b[0] - a[0]) * t / (n - 1), a[1] + (b[1] - a[1]) * t / (n - 1)] for t in range(n)]


def run_worker(minutes_ahead):
    return worker.run_once(datetime.now(timezone.utc) + timedelta(minutes=minutes_ahead))


# ====================================================================== Module 1 - auth & onboarding
class TestAuth:
    def test_register_login_profile(self, client):
        h = register(client, "auth1@example.com", "Meera Rao")
        p = client.get("/api/auth/profile", headers=h).json()
        assert p["name"] == "Meera Rao" and "password_hash" not in p and "token_version" not in p
        r = client.post("/api/auth/login", json={"email": "AUTH1@example.com", "password": "Secret123"})
        assert r.status_code == 200 and r.json()["token"]

    def test_validation_and_duplicates(self, client):
        assert client.post("/api/auth/register", json={"name": "A", "email": "x@example.com", "password": "short"}).status_code == 422
        assert client.post("/api/auth/register", json={"name": "Abc", "email": "x@example.com", "password": "lettersonly"}).status_code == 422
        register(client, "dup@example.com")
        assert client.post("/api/auth/register", json={"name": "Abc", "email": "dup@example.com", "password": "Secret123"}).status_code == 409
        assert client.post("/api/auth/login", json={"email": "dup@example.com", "password": "Wrong123"}).status_code == 401

    def test_protected_routes_require_token(self, client):
        for p in ["/api/me", "/api/contacts", "/api/dashboard", "/api/activity", "/api/model/metrics"]:
            assert client.get(p).status_code == 401
        assert client.get("/api/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401

    def test_forgot_and_reset_password(self, client):
        register(client, "reset@example.com")
        r = client.post("/api/auth/forgot-password", json={"email": "reset@example.com"}).json()
        assert r["delivery"] == "no_provider" and r["dev_reset_token"]          # honest: no e-mail provider
        unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"}).json()
        assert "dev_reset_token" not in unknown and unknown["ok"]                # no account enumeration
        assert client.post("/api/auth/reset-password", json={"token": r["dev_reset_token"], "password": "NewPass123"}).status_code == 200
        assert client.post("/api/auth/reset-password", json={"token": r["dev_reset_token"], "password": "NewPass123"}).status_code == 400
        assert client.post("/api/auth/login", json={"email": "reset@example.com", "password": "NewPass123"}).status_code == 200

    def test_change_password_and_logout_all(self, client):
        h = register(client, "chg@example.com")
        assert client.post("/api/auth/change-password", headers=h,
                           json={"current_password": "bad", "new_password": "Another123"}).status_code == 400
        r = client.post("/api/auth/change-password", headers=h,
                        json={"current_password": "Secret123", "new_password": "Another123"})
        assert r.status_code == 200
        assert client.get("/api/me", headers=h).status_code == 401                # old session revoked
        h2 = {"Authorization": f"Bearer {r.json()['token']}"}
        assert client.get("/api/me", headers=h2).status_code == 200
        client.post("/api/auth/logout", params={"all_devices": True}, headers=h2)
        assert client.get("/api/me", headers=h2).status_code == 401

    def test_onboarding_and_permissions(self, client, user):
        r = client.patch("/api/me/settings", headers=user,
                         json={"location_consent": True, "notifications_consent": True, "onboarding_done": True})
        assert r.status_code == 200 and r.json()["location_consent"] == 1 and r.json()["onboarding_done"] == 1
        p = client.patch("/api/me/profile", headers=user, json={"name": "New Name", "phone": "+91 99999 11111"}).json()
        assert p["name"] == "New Name"


# ====================================================================== Module 7 - contacts
class TestContacts:
    def test_crud_and_validation(self, client, user):
        assert client.post("/api/contacts", json={"name": "No Way"}, headers=user).status_code == 422
        c = add_contact(client, user, notify_on_risk=True, preferred_channel="sms")
        assert c["notify_on_risk"] == 1 and c["preferred_channel"] == "sms"
        u = client.put(f"/api/contacts/{c['id']}", headers=user,
                       json={"name": "Asha K", "email": "asha@example.com", "notify_on_sos": False}).json()
        assert u["name"] == "Asha K" and u["notify_on_sos"] == 0
        d = client.get(f"/api/contacts/{c['id']}", headers=user).json()
        assert d["recent_notifications"] == []
        assert client.delete(f"/api/contacts/{c['id']}", headers=user).status_code == 204
        assert client.get("/api/contacts", headers=user).json() == []

    def test_authorization_isolated_per_user(self, client):
        a = register(client, "owner@example.com")
        b = register(client, "intruder@example.com")
        c = add_contact(client, a)
        assert client.get(f"/api/contacts/{c['id']}", headers=b).status_code == 404
        assert client.put(f"/api/contacts/{c['id']}", headers=b, json={"name": "Hacked", "phone": "+91 9111111111"}).status_code == 404
        assert client.delete(f"/api/contacts/{c['id']}", headers=b).status_code == 404
        assert client.get("/api/contacts", headers=b).json() == []

    def test_test_notification_reports_true_status(self, client, user, monkeypatch):
        c = add_contact(client, user)
        r = client.post(f"/api/contacts/{c['id']}/test", headers=user).json()
        assert r["delivered"] is False and r["notification"]["status"] == "no_provider"
        monkeypatch.setattr(notify, "sms_configured", lambda: True)
        monkeypatch.setattr(notify, "_send_sms", lambda to, body: (_ for _ in ()).throw(RuntimeError("Twilio 401")))
        r = client.post(f"/api/contacts/{c['id']}/test", headers=user).json()
        assert r["notification"]["status"] == "failed" and "401" in r["notification"]["error"]

    def test_test_notification_success(self, client, user, fake_sms):
        c = add_contact(client, user)
        r = client.post(f"/api/contacts/{c['id']}/test", headers=user).json()
        assert r["delivered"] is False and r["reached_provider"] is True and fake_sms   # accepted ≠ delivered and fake_sms[0][0] == "+91 9000000001"


# ====================================================================== Module 10 - risk intelligence
class TestRisk:
    def test_current_location_assessment_stored(self, client, user):
        r = client.get("/api/risk/current-location", params={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}, headers=user).json()
        assert r["status"] == "ok"
        p = r["prediction"]
        assert 0 <= p["score"] <= 100 and p["level"] in ("Low", "Moderate", "High", "Critical")
        assert abs(sum(p["probabilities"].values()) - 1) < 0.01 and 0 < p["confidence"] <= 1
        assert r["coverage"]["level"] in ("Good", "Limited", "Sparse") and r["explanation"]
        assert r["assessed_at"] and r["day_type"] in ("weekday", "weekend")
        loc = client.get(f"/api/risk/location/{r['assessment_id']}", headers=user).json()
        assert loc["assessment"]["level"] == p["level"] and loc["current"]["status"] == "ok"

    def test_deterministic_not_random(self, client, user):
        q = {"lat": MG_ROAD[0], "lon": MG_ROAD[1], "time_bucket": "night", "day_type": "weekend"}
        a = client.get("/api/risk/point", params=q, headers=user).json()["prediction"]
        b = client.get("/api/risk/point", params=q, headers=user).json()["prediction"]
        assert a == b

    def test_time_and_day_change_prediction(self, client, user):
        r = client.get("/api/risk/point", params={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}, headers=user).json()
        assert set(r["by_time_of_day"]) == {"morning", "afternoon", "evening", "night"}
        assert set(r["by_day_type"]) == {"weekday", "weekend"}

    def test_insufficient_data_outside_coverage(self, client, user):
        r = client.post("/api/risk/analyze", json={"lat": OUTSIDE[0], "lon": OUTSIDE[1], "source": "manual"}, headers=user).json()
        assert r["status"] == "insufficient_data" and "Insufficient Data" in r["message"] and "prediction" not in r

    def test_manual_analysis_and_heatmap(self, client, user):
        r = client.post("/api/risk/analyze", headers=user, json={"lat": MG_ROAD[0], "lon": MG_ROAD[1], "label": "MG Road",
                        "source": "search", "time_bucket": "evening", "day_type": "weekday"}).json()
        assert r["status"] == "ok" and r["time_bucket"] == "evening" and r["label"] == "MG Road"
        h = client.get("/api/risk/heatmap", params={"time_bucket": "night", "day_type": "weekend"}, headers=user).json()
        assert h["cells"] and sum(h["counts"].values()) == len(h["cells"]) and h["day_type"] == "weekend"

    def test_nearby_incidents_and_resources(self, client, user):
        r = client.get("/api/risk/nearby-incidents", params={"lat": MAJESTIC[0], "lon": MAJESTIC[1], "radius_km": 0.5},
                       headers=user).json()
        assert r["status"] == "ok" and r["total"] > 0 and all(i["distance_km"] <= 0.5 for i in r["items"])
        res = client.get("/api/resources/nearby", params={"lat": MAJESTIC[0], "lon": MAJESTIC[1], "kind": "police"},
                         headers=user).json()
        assert res["items"] and all(i["type"] == "police" for i in res["items"])

    def test_alert_preferences(self, client, user):
        r = client.post("/api/risk/alerts/preferences", headers=user, json={"risk_alerts_enabled": True,
                        "risk_alert_min_level": "Critical", "risk_alert_cooldown_min": 15, "risk_alert_notify_contacts": False})
        assert r.status_code == 200
        assert client.get("/api/risk/alerts/preferences", headers=user).json()["risk_alert_min_level"] == "Critical"

    def test_zone_entry_alert_and_duplicate_prevention(self, client, user):
        client.patch("/api/me/settings", headers=user, json={"location_consent": True, "risk_alerts_enabled": True,
                                                             "risk_alert_min_level": "Moderate"})
        assert client.post("/api/risk/monitor", headers=user, json={"lat": 12.9200, "lon": 77.4700}).status_code == 200
        r1 = client.post("/api/risk/monitor", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        assert r1["alert"] and r1["alert"]["level"] in ("Moderate", "High", "Critical") and r1["alert"]["nearest_police"]
        r2 = client.post("/api/risk/monitor", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        assert r2["alert"] is None                                                # still inside: no repeat
        client.post("/api/risk/monitor", headers=user, json={"lat": 12.9200, "lon": 77.4700})
        r3 = client.post("/api/risk/monitor", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        assert r3["alert"] is None                                                # re-entry within cool-down
        assert len(client.get("/api/risk/alerts", headers=user).json()) == 1

    def test_monitor_requires_consent(self, client, user):
        assert client.post("/api/risk/monitor", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).status_code == 403

    def test_safer_routes_ranking(self, client, user, monkeypatch):
        risky = straight_route(MAJESTIC, MG_ROAD)
        detour = [[MAJESTIC[0], MAJESTIC[1]], [12.995, 77.575], [12.997, 77.60], [MG_ROAD[0], MG_ROAD[1]]]

        def fake_osrm(mode, pts, alternatives):
            if alternatives:
                return [{"coords": [tuple(p) for p in risky], "distance_m": 3900, "duration_s": 3000}]
            return [{"coords": [tuple(p) for p in detour], "distance_m": 5200, "duration_s": 4000}]
        monkeypatch.setattr(routing, "_osrm", fake_osrm)
        r = client.get("/api/risk/safer-routes", headers=user, params={"o_lat": MAJESTIC[0], "o_lon": MAJESTIC[1],
                       "d_lat": MG_ROAD[0], "d_lon": MG_ROAD[1], "time_bucket": "night"}).json()
        assert len(r["routes"]) >= 2 and r["recommended_id"] == r["routes"][0]["id"]
        for rt in r["routes"]:
            assert "explanation" in rt and "Safest" not in rt["tags"] and "duration_s" in rt and "distance_m" in rt
        assert "guaranteed" in r["summary"]
        fastest = next(x for x in r["routes"] if "Fastest" in x["tags"])
        assert fastest["high_risk_segments"]                                      # Majestic stretch flagged

    def test_routes_fallback_when_routing_unreachable(self, client, user, monkeypatch):
        monkeypatch.setattr(routing, "_osrm", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("offline")))
        r = client.post("/api/routes/safe", headers=user, json={"origin": {"lat": MAJESTIC[0], "lon": MAJESTIC[1]},
                        "destination": {"lat": MG_ROAD[0], "lon": MG_ROAD[1]}}).json()
        assert r["warning"] and r["routes"][0]["approximate"] is True


# ====================================================================== Module 4 - journeys
def start_journey(client, h, contact_ids=None, interval=10, route=None, **kw):
    route = route or straight_route(MG_ROAD, (12.9716, 77.6400))
    body = {"origin": {"lat": route[0][0], "lon": route[0][1]}, "destination": {"lat": route[-1][0], "lon": route[-1][1]},
            "destination_name": "Indiranagar", "route": route, "checkin_interval_min": interval, **kw}
    if contact_ids is not None:
        body["contact_ids"] = contact_ids
    r = client.post("/api/journeys/start", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


class TestJourney:
    def test_lifecycle_progress_arrival_completion(self, client, user, fake_sms):
        c1 = add_contact(client, user)
        add_contact(client, user, name="Not Selected", phone="+91 9000000002")
        j = start_journey(client, user, contact_ids=[c1["id"]])
        assert j["share_url"].startswith("http") and j["share_expires_at"] and j["total_distance_m"] > 0
        assert j["delivery"]["reached"] == 1 and len(fake_sms) == 1                 # only the selected contact
        assert client.post("/api/journeys/start", json={"origin": {"lat": 1, "lon": 1}, "destination": {"lat": 1, "lon": 2},
                           "route": [[1, 1], [1, 2]]}, headers=user).status_code == 409
        token = j["share_url"].rsplit("/", 1)[1]
        assert client.get(f"/api/share/{token}").json()["kind"] == "journey"
        mid = j["route"][15]
        p = client.post(f"/api/journeys/{j['id']}/location", json={"lat": mid[0], "lon": mid[1], "accuracy_m": 10},
                        headers=user).json()
        assert 30 < p["progress_pct"] < 70 and p["eta_at"] and not p["off_route"]
        end = j["route"][-1]
        p = client.post(f"/api/journeys/{j['id']}/location", json={"lat": end[0], "lon": end[1], "accuracy_m": 10},
                        headers=user).json()
        assert p["near_destination"] and any(e["type"] == "arrival" for e in p["events"])
        g = client.get(f"/api/journeys/{j['id']}", headers=user).json()
        assert g["track"] and g["progress_pct"] == 100
        done = client.post(f"/api/journeys/{j['id']}/complete", headers=user).json()
        assert done["sharing"] == "stopped"
        assert client.get(f"/api/share/{token}").status_code == 404               # link dead after completion

    def test_deviation_gps_noise_and_escalation(self, client, user, fake_sms):
        add_contact(client, user)
        j = start_journey(client, user)
        jid, off = j["id"], [12.9850, 77.6150]                                   # ~1 km off the route
        noisy = client.post(f"/api/journeys/{jid}/location", json={"lat": off[0], "lon": off[1], "accuracy_m": 2000},
                            headers=user).json()
        assert noisy["gps_usable"] is False and not noisy["off_route"]           # bad fix ignored
        r1 = client.post(f"/api/journeys/{jid}/location", json={"lat": off[0], "lon": off[1], "accuracy_m": 15}, headers=user).json()
        assert r1["off_route"] and not any(e["type"] == "deviation" for e in r1["events"])   # single fix: no alert yet
        r2 = client.post(f"/api/journeys/{jid}/location", json={"lat": off[0], "lon": off[1], "accuracy_m": 15}, headers=user).json()
        assert any(e["type"] == "deviation" and e["requires_response"] for e in r2["events"])  # user asked first
        sms_before = len(fake_sms)
        client.post(f"/api/journeys/{jid}/location", json={"lat": off[0], "lon": off[1], "accuracy_m": 15}, headers=user)
        r4 = client.post(f"/api/journeys/{jid}/location", json={"lat": off[0], "lon": off[1], "accuracy_m": 15}, headers=user).json()
        assert any(e["type"] == "deviation_escalated" for e in r4["events"]) and len(fake_sms) == sms_before + 1

    def test_deviation_acknowledge_snoozes(self, client, user):
        j = start_journey(client, user)
        off = [12.9850, 77.6150]
        for _ in range(2):
            client.post(f"/api/journeys/{j['id']}/location", json={"lat": off[0], "lon": off[1]}, headers=user)
        assert client.post(f"/api/journeys/{j['id']}/deviation", json={"action": "acknowledge"}, headers=user).json()["ok"]
        for _ in range(5):
            r = client.post(f"/api/journeys/{j['id']}/location", json={"lat": off[0], "lon": off[1]}, headers=user).json()
            assert not any(e["type"].startswith("deviation") for e in r["events"])

    def test_deviation_need_help_creates_sos(self, client, user):
        j = start_journey(client, user)
        r = client.post(f"/api/journeys/{j['id']}/deviation", json={"action": "need_help"}, headers=user).json()
        assert r["emergency"]["event_id"] and r["emergency"]["trigger"] == "deviation"

    def test_share_expiry_and_revoke(self, client, user):
        j = start_journey(client, user, share_expiry_min=15)
        token = j["share_url"].rsplit("/", 1)[1]
        run_worker(20)
        assert client.get(f"/api/share/{token}").status_code == 404
        en = client.post(f"/api/journeys/{j['id']}/share/enable", headers=user).json()
        tok2 = en["share_url"].rsplit("/", 1)[1]
        assert client.get(f"/api/share/{tok2}").status_code == 200
        client.post(f"/api/journeys/{j['id']}/share/revoke", headers=user)
        assert client.get(f"/api/share/{tok2}").status_code == 404

    def test_journey_checkin_escalation_to_auto_sos(self, client, user, fake_sms):
        add_contact(client, user)
        j = start_journey(client, user, interval=1)
        run_worker(1.5)
        assert client.get("/api/journeys/active", headers=user).json()["escalation_level"] == 1
        run_worker(4)
        assert client.get("/api/journeys/active", headers=user).json()["escalation_level"] == 2
        run_worker(7)
        a = client.get("/api/journeys/active", headers=user).json()
        assert a["escalation_level"] == 3 and a["status"] == "escalated"
        hist = client.get("/api/emergency/history", headers=user).json()
        assert hist[0]["trigger"] == "checkin_missed"

    def test_other_user_cannot_access_journey(self, client, user):
        j = start_journey(client, user)
        other = register(client, "journey-other@example.com")
        assert client.get(f"/api/journeys/{j['id']}", headers=other).status_code == 404
        assert client.post(f"/api/journeys/{j['id']}/location", json={"lat": 12.97, "lon": 77.6}, headers=other).status_code == 404


# ====================================================================== Module 5 - smart check-in
class TestCheckins:
    def test_full_escalation_workflow(self, client, user, fake_sms):
        client.patch("/api/me/settings", headers=user, json={"location_consent": True})
        client.get("/api/risk/current-location", params={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user)
        c1 = add_contact(client, user)
        add_contact(client, user, name="Other", phone="+91 9000000003")
        c = client.post("/api/checkins/start", headers=user, json={"label": "Reach PG", "expected_in_min": 10,
                        "reminder_min_before": 3, "grace_min": 5, "contact_ids": [c1["id"]]}).json()
        assert c["status"] == "active" and 590 < c["seconds_remaining"] <= 600
        assert client.post("/api/checkins/start", headers=user, json={"expected_in_min": 5}).status_code == 409
        assert run_worker(8)["reminded"] == 1
        assert any(a["type"] == "checkin_reminder" for a in client.get("/api/alerts", headers=user).json())
        assert run_worker(10.5)["overdue"] == 1
        assert client.get(f"/api/checkins/{c['id']}", headers=user).json()["status"] == "overdue"
        assert run_worker(13)["escalated"] == 0                                  # still within grace
        assert run_worker(16)["escalated"] == 1
        g = client.get(f"/api/checkins/{c['id']}", headers=user).json()
        mine = [m for m in fake_sms if "Reach PG" in m[1]]
        assert g["status"] == "escalated" and g["delivery"]["reached"] == 1 and len(mine) == 1   # selected contact only
        assert "openstreetmap.org" in mine[0][1]                                  # latest location shared
        ok = client.post(f"/api/checkins/{c['id']}/confirm", headers=user).json()
        assert ok["status"] == "completed" and ok["all_clear_sent"]

    def test_extend_cancel_and_location_privacy(self, client, user, fake_sms):
        client.patch("/api/me/settings", headers=user, json={"share_location_in_alerts": False})
        add_contact(client, user)
        c = client.post("/api/checkins/start", headers=user, json={"label": "Privacy test", "expected_in_min": 5, "grace_min": 2}).json()
        e = client.post(f"/api/checkins/{c['id']}/extend", headers=user, json={"minutes": 10}).json()
        assert e["seconds_remaining"] > 800 and e["extended_count"] == 1
        run_worker(18)
        mine = [m for m in fake_sms if "Privacy test" in m[1]]
        assert mine and all("openstreetmap" not in m[1] for m in mine)           # privacy setting respected
        x = client.post(f"/api/checkins/{c['id']}/cancel", headers=user).json()
        assert x["status"] == "cancelled"
        assert client.post(f"/api/checkins/{c['id']}/confirm", headers=user).status_code == 409

    def test_validation(self, client, user):
        assert client.post("/api/checkins/start", headers=user, json={}).status_code == 422
        assert client.post("/api/checkins/start", headers=user, json={"expected_in_min": 0}).status_code == 422


# ====================================================================== Module 6 - SOS
class TestEmergency:
    def test_sos_no_provider_is_not_reported_as_success(self, client, user):
        add_contact(client, user)
        r = client.post("/api/emergency/sos", json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}, headers=user).json()
        assert r["event_id"] and r["delivery"]["reached"] == 0 and r["delivery"]["no_provider"] == 1
        assert r["contacts_notified"] == 0 and "not delivered" in r["delivery_text"]
        s = client.get(f"/api/emergency/{r['event_id']}/status", headers=user).json()
        assert s["notifications"][0]["status"] == "no_provider" and s["status"] == "active"

    def test_sos_delivery_link_and_resolution(self, client, user, fake_sms):
        add_contact(client, user)
        r = client.post("/api/emergency/sos", json={"lat": MAJESTIC[0], "lon": MAJESTIC[1], "accuracy_m": 12}, headers=user).json()
        assert r["delivery"]["reached"] == 1 and r["nearest_police"] and r["location"]["source"] == "device GPS"
        token = r["share_url"].rsplit("/", 1)[1]
        assert token in fake_sms[0][1] and "openstreetmap.org" in fake_sms[0][1]
        pub = client.get(f"/api/share/{token}").json()
        assert pub["kind"] == "emergency" and pub["last_location"]["lat"]
        client.post(f"/api/emergency/{r['event_id']}/location", json={"lat": 12.98, "lon": 77.58}, headers=user)
        assert client.get(f"/api/share/{token}").json()["last_location"]["lat"] == 12.98
        res = client.post(f"/api/emergency/{r['event_id']}/resolve", headers=user).json()
        assert res["resolved"] == [r["event_id"]] and res["delivery"]["reached"] == 1
        assert client.get(f"/api/share/{token}").status_code == 404
        assert client.get("/api/emergency/history", headers=user).json()[0]["status"] == "resolved"

    def test_sos_uses_last_known_location_or_reports_unavailable(self, client, user):
        r = client.post("/api/emergency/sos", json={}, headers=user).json()
        assert r["location"] is None and "not available" in r["message"]
        client.post(f"/api/emergency/{r['event_id']}/resolve", headers=user)          # a 2nd press within 60 s would be de-duplicated
        client.patch("/api/me/settings", headers=user, json={"location_consent": True})
        client.get("/api/risk/current-location", params={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user)
        r = client.post("/api/emergency/sos", json={}, headers=user).json()
        assert r["location"]["source"].startswith("last known")

    def test_approximate_precision_applied(self, client, user, fake_sms):
        client.patch("/api/me/settings", headers=user, json={"share_precision": "approximate"})
        add_contact(client, user)
        client.post("/api/emergency/sos", json={"lat": 12.976712, "lon": 77.571345}, headers=user)
        assert "mlat=12.977" in fake_sms[0][1] and "12.97671" not in fake_sms[0][1]

    def test_legacy_endpoints(self, client, user):
        assert client.post("/api/sos", json={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user).status_code == 200
        assert client.post("/api/sos/cancel", headers=user).json()["ok"]


# ====================================================================== Module 3 - assistant
class TestAssistant:
    def test_retrieval_contextual_reply_and_history(self, client, user, isolated_unconfigured_llm):
        r = client.post("/api/assistant/chat", headers=user, json={"message": "Someone is following me",
                        "lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        assert r["intent"] == "followed" and r["sources"] and r["sources"][0]["id"] == "kb-followed"
        assert r["engine"] == "built-in NLP" and r["llm_status"] == "not_configured"
        assert "Nearest police" in r["reply"] and r["risk"]["status"] == "ok"
        r2 = client.post("/api/assistant/chat", headers=user, json={"message": "Is my current location safe?",
                         "lat": MAJESTIC[0], "lon": MAJESTIC[1], "conversation_id": r["conversation_id"]}).json()
        assert r2["intent"] == "risk_here" and "not a guarantee" in r2["reply"]
        conv = client.get(f"/api/assistant/conversations/{r['conversation_id']}", headers=user).json()
        assert len(conv["messages"]) == 4 and conv["messages"][1]["meta"]["sources"]

    @pytest.mark.parametrize("prompt,intent", [
        ("I feel unsafe.", "unsafe"), ("Someone is following me.", "followed"), ("I am travelling alone.", "travel_alone"),
        ("Find a safe place nearby.", "safe_place"), ("Is my current location safe?", "risk_here"),
        ("Find a safer route.", "route"), ("I need emergency assistance.", "emergency")])
    def test_quick_prompts(self, client, user, prompt, intent):
        r = client.post("/api/assistant/chat", headers=user, json={"message": prompt, "lat": MG_ROAD[0], "lon": MG_ROAD[1]}).json()
        assert r["intent"] == intent, (prompt, r["intent"])
        assert r["reply"].strip()

    def test_emergency_escalation_reports_real_delivery(self, client, user):
        add_contact(client, user)
        r = client.post("/api/assistant/chat", headers=user, json={"message": "I need emergency assistance",
                        "lat": MG_ROAD[0], "lon": MG_ROAD[1]}).json()
        assert "sos_sent" in r["actions"] and r["emergency"]["delivery"]["no_provider"] == 1
        assert "not delivered" in r["reply"]

    def test_safe_place_lists_real_resources(self, client, user):
        r = client.post("/api/assistant/chat", headers=user, json={"message": "Find a safe place nearby",
                        "lat": MG_ROAD[0], "lon": MG_ROAD[1]}).json()
        assert r["resources"] and "km" in r["reply"]

    def test_outside_coverage_and_no_location(self, client, user):
        r = client.post("/api/assistant/chat", headers=user, json={"message": "Is this area safe?",
                        "lat": OUTSIDE[0], "lon": OUTSIDE[1]}).json()
        assert "Insufficient Data" in r["reply"]
        r = client.post("/api/assistant/chat", headers=user, json={"message": "nearest police station"}).json()
        assert "Location isn't shared" in r["reply"]

    def test_discreet_safe_phrase(self, client, user):
        add_contact(client, user)
        assert client.patch("/api/me/settings", headers=user, json={"safe_phrase": "abc"}).status_code == 422
        client.patch("/api/me/settings", headers=user, json={"safe_phrase": "is the pharmacy open"})
        r = client.post("/api/assistant/chat", headers=user, json={"message": "Hey, is the pharmacy open late?",
                        "lat": MG_ROAD[0], "lon": MG_ROAD[1]}).json()
        assert r["discreet"] and "emergency" not in r["reply"].lower()
        assert client.get("/api/emergency/history", headers=user).json()[0]["trigger"] == "safe_phrase"

    def test_llm_failure_falls_back(self, client, user, monkeypatch):
        import app.assistant as A
        monkeypatch.setattr(A, "llm_reply", lambda *a, **k: (None, "error:APIConnectionError"))
        r = client.post("/api/assistant/chat", headers=user, json={"message": "cab safety tips"}).json()
        assert r["engine"] == "built-in NLP" and r["llm_status"].startswith("error") and r["reply"]

    def test_llm_used_when_available(self, client, user, monkeypatch):
        import app.assistant as A
        seen = {}

        def fake(message, history, intent, ctx, draft):
            seen["ctx"] = ctx
            return "Generated from context.", "ok"
        monkeypatch.setattr(A, "llm_reply", fake)
        r = client.post("/api/assistant/chat", headers=user, json={"message": "I am travelling alone tonight",
                        "lat": MG_ROAD[0], "lon": MG_ROAD[1]}).json()
        assert r["engine"] == "claude" and r["reply"] == "Generated from context."
        assert seen["ctx"]["retrieved"] and seen["ctx"]["risk"]["status"] == "ok"          # retrieval before generation

    def test_resources_endpoint_and_no_match(self, client, user):
        r = client.get("/api/assistant/resources", params={"q": "cab driver wrong route", "lat": MG_ROAD[0], "lon": MG_ROAD[1]},
                       headers=user).json()
        assert r["status"] == "ok" and r["documents"][0]["id"] in ("kb-wrong-route", "kb-cab") and r["nearby"]["police"]
        r = client.get("/api/assistant/resources", params={"q": "zzqx qqqv"}, headers=user).json()
        assert r["status"] == "no_match" and r["documents"] == []

    def test_conversation_delete_and_isolation(self, client, user):
        r = client.post("/api/assistant/chat", headers=user, json={"message": "hello"}).json()
        other = register(client, "conv-other@example.com")
        assert client.get(f"/api/assistant/conversations/{r['conversation_id']}", headers=other).status_code == 404
        assert client.delete(f"/api/assistant/conversations/{r['conversation_id']}", headers=user).status_code == 204
        assert client.get(f"/api/assistant/conversations/{r['conversation_id']}", headers=user).status_code == 404


# ====================================================================== Modules 2, 8, 9, 11
class TestDashboardActivitySettingsModel:
    def test_dashboard_is_live_data(self, client, user):
        d0 = client.get("/api/dashboard", headers=user).json()
        assert d0["location"] is None and d0["risk"] is None and d0["contacts"] == [] and d0["journey"] is None
        add_contact(client, user)
        start_journey(client, user)
        client.post("/api/checkins/start", headers=user, json={"expected_in_min": 30})
        d = client.get("/api/dashboard", params={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}, headers=user).json()
        assert d["risk"]["status"] == "ok" and len(d["forecast"]) == 3 and d["nearby"]["police"]
        assert d["journey"]["share_active"] and d["checkin"]["status"] == "active" and len(d["contacts"]) == 1
        assert d["recent_activity"] and d["counts"]["journeys_7d"] == 1

    def test_activity_filters_search_detail_stats(self, client, user):
        add_contact(client, user)
        j = start_journey(client, user)
        client.post(f"/api/journeys/{j['id']}/complete", headers=user)
        client.post("/api/emergency/sos", json={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user)
        client.post("/api/risk/analyze", json={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user)
        all_ = client.get("/api/activity", headers=user).json()
        cats = {e["category"] for e in all_["items"]}
        assert {"journey", "sharing", "sos", "notification", "assessment"} <= cats
        sos = client.get("/api/activity", params={"category": "sos"}, headers=user).json()
        assert sos["total"] == 1
        assert client.get("/api/activity", params={"q": "indiranagar"}, headers=user).json()["total"] >= 1
        today = datetime.now(timezone.utc).date().isoformat()
        assert client.get("/api/activity", params={"from": "2000-01-01", "to": "2000-01-02"}, headers=user).json()["total"] == 0
        assert client.get("/api/activity", params={"from": today}, headers=user).json()["total"] > 0
        det = client.get(f"/api/activity/{sos['items'][0]['key']}", headers=user).json()
        assert det["record"]["notifications"] and "share_token" not in det["record"]
        st = client.get("/api/activity/stats", params={"days": 7}, headers=user).json()
        assert len(st["series"]) == 7 and st["totals"]["sos"] == 1
        assert client.get("/api/activity", params={"category": "bogus"}, headers=user).status_code == 422

    def test_privacy_export_selective_delete_and_account_delete(self, client, user):
        add_contact(client, user)
        client.post("/api/assistant/chat", headers=user, json={"message": "hello"})
        client.post("/api/risk/analyze", json={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user)
        ex = client.get("/api/me/export", headers=user).json()
        assert ex["contacts"] and ex["assistant_messages"] and ex["risk_assessments"]
        d = client.post("/api/me/delete-data", headers=user, json={"categories": ["assistant", "assessments"]}).json()
        assert d["deleted"]["assistant"] == 1 and d["deleted"]["assessments"] == 1
        assert client.get("/api/assistant/conversations", headers=user).json() == []
        assert client.delete("/api/me", headers=user).status_code == 204
        assert client.get("/api/me", headers=user).status_code == 401

    def test_withdrawing_location_consent_erases_location(self, client, user):
        client.patch("/api/me/settings", headers=user, json={"location_consent": True})
        client.get("/api/risk/current-location", params={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user)
        assert client.get("/api/dashboard", headers=user).json()["location"]
        client.patch("/api/me/settings", headers=user, json={"location_consent": False})
        assert client.get("/api/dashboard", headers=user).json()["location"] is None

    def test_model_report_uses_real_evaluation(self, client, user):
        m = client.get("/api/model/report", headers=user).json()
        assert m["status"] == "trained" and m["engine_ready"]
        assert m["model_version"] == m["engine_model_version"]
        assert m["dataset"]["incidents_total"] > 0 and m["dataset"]["n_features"] == len(m["dataset"]["features"])
        d = m["models"][m["deployed"]]
        for k in ("accuracy", "precision_macro", "recall_macro", "macro_f1"):
            assert 0 <= d[k] <= 1
        cm = m["deployed_confusion_matrix"]
        assert sum(map(sum, cm)) == m["setup"]["n_test"]
        assert m["feature_importance"] and m["prediction_examples"] and m["cross_validation"]

    def test_model_report_when_untrained(self, client, user, monkeypatch, tmp_path):
        import app.risk_api as R
        monkeypatch.setattr(R, "BASE", tmp_path)            # no metrics.json for any city there
        m = client.get("/api/model/report", headers=user).json()
        assert m["status"] == "not_trained" and "models" not in m

    def test_incident_reports_unverified(self, client, user):
        r = client.post("/api/reports", headers=user, json={"lat": MG_ROAD[0], "lon": MG_ROAD[1],
                        "category": "Stalking", "severity": 3, "description": "Followed near metro"}).json()
        assert r["verification_status"] == "unverified"
        assert client.get("/api/reports", headers=user).json()[0]["id"] == r["id"]

    def test_health_config_and_security_headers(self, client, isolated_unconfigured_llm):
        r = client.get("/api/health")
        assert r.json()["model_ready"] and r.headers["Cache-Control"] == "no-store"
        assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        cfg = client.get("/api/config/status").json()
        assert cfg["llm"]["configured"] is False and "ANTHROPIC_API_KEY" not in str(cfg)

    def test_retention_purges_old_location_data(self, client, user):
        client.patch("/api/me/settings", headers=user, json={"retention_days": 1})
        client.post("/api/risk/analyze", json={"lat": MG_ROAD[0], "lon": MG_ROAD[1]}, headers=user)
        run_worker(60 * 24 * 2)
        assert client.get("/api/risk/assessments", headers=user).json() == []


# ====================================================================== maps & GPS hardening
class TestMapsAndGps:
    def test_referrer_policy_allows_tile_servers(self, client):
        # "no-referrer" made OpenStreetMap answer HTTP 403 "Access blocked"; origin-only referrers fix it
        assert client.get("/api/health").headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    def test_map_config_providers(self, client, monkeypatch):
        for k in ("AURA_MAP_PROVIDER", "MAPTILER_API_KEY", "STADIA_API_KEY"):
            monkeypatch.delenv(k, raising=False)
        c = client.get("/api/config/map").json()
        assert c["provider"] == "carto" and c["status"] == "ok" and "{z}" in c["tile_url"] and c["attribution"]
        monkeypatch.setenv("AURA_MAP_PROVIDER", "maptiler")
        c = client.get("/api/config/map").json()
        assert c["status"] == "config_missing" and c["required_env"] == "MAPTILER_API_KEY" and c["tile_url"] is None
        monkeypatch.setenv("MAPTILER_API_KEY", "k123")
        assert client.get("/api/config/map").json()["tile_url"].endswith("key=k123")
        monkeypatch.setenv("AURA_MAP_PROVIDER", "auto")
        assert client.get("/api/config/map").json()["provider"] == "maptiler"
        monkeypatch.setenv("AURA_MAP_PROVIDER", "bogus")
        assert client.get("/api/config/map").json()["status"] == "config_error"
        assert "k123" not in str(client.get("/api/config/status").json())

    def test_stale_and_future_gps_fixes(self, client, user):
        j = start_journey(client, user)
        old = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        off = [12.9850, 77.6150]
        for _ in range(5):
            r = client.post(f"/api/journeys/{j['id']}/location", headers=user,
                            json={"lat": off[0], "lon": off[1], "recorded_at": old}).json()
            assert r["stale"] and r["events"][0]["type"] == "stale_location"
        assert not any(a["type"].startswith("deviation") for a in client.get("/api/alerts", headers=user).json())
        fut = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        assert client.post(f"/api/journeys/{j['id']}/location", headers=user,
                           json={"lat": off[0], "lon": off[1], "recorded_at": fut}).status_code == 422
        now = datetime.now(timezone.utc).isoformat()
        mid = j["route"][10]
        r = client.post(f"/api/journeys/{j['id']}/location", headers=user,
                        json={"lat": mid[0], "lon": mid[1], "accuracy_m": 7, "recorded_at": now}).json()
        assert r["stale"] is False and r["progress_pct"] > 0
