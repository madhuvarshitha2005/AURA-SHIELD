from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app import risk_engine as risk_engine_module
from app.geo_features import haversine_km
from app.risk_engine import RiskEngine, engine as get_engine


def incidents(rows):
    defaults = {
        "incident_id": "id", "incident_category": "Theft", "severity": 2,
        "incident_date": "2026-01-01", "incident_time": "12:00",
        "time_of_day": "afternoon", "day_of_week": "Monday", "location": "fixture",
        "verification_status": "verified", "source": "fixture", "year": 2026,
    }
    return pd.DataFrame([{**defaults, **row} for row in rows])


def old_summary(engine, lat, lon, radius_km):
    d = haversine_km(lat, lon, engine.incidents.latitude.to_numpy(), engine.incidents.longitude.to_numpy())
    near = engine.incidents[d <= radius_km]
    verified = near[near.verification_status == "verified"]
    return {
        "kind": "Historical recorded incidents", "radius_km": radius_km,
        "total": int(len(near)), "verified": int(len(verified)),
        "unverified": int(len(near) - len(verified)),
        "by_category": verified.incident_category.value_counts().head(5).to_dict(),
        "by_time_of_day": verified.time_of_day.value_counts().to_dict(),
        "most_recent": near.incident_date.max() if len(near) else None,
        "data_source": engine.data_source, "insufficient": bool(len(near) < 3),
    }


@pytest.mark.parametrize(
    "center,points",
    [
        ((0.0, 0.0), [(0.0, 0.0), (0.00449, 0.0), (0.00451, 0.0), (-0.00449, 0.0)]),
        ((89.999, 40.0), [(89.999, 40.0), (89.995, -120.0), (89.98, 40.0)]),
        ((0.0, 179.999), [(0.0, -179.999), (0.0, 179.999), (0.0, 179.98)]),
        ((-89.999, -179.99), [(-89.999, 179.99), (-89.995, 0.0)]),
    ],
)
def test_historical_summary_matches_full_scan_at_boundaries(center, points):
    rows = [
        {"incident_id": str(i), "latitude": lat, "longitude": lon,
         "incident_category": "Theft" if i % 2 == 0 else "Assault",
         "verification_status": "verified" if i % 2 == 0 else "unverified",
         "incident_date": f"2026-01-{i + 1:02d}"}
        for i, (lat, lon) in enumerate(points)
    ]
    engine = RiskEngine.__new__(RiskEngine)
    engine.incidents = incidents(rows)
    engine.data_source = "fixture"
    assert engine.historical_summary(*center, radius_km=0.5) == old_summary(engine, *center, 0.5)


def test_historical_summary_empty_and_bounding_box_reduces_exact_distance_work(monkeypatch):
    rows = [{"latitude": 0.0, "longitude": 0.0, "incident_id": "near"}]
    rows += [{"latitude": 20 + i / 100, "longitude": 20, "incident_id": str(i)} for i in range(100)]
    engine = RiskEngine.__new__(RiskEngine)
    engine.incidents = incidents(rows)
    engine.data_source = "fixture"
    original = risk_engine_module.haversine_km
    scanned = []

    def recording_distance(lat, lon, lats, lons):
        scanned.append(len(lats))
        return original(lat, lon, lats, lons)

    monkeypatch.setattr(risk_engine_module, "haversine_km", recording_distance)
    expected = old_summary(engine, 0, 0, 0.5)
    scanned.clear()
    assert engine.historical_summary(0, 0, 0.5) == expected
    assert scanned == [1]
    assert engine.historical_summary(45, 45, 0.5)["total"] == 0


def old_nearby(engine, lat, lon, kind=None, limit=5, radius_km=5.0):
    d = haversine_km(lat, lon, engine.res_arr[:, 0], engine.res_arr[:, 1])
    order = np.argsort(d)
    out, seen = [], set()
    for j in order:
        if d[j] > radius_km:
            break
        resource = engine.resources[j]
        if kind and resource["type"] != kind:
            continue
        key = (resource["type"], resource["name"].strip().lower())
        if key in seen and not resource["name"].startswith("Unnamed"):
            continue
        seen.add(key)
        out.append({**resource, "distance_km": round(float(d[j]), 2)})
        if len(out) >= limit:
            break
    return out


def test_nearby_matches_legacy_order_ties_dedup_and_radius_edges():
    coords = [(0, 0), (0, 0), (0.00449, 0), (0.00451, 0), (0, 0.002)]
    resources = [
        {"type": "police", "name": name, "lat": lat, "lon": lon}
        for name, (lat, lon) in zip(("Equal A", "Equal B", "Inside", "Outside", "Equal A"), coords)
    ]
    engine = RiskEngine.__new__(RiskEngine)
    engine.resources = resources
    engine.res_arr = np.array([(r["lat"], r["lon"]) for r in resources])
    assert engine.nearby(0, 0, "police", 10, 0.5) == old_nearby(engine, 0, 0, "police", 10, 0.5)
    assert engine.nearby(0, 0, "police", 10, 0.5) == [
        {**resources[0], "distance_km": 0.0},
        {**resources[1], "distance_km": 0.0},
        {**resources[2], "distance_km": 0.5},
    ]


def test_nearby_empty_and_equal_distance_results_match_legacy():
    engine = RiskEngine.__new__(RiskEngine)
    engine.resources = []
    engine.res_arr = np.empty((0, 2))
    assert engine.nearby(0, 0) == old_nearby(engine, 0, 0)
    engine.resources = [
        {"type": "hospital", "name": "East", "lat": 0, "lon": 0.01},
        {"type": "hospital", "name": "West", "lat": 0, "lon": -0.01},
    ]
    engine.res_arr = np.array([(r["lat"], r["lon"]) for r in engine.resources])
    assert engine.nearby(0, 0, "hospital", 5, 2) == old_nearby(engine, 0, 0, "hospital", 5, 2)


def test_prediction_and_shap_fields_match_legacy_hotpaths(monkeypatch):
    multi = get_engine()
    engine = multi.primary
    lat, lon = 12.9716, 77.5946
    monkeypatch.setattr(engine, "historical_summary", lambda a, b, radius_km=0.5: old_summary(engine, a, b, radius_km))
    monkeypatch.setattr(engine, "nearby", lambda a, b, kind=None, limit=5, radius_km=5.0:
                        old_nearby(engine, a, b, kind, limit, radius_km))
    legacy = engine.point_risk(lat, lon, None, "evening", "weekday")
    monkeypatch.undo()
    optimized = engine.point_risk(lat, lon, None, "evening", "weekday")
    for field in ("prediction", "explanation", "historical", "nearby", "coverage", "by_time_of_day", "by_day_type"):
        assert optimized[field] == legacy[field]
