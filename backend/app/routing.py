"""
Risk-aware route recommendation.

1. Ask OSRM (OpenStreetMap routing, free) for the direct route + alternatives.
2. Add detour candidates by routing through via-points offset to each side of the trip.
3. Sample every route every ~75 m, look up predicted risk for the current time of day.
4. Rank by risk exposure; label "Lowest risk" and "Fastest" (never "safe": predictions are not guarantees).
"""
from __future__ import annotations

import math
from datetime import datetime

import httpx
import numpy as np

from .config import OSRM
from .geo_features import BUCKETS, DAY_TYPES, haversine_km, split_slot
from .risk_engine import LEVEL_COLORS, engine


def _osrm(mode: str, pts: list[tuple[float, float]], alternatives: bool):
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in pts)
    url = f"{OSRM[mode]}/{coords}"
    params = {"overview": "full", "geometries": "geojson",
              "alternatives": "3" if alternatives else "false", "steps": "false"}
    r = httpx.get(url, params=params, timeout=20,
                  headers={"User-Agent": "aura-shield-student-project/1.0"})
    r.raise_for_status()
    data = r.json()
    if data.get("code") != "Ok":
        return []
    return [{"coords": [(lat, lon) for lon, lat in rt["geometry"]["coordinates"]],
             "distance_m": rt["distance"], "duration_s": rt["duration"]} for rt in data["routes"]]


def _straight(o, d, mode):
    n = 40
    coords = [(o[0] + (d[0] - o[0]) * t, o[1] + (d[1] - o[1]) * t) for t in np.linspace(0, 1, n)]
    dist = haversine_km(o[0], o[1], d[0], d[1]) * 1000
    speed = 1.3 if mode == "walk" else 6.5
    return [{"coords": coords, "distance_m": dist, "duration_s": dist / speed, "approximate": True}]


def densify(coords, step_m=75.0):
    out = [coords[0]]
    for (a_lat, a_lon), (b_lat, b_lon) in zip(coords, coords[1:]):
        seg = haversine_km(a_lat, a_lon, b_lat, b_lon) * 1000
        n = max(1, int(seg // step_m))
        for k in range(1, n + 1):
            t = k / n
            out.append((a_lat + (b_lat - a_lat) * t, a_lon + (b_lon - a_lon) * t))
    return out


def score_route(coords, bucket_idx):
    eng = engine()
    pts = densify(coords)
    levels, scores, unknown = [], [], 0
    segments = []                      # contiguous High/Critical stretches
    cur = None
    for lat, lon in pts:
        lv, sc = eng.cell_risk(lat, lon, bucket_idx)
        if lv is None:
            unknown += 1
            lv, sc = "Unknown", None
        else:
            scores.append(sc)
        levels.append(lv)
        if lv in ("High", "Critical"):
            if cur is None:
                cur = {"level": lv, "coords": []}
                segments.append(cur)
            cur["coords"].append([lat, lon])
            if lv == "Critical":
                cur["level"] = "Critical"
        else:
            cur = None
    n = len(pts)
    counts = {lv: levels.count(lv) for lv in ["Low", "Moderate", "High", "Critical", "Unknown"]}
    sc = np.array(scores) if scores else np.array([0.0])
    exposure = float(sc.mean())
    return {
        "risk_exposure": round(exposure, 1),
        "max_score": round(float(sc.max()), 1),
        "share_by_level": {k: round(v / n, 3) for k, v in counts.items()},
        "high_risk_share": round((counts["High"] + counts["Critical"]) / n, 3),
        "high_risk_segments": [s for s in segments if len(s["coords"]) >= 2],
        "insufficient_data_share": round(unknown / n, 3),
        "overall_level": ("Critical" if exposure >= 60 else "High" if exposure >= 40
                          else "Moderate" if exposure >= 20 else "Low"),
    }


def _via_points(o, d):
    mid = ((o[0] + d[0]) / 2, (o[1] + d[1]) / 2)
    dlat, dlon = d[0] - o[0], d[1] - o[1]
    length = math.hypot(dlat, dlon)
    if length < 1e-4:
        return []
    perp = (-dlon / length, dlat / length)
    out = []
    for f in (0.22, -0.22):
        off = f * length
        out.append((mid[0] + perp[0] * off, mid[1] + perp[1] * off))
    return out


def plan_routes(origin, dest, mode="walk", when: datetime | None = None, bucket: str | None = None,
                day_type: str | None = None):
    eng = engine()
    eng.require()
    b = eng.slot_for(when, bucket, day_type)
    warning = None
    try:
        cands = _osrm(mode, [origin, dest], alternatives=True)
        for v in _via_points(origin, dest):
            try:
                cands += _osrm(mode, [origin, v, dest], alternatives=False)
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        cands = _straight(origin, dest, mode)
        warning = "Routing service unreachable - showing straight-line approximation."
    if not cands:
        cands = _straight(origin, dest, mode)
        warning = "No road route found - showing straight-line approximation."

    # de-duplicate near-identical routes
    uniq = []
    for c in sorted(cands, key=lambda r: r["duration_s"]):
        if all(abs(c["distance_m"] - u["distance_m"]) > 0.03 * u["distance_m"] for u in uniq):
            uniq.append(c)
    fastest = min(u["duration_s"] for u in uniq)
    uniq = [u for u in uniq if u["duration_s"] <= 1.8 * fastest][:5]   # drop absurd detours

    routes = []
    for k, c in enumerate(uniq):
        risk = score_route(c["coords"], b)
        routes.append({
            "id": k, "coords": [[round(a, 6), round(o, 6)] for a, o in c["coords"]],
            "distance_m": round(c["distance_m"]), "duration_s": round(c["duration_s"]),
            "approximate": c.get("approximate", False), **risk,
            "color": LEVEL_COLORS[risk["overall_level"]],
        })
    fastest_r = min(routes, key=lambda r: r["duration_s"])
    fd = fastest_r["duration_s"]

    def safety_cost(r):
        # risk exposure + time spent in high/critical zones, with a mild penalty for long detours
        return r["risk_exposure"] + 40 * r["high_risk_share"] + 15 * (r["duration_s"] / fd - 1)

    for r in routes:
        r["safety_cost"] = round(safety_cost(r), 1)
    safest = min(routes, key=safety_cost)
    if safety_cost(fastest_r) - safety_cost(safest) < 3:      # not a meaningful improvement
        safest = fastest_r
    for r in routes:
        tags = []
        if r is safest:
            tags.append("Lowest risk")
        if r is fastest_r:
            tags.append("Fastest")
        r["tags"] = tags
        r["explanation"] = _explain_route(r, fastest_r, r is safest)
    routes.sort(key=lambda r: (0 if r is safest else 1, r["risk_exposure"]))
    rec = routes[0]
    extra = round((rec["duration_s"] - fastest_r["duration_s"]) / 60)
    if rec is fastest_r:
        summary = "The fastest route is also the best balance of risk and time."
    else:
        summary = (f"Recommended route lowers average predicted risk from {fastest_r['risk_exposure']:.0f} to "
                   f"{rec['risk_exposure']:.0f} and high/critical exposure from "
                   f"{fastest_r['high_risk_share'] * 100:.0f}% to {rec['high_risk_share'] * 100:.0f}% "
                   f"for about {extra} extra minutes.")
    if rec["high_risk_share"] > 0.5:
        summary += " Every option passes through high-risk areas at this time - consider a cab and start Follow-Me sharing."
    summary += " Risk levels are statistical predictions; no route can be guaranteed safe."
    tb, dt = split_slot(b)
    return {
        "time_bucket": BUCKETS[tb], "day_type": DAY_TYPES[dt], "mode": mode,
        "model_version": eng.model_version,
        "routes": routes, "recommended_id": rec["id"],
        "summary": summary,
        "warning": warning, "kind": "AI-generated prediction",
    }


def _explain_route(r, fastest, recommended):
    parts = []
    hs = r["high_risk_segments"]
    if recommended and r is not fastest:
        parts.append(f"Recommended: average predicted risk {r['risk_exposure']:.0f} vs {fastest['risk_exposure']:.0f} "
                     f"on the fastest route, {round((r['duration_s'] - fastest['duration_s']) / 60)} min longer.")
    elif recommended:
        parts.append("Recommended: no alternative lowered predicted risk enough to justify a longer trip.")
    if hs:
        crit = sum(1 for s in hs if s["level"] == "Critical")
        parts.append(f"Passes {len(hs)} high-risk stretch(es)" + (f", {crit} critical" if crit else "") + ".")
    else:
        parts.append("No high or critical stretches predicted for this time.")
    if r["insufficient_data_share"] > 0.2:
        parts.append(f"{r['insufficient_data_share'] * 100:.0f}% of the route has insufficient data.")
    if r.get("approximate"):
        parts.append("Straight-line approximation - road routing was unavailable.")
    return " ".join(parts)


def _proj(lat0):
    k = math.cos(math.radians(lat0))
    return lambda la, lo: (lo * k * 111320, la * 110540)


def route_length_m(coords) -> float:
    return float(sum(haversine_km(a[0], a[1], b[0], b[1]) * 1000 for a, b in zip(coords, coords[1:])))


def progress_along_route(lat, lon, coords):
    """Return (distance_from_route_m, distance_travelled_along_route_m, total_m)."""
    if len(coords) < 2:
        return 0.0, 0.0, 0.0
    P = _proj(lat)
    px, py = P(lat, lon)
    best, best_along, along = float("inf"), 0.0, 0.0
    for (alat, alon), (blat, blon) in zip(coords, coords[1:]):
        ax, ay = P(alat, alon)
        bx, by = P(blat, blon)
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0 if L2 == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L2))
        d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        seg = math.sqrt(L2)
        if d < best:
            best, best_along = d, along + t * seg
        along += seg
    return best, best_along, along


def distance_to_route_m(lat, lon, coords) -> float:
    """Approximate min distance from a point to a polyline (equirectangular projection)."""
    if not coords:
        return 0.0
    k = math.cos(math.radians(lat))
    px, py = lon * k * 111320, lat * 110540
    best = float("inf")
    for (alat, alon), (blat, blon) in zip(coords, coords[1:] or coords):
        ax, ay = alon * k * 111320, alat * 110540
        bx, by = blon * k * 111320, blat * 110540
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
        cx, cy = ax + t * dx, ay + t * dy
        best = min(best, math.hypot(px - cx, py - cy))
    return best
