import asyncio
import logging
import shutil
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

import app.models  # noqa: F401  (register tables)
from app.ai.gateway import ai_available, model_name, provider, transcription_backend
from app.api import scim
from app.api.deps import current_user
from app.api.v1 import admin, assessments, auth, sessions, skills, sso, videos
from app.compliance.retention import purge_expired_frames, purge_expired_records
from app.core.config import get_settings
from app.core.db import Base, SessionLocal, engine
from app.core.observability import ObservabilityMiddleware, configure_logging, metrics_body
from app.cv.detector import detector_status
from app.sessions import hub
from app.sessions.orchestrator import SessionError
from app.skillgraph.service import SkillError

VERSION = "0.2.0"
log = logging.getLogger("skillos")


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    s = get_settings()
    if s.auto_create_schema:
        # Keeps local setup to one command. Production runs `alembic upgrade head` (see docs/deployment.md).
        Base.metadata.create_all(engine)
    if s.seed_demo_data:
        from app.seed.demo import seed

        with SessionLocal() as db:
            seed(db)
    log.info("SkillOS API %s starting (env=%s)", VERSION, s.env)
    tasks = [asyncio.create_task(_purge_periodically()), asyncio.create_task(hub.listen())]
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()


PURGE_INTERVAL_S = 6 * 3600


def _purge_once() -> None:
    with SessionLocal() as db:
        purge_expired_frames(db)
        purge_expired_records(db)


async def _purge_periodically() -> None:
    """Apply retention policies at startup and then every few hours.

    Safe with several replicas: every step is an idempotent delete."""
    while True:
        try:
            await asyncio.to_thread(_purge_once)
        except Exception:
            log.exception("retention purge failed")
        await asyncio.sleep(PURGE_INTERVAL_S)


app = FastAPI(title="SkillOS API", version=VERSION, lifespan=lifespan,
              description="Capture expert practical skills, guide learners, and verify competency from evidence.")

app.add_middleware(CORSMiddleware, allow_origins=get_settings().allowed_origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   allow_headers=["Authorization", "Content-Type", "X-Request-ID"], expose_headers=["X-Request-ID"])
app.add_middleware(ObservabilityMiddleware)

API = "/api/v1"
for r in (auth.router, sso.router, admin.router, skills.router, videos.router, sessions.router, assessments.router):
    app.include_router(r, prefix=API)
app.include_router(scim.router)


@app.exception_handler(SessionError)
async def _session_error(_: Request, e: SessionError):
    return JSONResponse({"detail": {"code": e.code, "message": e.message}}, status_code=e.status)


@app.exception_handler(SkillError)
async def _skill_error(_: Request, e: SkillError):
    return JSONResponse({"detail": {"message": e.message, **e.details}}, status_code=e.status)


@app.exception_handler(scim.ScimError)
async def _scim_error(_: Request, e: scim.ScimError):
    return scim.error_response(e)


@app.exception_handler(Exception)
async def _unhandled(request: Request, e: Exception):
    # Log the details; give the client only a reference it can quote to support.
    from app.core import context

    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "internal error", "request_id": context.request_id.get()}, status_code=500)


@app.get("/health", tags=["system"])
def health():
    """Liveness: the process is up. Doesn't touch dependencies, so a database blip doesn't restart every pod."""
    return {"status": "ok", "version": VERSION}


@app.get("/ready", tags=["system"])
def ready():
    """Readiness: the database (and Redis, if configured) answer. Load balancers route traffic only when this is 200."""
    checks: dict[str, str] = {}
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = f"error: {type(e).__name__}"
    url = get_settings().redis_url
    if url:
        try:
            from redis import Redis

            Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1).ping()
            checks["redis"] = "ok"
        except Exception as e:
            checks["redis"] = f"error: {type(e).__name__}"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "unavailable", "checks": checks}, status_code=200 if ok else 503)


@app.get("/metrics", include_in_schema=False)
def metrics():
    if not get_settings().metrics_enabled:
        return Response(status_code=404)
    body, media = metrics_body()
    return Response(body, media_type=media)


@app.get(f"{API}/system/capabilities", tags=["system"])
def capabilities(_=Depends(current_user)):
    """What is actually configured, so the UI can show limitations instead of pretending."""
    s = get_settings()
    return {"ai": ai_available(), "ai_provider": provider(), "ai_model": model_name(),
            "transcription": transcription_backend(), "detector": detector_status(),
            "ffmpeg": bool(shutil.which("ffmpeg")), "self_registration": s.allow_self_registration,
            "version": VERSION}


@app.get(f"{API}/system/public-config", tags=["system"])
def public_config():
    """Settings the sign-in page needs before anyone is signed in."""
    return {"self_registration": get_settings().allow_self_registration, "version": VERSION}
