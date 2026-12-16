import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import app.models  # noqa: F401  (register tables)
from app.api import scim, system
from app.api.v1 import admin, assessments, auth, sessions, skills, sso, videos
from app.compliance.retention import purge_periodically
from app.core import context
from app.core.config import VERSION, get_settings
from app.core.db import Base, SessionLocal, engine
from app.core.observability import ObservabilityMiddleware, configure_logging
from app.identity.accounts import AccountError
from app.sessions import hub
from app.sessions.orchestrator import SessionError
from app.skillgraph.service import SkillError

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
    tasks = [asyncio.create_task(purge_periodically()), asyncio.create_task(hub.listen())]
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()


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
app.include_router(system.router)


@app.exception_handler(SessionError)
async def _session_error(_: Request, e: SessionError):
    return JSONResponse({"detail": {"code": e.code, "message": e.message}}, status_code=e.status)


@app.exception_handler(SkillError)
async def _skill_error(_: Request, e: SkillError):
    return JSONResponse({"detail": {"message": e.message, **e.details}}, status_code=e.status)


@app.exception_handler(AccountError)
async def _account_error(_: Request, e: AccountError):
    return JSONResponse({"detail": e.message}, status_code=e.status)


@app.exception_handler(scim.ScimError)
async def _scim_error(_: Request, e: scim.ScimError):
    return scim.error_response(e)


@app.exception_handler(Exception)
async def _unhandled(request: Request, e: Exception):
    # Log the details; give the client only a reference it can quote to support.
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "internal error", "request_id": context.request_id.get()}, status_code=500)
