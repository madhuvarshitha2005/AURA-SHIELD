"""Failure-mode tests for the Overpass retrieval/cache boundary."""
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ml import fetch_resources as fr  # noqa: E402


def elements():
    out = []
    for i in range(6):
        out.append({"type": "node", "id": 100 + i, "lat": 17.35 + i / 1000, "lon": 78.35 + i / 1000,
                    "tags": {"amenity": "police", "name": f"Police {i}"}})
    for i, amenity in enumerate(("hospital", "clinic", "doctors")):
        out.append({"type": "node", "id": 200 + i, "lat": 17.40 + i / 1000, "lon": 78.40 + i / 1000,
                    "tags": {"amenity": amenity, "name": f"Medical {i}"}})
    return out


class Response:
    status_code = 200
    request = httpx.Request("POST", "http://test")

    def __init__(self, values):
        self.values = values

    def raise_for_status(self):
        return None

    def json(self):
        return {"elements": self.values}


class StatusResponse(Response):
    def __init__(self, status, values=None):
        super().__init__(values or [])
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=self.request, response=self)


@pytest.fixture()
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(fr, "ROOT", tmp_path)
    monkeypatch.setattr(fr, "DEFAULT_ENDPOINTS", [])
    monkeypatch.setenv("AURA_OVERPASS_URLS", "http://primary,http://fallback")
    monkeypatch.setenv("AURA_OVERPASS_RETRIES", "1")
    monkeypatch.setenv("AURA_OVERPASS_BACKOFF_S", "0.01")
    monkeypatch.setenv("AURA_OVERPASS_TILE_DEG", "0.2")
    monkeypatch.setenv("AURA_RESOURCE_CACHE_TTL_S", "1")
    return tmp_path


def test_parse_deduplicates_osm_ids_and_maps_medical_amenities():
    parsed = fr.parse(elements() + [elements()[0]])
    assert len(parsed) == 9
    assert sum(x["type"] == "police" for x in parsed) == 6
    assert sum(x["type"] == "hospital" for x in parsed) == 3
    assert {x["facility_type"] for x in parsed if x["type"] == "hospital"} == {"hospital", "clinic", "doctors"}


def test_tiles_and_fallback_endpoint(monkeypatch, isolated):
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        if url == "http://primary":
            raise httpx.ReadTimeout("primary timed out", request=httpx.Request("POST", url))
        return Response(elements())

    monkeypatch.setattr(fr.httpx, "post", post)
    fr.main("hyderabad")
    out = json.loads((isolated / "backend/data/cities/hyderabad/resources.json").read_text())
    assert out["meta"]["retrieval_status"] == "success"
    assert out["meta"]["tiles_requested"] > 1
    assert all(x == "http://primary" or x == "http://fallback" for x in calls)


def test_retryable_http_status_is_retried(monkeypatch, isolated):
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        if len(calls) <= 2:
            return StatusResponse(503)
        return Response(elements())

    monkeypatch.setattr(fr.httpx, "post", post)
    fr.main("hyderabad")
    assert calls[:2] == ["http://primary", "http://primary"]


def test_partial_tile_retrieval_is_marked_without_fabricating_failed_tile(monkeypatch, isolated):
    calls = []
    monkeypatch.setattr(fr, "endpoints", lambda: ["http://only"])

    def post(url, **kwargs):
        calls.append(url)
        if len(calls) <= 2:
            raise httpx.ReadTimeout("one tile timed out", request=httpx.Request("POST", url))
        return Response(elements())

    monkeypatch.setattr(fr.httpx, "post", post)
    fr.main("hyderabad")
    out = json.loads((isolated / "backend/data/cities/hyderabad/resources.json").read_text())
    assert out["meta"]["retrieval_status"] == "partial"
    assert out["meta"]["tiles_succeeded"] < out["meta"]["tiles_requested"]


def test_empty_response_keeps_valid_cache(monkeypatch, isolated):
    monkeypatch.setattr(fr.httpx, "post", lambda *a, **k: Response(elements()))
    fr.main("hyderabad")
    path = isolated / "backend/data/cities/hyderabad/resources.json"
    original = json.loads(path.read_text())
    monkeypatch.setenv("AURA_RESOURCE_REFRESH_S", "1")
    monkeypatch.setenv("AURA_RESOURCE_REFRESH", "1")
    monkeypatch.setattr(fr.httpx, "post", lambda *a, **k: Response([]))
    fr.main("hyderabad")
    stale = json.loads(path.read_text())
    assert len(stale["resources"]) == len(original["resources"])
    assert stale["meta"]["retrieval_status"] == "stale_cache"
    assert stale["meta"]["last_error"]


def test_all_endpoints_down_without_cache_is_honest(monkeypatch, isolated):
    monkeypatch.setattr(fr.httpx, "post", lambda url, **k: (_ for _ in ()).throw(httpx.ConnectError("offline", request=httpx.Request("POST", url))))
    with pytest.raises(RuntimeError, match="no valid OpenStreetMap cache"):
        fr.main("hyderabad")


def test_expired_cache_is_used_when_refresh_fails(monkeypatch, isolated):
    monkeypatch.setattr(fr.httpx, "post", lambda *a, **k: Response(elements()))
    fr.main("hyderabad")
    path = isolated / "backend/data/cities/hyderabad/resources.json"
    cached = json.loads(path.read_text())
    cached["meta"]["retrieved_at"] = "2020-01-01T00:00:00+00:00"
    path.write_text(json.dumps(cached))
    monkeypatch.setenv("AURA_RESOURCE_REFRESH", "1")
    monkeypatch.setattr(fr.httpx, "post", lambda url, **k: (_ for _ in ()).throw(httpx.ConnectError("offline", request=httpx.Request("POST", url))))
    fr.main("hyderabad")
    assert json.loads(path.read_text())["meta"]["retrieval_status"] == "stale_cache"
