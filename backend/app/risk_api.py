"""
Module 10 & 11 - Predictive Location Intelligence and the ML Model Report.
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query

from .config import BASE, local_now
from .db import audit, get_db, now_iso, row, rows
from .geo_features import BUCKETS, CITIES, DAY_TYPES, DEFAULT_CITY, RISK_LEVELS, city_for, city_paths
from .risk_engine import ModelUnavailable, engine
from .routing import plan_routes
from .schemas import AnalyzeIn, MonitorIn, ReportIn, RouteIn
from .security import current_user
from .services import evaluate_risk_zone, fresh_user, update_last_location

router = APIRouter(prefix="/api", tags=["risk"])
BUCKET_RE = "^(morning|afternoon|evening|night)$"
DAY_RE = "^(weekday|weekend)$"


def _ready():
    eng = engine()
    if not eng.ready:
        raise HTTPException(503, f"Risk model unavailable: {eng.unavailable_reason}")
    return eng


def store_assessment(con, user_id, risk: dict, source: str, label: str | None = None):
    p = risk.get("prediction") or {}
    cur = con.execute(
        "INSERT INTO risk_assessments(user_id, lat, lon, label, source, time_bucket, day_type, status, level, score,"
        " confidence, coverage, model_version, factors_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (user_id, risk["lat"], risk["lon"], label, source, risk.get("time_bucket"), risk.get("day_type"),
         risk["status"], p.get("level"), p.get("score"), p.get("confidence"),
         (risk.get("coverage") or {}).get("level"), risk.get("model_version"),
         json.dumps([{"label": e["label"], "value": e["value"], "impact": e["impact"]}
                     for e in risk.get("explanation", [])[:5]]), now_iso()))
    return cur.lastrowid


# ---------------------------------------------------------------- current location & analysis
@router.get("/risk/point")
def risk_point(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180),
               time_bucket: str | None = Query(None, pattern=BUCKET_RE),
               day_type: str | None = Query(None, pattern=DAY_RE), user=Depends(current_user)):
    """Read-only risk lookup (not stored) - used when exploring the map."""
    return engine().point_risk(lat, lon, None, time_bucket, day_type)


@router.get("/risk/current-location")
def risk_current_location(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180),
                          accuracy_m: float | None = Query(None, ge=0, le=100000), user=Depends(current_user)):
    """Assess the user's GPS position for the current time slot and store the assessment."""
    eng = engine()
    risk = eng.point_risk(lat, lon)
    with get_db() as con:
        u = fresh_user(con, user["id"])
        update_last_location(con, u, lat, lon, accuracy_m)
        risk["assessment_id"] = store_assessment(con, user["id"], risk, "gps")
    risk["accuracy_m"] = accuracy_m
    risk["location_quality"] = {
        "source": "gps",
        "accuracy_m": accuracy_m,
        "approximate": accuracy_m is None or accuracy_m > 50,
        "message": (f"GPS accuracy ±{round(accuracy_m)} m; the assessment uses this as an approximate location."
                     if accuracy_m is not None else "GPS accuracy was not supplied; the assessment is approximate."),
    }
    return risk


@router.post("/risk/analyze")
def risk_analyze(body: AnalyzeIn, user=Depends(current_user)):
    """Assess any location (manual pick or place search) for a chosen time slot and store it."""
    risk = engine().point_risk(body.lat, body.lon, None, body.time_bucket, body.day_type)
    risk["label"] = body.label
    with get_db() as con:
        risk["assessment_id"] = store_assessment(con, user["id"], risk, body.source, body.label)
    return risk


@router.get("/risk/location/{location_id}")
def risk_location(location_id: int, refresh: bool = True, user=Depends(current_user)):
    """A stored assessment, plus a fresh re-assessment for the same place and slot."""
    with get_db() as con:
        a = row(con.execute("SELECT * FROM risk_assessments WHERE id=? AND user_id=?",
                            (location_id, user["id"])).fetchone())
    if not a:
        raise HTTPException(404, "Assessment not found")
    a["factors"] = json.loads(a.pop("factors_json") or "[]")
    out = {"assessment": a}
    if refresh and a["lat"] is not None:
        out["current"] = engine().point_risk(a["lat"], a["lon"], None, a["time_bucket"], a["day_type"])
    return out


@router.get("/risk/assessments")
def risk_assessments(limit: int = Query(50, ge=1, le=500), user=Depends(current_user)):
    with get_db() as con:
        return rows(con.execute("SELECT id, lat, lon, label, source, time_bucket, day_type, status, level, score,"
                                " confidence, coverage, created_at FROM risk_assessments WHERE user_id=?"
                                " ORDER BY id DESC LIMIT ?", (user["id"], limit)).fetchall())


def _city_key(city: str | None, lat: float | None, lon: float | None) -> str:
    """City from an explicit key, else from the given position (the user's location), else the default."""
    if city:
        if city not in CITIES:
            raise HTTPException(422, f"Unknown city '{city}'. Supported: {', '.join(CITIES)}")
        return city
    c = city_for(lat, lon) if lat is not None and lon is not None else None
    return c.key if c else DEFAULT_CITY.key


@router.get("/risk/cities")
def risk_cities(user=Depends(current_user)):
    """Supported cities and whether their risk data is ready, being prepared or failed."""
    return {"cities": engine().cities()}


@router.get("/risk/heatmap")
def risk_heatmap(time_bucket: str | None = Query(None, pattern=BUCKET_RE),
                 day_type: str | None = Query(None, pattern=DAY_RE), city: str | None = None,
                 lat: float | None = Query(None, ge=-90, le=90), lon: float | None = Query(None, ge=-180, le=180),
                 user=Depends(current_user)):
    from . import city_builder
    from .risk_engine import ModelUnavailable
    eng = engine()
    key = _city_key(city, lat, lon)
    slot = eng.slot_for(local_now(), time_bucket, day_type)
    b, d = slot % 4, slot // 4
    try:
        return eng.heatmap(BUCKETS[b], DAY_TYPES[d], key)
    except ModelUnavailable:
        city_builder.ensure(key)
        st = eng.city_status(key)
        raise HTTPException(503, {"message": f"{CITIES[key].name} risk data is "
                                  + ("being prepared - try again in a minute." if st["status"] == "preparing"
                                     else f"not available ({st.get('error') or st['status']})."),
                                  "city_status": st})


@router.get("/risk/nearby-incidents")
def nearby_incidents(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180),
                     radius_km: float = Query(1.0, gt=0, le=5), verified_only: bool = False,
                     limit: int = Query(300, ge=1, le=2000), user=Depends(current_user)):
    eng = engine()
    _, ce = eng.for_point(lat, lon)
    if ce is None:
        return {"status": "insufficient_data", "message": "Insufficient Data - outside the dataset area.",
                "total": 0, "items": []}
    out = ce.incidents_near(lat, lon, radius_km, limit, verified_only)
    with get_db() as con:
        out["community_reports"] = rows(con.execute(
            "SELECT id, lat, lon, category, severity, occurred_at, verification_status FROM incident_reports"
            " WHERE user_id=? AND ABS(lat-?)<? AND ABS(lon-?)<?",
            (user["id"], lat, radius_km / 111, lon, radius_km / 108)).fetchall())
    return {"status": "ok", "kind": "Historical recorded incidents", "radius_km": radius_km,
            "data_source": ce.data_source, "city": ce.city.name, **out}


@router.post("/risk/monitor")
def risk_monitor(body: MonitorIn, user=Depends(current_user)):
    """Passive zone monitoring: the app posts the location periodically (with consent);
    an alert is returned only on ENTRY into an area at/above the user's alert level."""
    with get_db() as con:
        u = fresh_user(con, user["id"])
        if not u.get("location_consent"):
            raise HTTPException(403, "Location permission has not been granted in AURA-SHIELD settings")
        update_last_location(con, u, body.lat, body.lon, body.accuracy_m)
        eng = engine()
        level, score = eng.cell_risk(body.lat, body.lon, eng.slot_for())
        alert = evaluate_risk_zone(con, u, body.lat, body.lon, "monitor")
        return {"level": level, "score": round(score, 1) if score is not None else None,
                "status": "ok" if level else "insufficient_data", "alert": alert,
                "alerts_enabled": bool(u.get("risk_alerts_enabled"))}


@router.get("/risk/alerts")
def list_risk_alerts(user=Depends(current_user)):
    with get_db() as con:
        return rows(con.execute("SELECT * FROM risk_alerts WHERE user_id=? ORDER BY id DESC LIMIT 100",
                                (user["id"],)).fetchall())


# ---------------------------------------------------------------- routes
@router.post("/routes/safe")
def safe_routes(body: RouteIn, user=Depends(current_user)):
    try:
        return plan_routes((body.origin.lat, body.origin.lon), (body.destination.lat, body.destination.lon),
                           body.mode, None, body.time_bucket, body.day_type)
    except ModelUnavailable as e:
        raise HTTPException(503, str(e))


@router.get("/risk/safer-routes")
def safer_routes(o_lat: float = Query(ge=-90, le=90), o_lon: float = Query(ge=-180, le=180),
                 d_lat: float = Query(ge=-90, le=90), d_lon: float = Query(ge=-180, le=180),
                 mode: str = Query("walk", pattern="^(walk|drive)$"),
                 time_bucket: str | None = Query(None, pattern=BUCKET_RE),
                 day_type: str | None = Query(None, pattern=DAY_RE), user=Depends(current_user)):
    try:
        return plan_routes((o_lat, o_lon), (d_lat, d_lon), mode, None, time_bucket, day_type)
    except ModelUnavailable as e:
        raise HTTPException(503, str(e))


# ---------------------------------------------------------------- incidents, resources, reports
@router.get("/incidents")
def incidents(south: float = Query(ge=-90, le=90), west: float = Query(ge=-180, le=180),
              north: float = Query(ge=-90, le=90), east: float = Query(ge=-180, le=180),
              verified_only: bool = False, category: str | None = None,
              year: int | None = Query(None, ge=2000, le=2100),
              limit: int = Query(800, ge=1, le=3000), user=Depends(current_user)):
    if north <= south or east <= west:
        raise HTTPException(422, "Invalid bounding box")
    _, ce = engine().for_point((south + north) / 2, (west + east) / 2)
    return {"kind": "Historical recorded incidents", "data_source": ce.data_source if ce else None,
            "items": ce.incidents_in(south, west, north, east, limit, verified_only, category, year) if ce else []}


@router.get("/resources/nearby")
def resources_nearby(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180),
                     kind: str | None = Query(None, pattern="^(police|hospital|fire_station)$"),
                     radius_km: float = Query(3, gt=0, le=20), limit: int = Query(10, ge=1, le=50),
                     user=Depends(current_user)):
    _, ce = engine().for_point(lat, lon)
    return {"source": ce.resources_meta["source"] if ce else None,
            "resource_status": ce.resource_status() if ce else None,
            "items": ce.nearby(lat, lon, kind, limit, radius_km) if ce else []}


@router.post("/reports", status_code=201, tags=["reports"])
def create_report(body: ReportIn, user=Depends(current_user)):
    """User-submitted incident report. Stored as UNVERIFIED and never fed to the model automatically."""
    occurred = body.occurred_at or now_iso()
    try:
        datetime.fromisoformat(occurred)
    except ValueError:
        raise HTTPException(422, "occurred_at must be an ISO-8601 timestamp")
    with get_db() as con:
        cur = con.execute("INSERT INTO incident_reports(user_id, lat, lon, category, severity, description, occurred_at,"
                          " created_at) VALUES (?,?,?,?,?,?,?,?)",
                          (user["id"], body.lat, body.lon, body.category, body.severity, body.description,
                           occurred, now_iso()))
        audit(con, user["id"], "incident_report", str(cur.lastrowid))
        return row(con.execute("SELECT * FROM incident_reports WHERE id=?", (cur.lastrowid,)).fetchone())


@router.get("/reports", tags=["reports"])
def list_reports(user=Depends(current_user)):
    with get_db() as con:
        return rows(con.execute("SELECT * FROM incident_reports WHERE user_id=? ORDER BY id DESC", (user["id"],)).fetchall())


@router.get("/incident-categories", tags=["reports"])
def incident_categories(user=Depends(current_user)):
    cats = set()
    for e in engine().engines.values():
        cats |= set(e.incidents.incident_category.unique().tolist())
    return sorted(cats)


# ---------------------------------------------------------------- analytics & model report
def _city_engine(city, lat, lon):
    key = _city_key(city, lat, lon)
    e = engine().get(key)
    if e is None:
        raise HTTPException(503, f"{CITIES[key].name} data is not ready yet")
    return e


@router.get("/analytics/summary", tags=["analytics"])
def analytics(city: str | None = None, lat: float | None = None, lon: float | None = None,
              user=Depends(current_user)):
    eng = _city_engine(city, lat, lon)
    df = eng.incidents
    v = df[df.verification_status == "verified"]
    month = pd.to_datetime(df.incident_date).dt.to_period("M").astype(str)
    monthly = df.groupby(month).size()
    hour = df.groupby("hour").size().reindex(range(24), fill_value=0)
    dow_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    dow = df.groupby("day_of_week").size().reindex(dow_order, fill_value=0)
    areas = df.groupby("location").agg(n=("incident_id", "size"), sev=("severity", "mean"))
    yearly_area = df.pivot_table(index="location", columns="year", values="incident_id", aggfunc="count", fill_value=0)
    ys = sorted(df.year.unique())
    trend = ((yearly_area[ys[-1]] - yearly_area[ys[-2]]) / yearly_area[ys[-2]].clip(lower=1) * 100).round(1) \
        if len(ys) > 1 else pd.Series(dtype=float)
    lvl_share = {}
    if eng.ready:
        for b in BUCKETS:
            lvl_share[b] = eng.heatmap(b, "weekday")["counts"]
    return {
        "city": eng.city.name, "city_key": eng.city.key,
        "data_note": f"Incident source: {eng.data_source}. Resource locations: {eng.resources_meta['source']}.",
        "totals": {"incidents": int(len(df)), "verified": int(len(v)), "unverified": int(len(df) - len(v)),
                   "years": [int(y) for y in ys], "police_stations": sum(r["type"] == "police" for r in eng.resources),
                   "hospitals": sum(r["type"] == "hospital" for r in eng.resources)},
        "monthly": [{"month": m, "count": int(c)} for m, c in monthly.items()],
        "by_hour": [{"hour": int(h), "count": int(c)} for h, c in hour.items()],
        "by_day": [{"day": d[:3], "count": int(c)} for d, c in dow.items()],
        "by_category": [{"category": k, "count": int(c)} for k, c in df.incident_category.value_counts().items()],
        "by_severity": [{"severity": int(k), "count": int(c)} for k, c in df.severity.value_counts().sort_index().items()],
        "by_time_of_day": [{"bucket": b, "count": int((df.time_of_day == b).sum())} for b in BUCKETS],
        "top_areas": [{"area": a, "count": int(r.n), "avg_severity": round(float(r.sev), 2),
                       "yoy_change_pct": float(trend.get(a, 0))}
                      for a, r in areas.sort_values("n", ascending=False).head(12).iterrows()],
        "predicted_cells_by_level": lvl_share,
    }


@router.get("/model/metrics", tags=["model"])
@router.get("/model/report", tags=["model"])
def model_metrics(city: str | None = None, lat: float | None = None, lon: float | None = None,
                  user=Depends(current_user)):
    key = _city_key(city, lat, lon)
    eng = engine().get(key)
    f = city_paths(BASE, CITIES[key])[1] / "metrics.json"
    if eng is None or not f.exists():
        return {"status": "not_trained", "city": CITIES[key].name, "city_key": key,
                "cities": engine().cities(),
                "message": f"The {CITIES[key].name} model has not been trained or evaluated yet. "
                f"Run `python ml/train.py --city {key}` (or open the app there - it is prepared automatically).",
                "engine_ready": bool(eng and eng.ready)}
    m = json.loads(f.read_text(encoding="utf-8"))
    m.setdefault("status", "trained")
    m["engine_ready"] = eng.ready
    m["engine_model_version"] = eng.model_version
    m["engine_trained_at"] = eng.model_trained_at
    if eng.ready and m.get("model_version") and m["model_version"] != eng.model_version:
        m["warning"] = "The evaluation report and the loaded model have different versions - restart the API."
    if not eng.ready:
        m["warning"] = f"The model file could not be loaded: {eng.unavailable_reason}"
    m["levels"] = RISK_LEVELS
    m["city"], m["city_key"], m["cities"] = CITIES[key].name, key, engine().cities()
    return m


@router.post("/model/reload", tags=["model"])
def model_reload(user=Depends(current_user)):
    from .risk_engine import reload_engine
    eng = reload_engine()
    with get_db() as con:
        audit(con, user["id"], "model_reload", str(eng.model_version))
    return {"ready": eng.ready, "model_version": eng.model_version, "reason": eng.unavailable_reason}
