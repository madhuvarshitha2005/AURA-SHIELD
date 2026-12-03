"""
Tests for the phase-4 features: low-battery safeguard, shake-triggered SOS, offline-SOS replay note, assistant
retrieval quality (hybrid lexical retrieval + query normalisation), new assistant intents and the
low-confidence "did you mean" clarification. All providers are mocked.
"""
from datetime import datetime, timedelta, timezone

from test_api import (MAJESTIC, MG_ROAD, add_contact, client, fake_sms, register,  # noqa: F401
                      start_journey, user)

from app.assistant import INTENT_QUERY, classify, kb

UTC = timezone.utc


class TestLowBattery:
    def test_alerts_journey_contacts_once(self, client, user, fake_sms):
        c1 = add_contact(client, user, name="Follower", phone="+91 9000000011", can_view_location=True)
        add_contact(client, user, name="NotOnJourney", phone="+91 9000000012")
        j = start_journey(client, user, contact_ids=[c1["id"]])
        client.post(f"/api/journeys/{j['id']}/location", headers=user, json={"lat": MG_ROAD[0], "lon": MG_ROAD[1], "accuracy_m": 10})
        before = len(fake_sms)
        r = client.post(f"/api/journeys/{j['id']}/battery", headers=user, json={"level": 0.12, "charging": False}).json()
        assert r["alerted"] is True and r["delivery"]["reached"] == 1
        msgs = fake_sms[before:]
        assert len(msgs) == 1 and msgs[0][0] == "+91 9000000011" and "12%" in msgs[0][1] and "Live:" in msgs[0][1]
        r2 = client.post(f"/api/journeys/{j['id']}/battery", headers=user, json={"level": 0.08, "charging": False}).json()
        assert r2 == {"alerted": False, "reason": "already_alerted"} and len(fake_sms) == before + 1

    def test_no_alert_when_charging_or_not_low(self, client, user, fake_sms):
        j = start_journey(client, user)
        for body in ({"level": 0.5, "charging": False}, {"level": 0.05, "charging": True}):
            assert client.post(f"/api/journeys/{j['id']}/battery", headers=user, json=body).json()["alerted"] is False

    def test_validation_and_isolation(self, client, user):
        j = start_journey(client, user)
        assert client.post(f"/api/journeys/{j['id']}/battery", headers=user, json={"level": 1.5}).status_code == 422
        other = register(client, f"bat-other-{datetime.now().timestamp()}@example.com")
        assert client.post(f"/api/journeys/{j['id']}/battery", headers=other, json={"level": 0.1}).status_code == 404

    def test_ended_journey_does_not_alert(self, client, user, fake_sms):
        j = start_journey(client, user)
        client.post(f"/api/journeys/{j['id']}/end", headers=user)
        r = client.post(f"/api/journeys/{j['id']}/battery", headers=user, json={"level": 0.1}).json()
        assert r["alerted"] is False and r["reason"] == "journey_not_active"


class TestSosTriggers:
    def test_shake_trigger_is_recorded_and_named(self, client, user, fake_sms):
        add_contact(client, user)
        r = client.post("/api/emergency/sos", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1], "trigger": "shake"}).json()
        assert r["trigger"] == "shake" and "phone-shake SOS" in fake_sms[-1][1]

    def test_button_after_silent_sos_is_not_swallowed(self, client, user, fake_sms):
        add_contact(client, user)
        s1 = client.post("/api/emergency/sos", headers=user, json={"silent": True}).json()
        s2 = client.post("/api/emergency/sos", headers=user, json={"lat": MAJESTIC[0], "lon": MAJESTIC[1]}).json()
        assert s2["event_id"] != s1["event_id"] and not s2.get("duplicate") and len(fake_sms) == 2

    def test_unknown_trigger_rejected(self, client, user):
        assert client.post("/api/emergency/sos", headers=user, json={"trigger": "silent-hack"}).status_code == 422

    def test_offline_replay_note_and_original_fix_time(self, client, user, fake_sms):
        add_contact(client, user)
        fix = (datetime.now(UTC) - timedelta(minutes=4)).isoformat()
        r = client.post("/api/emergency/sos", headers=user, json={
            "lat": MAJESTIC[0], "lon": MAJESTIC[1], "recorded_at": fix,
            "note": "SOS pressed at 14:10 while offline - sent after reconnecting."}).json()
        assert "while offline" in fake_sms[-1][1]
        assert r["location"]["at"].startswith(fix[:16])          # contacts see when the position was actually taken


def _top(q):
    intent, conf = classify(q)
    return [d["title"] for d in kb().search(q, expansion=INTENT_QUERY.get(intent, "") if conf >= 0.3 else "")]


class TestRetrievalQuality:
    # Fresh queries written after tuning was frozen (also in AUDIT_REPORT.md). Thresholds guard against regressions.
    HOLDOUT = [
        ("there is a man who has been on every bus I took today", "If you think someone is following you"),
        ("my cab driver keeps asking personal questions and took a turn into an empty road", "Driver taking a wrong route"),
        ("my brother slaps me whenever he is angry", "Domestic violence support"),
        ("an unknown number keeps sending me obscene videos", "Online threats and cyber stalking"),
        ("a stranger rubbed against me in the crowded train", "Responding to harassment or eve-teasing"),
        ("my leg is badly cut after I fell running away", "If you are injured"),
        ("heading to a pub with colleagues", "Parties and nights out"),
        ("the owner of my paying guest has a spare key", "Safety at a PG, hostel or new accommodation"),
        ("how do I let my dad follow my trip on a map", "Follow-Me journey sharing"),
        ("I want an automatic alert if I don't reach home in 30 minutes", "How smart check-ins work"),
        ("is the women's compartment safer at night", "Buses and metro"),
        ("my heart is racing and I don't know what to do", "Feeling unsafe right now"),
        ("what is 1091", "Emergency helplines in India"),
        ("can I report at a police station far from where it happened", "Reporting to the police and Zero FIR"),
        ("going trekking alone next month", "Travelling alone"),
        ("i need to hide somewhere now", "Finding a safe place nearby"),
        ("what makes an area critical on the map", "What the risk levels mean"),
        ("can I trigger sos by typing a normal sentence", "Discreet emergency safe phrase"),
        ("my office cab drops me last every night", "Taking a cab or auto safely"),
        ("street lights are off on my road home", "Walking at night"),
    ]

    def test_holdout_top3_recall(self):
        hits = sum(exp in _top(q)[:3] for q, exp in self.HOLDOUT)
        assert hits >= 16, f"top-3 recall {hits}/20"

    def test_hinglish_and_colloquial(self):
        assert _top("koi mera peecha kar raha hai")[0] == "If you think someone is following you"
        assert _top("my uber driver is going a different way")[0] == "Driver taking a wrong route"
        assert _top("I am frightened")[0] == "Feeling unsafe right now"

    def test_typo_tolerance(self):
        assert "If you think someone is following you" in _top("somone is folowing me")[:2]

    def test_new_intents(self, client, user):
        r = client.post("/api/assistant/chat", headers=user, json={"message": "my husband beats me every night"}).json()
        assert r["intent"] == "domestic" and "181" in r["reply"] and r["sources"][0]["title"] == "Domestic violence support"
        r = client.post("/api/assistant/chat", headers=user, json={"message": "someone is blackmailing me with my photos on instagram"}).json()
        assert r["intent"] == "cyber" and "1930" in r["reply"]

    def test_low_confidence_asks_instead_of_guessing(self, client, user):
        r = client.post("/api/assistant/chat", headers=user, json={"message": "purple elephant quantum soup"}).json()
        assert r["actions"] == ["clarify"] and len(r["suggestions"]) >= 1 and "112" in r["reply"]

    def test_danger_words_never_downgraded_to_clarify(self, client, user):
        r = client.post("/api/assistant/chat", headers=user, json={"message": "help me"}).json()
        assert r["intent"] == "emergency" and r["actions"] != ["clarify"]
