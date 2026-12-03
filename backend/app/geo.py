"""
Area names for coordinates (reverse geocoding) - "Kukatpally, Hyderabad" instead of bare numbers.

Provider order: MapTiler Geocoding (when MAPTILER_API_KEY is set) -> Photon (OpenStreetMap, no key).
Results are cached in SQLite (key = coordinates rounded to ~11 m, 30-day TTL) so the dashboard, journey and
the SOS message to contacts get the name instantly, and a recent name still works when the provider is down.
Nothing is ever guessed: if no provider answers, the API says "unavailable" and messages carry only the link.
"""
from __future__ import annotations

import json
import os
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from .db import get_db, row
from .security import current_user

router = APIRouter(prefix="/api/geo", tags=["geo"])

TTL_DAYS = 30
NEAR_DEG = 0.0015          # ~150 m: an area name cached this close is reused for alerts
_RATE: dict[int, deque] = defaultdict(deque)
RATE_LIMIT = 40            # lookups per user per minute (cache hits are free)

AREA_TYPES = ("neighbourhood", "place", "locality", "municipal_district", "joint_submunicipality")
CITY_TYPES = ("municipality", "joint_municipality", "county", "subregion")


def _key(lat, lon):
    return f"{round(lat, 4):.4f},{round(lon, 4):.4f}"


def _types(f) -> list[str]:
    t = f.get("place_type") or []
    if not t and f.get("id"):
        t = [str(f["id"]).split(".")[0]]
    return list(t)


def parse_maptiler(j: dict) -> dict | None:
    """MapTiler reverse result -> components. The first feature is the most specific; `context` holds the parents."""
    feats = j.get("features") or []
    if not feats:
        return None
    f = feats[0]
    parts = {}
    for item in [f] + list(f.get("context") or []):
        for t in _types(item):
            parts.setdefault(t, item.get("text"))
    road = parts.get("road") or parts.get("address")
    if road and parts.get("address") and f.get("address"):
        road = f"{f.get('address')} {road}"
    area = next((parts[t] for t in AREA_TYPES if parts.get(t)), None)
    city = next((parts[t] for t in CITY_TYPES if parts.get(t)), None)
    return _finish(road=road, area=area, city=city, state=parts.get("region"), country=parts.get("country"),
                   postcode=parts.get("postal_code"), source="MapTiler Geocoding (OpenStreetMap data)")


def parse_photon(j: dict) -> dict | None:
    feats = j.get("features") or []
    if not feats:
        return None
    p = feats[0].get("properties") or {}
    road = p.get("street") or (p.get("name") if p.get("osm_key") == "highway" else None)
    area = p.get("district") or p.get("locality") or (p.get("name") if p.get("type") in ("district", "locality") else None)
    return _finish(road=road, area=area, city=p.get("city") or p.get("county"), state=p.get("state"),
                   country=p.get("country"), postcode=p.get("postcode"), source="Photon (OpenStreetMap data)")


def _finish(**c) -> dict | None:
    if c["area"] and c["city"] and c["area"].strip().lower() == c["city"].strip().lower():
        c["area"] = None
    label = ", ".join(x for x in (c["area"], c["city"]) if x) or c["state"] or c["country"]
    if not label:
        return None
    detail = ", ".join(x for x in (c["road"], c["area"], c["city"], c["state"]) if x)
    return {**c, "label": label, "detail": detail or label}


def _fetch(lat: float, lon: float, timeout: float) -> dict | None:
    if os.getenv("AURA_REVERSE_GEOCODING", "1") == "0":
        raise RuntimeError("reverse geocoding disabled (AURA_REVERSE_GEOCODING=0)")
    key = os.getenv("MAPTILER_API_KEY")
    errors = []
    if key:
        try:
            r = httpx.get(f"https://api.maptiler.com/geocoding/{lon:.6f},{lat:.6f}.json",
                          params={"key": key, "language": "en"}, timeout=timeout,
                          headers={"Referer": os.getenv("AURA_PUBLIC_URL", "http://localhost:8000") + "/"})
            r.raise_for_status()
            out = parse_maptiler(r.json())
            if out:
                return out
        except Exception as e:  # noqa: BLE001
            errors.append(f"MapTiler: {e}")
    try:
        r = httpx.get(os.getenv("AURA_REVERSE_GEOCODER_URL", "https://photon.komoot.io/reverse"),
                      params={"lat": lat, "lon": lon, "lang": "en"}, timeout=timeout,
                      headers={"User-Agent": "aura-shield/1.0"})
        r.raise_for_status()
        return parse_photon(r.json())
    except Exception as e:  # noqa: BLE001
        errors.append(f"Photon: {e}")
    raise RuntimeError("; ".join(errors))


def cached(con, lat: float, lon: float, near: bool = False) -> dict | None:
    since = (datetime.now(timezone.utc) - timedelta(days=TTL_DAYS)).isoformat()
    if near:
        r = row(con.execute(
            "SELECT data FROM geocode_cache WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? AND created_at>=?"
            " ORDER BY (lat-?)*(lat-?)+(lon-?)*(lon-?) LIMIT 1",
            (lat - NEAR_DEG, lat + NEAR_DEG, lon - NEAR_DEG, lon + NEAR_DEG, since, lat, lat, lon, lon)).fetchone())
    else:
        r = row(con.execute("SELECT data FROM geocode_cache WHERE key=? AND created_at>=?", (_key(lat, lon), since)).fetchone())
    return json.loads(r["data"]) if r else None


def _with_con(con, fn):
    if con is not None:                    # reuse the caller's transaction (avoids "database is locked")
        return fn(con)
    with get_db() as c:
        return fn(c)


def reverse(lat: float, lon: float, timeout: float = 5.0, con=None) -> dict:
    """{"status": "ok", label, detail, area, city, ...} or {"status": "unavailable", "reason": ...}."""
    hit = _with_con(con, lambda c: cached(c, lat, lon))
    if hit:
        return {"status": "ok", **hit, "cached": True}
    try:
        out = _fetch(lat, lon, timeout)
    except RuntimeError as e:
        near = _with_con(con, lambda c: cached(c, lat, lon, near=True))
        if near:
            return {"status": "ok", **near, "cached": True, "approximate": True}
        return {"status": "unavailable", "reason": f"area name service unreachable ({str(e)[:160]})"}
    if not out:
        return {"status": "unavailable", "reason": "no named area at this point"}
    _with_con(con, lambda c: c.execute(
        "INSERT OR REPLACE INTO geocode_cache (key, lat, lon, data, created_at) VALUES (?,?,?,?,?)",
        (_key(lat, lon), lat, lon, json.dumps(out), datetime.now(timezone.utc).isoformat(timespec="seconds"))))
    return {"status": "ok", **out, "cached": False}


def area_label(lat, lon, live_timeout: float | None = None, con=None) -> str | None:
    """Area name for alert messages: a cached name within ~150 m, else (optionally) a quick live lookup."""
    if lat is None or lon is None:
        return None
    try:
        hit = _with_con(con, lambda c: cached(c, lat, lon) or cached(c, lat, lon, near=True))
        if hit:
            return hit["label"]
        if live_timeout:
            r = reverse(lat, lon, timeout=live_timeout, con=con)
            return r.get("label") if r["status"] == "ok" else None
    except Exception as e:  # noqa: BLE001 - an area name must never break an alert
        print("area_label failed:", repr(e))
        return None
    return None


@router.get("/reverse")
def reverse_api(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), user=Depends(current_user)):
    with get_db() as con:
        hit = cached(con, lat, lon)
    if hit:
        return {"status": "ok", **hit, "cached": True}
    q, now = _RATE[user["id"]], time.time()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        raise HTTPException(429, "Too many area-name lookups - try again in a minute")
    q.append(now)
    return reverse(lat, lon)
