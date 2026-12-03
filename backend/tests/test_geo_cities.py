"""
Area names (reverse geocoding) and multi-city risk coverage (Bengaluru + Hyderabad).
Provider responses are mocked - no network. The full Hyderabad build is tested end-to-end in an isolated copy
of the project against a local mock Overpass server (set AURA_SLOW_TESTS=1; ~2 min).
"""
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from test_api import MAJESTIC, add_contact, client, fake_sms, register, start_journey, user  # noqa: F401

from app import geo
from app.db import get_db
from app.geo_features import CITIES, city_for

KUKATPALLY = (17.4930, 78.3980)

# Shape of a MapTiler reverse-geocoding answer (most specific feature first, parents in `context`)
MAPTILER_KPHB = {"type": "FeatureCollection", "features": [{
    "id": "road.123", "text": "KPHB Main Road", "place_type": ["road"], "place_name": "KPHB Main Road, Kukatpally, Hyderabad, Telangana, India",
    "center": [78.398, 17.493],
    "context": [
        {"id": "neighbourhood.1", "text": "KPHB Colony", "place_type": ["neighbourhood"]},
        {"id": "locality.2", "text": "Kukatpally", "place_type": ["locality"]},
        {"id": "municipality.3", "text": "Hyderabad", "place_type": ["municipality"]},
        {"id": "postal_code.4", "text": "500072"},
        {"id": "region.5", "text": "Telangana", "place_type": ["region"]},
        {"id": "country.6", "text": "India", "place_type": ["country"]},
    ]}]}
PHOTON_KPHB = {"features": [{"properties": {"street": "KPHB Main Road", "district": "Kukatpally", "city": "Hyderabad",
                                            "state": "Telangana", "country": "India", "postcode": "500072"}}]}


class FakeResp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._d


@pytest.fixture()
def geocoder(monkeypatch):
    """Enable reverse geocoding with a mocked provider; returns the list of requested URLs."""
    calls = []
    monkeypatch.setenv("AURA_REVERSE_GEOCODING", "1")
    monkeypatch.setenv("MAPTILER_API_KEY", "test-key")

    def fake_get(url, params=None, **kw):
        calls.append(url)
        return FakeResp(MAPTILER_KPHB) if "maptiler" in url else FakeResp(PHOTON_KPHB)
    monkeypatch.setattr(geo.httpx, "get", fake_get)
    with get_db() as con:
        con.execute("DELETE FROM geocode_cache")
    return calls


class TestParsing:
    def test_maptiler_components(self):
        p = geo.parse_maptiler(MAPTILER_KPHB)
        assert p["label"] == "KPHB Colony, Hyderabad" and p["road"] == "KPHB Main Road"
        assert p["city"] == "Hyderabad" and p["state"] == "Telangana" and p["postcode"] == "500072"
        assert p["detail"] == "KPHB Main Road, KPHB Colony, Hyderabad, Telangana"

    def test_maptiler_without_neighbourhood_uses_locality(self):
        d = json.loads(json.dumps(MAPTILER_KPHB))
        d["features"][0]["context"] = [c for c in d["features"][0]["context"] if c["text"] != "KPHB Colony"]
        assert geo.parse_maptiler(d)["label"] == "Kukatpally, Hyderabad"

    def test_photon_components(self):
        assert geo.parse_photon(PHOTON_KPHB)["label"] == "Kukatpally, Hyderabad"

    def test_empty_results_are_not_invented(self):
        assert geo.parse_maptiler({"features": []}) is None and geo.parse_photon({"features": []}) is None


class TestReverseApi:
    def test_lookup_then_cache(self, client, user, geocoder):
        r = client.get("/api/geo/reverse", headers=user, params={"lat": KUKATPALLY[0], "lon": KUKATPALLY[1]}).json()
        assert r["status"] == "ok" and r["label"] == "KPHB Colony, Hyderabad" and r["cached"] is False
        assert "api.maptiler.com/geocoding/78.398000,17.493000.json" in geocoder[0]
        r2 = client.get("/api/geo/reverse", headers=user, params={"lat": KUKATPALLY[0] + 0.00002, "lon": KUKATPALLY[1]}).json()
        assert r2["cached"] is True and len(geocoder) == 1                     # same ~11 m cell: no second call

    def test_maptiler_down_falls_back_to_photon(self, client, user, geocoder, monkeypatch):
        def get(url, params=None, **kw):
            geocoder.append(url)
            return FakeResp({}, 403) if "maptiler" in url else FakeResp(PHOTON_KPHB)
        monkeypatch.setattr(geo.httpx, "get", get)
        r = client.get("/api/geo/reverse", headers=user, params={"lat": 17.40, "lon": 78.47}).json()
        assert r["label"] == "Kukatpally, Hyderabad" and "Photon" in r["source"]

    def test_all_providers_down_is_honest(self, client, user, geocoder, monkeypatch):
        monkeypatch.setattr(geo.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("offline")))
        r = client.get("/api/geo/reverse", headers=user, params={"lat": 17.30, "lon": 78.30}).json()
        assert r["status"] == "unavailable" and "label" not in r

    def test_recent_name_nearby_reused_when_offline(self, client, user, geocoder, monkeypatch):
        client.get("/api/geo/reverse", headers=user, params={"lat": KUKATPALLY[0], "lon": KUKATPALLY[1]})
        monkeypatch.setattr(geo.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("offline")))
        r = client.get("/api/geo/reverse", headers=user, params={"lat": KUKATPALLY[0] + 0.0006, "lon": KUKATPALLY[1]}).json()
        assert r["status"] == "ok" and r["approximate"] is True and r["label"] == "KPHB Colony, Hyderabad"

    def test_requires_login_and_validates(self, client, user):
        assert client.get("/api/geo/reverse", params={"lat": 17.4, "lon": 78.4}).status_code in (401, 403)
        assert client.get("/api/geo/reverse", headers=user, params={"lat": 95, "lon": 78.4}).status_code == 422


class TestAreaInAlerts:
    def test_sos_message_names_the_area(self, client, user, fake_sms, geocoder):
        add_contact(client, user)
        client.post("/api/emergency/sos", headers=user, json={"lat": KUKATPALLY[0], "lon": KUKATPALLY[1], "accuracy_m": 20})
        assert "near KPHB Colony, Hyderabad" in fake_sms[-1][1] and "openstreetmap.org/?mlat=" in fake_sms[-1][1]

    def test_sos_without_area_still_sends_link(self, client, user, fake_sms, monkeypatch):
        monkeypatch.setenv("AURA_REVERSE_GEOCODING", "0")
        add_contact(client, user)
        client.post("/api/emergency/sos", headers=user, json={"lat": 17.31, "lon": 78.33})
        assert " near " not in fake_sms[-1][1] and "openstreetmap.org" in fake_sms[-1][1]

    def test_share_view_shows_area(self, client, user, geocoder):
        client.get("/api/geo/reverse", headers=user, params={"lat": KUKATPALLY[0], "lon": KUKATPALLY[1]})
        j = start_journey(client, user)
        client.post(f"/api/journeys/{j['id']}/location", headers=user, json={"lat": KUKATPALLY[0], "lon": KUKATPALLY[1], "accuracy_m": 10})
        tok = j["share_url"].rstrip("/").split("/")[-1]
        assert client.get(f"/api/share/{tok}").json()["area"] == "KPHB Colony, Hyderabad"


class TestCities:
    def test_city_lookup(self):
        assert city_for(*KUKATPALLY).key == "hyderabad"
        assert city_for(*MAJESTIC).key == "bengaluru"
        assert city_for(19.07, 72.87) is None                       # Mumbai: not covered
        assert set(CITIES) >= {"bengaluru", "hyderabad"}

    def test_hyderabad_point_routes_to_hyderabad(self, client, user):
        r = client.get("/api/risk/current-location", headers=user, params={"lat": KUKATPALLY[0], "lon": KUKATPALLY[1], "accuracy_m": 30}).json()
        assert r.get("city") == "Hyderabad" or r.get("prediction", {}).get("city") == "Hyderabad" or "Hyderabad" in json.dumps(r)
        assert "outside the area covered by the dataset (Bengaluru)" not in json.dumps(r)
        if r["status"] != "ok":                                     # data not built in this test DB
            assert r["status"] in ("city_preparing", "insufficient_data") and "No prediction is made" in r["message"]

    def test_cities_endpoint(self, client, user):
        cs = {c["key"]: c for c in client.get("/api/risk/cities", headers=user).json()["cities"]}
        assert cs["bengaluru"]["status"] == "ready" and "hyderabad" in cs

    def test_outside_all_cities(self, client, user):
        r = client.get("/api/risk/current-location", headers=user, params={"lat": 19.07, "lon": 72.87, "accuracy_m": 30}).json()
        assert r["status"] == "insufficient_data" and "Bengaluru and Hyderabad" in r["message"]


# ---------------------------------------------------------------- full Hyderabad build (slow, isolated)
@pytest.mark.skipif(os.getenv("AURA_SLOW_TESTS") != "1", reason="set AURA_SLOW_TESTS=1 (builds + trains a city, ~2 min)")
def test_hyderabad_pipeline_end_to_end(tmp_path):
    import random
    rnd = random.Random(7)
    els = [{"type": "node", "id": 900000 + i, "lat": rnd.uniform(17.30, 17.56), "lon": rnd.uniform(78.30, 78.60),
            "tags": {"amenity": ["police", "hospital", "fire_station"][i % 3], "name": f"MOCK {i}"}} for i in range(60)]

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            b = json.dumps({"elements": els}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    root = Path(__file__).resolve().parents[2]
    work = tmp_path / "proj"
    shutil.copytree(root / "backend", work / "backend", ignore=shutil.ignore_patterns("static", "*.db*", "__pycache__", "cities"))
    shutil.copytree(root / "ml", work / "ml", ignore=shutil.ignore_patterns("__pycache__"))
    env = {**os.environ, "AURA_OVERPASS_URL": f"http://127.0.0.1:{srv.server_port}/api/interpreter",
           "NO_PROXY": "127.0.0.1,localhost", "AURA_DB": str(work / "t.db")}
    for script in ("fetch_resources", "generate_data", "train"):
        p = subprocess.run([sys.executable, f"ml/{script}.py", "--city", "hyderabad"], cwd=work, env=env,
                           capture_output=True, text=True, timeout=900)
        assert p.returncode == 0, p.stderr[-800:]
    check = ("from app.risk_engine import engine; e = engine(); r = e.point_risk(17.493, 78.398); "
             "h = e.heatmap('night', 'weekday', 'hyderabad'); import json; "
             "print(json.dumps([r['status'], r['prediction']['level'], h['city'], sum(h['counts'].values())]))")
    p = subprocess.run([sys.executable, "-c", check], cwd=work / "backend", env={**env, "AURA_AUTO_BUILD_CITIES": "0"},
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-800:]
    status, level, city, cells = json.loads(p.stdout.strip().splitlines()[-1])
    assert status == "ok" and level in ("Low", "Moderate", "High", "Critical") and city == "Hyderabad" and cells > 1000
    srv.shutdown()
