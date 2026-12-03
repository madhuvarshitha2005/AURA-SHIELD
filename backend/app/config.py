import os
import secrets
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parents[1]          # backend/
DATA_DIR = BASE / "data"
MODEL_DIR = BASE / "models"
STATIC_DIR = BASE / "static"                         # built React app
DB_PATH = Path(os.getenv("AURA_DB", BASE / "aura_shield.db"))


def _load_dotenv():
    """Minimal .env loader (backend/.env) so API keys stay out of source code."""
    f = BASE / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

_secret_file = BASE / ".jwt_secret"
if os.getenv("AURA_JWT_SECRET"):
    JWT_SECRET = os.environ["AURA_JWT_SECRET"]
else:
    if not _secret_file.exists():
        _secret_file.write_text(secrets.token_urlsafe(48))
    JWT_SECRET = _secret_file.read_text().strip()
JWT_ALG = "HS256"
JWT_HOURS = float(os.getenv("AURA_JWT_HOURS", 24))

# The incident data and time-of-day model use local (Bengaluru) time, whatever the server clock is.
LOCAL_TZ = ZoneInfo(os.getenv("AURA_TZ", "Asia/Kolkata"))


def local_now() -> datetime:
    return datetime.now(LOCAL_TZ)


# Absolute base URL used inside SMS / e-mail links (contacts open these on their phones)
PUBLIC_URL = os.getenv("AURA_PUBLIC_URL", "http://localhost:8000").rstrip("/")
DEV_MODE = os.getenv("AURA_DEV_MODE", "0") == "1"   # shows password-reset tokens when no e-mail provider exists

# Journey monitoring
DEVIATION_THRESHOLD_M = float(os.getenv("AURA_DEVIATION_M", 250))
DEVIATION_WARN_PINGS = 2           # consecutive off-route pings before the user is asked
DEVIATION_ESCALATE_PINGS = 4       # consecutive off-route pings (no "I'm OK") before contacts are told
DEVIATION_SNOOZE_MIN = 5           # "I'm OK" suppresses deviation prompts for this long
ARRIVAL_RADIUS_M = 80
MAX_USABLE_ACCURACY_M = 150        # GPS fixes worse than this are not used for deviation decisions
ESCALATION_GRACE_MIN = float(os.getenv("AURA_GRACE_MIN", 2))      # missed journey check-in -> notify contacts
SOS_AUTO_MIN = float(os.getenv("AURA_SOS_AUTO_MIN", 5))           # missed journey check-in -> auto SOS
PING_RETENTION_HOURS = 24                                        # location history kept after journey end
WORKER_INTERVAL_S = float(os.getenv("AURA_WORKER_INTERVAL_S", 10))

# Routing: OSRM-compatible endpoints. The public FOSSGIS servers are for light use only - point these
# at your own OSRM instance (or a commercial OSRM host) in production.
OSRM = {
    "walk": os.getenv("AURA_OSRM_WALK_URL", "https://routing.openstreetmap.de/routed-foot/route/v1/driving"),
    "drive": os.getenv("AURA_OSRM_DRIVE_URL", "https://routing.openstreetmap.de/routed-car/route/v1/driving"),
}

# ---------------------------------------------------------------- map tiles / geocoding
# AURA_MAP_PROVIDER = auto | maptiler | stadia | carto | osm
#   auto     -> maptiler if MAPTILER_API_KEY is set, else stadia if STADIA_API_KEY is set, else carto
#   maptiler -> needs MAPTILER_API_KEY   (recommended for production; restrict the key to your domain)
#   stadia   -> needs STADIA_API_KEY     (or domain authentication in the Stadia dashboard)
#   carto    -> CARTO Voyager basemap, no key; free tier has usage limits - development / small deployments
#   osm      -> tile.openstreetmap.org; volunteer-run, light use only, requires a Referer (sent by the app)
MAP_PROVIDERS = {
    "maptiler": {"label": "MapTiler Streets", "key_env": "MAPTILER_API_KEY",
                 "tile_url": "https://api.maptiler.com/maps/streets-v2/256/{z}/{x}/{y}.png?key={key}",
                 "attribution": '<a href="https://www.maptiler.com/copyright/" target="_blank">&copy; MapTiler</a> '
                                '<a href="https://www.openstreetmap.org/copyright" target="_blank">&copy; OpenStreetMap contributors</a>',
                 "max_zoom": 20, "production_ready": True},
    "stadia": {"label": "Stadia OSM Bright", "key_env": "STADIA_API_KEY", "key_optional": True,
               "tile_url": "https://tiles.stadiamaps.com/tiles/osm_bright/{z}/{x}/{y}{r}.png{keyq}",
               "attribution": '&copy; <a href="https://stadiamaps.com/" target="_blank">Stadia Maps</a> '
                              '&copy; <a href="https://openmaptiles.org/" target="_blank">OpenMapTiles</a> '
                              '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a>',
               "max_zoom": 20, "production_ready": True},
    "carto": {"label": "CARTO Voyager", "key_env": None,
              "tile_url": "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png",
              "attribution": '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a> '
                             'contributors &copy; <a href="https://carto.com/attributions" target="_blank">CARTO</a>',
              "subdomains": "abcd", "max_zoom": 20, "production_ready": False,
              "note": "CARTO basemaps are free within CARTO's usage limits. Set MAPTILER_API_KEY for production."},
    "osm": {"label": "OpenStreetMap", "key_env": None,
            "tile_url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "attribution": '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a> contributors',
            "max_zoom": 19, "production_ready": False,
            "note": "Volunteer-run tiles for light use only (OSM Tile Usage Policy)."},
}


def map_provider_config() -> dict:
    want = os.getenv("AURA_MAP_PROVIDER", "auto").strip().lower()
    if want == "auto":
        want = "maptiler" if os.getenv("MAPTILER_API_KEY") else "stadia" if os.getenv("STADIA_API_KEY") else "carto"
    p = MAP_PROVIDERS.get(want)
    if p is None:
        return {"provider": want, "status": "config_error",
                "message": f"Unknown AURA_MAP_PROVIDER '{want}'. Use one of: auto, {', '.join(MAP_PROVIDERS)}."}
    key = os.getenv(p["key_env"]) if p.get("key_env") else None
    out = {"provider": want, "label": p["label"], "attribution": p["attribution"], "max_zoom": p["max_zoom"],
           "subdomains": p.get("subdomains", "abc"), "production_ready": p["production_ready"],
           "note": p.get("note"), "status": "ok",
           "geocoder_url": os.getenv("AURA_GEOCODER_URL", "https://photon.komoot.io/api/"), "geocoder": "photon",
           "geocoder_country": os.getenv("AURA_GEOCODER_COUNTRY", "in"),
           "routing": {"walk": OSRM["walk"].split("/route/")[0], "drive": OSRM["drive"].split("/route/")[0]}}
    if p.get("key_env") and not key and not p.get("key_optional"):
        out.update(status="config_missing", tile_url=None, required_env=p["key_env"],
                   message=f"{p['label']} needs an API key. Set {p['key_env']} in backend/.env and restart the server.")
        return out
    out["tile_url"] = p["tile_url"].replace("{key}", key or "").replace("{keyq}", f"?api_key={key}" if key else "")
    if want == "maptiler" and key and not os.getenv("AURA_GEOCODER_URL"):
        # same browser key powers MapTiler's geocoding API (search suggestions)
        out["geocoder"] = "maptiler"
        out["geocoder_url"] = f"https://api.maptiler.com/geocoding/{{q}}.json?key={key}"
    return out


ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")

HELPLINES = [
    {"name": "Emergency (ERSS)", "number": "112"},
    {"name": "Women Helpline", "number": "1091"},
    {"name": "Women Helpline (Domestic abuse)", "number": "181"},
    {"name": "Police", "number": "100"},
    {"name": "Ambulance", "number": "108"},
    {"name": "Cyber Crime Helpline", "number": "1930"},
]
