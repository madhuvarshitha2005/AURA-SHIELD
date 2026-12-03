"""
AURA-SHIELD API - FastAPI application.

Run:  uvicorn app.main:app --reload   (from the backend/ folder)
Docs: http://localhost:8000/docs
"""
from __future__ import annotations

import asyncio
import mimetypes
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import account, activity, assistant, checkins, city_builder, geo, notify, push, risk_api, safety, worker
from .config import DEV_MODE, PUBLIC_URL, STATIC_DIR, map_provider_config
from .db import init_db
from .risk_engine import engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    engine()                                   # load model + precompute predictions
    assistant.kb()                             # build the retrieval index
    # prepare every supported city in the background right away (first use would otherwise wait ~2 min);
    # needs internet for the OpenStreetMap download - failures are retried, nothing is invented meanwhile
    if os.getenv("AURA_PRELOAD_CITIES", "1") == "1" and os.getenv("AURA_DISABLE_WORKER") != "1":
        for c in engine().cities():
            if c["status"] != "ready":
                city_builder.ensure(c["key"])
    task = None
    if os.getenv("AURA_DISABLE_WORKER") != "1":
        task = asyncio.create_task(worker.worker_loop())
    yield
    if task:
        task.cancel()


app = FastAPI(title="AURA-SHIELD API", version="2.0.0",
              description="AI-Powered Predictive Women's Safety & Threat-Aware Companion System",
              lifespan=lifespan)
origins = [o.strip() for o in os.getenv("AURA_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    # strict-origin-when-cross-origin: cross-origin requests (map tiles, geocoder) receive only the ORIGIN,
    # never the path - so /share/<token> links cannot leak, while tile servers that require a Referer
    # (OpenStreetMap's tile usage policy) keep working. "no-referrer" caused HTTP 403 "Access blocked" tiles.
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(self)")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    print("Unhandled error:", repr(exc))
    return JSONResponse(status_code=500, content={"detail": "Internal server error - the action did not complete."})


for r in (account.router, safety.router, checkins.router, assistant.router, risk_api.router, activity.router, push.router,
          geo.router):
    app.include_router(r)


@app.get("/api/health", tags=["meta"])
def health():
    eng = engine()
    return {"status": "ok", "model_ready": eng.ready, "model_version": eng.model_version,
            "model_trained_at": eng.model_trained_at, "incidents": int(len(eng.incidents)),
            "resources": len(eng.resources), "worker": worker.last_run,
            "worker_enabled": os.getenv("AURA_DISABLE_WORKER") != "1"}


@app.post("/api/notify/twilio-status", tags=["meta"], include_in_schema=False)
async def twilio_status(request: Request):
    """Twilio delivery receipts (StatusCallback). Signature-verified; updates accepted -> sent -> delivered/failed."""
    # parsed by hand: avoids the python-multipart dependency (its absence crashed this endpoint)
    from urllib.parse import parse_qsl
    form = dict(parse_qsl((await request.body()).decode("utf-8", "replace"), keep_blank_values=True))
    url = f"{PUBLIC_URL}/api/notify/twilio-status"
    if not notify.twilio_signature_valid(url, form, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(403, "Invalid Twilio signature")
    from .db import get_db as _gdb
    with _gdb() as con:
        result = notify.apply_twilio_status(con, form.get("MessageSid", ""), form.get("MessageStatus", ""), form.get("ErrorCode"))
    return {"ok": True, "result": result}


@app.get("/api/config/map", tags=["meta"])
def map_config():
    """Public map configuration for the frontend (tile provider, geocoder, routing). Contains only
    browser-side keys (MapTiler/Stadia keys are designed to be public and must be domain-restricted)."""
    return map_provider_config()


@app.get("/api/config/status", tags=["meta"])
def config_status():
    """Which optional external services are configured (no secrets are returned)."""
    eng = engine()
    return {
        "llm": {"provider": "anthropic", "configured": bool(os.getenv("ANTHROPIC_API_KEY"))},
        "notifications": notify.providers_status(),
        "web_push": {"configured": push.available(), "note": "VAPID keys are generated locally; browsers deliver via their push services"},
        "model": {"ready": eng.ready, "version": eng.model_version, "reason": eng.unavailable_reason},
        "maps": {k: v for k, v in map_provider_config().items() if k not in ("tile_url", "geocoder_url")},   # no keys
        "public_url": PUBLIC_URL, "dev_mode": DEV_MODE,
    }


# ---------------------------------------------------------------- serve built frontend (single-command run)
mimetypes.add_type("application/manifest+json", ".webmanifest")
if (STATIC_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = (STATIC_DIR / path).resolve()
        if path and f.is_file() and STATIC_DIR.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(STATIC_DIR / "index.html")
