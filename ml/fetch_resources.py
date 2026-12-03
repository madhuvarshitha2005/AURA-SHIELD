"""Resilient retrieval of real OpenStreetMap safety resources via Overpass."""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.geo_features import CITIES, city_paths  # noqa: E402

USER_AGENT = "aura-shield-safety-data/2.1 (OpenStreetMap contributors)"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
DEFAULT_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
FACILITY_AMENITIES = ("police", "hospital", "clinic", "doctors", "fire_station")
logger = logging.getLogger("aura.resources")


def _float_env(name: str, default: float) -> float:
    try:
        return max(0.1, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def endpoints() -> list[str]:
    configured = os.getenv("AURA_OVERPASS_URLS", "")
    values = [x.strip() for x in configured.split(",") if x.strip()]
    single = os.getenv("AURA_OVERPASS_URL", "").strip()
    if single:
        values.insert(0, single)
    return list(dict.fromkeys(values + DEFAULT_ENDPOINTS))


def query_for(bbox):
    s, w, n, e = bbox
    amenities = "|".join(FACILITY_AMENITIES)
    return f"""
[out:json][timeout:45];
(
  nwr["amenity"~"^{amenities}$"]({s},{w},{n},{e});
);
out center tags;
"""


def _tiles(bbox):
    south, west, north, east = bbox
    step = _float_env("AURA_OVERPASS_TILE_DEG", 0.15)
    lat = south
    while lat < north:
        lon = west
        tile_n = min(lat + step, north)
        while lon < east:
            yield (lat, lon, tile_n, min(lon + step, east))
            lon += step
        lat += step


def _timeout() -> httpx.Timeout:
    return httpx.Timeout(
        connect=_float_env("AURA_OVERPASS_CONNECT_TIMEOUT_S", 10),
        read=_float_env("AURA_OVERPASS_READ_TIMEOUT_S", 45),
        write=_float_env("AURA_OVERPASS_WRITE_TIMEOUT_S", 15),
        pool=_float_env("AURA_OVERPASS_POOL_TIMEOUT_S", 10),
    )


def fetch(query: str, endpoint_list: list[str] | None = None) -> list[dict]:
    """POST one query with bounded exponential retries and endpoint failover."""
    retries = max(0, int(_float_env("AURA_OVERPASS_RETRIES", 2)))
    backoff = _float_env("AURA_OVERPASS_BACKOFF_S", 1.0)
    last_err: Exception | None = None
    for url in endpoint_list or endpoints():
        for attempt in range(retries + 1):
            try:
                response = httpx.post(url, data={"data": query}, timeout=_timeout(), headers={"User-Agent": USER_AGENT})
                if response.status_code in RETRYABLE_STATUS:
                    request = getattr(response, "request", httpx.Request("POST", url))
                    raise httpx.HTTPStatusError(f"Overpass HTTP {response.status_code}", request=request, response=response)
                response.raise_for_status()
                payload = response.json()
                elements = payload.get("elements") if isinstance(payload, dict) else None
                if not isinstance(elements, list):
                    raise RuntimeError("Overpass response did not contain an elements list")
                return elements
            except Exception as exc:  # network/provider failures are expected at this boundary
                last_err = exc
                response_status = getattr(getattr(exc, "response", None), "status_code", None)
                retryable = isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError)) or response_status in RETRYABLE_STATUS
                if attempt < retries and retryable:
                    time.sleep(backoff * (2 ** attempt))
                    continue
                print(f"  {url} failed after {attempt + 1} attempt(s): {exc}", file=sys.stderr)
                logger.warning("overpass_request_failed", extra={"endpoint": url, "attempt": attempt + 1, "error": str(exc)})
                break
    raise RuntimeError(f"all Overpass endpoints failed: {last_err}")


def parse(elements: list[dict]) -> list[dict]:
    """Normalize OSM nodes/ways/relations and deduplicate by OSM element ID."""
    items, seen = [], set()
    for element in elements:
        tags = element.get("tags") or {}
        amenity = tags.get("amenity")
        if amenity not in FACILITY_AMENITIES:
            continue
        lat = element.get("lat") or (element.get("center") or {}).get("lat")
        lon = element.get("lon") or (element.get("center") or {}).get("lon")
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        osm_id = f"osm-{element.get('type', 'unknown')}-{element.get('id')}"
        if osm_id in seen:
            continue
        seen.add(osm_id)
        kind = "hospital" if amenity in {"hospital", "clinic", "doctors"} else amenity
        name = tags.get("name:en") or tags.get("name") or f"Unnamed {kind.replace('_', ' ')}"
        items.append({
            "id": osm_id, "name": name, "type": kind, "amenity": amenity, "facility_type": amenity,
            "lat": round(lat, 6), "lon": round(lon, 6),
            "phone": tags.get("phone") or tags.get("contact:phone"),
            "source": "OpenStreetMap contributors (ODbL) via Overpass API", "verified": True,
        })
    return items


def _usable(items: list[dict]) -> bool:
    return sum(x.get("type") == "police" for x in items) >= 5 and sum(x.get("type") == "hospital" for x in items) >= 1


def _read_bundle(path: Path) -> dict | None:
    try:
        bundle = json.loads(path.read_text(encoding="utf-8"))
        items = bundle.get("resources", [])
        return bundle if isinstance(items, list) and _usable(items) else None
    except (OSError, ValueError, TypeError):
        return None


def _fresh(bundle: dict | None) -> bool:
    if not bundle:
        return False
    try:
        retrieved = datetime.fromisoformat(bundle["meta"]["retrieved_at"])
        return datetime.now(timezone.utc) - retrieved <= timedelta(seconds=_float_env("AURA_RESOURCE_CACHE_TTL_S", 7 * 86400))
    except (KeyError, TypeError, ValueError):
        return False


def _write(path: Path, items: list[dict], meta: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps({"meta": meta, "resources": items}, indent=1), encoding="utf-8")
    tmp.replace(path)


def _retrieve(city) -> tuple[list[dict], dict]:
    elements: list[dict] = []
    errors: list[str] = []
    completed = 0
    tiles = list(_tiles(city.bbox))
    for tile in tiles:
        try:
            elements.extend(fetch(query_for(tile)))
            completed += 1
        except Exception as exc:
            errors.append(str(exc))
            logger.warning("overpass_tile_failed", extra={"bbox": tile, "error": str(exc)})
    items = parse(elements)
    if not _usable(items):
        raise RuntimeError(f"Overpass returned insufficient mapped facilities (police={sum(x['type'] == 'police' for x in items)}, hospitals={sum(x['type'] == 'hospital' for x in items)})")
    return items, {
        "source": "OpenStreetMap contributors (ODbL) via Overpass API",
        "retrieval_status": "success" if completed == len(tiles) else "partial",
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cache_ttl_s": int(_float_env("AURA_RESOURCE_CACHE_TTL_S", 7 * 86400)),
        "city": city.name, "tiles_requested": len(tiles), "tiles_succeeded": completed,
        "coverage_bbox": list(city.bbox), "warnings": errors[:5],
    }


def main(city_key="bengaluru"):
    city = CITIES[city_key]
    out = city_paths(ROOT / "backend", city)[0] / "resources.json"
    cache = out.with_name("resources.cache.json")
    existing = _read_bundle(out)
    cached = _read_bundle(cache) or existing
    if cached and _fresh(cached) and os.getenv("AURA_RESOURCE_REFRESH", "0") != "1":
        if not existing:
            _write(out, cached["resources"], cached["meta"])
        print(f"Using cached OpenStreetMap resources -> {out}")
        return
    try:
        items, meta = _retrieve(city)
        if cached and len(items) < max(10, int(len(cached["resources"]) * 0.75)):
            raise RuntimeError("new Overpass response was incomplete; retained the previous cache")
        _write(cache, items, meta)
        _write(out, items, meta)
        counts = {kind: sum(i["type"] == kind for i in items) for kind in ("police", "hospital", "fire_station")}
        print(f"Wrote {len(items)} resources -> {out}  {counts} ({meta['retrieval_status']})")
    except Exception as exc:
        if cached and _usable(cached["resources"]):
            meta = dict(cached.get("meta") or {})
            meta.update({"retrieval_status": "stale_cache", "last_attempt_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "last_error": str(exc)[:300]})
            _write(out, cached["resources"], meta)
            print(f"Overpass unavailable; using cached OpenStreetMap resources: {exc}", file=sys.stderr)
            logger.warning("overpass_cache_fallback", extra={"city": city.name, "error": str(exc)})
            return
        raise RuntimeError(f"no valid OpenStreetMap cache is available: {exc}") from exc


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="bengaluru", choices=sorted(CITIES))
    main(ap.parse_args().city)
