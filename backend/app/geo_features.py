"""
Shared geospatial feature engineering - used by BOTH the training script (ml/train.py)
and the API at runtime, so features are always computed the same way.

The city is divided into a grid of ~550 m x 550 m cells. Predictions are made for every
(cell, time slot), where a *slot* combines the time of day (morning / afternoon / evening /
night) with the day type (weekday / weekend):

    slot = day_type_idx * 4 + bucket_idx            ->  8 slots, 0..7

Features are computed from a *history window* of incidents plus distances to real police
stations / hospitals (OpenStreetMap). Slot-specific counts are normalised by the number of
days of that type in a week (5 weekdays vs 2 weekend days) so weekday and weekend rates are
directly comparable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

CELL = 0.005                                   # degrees (~550 m)


@dataclass(frozen=True)
class City:
    """A supported study area. Each city has its own grid, incident data, OSM resources and model."""
    key: str
    name: str
    south: float
    west: float
    north: float
    east: float
    center: tuple
    urban_radius_km: float                     # beyond this we report "insufficient data"

    @property
    def n_rows(self) -> int:
        return int(round((self.north - self.south) / CELL))

    @property
    def n_cols(self) -> int:
        return int(round((self.east - self.west) / CELL))

    @property
    def bbox(self):
        return (self.south, self.west, self.north, self.east)

    def contains(self, lat, lon) -> bool:
        return self.south <= lat < self.north and self.west <= lon < self.east


CITIES = {
    # BBMP region
    "bengaluru": City("bengaluru", "Bengaluru", 12.83, 77.45, 13.14, 77.78, (12.9716, 77.5946), 16.0),
    # GHMC + Cyberabad / Rachakonda urban area (Miyapur & Patancheru in the west to Uppal / LB Nagar in the east)
    "hyderabad": City("hyderabad", "Hyderabad", 17.24, 78.24, 17.62, 78.68, (17.4100, 78.4600), 21.0),
}
DEFAULT_CITY = CITIES["bengaluru"]


def city_for(lat, lon) -> City | None:
    """The supported city whose study area contains this point (None if outside every city)."""
    if lat is None or lon is None:
        return None
    for c in CITIES.values():
        if c.contains(lat, lon):
            return c
    return None


def city_paths(backend_dir, city: City):
    """(data_dir, model_dir, reports_dir) for a city. Bengaluru keeps the original top-level locations."""
    from pathlib import Path
    b = Path(backend_dir)
    if city.key == DEFAULT_CITY.key:
        return b / "data", b / "models", b.parent / "reports"
    return b / "data" / "cities" / city.key, b / "models" / city.key, b.parent / "reports" / city.key


# Backwards-compatible module constants (Bengaluru)
SOUTH, WEST, NORTH, EAST = DEFAULT_CITY.bbox
N_ROWS, N_COLS = DEFAULT_CITY.n_rows, DEFAULT_CITY.n_cols
CITY_CENTER = DEFAULT_CITY.center
URBAN_RADIUS_KM = DEFAULT_CITY.urban_radius_km

BUCKETS = ["morning", "afternoon", "evening", "night"]   # 06-12, 12-18, 18-22, 22-06
DAY_TYPES = ["weekday", "weekend"]
N_SLOTS = len(BUCKETS) * len(DAY_TYPES)
DAY_FACTOR = np.array([7 / 5, 7 / 2])          # weekday / weekend normalisation (per-week equivalent)
RISK_LEVELS = ["Low", "Moderate", "High", "Critical"]
LEVEL_WEIGHT = np.array([0.0, 33.0, 66.0, 100.0])

# Incident categories treated as violent / contact offences (used as a category feature)
VIOLENT_CATEGORIES = {
    "Sexual harassment / molestation", "Physical assault", "Kidnapping / abduction attempt",
}

FEATURES = [
    "bucket_idx", "is_night", "is_weekend",
    "hist_cell_slot", "hist_cell_all", "hist_neigh3_slot", "hist_neigh5_all",
    "neigh3_severity_mean", "neigh3_violent_share", "neigh3_night_share", "neigh3_weekend_share",
    "neigh3_trend",
    "dist_police_km", "police_within_1km", "dist_hospital_km", "hospitals_within_1km",
    "dist_center_km",
]

FEATURE_LABELS = {
    "bucket_idx": "Time of day",
    "is_night": "Night-time (22:00-06:00)",
    "is_weekend": "Weekend",
    "hist_cell_slot": "Past incidents in this exact area at this time and day type",
    "hist_cell_all": "Past incidents in this exact area (all times)",
    "hist_neigh3_slot": "Past incidents within ~800 m at this time and day type",
    "hist_neigh5_all": "Incident density within ~1.4 km",
    "neigh3_severity_mean": "Average severity of nearby incidents",
    "neigh3_violent_share": "Share of nearby incidents that were violent / contact offences",
    "neigh3_night_share": "Share of nearby incidents happening at night",
    "neigh3_weekend_share": "Share of nearby incidents happening on weekends",
    "neigh3_trend": "Recent trend of nearby incidents (rising/falling)",
    "dist_police_km": "Distance to nearest police station",
    "police_within_1km": "Police stations within 1 km",
    "dist_hospital_km": "Distance to nearest hospital",
    "hospitals_within_1km": "Hospitals within 1 km",
    "dist_center_km": "Distance from city centre",
}


def hour_to_bucket(h: int) -> int:
    if 6 <= h < 12:
        return 0
    if 12 <= h < 18:
        return 1
    if 18 <= h < 22:
        return 2
    return 3


def day_type_of(dt: datetime) -> int:
    """0 = weekday, 1 = weekend. Night hours before 06:00 belong to the previous evening's day."""
    wd = dt.weekday()
    if dt.hour < 6:
        wd = (wd - 1) % 7
    return 1 if wd >= 5 else 0


def slot_of(bucket_idx: int, day_type_idx: int) -> int:
    return day_type_idx * len(BUCKETS) + bucket_idx


def split_slot(slot: int) -> tuple[int, int]:
    return slot % len(BUCKETS), slot // len(BUCKETS)


def in_area(lat: float, lon: float, city: City = DEFAULT_CITY) -> bool:
    return city.contains(lat, lon)


def cell_of(lat, lon, city: City = DEFAULT_CITY):
    r = np.floor((np.asarray(lat) - city.south) / CELL).astype(int)
    c = np.floor((np.asarray(lon) - city.west) / CELL).astype(int)
    return r, c


def cell_center(r, c, city: City = DEFAULT_CITY):
    return city.south + (np.asarray(r) + 0.5) * CELL, city.west + (np.asarray(c) + 0.5) * CELL


def cell_bounds(r: int, c: int, city: City = DEFAULT_CITY):
    s, w = city.south + r * CELL, city.west + c * CELL
    return [s, w, s + CELL, w + CELL]


def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def _box_sum(grid: np.ndarray, k: int) -> np.ndarray:
    """Sum over a (2k+1)x(2k+1) neighbourhood for every cell (zero padded)."""
    p = np.pad(grid, k)
    out = np.zeros_like(grid, dtype=float)
    for dr in range(-k, k + 1):
        for dc in range(-k, k + 1):
            out += p[k + dr:k + dr + grid.shape[0], k + dc:k + dc + grid.shape[1]]
    return out


def incident_weight(df: pd.DataFrame) -> np.ndarray:
    """Severity-weighted count; unverified reports count half."""
    w = df["severity"].to_numpy(float) / 3.0
    return w * np.where(df["verification_status"] == "verified", 1.0, 0.5)


def _clip_area(df: pd.DataFrame, city: City = DEFAULT_CITY) -> pd.DataFrame:
    return df[(df.latitude >= city.south) & (df.latitude < city.north) &
              (df.longitude >= city.west) & (df.longitude < city.east)].copy()


def incident_slots(df: pd.DataFrame) -> np.ndarray:
    """Slot index (0..7) of every incident, using its local date and hour."""
    dts = pd.to_datetime(df["incident_date"] + " " + df["incident_time"])
    b = df["hour"].map(hour_to_bucket).to_numpy()
    wd = dts.dt.day_of_week.to_numpy()
    wd = np.where(df["hour"].to_numpy() < 6, (wd - 1) % 7, wd)       # pre-dawn -> previous day
    dtype = (wd >= 5).astype(int)
    return dtype * len(BUCKETS) + b


def build_feature_table(hist: pd.DataFrame, resources: list[dict],
                        recent_year: int | None = None, city: City = DEFAULT_CITY) -> pd.DataFrame:
    """Return one row per (cell, slot) with FEATURES + row/col/lat/lon/slot."""
    N_ROWS, N_COLS = city.n_rows, city.n_cols   # noqa: N806 - per-city grid
    hist = _clip_area(hist, city)
    r, c = cell_of(hist.latitude, hist.longitude, city)
    s = incident_slots(hist)
    b = s % len(BUCKETS)
    w = incident_weight(hist)
    sev = hist["severity"].to_numpy(float)
    violent = hist["incident_category"].isin(VIOLENT_CATEGORIES).to_numpy(float)

    g_s = np.zeros((N_SLOTS, N_ROWS, N_COLS))     # weighted count per slot
    np.add.at(g_s, (s, r, c), w)
    g_all = g_s.sum(0)
    g_n = np.zeros((N_ROWS, N_COLS))              # raw count
    np.add.at(g_n, (r, c), 1)
    g_sev = np.zeros((N_ROWS, N_COLS))
    np.add.at(g_sev, (r, c), sev)
    g_vio = np.zeros((N_ROWS, N_COLS))
    np.add.at(g_vio, (r, c), violent)
    g_night = np.zeros((N_ROWS, N_COLS))
    np.add.at(g_night, (r, c), (b == 3).astype(float))
    g_wkend = np.zeros((N_ROWS, N_COLS))
    np.add.at(g_wkend, (r, c), (s >= len(BUCKETS)).astype(float))

    years = pd.to_datetime(hist["incident_date"]).dt.year.to_numpy()
    if recent_year is None:
        recent_year = int(years.max())
    g_recent = np.zeros((N_ROWS, N_COLS))
    g_old = np.zeros((N_ROWS, N_COLS))
    np.add.at(g_recent, (r[years == recent_year], c[years == recent_year]), 1)
    np.add.at(g_old, (r[years < recent_year], c[years < recent_year]), 1)
    n_old_years = max(1, len(set(years[years < recent_year])))

    n3 = _box_sum(g_n, 1)

    def share(g):
        g3 = _box_sum(g, 1)
        return np.divide(g3, n3, out=np.zeros_like(g3), where=n3 > 0).ravel()

    rec3 = _box_sum(g_recent, 1)
    old3 = _box_sum(g_old, 1) / n_old_years
    all5 = _box_sum(g_all, 2)

    rr, cc = np.meshgrid(np.arange(N_ROWS), np.arange(N_COLS), indexing="ij")
    lat_c, lon_c = cell_center(rr, cc, city)
    flat_lat, flat_lon = lat_c.ravel(), lon_c.ravel()

    def nearest(kind):
        pts = np.array([(x["lat"], x["lon"]) for x in resources if x["type"] == kind])
        d = haversine_km(flat_lat[:, None], flat_lon[:, None], pts[None, :, 0], pts[None, :, 1])
        return d.min(1), (d <= 1.0).sum(1)

    dpol, npol = nearest("police")
    dhos, nhos = nearest("hospital")
    dcen = haversine_km(flat_lat, flat_lon, *city.center)

    base = pd.DataFrame({
        "row": rr.ravel(), "col": cc.ravel(), "lat": flat_lat, "lon": flat_lon,
        "hist_cell_all": g_all.ravel(), "hist_neigh5_all": all5.ravel(),
        "neigh3_severity_mean": share(g_sev),
        "neigh3_violent_share": share(g_vio),
        "neigh3_night_share": share(g_night),
        "neigh3_weekend_share": share(g_wkend),
        "neigh3_trend": ((rec3 + 1) / (old3 + 1)).ravel(),
        "dist_police_km": dpol, "police_within_1km": npol,
        "dist_hospital_km": dhos, "hospitals_within_1km": nhos,
        "dist_center_km": dcen,
    })
    parts = []
    for slot in range(N_SLOTS):
        bi, di = split_slot(slot)
        p = base.copy()
        p["slot"] = slot
        p["bucket_idx"] = bi
        p["is_night"] = int(bi == 3)
        p["is_weekend"] = di
        p["hist_cell_slot"] = (g_s[slot] * DAY_FACTOR[di]).ravel()
        p["hist_neigh3_slot"] = (_box_sum(g_s[slot], 1) * DAY_FACTOR[di]).ravel()
        parts.append(p)
    out = pd.concat(parts, ignore_index=True)
    out["insufficient"] = (out["dist_center_km"] > city.urban_radius_km).astype(int)
    out["raw_count_neigh3"] = np.tile(n3.ravel(), N_SLOTS)
    return out


def label_scores(future: pd.DataFrame, city: City = DEFAULT_CITY) -> np.ndarray:
    """Severity-weighted 3x3-neighbourhood incident score per (slot, cell) in the label period,
    normalised by day type so weekday and weekend scores share the same scale."""
    N_ROWS, N_COLS = city.n_rows, city.n_cols   # noqa: N806
    future = _clip_area(future, city)
    r, c = cell_of(future.latitude, future.longitude, city)
    s = incident_slots(future)
    g = np.zeros((N_SLOTS, N_ROWS, N_COLS))
    np.add.at(g, (s, r, c), incident_weight(future))
    return np.stack([_box_sum(g[i], 1) * DAY_FACTOR[split_slot(i)[1]] for i in range(N_SLOTS)])
