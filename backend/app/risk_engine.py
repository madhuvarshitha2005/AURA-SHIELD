"""
Risk intelligence engine: loads the trained model, pre-computes predictions for every
(grid cell, time slot) and serves point risk, explanations, heatmap and incident lookups.

Data provenance is always explicit in responses:
  - "prediction"  -> AI-generated estimate from the ML model
  - "historical"  -> recorded incidents (verified / unverified flag kept)
If the model is missing or incompatible, the engine reports status "model_unavailable"
instead of inventing scores.
"""
from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache

import joblib
import numpy as np
import pandas as pd

from .config import BASE, local_now
from .geo_features import (BUCKETS, CELL, CITIES, DAY_TYPES, DEFAULT_CITY, FEATURE_LABELS, FEATURES,
                           LEVEL_WEIGHT, RISK_LEVELS, City, build_feature_table, cell_bounds, cell_of,
                           city_for, city_paths, day_type_of, haversine_km, hour_to_bucket, slot_of,
                           split_slot)

LEVEL_COLORS = {"Low": "#34d399", "Moderate": "#fbbf24", "High": "#fb7185", "Critical": "#be123c"}
LEVEL_RANK = {lv: i for i, lv in enumerate(RISK_LEVELS)}
EARTH_RADIUS_KM = 6371.0


def _radius_bbox_mask(lat, lon, radius_km, latitudes, longitudes):
    """Conservative spherical bounding box, including longitude wraparound/poles."""
    if radius_km < 0:
        return np.zeros(np.shape(latitudes), dtype=bool)
    if not np.isfinite(lat) or not np.isfinite(lon) or not np.isfinite(radius_km):
        return np.ones(np.shape(latitudes), dtype=bool)
    angular = radius_km / EARTH_RADIUS_KM
    if angular >= np.pi:
        return np.ones(np.shape(latitudes), dtype=bool)
    lat_rad = np.radians(lat)
    lat_delta = np.degrees(angular)
    lat_mask = (latitudes >= max(-90.0, lat - lat_delta)) & (latitudes <= min(90.0, lat + lat_delta))
    if abs(lat_rad) + angular >= np.pi / 2 or abs(lat) > 90 or abs(lon) > 180:
        return lat_mask
    ratio = np.sin(angular) / np.cos(lat_rad)
    if ratio >= 1:
        return lat_mask
    lon_delta = np.degrees(np.arcsin(max(-1.0, ratio)))
    west, east = lon - lon_delta, lon + lon_delta
    if west < -180:
        lon_mask = (longitudes >= west + 360) | (longitudes <= east)
    elif east > 180:
        lon_mask = (longitudes >= west) | (longitudes <= east - 360)
    else:
        lon_mask = (longitudes >= west) & (longitudes <= east)
    return lat_mask & lon_mask


class ModelUnavailable(RuntimeError):
    pass


class RiskEngine:
    """Risk engine for ONE city (its own grid, incidents, OSM resources and trained model)."""

    def __init__(self, city: City = DEFAULT_CITY):
        self.city = city
        self.data_dir, self.model_dir, _ = city_paths(BASE, city)
        self.n_rows, self.n_cols = city.n_rows, city.n_cols
        self.incidents = pd.read_csv(self.data_dir / "incidents.csv")
        self.incidents["year"] = self.incidents["incident_date"].str[:4].astype(int)
        res = json.loads((self.data_dir / "resources.json").read_text(encoding="utf-8"))
        self.resources = res["resources"]
        self.resources_meta = res["meta"]
        self.res_arr = np.array([(r["lat"], r["lon"]) for r in self.resources])
        r, c = cell_of(self.incidents.latitude, self.incidents.longitude, city)
        self.incidents["row"], self.incidents["col"] = r, c
        self.data_source = str(self.incidents.source.iloc[0]) if len(self.incidents) else "none"

        self.ready, self.unavailable_reason = False, None
        self.model_trained_at = self.model_version = None
        self.model_name = None
        try:
            self._load_model()
        except Exception as e:  # noqa: BLE001
            self.unavailable_reason = str(e)

    def _load_model(self):
        path = self.model_dir / "risk_model.joblib"
        if not path.exists():
            raise ModelUnavailable(f"No trained model found for {self.city.name}. "
                                   f"Run `python ml/train.py --city {self.city.key}`.")
        bundle = joblib.load(path)
        if bundle.get("features") != FEATURES:
            raise ModelUnavailable("Saved model was trained with a different feature set. Re-run `python ml/train.py`.")
        self.model = bundle["model"]
        self.thresholds = bundle["thresholds"]
        self.model_trained_at = bundle["trained_at"]
        self.model_version = bundle.get("model_version", "unversioned")
        self.model_name = bundle.get("model_name", "Random Forest")
        self.shap_space = bundle.get("shap_space", "probability")
        import shap
        self.explainer = shap.TreeExplainer(self.model)

        # Deployment features: most recent window of the same length as the training window
        last = int(self.incidents["year"].max())
        n_years = int(bundle.get("history_window_years", 2))
        window = self.incidents[self.incidents.year > last - n_years]
        self.table = build_feature_table(window, self.resources, recent_year=last, city=self.city)
        self.history_window = f"{last - n_years + 1}-{last}"
        self.proba = self.model.predict_proba(self.table[FEATURES])
        self.level_idx = self.proba.argmax(1)
        self.score = self.proba @ LEVEL_WEIGHT
        self.insufficient = self.table["insufficient"].to_numpy().astype(bool)
        self.raw_neigh = self.table["raw_count_neigh3"].to_numpy()
        self.ready = True

    def require(self):
        if not self.ready:
            raise ModelUnavailable(self.unavailable_reason or "Model unavailable")

    # ------------------------------------------------------------------ slot helpers
    @staticmethod
    def slot_for(when: datetime | None = None, bucket: str | None = None, day_type: str | None = None) -> int:
        when = when or local_now()
        b = BUCKETS.index(bucket) if bucket in BUCKETS else hour_to_bucket(when.hour)
        d = DAY_TYPES.index(day_type) if day_type in DAY_TYPES else day_type_of(when)
        return slot_of(b, d)

    # kept for older callers: returns a slot (time of day + today's day type)
    def bucket_for(self, when: datetime | None, bucket: str | None = None) -> int:
        return self.slot_for(when, bucket)

    def _idx(self, slot: int, r: int, c: int) -> int:
        return slot * self.n_rows * self.n_cols + r * self.n_cols + c

    def cell_key(self, lat: float, lon: float) -> str | None:
        if not self.city.contains(lat, lon):
            return None
        r, c = cell_of(lat, lon, self.city)
        key = f"{int(r)}:{int(c)}"
        return key if self.city.key == DEFAULT_CITY.key else f"{self.city.key}:{key}"

    def cell_risk(self, lat: float, lon: float, slot: int):
        """Fast lookup used for routes / journeys / monitoring. Returns (level, score) or (None, None)."""
        if not self.ready or not self.city.contains(lat, lon):
            return None, None
        r, c = cell_of(lat, lon, self.city)
        i = self._idx(slot, int(r), int(c))
        if self.insufficient[i]:
            return None, None
        return RISK_LEVELS[self.level_idx[i]], float(self.score[i])

    def coverage(self, i: int, hist_total: int) -> dict:
        """How much data supports a prediction (shown next to the model confidence)."""
        n = int(self.raw_neigh[i])
        if n >= 25 and hist_total >= 10:
            lvl, msg = "Good", "Plenty of historical records around this cell."
        elif n >= 5:
            lvl, msg = "Limited", "Few historical records nearby - treat the estimate with caution."
        else:
            lvl, msg = "Sparse", ("Almost no records nearby. A Low level here may simply mean nothing was "
                                  "reported, not that the area is verified safe.")
        return {"level": lvl, "records_in_neighbourhood": n, "message": msg,
                "history_window": self.history_window}

    # ------------------------------------------------------------------ point risk + XAI
    @lru_cache(maxsize=4096)
    def _explain_cached(self, i: int, cls: int, top: int = 6):
        X = self.table.loc[[i], FEATURES]
        sv = np.asarray(self.explainer.shap_values(X))[0].T                    # (k classes, f)
        p = self.proba[i]
        if self.shap_space == "probability":
            toward_risk = (sv * LEVEL_WEIGHT[:, None]).sum(0)                    # exact contribution to 0-100 score
        else:
            w = LEVEL_WEIGHT - p @ LEVEL_WEIGHT
            toward_risk = (sv * (p * w)[:, None]).sum(0)
        own = sv[cls]
        out = []
        for j in np.argsort(-np.abs(toward_risk))[:top]:
            f = FEATURES[j]
            out.append({
                "feature": f, "label": FEATURE_LABELS[f],
                "value": self._fmt(f, float(X.iloc[0, j])),
                "impact": round(float(toward_risk[j]), 3),
                "shap_for_predicted_class": round(float(own[j]), 3),
                "direction": "raises risk" if toward_risk[j] > 0 else "lowers risk",
            })
        return tuple(tuple(item.items()) for item in out)

    def explain(self, i: int, cls: int, top: int = 6):
        """Return deterministic SHAP explanations, reusing repeated cell/slot work."""
        return [dict(item) for item in self._explain_cached(int(i), int(cls), int(top))]

    @staticmethod
    def _fmt(f, v):
        if f == "bucket_idx":
            return BUCKETS[int(v)]
        if f in ("is_night", "is_weekend"):
            return "yes" if v else "no"
        if f.startswith("dist_"):
            return f"{v:.2f} km"
        if f.endswith("_share"):
            return f"{v * 100:.0f}%"
        if f == "neigh3_trend":
            return f"x{v:.2f} vs previous year"
        if f == "neigh3_severity_mean":
            return f"{v:.1f} / 5"
        return f"{v:.1f}" if isinstance(v, float) and not float(v).is_integer() else str(int(v))

    def point_risk(self, lat: float, lon: float, when: datetime | None = None,
                   bucket: str | None = None, day_type: str | None = None) -> dict:
        slot = self.slot_for(when, bucket, day_type)
        b, d = split_slot(slot)
        base = {"lat": lat, "lon": lon, "time_bucket": BUCKETS[b], "day_type": DAY_TYPES[d],
                "assessed_at": local_now().isoformat(timespec="seconds"),
                "model_version": self.model_version, "city": self.city.name, "city_key": self.city.key,
                "resource_status": self.resource_status()}
        if not self.ready:
            return {**base, "status": "model_unavailable", "message": self.unavailable_reason,
                    "nearby": {"police": self.nearby(lat, lon, "police", 2, 10),
                               "hospital": self.nearby(lat, lon, "hospital", 2, 10)}}
        if not self.city.contains(lat, lon):
            return {**base, "status": "insufficient_data",
                    "message": f"Insufficient Data - this location is outside the {self.city.name} study area."}
        r, c = (int(v) for v in cell_of(lat, lon, self.city))
        i = self._idx(slot, r, c)
        if self.insufficient[i]:
            return {**base, "status": "insufficient_data",
                    "message": f"Insufficient Data - this location is more than {self.city.urban_radius_km:g} km "
                               f"from {self.city.name} city centre, where the dataset has no reliable coverage.",
                    "nearby": {"police": self.nearby(lat, lon, "police", 2, 10),
                               "hospital": self.nearby(lat, lon, "hospital", 2, 10)}}
        cls = int(self.level_idx[i])
        level = RISK_LEVELS[cls]
        hist = self.historical_summary(lat, lon, radius_km=0.5)
        return {
            **base, "status": "ok",
            "city": self.city.name, "city_key": self.city.key, "data_source": self.data_source,
            "prediction": {
                "kind": "AI-generated prediction",
                "level": level, "color": LEVEL_COLORS[level],
                "score": round(float(self.score[i]), 1),
                "probabilities": {lv: round(float(p), 3) for lv, p in zip(RISK_LEVELS, self.proba[i])},
                "confidence": round(float(self.proba[i].max()), 3),
                "cell": {"row": r, "col": c, "key": self.cell_key(lat, lon), "bounds": cell_bounds(r, c, self.city)},
                "model": self.model_name, "model_version": self.model_version,
                "history_window": self.history_window,
            },
            "coverage": self.coverage(i, hist["total"]),
            "explanation": self.explain(i, cls),
            "historical": hist,
            "nearby": {
                "police": self.nearby(lat, lon, "police", 2, 10),
                "hospital": self.nearby(lat, lon, "hospital", 2, 10),
            },
            "by_time_of_day": {BUCKETS[k]: {
                "level": RISK_LEVELS[self.level_idx[self._idx(slot_of(k, d), r, c)]],
                "score": round(float(self.score[self._idx(slot_of(k, d), r, c)]), 1)} for k in range(4)},
            "by_day_type": {DAY_TYPES[k]: {
                "level": RISK_LEVELS[self.level_idx[self._idx(slot_of(b, k), r, c)]],
                "score": round(float(self.score[self._idx(slot_of(b, k), r, c)]), 1)} for k in range(2)},
            "advice": self.advice(level, BUCKETS[b]),
        }

    @staticmethod
    def advice(level, bucket):
        tips = {
            "Low": ["Few past reports here. Stay aware of your surroundings as usual."],
            "Moderate": ["Prefer well-lit main roads.", "Keep your phone charged and Follow-Me sharing on."],
            "High": ["Avoid isolated stretches; stay near shops and crowds.",
                     "Start a monitored journey with check-ins.",
                     "Consider a cab/auto from an official stand instead of walking."],
            "Critical": ["Avoid this area if possible - choose a lower-risk route option.",
                         "Share live location with a trusted contact now.",
                         "Keep 112 ready; the nearest police station is listed below."],
        }[level]
        if bucket == "night" and level != "Low":
            tips = tips + ["Night-time raises risk here - travel with company if you can."]
        return tips

    def historical_summary(self, lat, lon, radius_km=0.5):
        latitudes = self.incidents.latitude.to_numpy()
        longitudes = self.incidents.longitude.to_numpy()
        candidates = np.flatnonzero(_radius_bbox_mask(lat, lon, radius_km, latitudes, longitudes))
        d = haversine_km(lat, lon, latitudes[candidates], longitudes[candidates])
        within_radius = np.zeros(len(self.incidents), dtype=bool)
        within_radius[candidates] = d <= radius_km
        near = self.incidents[within_radius]
        ver = near[near.verification_status == "verified"]
        return {
            "kind": "Historical recorded incidents",
            "radius_km": radius_km,
            "total": int(len(near)), "verified": int(len(ver)), "unverified": int(len(near) - len(ver)),
            "by_category": ver.incident_category.value_counts().head(5).to_dict(),
            "by_time_of_day": ver.time_of_day.value_counts().to_dict(),
            "most_recent": near.incident_date.max() if len(near) else None,
            "data_source": self.data_source,
            "insufficient": bool(len(near) < 3),
        }

    # ------------------------------------------------------------------ heatmap & incidents
    @lru_cache(maxsize=16)
    def heatmap(self, bucket: str, day_type: str = "weekday"):
        self.require()
        slot = slot_of(BUCKETS.index(bucket), DAY_TYPES.index(day_type))
        n = self.n_rows * self.n_cols
        start = slot * n
        cells = []
        for k in range(n):
            i = start + k
            if self.insufficient[i]:
                continue
            r, c = divmod(k, self.n_cols)
            cells.append([r, c, int(self.level_idx[i]), round(float(self.score[i]), 1)])
        counts = [0, 0, 0, 0]
        for cl in cells:
            counts[cl[2]] += 1
        return {"bucket": bucket, "day_type": day_type, "cell_size_deg": CELL,
                "origin": [self.city.south, self.city.west], "city": self.city.name, "city_key": self.city.key,
                "levels": RISK_LEVELS, "colors": [LEVEL_COLORS[lv] for lv in RISK_LEVELS],
                "counts": dict(zip(RISK_LEVELS, counts)),
                "coverage_radius_km": self.city.urban_radius_km, "city_center": self.city.center,
                "kind": "AI-generated prediction", "model_version": self.model_version,
                "data_source": self.data_source, "resource_status": self.resource_status(),
                "generated_at": local_now().isoformat(timespec="seconds"), "cells": cells}

    _COLS = ["incident_id", "latitude", "longitude", "incident_category", "severity", "incident_date",
             "incident_time", "time_of_day", "day_of_week", "location", "verification_status", "source"]

    def incidents_in(self, south, west, north, east, limit=1500, verified_only=False,
                     category=None, year=None):
        q = self.incidents[(self.incidents.latitude.between(south, north)) &
                           (self.incidents.longitude.between(west, east))]
        if verified_only:
            q = q[q.verification_status == "verified"]
        if category:
            q = q[q.incident_category == category]
        if year:
            q = q[q.year == year]
        q = q.sort_values("incident_date", ascending=False).head(limit)
        return q[self._COLS].to_dict("records")

    def incidents_near(self, lat, lon, radius_km=1.0, limit=300, verified_only=False):
        d = haversine_km(lat, lon, self.incidents.latitude.to_numpy(), self.incidents.longitude.to_numpy())
        mask = d <= radius_km
        q = self.incidents[mask].assign(distance_km=np.round(d[mask], 3))
        if verified_only:
            q = q[q.verification_status == "verified"]
        q = q.sort_values("incident_date", ascending=False)
        items = q.head(limit)[self._COLS + ["distance_km"]].to_dict("records")
        return {"total": int(len(q)), "items": items,
                "by_category": q.incident_category.value_counts().to_dict(),
                "by_time_of_day": q.time_of_day.value_counts().to_dict()}

    # ------------------------------------------------------------------ resources
    def resource_status(self):
        """Expose resource provenance/cache state without implying facilities prove safety."""
        meta = self.resources_meta or {}
        return {
            "source": meta.get("source", "OpenStreetMap contributors (ODbL) via Overpass API"),
            "retrieval_status": meta.get("retrieval_status", "legacy_dataset"),
            "last_updated": meta.get("retrieved_at"),
            "last_attempt_at": meta.get("last_attempt_at"),
            "cache_ttl_s": meta.get("cache_ttl_s"),
            "warnings": meta.get("warnings", []),
            "coverage_bbox": meta.get("coverage_bbox", list(self.city.bbox)),
            "police": sum(r.get("type") == "police" for r in self.resources),
            "hospitals": sum(r.get("type") == "hospital" for r in self.resources),
        }

    def nearby(self, lat, lon, kind=None, limit=5, radius_km=5.0):
        if lat is None or lon is None or not len(self.res_arr):
            return []
        d = haversine_km(lat, lon, self.res_arr[:, 0], self.res_arr[:, 1])
        in_radius = np.flatnonzero(d <= radius_km)
        order = in_radius[np.argsort(d[in_radius])]
        out, seen = [], set()
        for j in order:
            r = self.resources[j]
            if kind and r["type"] != kind:
                continue
            key = (r["type"], r["name"].strip().lower())
            if key in seen and not r["name"].startswith("Unnamed"):   # OSM often maps a place twice
                continue
            seen.add(key)
            out.append({**r, "distance_km": round(float(d[j]), 2)})
            if len(out) >= limit:
                break
        return out


class MultiEngine:
    """Routes every request to the engine of the city that contains the location.

    Cities whose data has not been built yet are prepared in the background on first use
    (see city_builder). Attributes not defined here (ready, model_version, incidents ...) come
    from the default city's engine so older callers keep working."""

    def __init__(self):
        self.engines: dict[str, RiskEngine] = {}
        self.errors: dict[str, str] = {}
        for key in CITIES:
            self._load(key)

    def _load(self, key):
        city = CITIES[key]
        data_dir = city_paths(BASE, city)[0]
        if not (data_dir / "incidents.csv").exists() or not (data_dir / "resources.json").exists():
            self.engines.pop(key, None)
            self.errors[key] = "not_built"
            return None
        try:
            e = RiskEngine(city)
            self.engines[key] = e
            self.errors.pop(key, None)
            return e
        except Exception as ex:  # noqa: BLE001
            self.errors[key] = str(ex)
            return None

    def reload_city(self, key):
        self._load(key)
        return self.engines.get(key)

    @property
    def primary(self) -> RiskEngine:
        return self.engines[DEFAULT_CITY.key]

    def __getattr__(self, name):
        if name.startswith("_") or name == "engines":
            raise AttributeError(name)
        e = self.__dict__.get("engines", {}).get(DEFAULT_CITY.key)
        if e is None:
            raise AttributeError(name)
        return getattr(e, name)

    def get(self, key) -> RiskEngine | None:
        return self.engines.get(key)

    def for_point(self, lat, lon):
        city = city_for(lat, lon)
        return city, (self.engines.get(city.key) if city else None)

    # ---- status of each city (used by /api/risk/cities and the UI)
    def city_status(self, key) -> dict:
        from . import city_builder
        city = CITIES[key]
        e = self.engines.get(key)
        st = {"key": key, "name": city.name, "bbox": list(city.bbox), "center": list(city.center),
              "coverage_radius_km": city.urban_radius_km}
        if e and e.ready:
            return {**st, "status": "ready", "model_version": e.model_version, "data_source": e.data_source,
                    "resources": len(e.resources)}
        b = city_builder.status(key)
        if b["state"] == "running":
            return {**st, "status": "preparing", "step": b["step"], "started_at": b["started_at"]}
        if b["state"] == "failed":
            return {**st, "status": "failed", "error": b["error"]}
        if e:
            return {**st, "status": "model_unavailable", "error": e.unavailable_reason}
        return {**st, "status": "not_built"}

    def cities(self):
        return [self.city_status(k) for k in CITIES]

    def _not_ready(self, city, lat, lon, base):
        from . import city_builder
        city_builder.ensure(city.key)
        st = self.city_status(city.key)
        if st["status"] == "preparing":
            msg = (f"Preparing {city.name} risk data (first use): downloading real police / hospital locations "
                   f"from OpenStreetMap and training the model. This takes a few minutes (only once) - no prediction is made "
                   f"until it's ready. Current step: {st['step']}.")
        elif st["status"] == "failed":
            msg = (f"{city.name} risk data could not be prepared ({st['error']}). No prediction is made. "
                   "Check the internet connection - it is retried automatically.")
        else:
            msg = f"{city.name} risk data is not available yet. No prediction is made."
        return {**base, "status": "city_preparing" if st["status"] in ("preparing", "not_built") else "insufficient_data",
                "city": city.name, "city_key": city.key, "city_status": st, "message": msg}

    # ---- dispatching API (same signatures as RiskEngine)
    slot_for = staticmethod(RiskEngine.slot_for)

    def bucket_for(self, when, bucket=None):
        return self.slot_for(when, bucket)

    def require(self):
        if not any(e.ready for e in self.engines.values()):
            raise ModelUnavailable(self.primary.unavailable_reason or "Model unavailable")

    def point_risk(self, lat, lon, when=None, bucket=None, day_type=None):
        city, e = self.for_point(lat, lon)
        slot = self.slot_for(when, bucket, day_type)
        b, d = split_slot(slot)
        base = {"lat": lat, "lon": lon, "time_bucket": BUCKETS[b], "day_type": DAY_TYPES[d],
                "assessed_at": local_now().isoformat(timespec="seconds"), "model_version": None}
        if city is None:
            names = " and ".join(c.name for c in CITIES.values())
            return {**base, "status": "insufficient_data",
                    "message": f"Insufficient Data - risk predictions are available for {names}. This location is "
                               "outside both study areas, so no prediction is made."}
        if e is None or not e.ready:
            return self._not_ready(city, lat, lon, base)
        return e.point_risk(lat, lon, when, bucket, day_type)

    def cell_risk(self, lat, lon, slot):
        _, e = self.for_point(lat, lon)
        return e.cell_risk(lat, lon, slot) if e else (None, None)

    def cell_key(self, lat, lon):
        _, e = self.for_point(lat, lon)
        return e.cell_key(lat, lon) if e else None

    def nearby(self, lat, lon, kind=None, limit=5, radius_km=5.0):
        _, e = self.for_point(lat, lon)
        return e.nearby(lat, lon, kind, limit, radius_km) if e else []

    def historical_summary(self, lat, lon, radius_km=0.5):
        _, e = self.for_point(lat, lon)
        if not e:
            return {"kind": "Historical recorded incidents", "radius_km": radius_km, "total": 0, "verified": 0,
                    "unverified": 0, "by_category": {}, "by_time_of_day": {}, "most_recent": None,
                    "data_source": None, "insufficient": True}
        return e.historical_summary(lat, lon, radius_km)

    def incidents_near(self, lat, lon, radius_km=1.0, limit=300, verified_only=False):
        _, e = self.for_point(lat, lon)
        if not e:
            return {"total": 0, "items": [], "by_category": {}, "by_time_of_day": {}}
        return e.incidents_near(lat, lon, radius_km, limit, verified_only)

    def incidents_in(self, south, west, north, east, *a, **k):
        _, e = self.for_point((south + north) / 2, (west + east) / 2)
        return e.incidents_in(south, west, north, east, *a, **k) if e else []

    def heatmap(self, bucket, day_type="weekday", city: str | None = None):
        e = self.engines.get(city or DEFAULT_CITY.key)
        if e is None or not e.ready:
            raise ModelUnavailable(f"{CITIES[city or DEFAULT_CITY.key].name} risk data is not ready yet")
        return e.heatmap(bucket, day_type)


_engine: MultiEngine | None = None


def engine() -> MultiEngine:
    global _engine
    if _engine is None:
        _engine = MultiEngine()
    return _engine


def reload_engine() -> MultiEngine:
    global _engine
    _engine = MultiEngine()
    return _engine
