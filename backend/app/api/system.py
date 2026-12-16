"""Health, readiness, metrics and what this server has configured."""
import shutil

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app.ai.gateway import ai_available, model_name, provider, transcription_backend
from app.api.deps import current_user
from app.core.config import VERSION, get_settings
from app.core.db import engine
from app.core.observability import metrics_body
from app.cv.detector import detector_status

# Probes and metrics live at the root, where load balancers and Prometheus expect them;
# the two configuration endpoints are part of the versioned API.
router = APIRouter(tags=["system"])
API = "/api/v1"


@router.get("/health")
def health():
    """Liveness: the process is up. Doesn't touch dependencies, so a database blip doesn't restart every pod."""
    return {"status": "ok", "version": VERSION}


@router.get("/ready")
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


@router.get("/metrics", include_in_schema=False)
def metrics():
    if not get_settings().metrics_enabled:
        return Response(status_code=404)
    body, media = metrics_body()
    return Response(body, media_type=media)


@router.get(f"{API}/system/capabilities")
def capabilities(_=Depends(current_user)):
    """What is actually configured, so the UI can show limitations instead of pretending."""
    s = get_settings()
    return {"ai": ai_available(), "ai_provider": provider(), "ai_model": model_name(),
            "transcription": transcription_backend(), "detector": detector_status(),
            "ffmpeg": bool(shutil.which("ffmpeg")), "self_registration": s.allow_self_registration,
            "version": VERSION}


@router.get(f"{API}/system/public-config")
def public_config():
    """Settings the sign-in page needs before anyone is signed in."""
    return {"self_registration": get_settings().allow_self_registration, "version": VERSION}
