"""
Synthetic, statistically-calibrated incident dataset for a supported city (Bengaluru, Hyderabad).

    python ml/generate_data.py                    # Bengaluru -> backend/data/incidents.csv
    python ml/generate_data.py --city hyderabad   # -> backend/data/cities/hyderabad/incidents.csv

WHY SYNTHETIC?
  NCRB ("Crime in India") publishes only district / city-level yearly totals - there is
  no public incident-level dataset for Indian cities with latitude/longitude. To train a
  geographical model we therefore GENERATE incident points whose
    * yearly volume is scaled to NCRB's order of magnitude for the city,
    * spatial pattern follows real-world drivers (transit hubs, markets, nightlife areas,
      IT corridors, distance from police stations - which are REAL OSM locations),
    * temporal pattern follows typical hour / weekday / month profiles.
  Every record is tagged source = "SYNTHETIC" so the app never presents it as real
  crime data. Swap in a real CSV with the same columns and the rest of the pipeline works.

Output: backend/data/incidents.csv
"""
import json
import zlib
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.geo_features import CITIES, city_paths  # noqa: E402

DATA = ROOT / "backend" / "data"
RNG = np.random.default_rng(42)

# Reference: NCRB Crime in India reports a few thousand crimes against women per year for
# Bengaluru metropolitan city. Set this to the exact figure from the latest report you cite.
NCRB_ANNUAL_REFERENCE = 3900
YEARS = [2023, 2024, 2025]
YEARLY_GROWTH = 1.06            # mild upward trend in reporting
CITY_CENTER = (12.9716, 77.5946)

# (name, lat, lon, weight, spread_deg, night_factor, growth_in_2025)
HOTSPOTS = [
    ("Majestic / KSR Bus Stand", 12.9767, 77.5713, 1.00, 0.006, 1.6, 1.0),
    ("KR Market",                12.9647, 77.5776, 0.80, 0.005, 1.5, 1.0),
    ("Shivajinagar",             12.9857, 77.6057, 0.70, 0.005, 1.4, 1.0),
    ("MG Road / Brigade Road",   12.9737, 77.6080, 0.65, 0.005, 1.8, 1.0),
    ("Koramangala",              12.9352, 77.6245, 0.60, 0.008, 1.7, 1.1),
    ("Silk Board Junction",      12.9177, 77.6238, 0.45, 0.005, 1.2, 1.0),
    ("Marathahalli",             12.9569, 77.7011, 0.55, 0.007, 1.3, 1.3),
    ("Whitefield",               12.9698, 77.7500, 0.45, 0.010, 1.3, 1.5),
    ("Electronic City",          12.8452, 77.6602, 0.45, 0.010, 1.4, 1.4),
    ("Yeshwanthpur",             13.0285, 77.5409, 0.45, 0.006, 1.3, 1.0),
    ("Hebbal",                   13.0358, 77.5970, 0.35, 0.007, 1.2, 1.1),
    ("KR Puram",                 13.0076, 77.6950, 0.50, 0.007, 1.4, 1.2),
    ("Jayanagar",                12.9250, 77.5938, 0.30, 0.007, 1.0, 1.0),
    ("Banashankari",             12.9255, 77.5468, 0.30, 0.008, 1.1, 1.0),
    ("Indiranagar",              12.9719, 77.6412, 0.40, 0.006, 1.7, 1.0),
    ("Yelahanka",                13.1007, 77.5963, 0.25, 0.010, 1.2, 1.2),
    ("Kengeri",                  12.9081, 77.4826, 0.25, 0.009, 1.3, 1.3),
    ("Bommanahalli",             12.9030, 77.6240, 0.30, 0.007, 1.3, 1.1),
    ("Peenya Industrial Area",   13.0329, 77.5273, 0.35, 0.010, 1.6, 1.0),
    ("Hennur / Kalyan Nagar",    13.0280, 77.6400, 0.25, 0.008, 1.3, 1.4),
]
# Hyderabad: real neighbourhood centres (approximate coordinates). Weights encode typical drivers
# (transit hubs, markets, nightlife, IT corridors) - they are modelling assumptions, not crime records.
HYDERABAD_HOTSPOTS = [
    ("Secunderabad Railway Station",   17.4337, 78.5016, 1.00, 0.006, 1.6, 1.0),
    ("MGBS / Imlibun Bus Station",     17.3784, 78.4825, 0.90, 0.005, 1.6, 1.0),
    ("Charminar / Laad Bazaar",        17.3616, 78.4747, 0.80, 0.005, 1.4, 1.0),
    ("Koti / Sultan Bazar",            17.3850, 78.4867, 0.70, 0.005, 1.4, 1.0),
    ("Nampally / Abids",               17.3920, 78.4720, 0.60, 0.005, 1.4, 1.0),
    ("Ameerpet",                       17.4375, 78.4482, 0.70, 0.006, 1.5, 1.0),
    ("Kukatpally / KPHB",              17.4849, 78.4138, 0.60, 0.008, 1.4, 1.2),
    ("Miyapur",                        17.4968, 78.3614, 0.45, 0.008, 1.3, 1.3),
    ("HITEC City / Madhapur",          17.4483, 78.3915, 0.55, 0.008, 1.5, 1.3),
    ("Gachibowli",                     17.4401, 78.3489, 0.45, 0.009, 1.4, 1.4),
    ("Kondapur",                       17.4699, 78.3578, 0.35, 0.008, 1.3, 1.3),
    ("Jubilee Hills / Banjara Hills",  17.4239, 78.4200, 0.40, 0.008, 1.8, 1.0),
    ("Begumpet",                       17.4447, 78.4664, 0.35, 0.006, 1.3, 1.0),
    ("Dilsukhnagar",                   17.3687, 78.5247, 0.65, 0.006, 1.4, 1.1),
    ("LB Nagar",                       17.3457, 78.5522, 0.50, 0.007, 1.4, 1.2),
    ("Uppal",                          17.4058, 78.5591, 0.45, 0.007, 1.3, 1.2),
    ("Mehdipatnam",                    17.3959, 78.4383, 0.45, 0.006, 1.3, 1.0),
    ("Malakpet",                       17.3730, 78.5000, 0.40, 0.006, 1.3, 1.0),
    ("Tolichowki",                     17.4000, 78.4150, 0.30, 0.007, 1.3, 1.1),
    ("Lakdikapul",                     17.4040, 78.4650, 0.30, 0.005, 1.2, 1.0),
    ("Tarnaka / Habsiguda",            17.4180, 78.5400, 0.30, 0.007, 1.2, 1.1),
]
CITY_PROFILES = {
    # NCRB_ANNUAL_REFERENCE: order of magnitude of crimes against women per year in the city -
    # set it to the exact figure of the report you cite.
    "bengaluru": {"ncrb": 3900, "hotspots": None, "disc_km": 13.5, "id_prefix": "INC"},
    "hyderabad": {"ncrb": 2600, "hotspots": HYDERABAD_HOTSPOTS, "disc_km": 17.0, "id_prefix": "HYD"},
}
BACKGROUND_SHARE = 0.18         # incidents spread over the whole urban area

# category: (share, severity probabilities for 1..5, hour profile key)
CATEGORIES = {
    "Verbal harassment / eve-teasing": (0.24, [0.35, 0.40, 0.20, 0.05, 0.00], "evening"),
    "Stalking":                        (0.13, [0.10, 0.35, 0.40, 0.15, 0.00], "evening"),
    "Chain / bag snatching":           (0.17, [0.05, 0.30, 0.45, 0.18, 0.02], "day_evening"),
    "Sexual harassment / molestation": (0.18, [0.00, 0.10, 0.35, 0.40, 0.15], "night"),
    "Physical assault":                (0.12, [0.00, 0.05, 0.30, 0.45, 0.20], "night"),
    "Cyber-linked offline threat":     (0.07, [0.20, 0.40, 0.30, 0.10, 0.00], "day"),
    "Kidnapping / abduction attempt":  (0.04, [0.00, 0.00, 0.10, 0.40, 0.50], "night"),
    "Theft (personal)":                (0.05, [0.40, 0.40, 0.20, 0.00, 0.00], "day"),
}

HOURS = np.arange(24)


def _profile(peaks):
    p = np.full(24, 0.15)
    for h, w, s in peaks:
        d = np.minimum(np.abs(HOURS - h), 24 - np.abs(HOURS - h))
        p += w * np.exp(-0.5 * (d / s) ** 2)
    return p / p.sum()


HOUR_PROFILES = {
    "day":         _profile([(11, 1.0, 3), (16, 0.8, 2)]),
    "day_evening": _profile([(10, 0.6, 2), (19, 1.0, 2.5)]),
    "evening":     _profile([(9, 0.5, 1.5), (19, 1.0, 2), (22, 0.5, 1.5)]),
    "night":       _profile([(21, 1.0, 2), (0, 0.9, 2), (3, 0.3, 1.5)]),
}
DOW_W = np.array([0.95, 0.92, 0.93, 0.97, 1.10, 1.15, 0.98])        # Mon..Sun
MONTH_W = np.array([0.95, 0.92, 0.98, 1.00, 1.03, 0.97, 0.95, 1.00, 1.03, 1.10, 1.08, 1.12])


def time_of_day(h):
    if 6 <= h < 12:
        return "morning"
    if 12 <= h < 18:
        return "afternoon"
    if 18 <= h < 22:
        return "evening"
    return "night"


def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def main(city_key="bengaluru"):
    city = CITIES[city_key]
    prof = CITY_PROFILES[city_key]
    data_dir = city_paths(ROOT / "backend", city)[0]
    hotspots = prof["hotspots"] or HOTSPOTS
    center = city.center if city_key != "bengaluru" else CITY_CENTER
    rng = np.random.default_rng(42 if city_key == "bengaluru" else zlib.crc32(city_key.encode()))   # reproducible
    res = json.loads((data_dir / "resources.json").read_text(encoding="utf-8"))["resources"]
    police = np.array([(r["lat"], r["lon"]) for r in res if r["type"] == "police"])

    cats = list(CATEGORIES)
    cat_p = np.array([CATEGORIES[c][0] for c in cats])
    cat_p /= cat_p.sum()

    rows = []
    for yi, year in enumerate(YEARS):
        n_target = int(prof["ncrb"] * YEARLY_GROWTH ** yi)
        hs_w = np.array([h[3] * (h[6] if year == 2025 else 1.0 + (h[6] - 1) * 0.4 * yi) for h in hotspots])
        hs_w /= hs_w.sum()
        made = 0
        while made < n_target:
            # --- location -------------------------------------------------------------
            if rng.random() < BACKGROUND_SHARE:
                r = prof["disc_km"] * np.sqrt(rng.random())   # km, uniform in disc
                th = rng.random() * 2 * np.pi
                lat = center[0] + (r / 111.0) * np.sin(th)
                lon = center[1] + (r / (111.32 * np.cos(np.radians(center[0])))) * np.cos(th)
                hs = None
            else:
                k = rng.choice(len(hotspots), p=hs_w)
                hs = hotspots[k]
                lat = rng.normal(hs[1], hs[4])
                lon = rng.normal(hs[2], hs[4])
            # police-presence deterrence (rejection sampling against nearest REAL station)
            dmin = haversine_km(lat, lon, police[:, 0], police[:, 1]).min()
            if rng.random() < 0.45 * np.exp(-dmin / 0.5):
                continue

            # --- category, time ---------------------------------------------------------
            cat = cats[rng.choice(len(cats), p=cat_p)]
            share, sev_p, hour_key = CATEGORIES[cat]          # (don't shadow the city profile `prof`)
            hp = HOUR_PROFILES[hour_key].copy()
            if hs is not None:                               # nightlife / transit hubs
                night = (HOURS >= 20) | (HOURS < 5)
                hp[night] *= hs[5]
                hp /= hp.sum()
            hour = int(rng.choice(24, p=hp))
            month = int(rng.choice(12, p=MONTH_W / MONTH_W.sum())) + 1
            for _ in range(10):                              # day with weekday weighting
                day = int(rng.integers(1, 29 if month == 2 else 31))
                dt = datetime(year, month, day, hour, int(rng.integers(0, 60)))
                if rng.random() < DOW_W[dt.weekday()] / DOW_W.max():
                    break
            sev = int(rng.choice(5, p=sev_p)) + 1
            if hour >= 22 or hour < 5:
                sev = min(5, sev + int(rng.random() < 0.2))
            reported = dt + timedelta(hours=float(rng.gamma(1.5, 6 if sev >= 4 else 14)))
            verified = rng.random() < (0.62 + 0.06 * sev)

            nearest = min(hotspots, key=lambda h: (h[1] - lat) ** 2 + (h[2] - lon) ** 2)
            rows.append({
                "incident_date": dt.date().isoformat(),
                "incident_time": dt.strftime("%H:%M"),
                "latitude": round(float(lat), 6),
                "longitude": round(float(lon), 6),
                "incident_category": cat,
                "severity": sev,
                "reported_at": reported.isoformat(timespec="minutes"),
                "location": nearest[0],
                "source": "SYNTHETIC (calibrated to NCRB city-level scale)",
                "verification_status": "verified" if verified else "unverified",
                "time_of_day": time_of_day(hour),
                "day_of_week": dt.strftime("%A"),
                "hour": hour,
            })
            made += 1

    df = pd.DataFrame(rows).sort_values(["incident_date", "incident_time"]).reset_index(drop=True)
    df.insert(0, "incident_id", [f"{prof['id_prefix']}-{i:06d}" for i in range(1, len(df) + 1)])
    df.to_csv(data_dir / "incidents.csv", index=False)
    print(f"Wrote {len(df)} incidents -> {data_dir / 'incidents.csv'}")
    print(df.groupby(df.incident_date.str[:4]).size().to_string())
    print(df.verification_status.value_counts().to_string())


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="bengaluru", choices=sorted(CITIES))
    main(ap.parse_args().city)
