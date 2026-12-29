import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import errors
from .auth import current_user
from .config import get_settings
from .db import db
from .rate_limit import limit, limiter
from .routes import (
    assistant,
    audit,
    calendar,
    commitments,
    companies,
    conversations,
    dashboard,
    departments,
    extension,
    inbox,
    integrations,
    invitations,
    me,
    meetings,
    members,
    proposals,
    realtime,
    roles,
)
from .services.events import hub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("punct")
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.connect(settings)
    limiter.connect(settings.redis_url.get_secret_value() if settings.redis_url else None)
    hub.start(settings)
    yield
    await hub.stop()
    await limiter.close()
    await db.close()


production = settings.environment == "production"
app = FastAPI(
    title="Punct. API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None if production else "/docs",
    redoc_url=None,
    openapi_url=None if production else "/openapi.json",
)
errors.install(app)


@app.middleware("http")
async def request_log(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("unhandled error request_id=%s path=%s", request_id, request.url.path)
        response = JSONResponse(
            errors.body("internal", f"Something went wrong on our side. Reference {request_id}."),
            500,
        )
    response.headers["X-Request-Id"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers.setdefault("Cache-Control", "no-store")
    log.info(
        "%s %s %s %.0fms request_id=%s",
        request.method,
        "/v1/files/…" if request.url.path.startswith("/v1/files/") else request.url.path,
        response.status_code,
        (time.perf_counter() - start) * 1000,
        request_id,
    )
    return response


# Added last so it wraps everything, including error responses.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.web_url],
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["authorization", "content-type", "x-guest-session"],
    expose_headers=["x-request-id", "retry-after"],
    max_age=600,
)

signed_in = [Depends(current_user), Depends(limit("api", 300, 60))]
for module in (
    me, companies, departments, members, roles, audit, dashboard, conversations, commitments, inbox,
    proposals, calendar, meetings, assistant, integrations, extension, invitations,
):  # fmt: skip
    app.include_router(module.router, prefix="/v1", dependencies=signed_in)
app.include_router(integrations.account, prefix="/v1", dependencies=signed_in)
for module in (invitations, conversations, calendar, meetings, integrations):
    app.include_router(module.public, prefix="/v1")
app.include_router(realtime.router, prefix="/v1")


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok"}


@app.get("/ready", tags=["system"])
async def ready():
    """Healthy only when the database answers."""
    try:
        await db.pool.fetchval("select 1")
    except Exception:
        log.exception("readiness check failed")
        return JSONResponse({"status": "unavailable"}, 503)
    return {"status": "ready"}
