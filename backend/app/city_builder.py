"""
Prepares a city's risk data on first use, in the background:

    1. fetch REAL police stations / hospitals / fire stations from OpenStreetMap (Overpass API)
    2. generate the SYNTHETIC incident dataset for the city (ml/generate_data.py - same documented method
       and SYNTHETIC labelling as Bengaluru, using the real police locations)
    3. train + evaluate the model with spatial cross-validation (ml/train.py)
    4. hot-load the new engine

Nothing is invented if step 1 fails: the city stays "failed" (retried after RETRY_AFTER_S) and the
API keeps answering "Insufficient Data". Disable with AURA_AUTO_BUILD_CITIES=0 and run the three
scripts with `--city <key>` instead (run.sh / run.ps1 --setup do this).
"""
from __future__ import annotations

import importlib.util
import os
import threading
import time
from datetime import datetime, timezone

from .config import BASE

ML_DIR = BASE.parent / "ml"
RETRY_AFTER_S = 600
_lock = threading.Lock()
_state: dict[str, dict] = {}


def _new():
    return {"state": "idle", "step": None, "started_at": None, "finished_at": None, "error": None, "failed_at": 0.0}


def status(key: str) -> dict:
    return dict(_state.get(key) or _new())


def _module(name):
    spec = importlib.util.spec_from_file_location(f"aura_ml_{name}", ML_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build(key: str):
    """Run the three pipeline steps for a city (blocking). Raises on failure."""
    st = _state.setdefault(key, _new())
    st["step"] = "downloading police & hospital locations (OpenStreetMap)"
    try:
        _module("fetch_resources").main(key)
    except SystemExit as e:
        raise RuntimeError("OpenStreetMap (Overpass API) returned too few police stations" if e.code == 2
                           else "could not download police / hospital locations from OpenStreetMap") from None
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"could not download police / hospital locations from OpenStreetMap: {e}") from None
    st["step"] = "generating the incident dataset"
    _module("generate_data").main(key)
    st["step"] = "training the risk model"
    _module("train").main(key)
    st["step"] = "loading the model"
    from .risk_engine import engine
    e = engine().reload_city(key)
    if e is None or not e.ready:
        raise RuntimeError(engine().errors.get(key) or (e and e.unavailable_reason) or "model failed to load")


def _run(key: str):
    st = _state[key]
    try:
        build(key)
        st.update(state="done", step=None, error=None, finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    except Exception as e:  # noqa: BLE001
        st.update(state="failed", step=None, error=str(e)[:300], failed_at=time.time())


def ensure(key: str, background: bool = True) -> dict:
    """Start preparing a city if it isn't ready/being prepared. Safe to call on every request."""
    if os.getenv("AURA_AUTO_BUILD_CITIES", "1") == "0":
        return status(key)
    from .risk_engine import engine
    e = engine().get(key)
    if e is not None and e.ready:
        return status(key)
    with _lock:
        st = _state.setdefault(key, _new())
        if st["state"] == "running":
            return dict(st)
        if st["state"] == "failed" and time.time() - st["failed_at"] < RETRY_AFTER_S:
            return dict(st)
        st.update(state="running", step="starting", error=None,
                  started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    if background:
        threading.Thread(target=_run, args=(key,), daemon=True, name=f"city-build-{key}").start()
    else:
        _run(key)
    return status(key)
