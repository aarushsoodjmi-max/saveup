import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    account,
    achievements,
    admin,
    admin_security,
    auth,
    auto_save,
    calendar,
    challenges,
    dashboard,
    emergency_contacts,
    goals,
    meta,
    notifications,
    payments,
    public_approvals,
    transactions,
    users,
    withdrawals,
)
from app.api.v1 import settings as settings_api
from app.core import redis as redis_module
from app.core.config import settings
from app.core.database import engine
from app.core.error_handlers import register_exception_handlers
from app.core.middleware import (
    BodySizeLimitMiddleware,
    ProxyHeadersMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
    configure_logging,
)
from app.core.rate_limit_middleware import RateLimitMiddleware

configure_logging(settings.log_level)
logger = logging.getLogger("saveup.startup")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Startup: verify (but don't hard-fail on) DB/Redis connectivity so
    # a misconfigured deployment is loud in the logs immediately rather
    # than surfacing as a mysterious 500 on the first request.
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        logger.info("Database connection OK")
    except Exception:
        logger.exception("Database connection FAILED at startup")

    if redis_module.ping():
        logger.info("Redis connection OK")
    else:
        logger.error("Redis connection FAILED at startup")

    logger.info("%s v%s starting in %s mode", settings.app_name, settings.app_version, settings.environment)
    yield
    logger.info("%s shutting down", settings.app_name)


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# --- Middleware (order matters: outermost added last is outermost) ---
# Innermost, so a 429 still gets CORS headers and a request id.
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(ProxyHeadersMiddleware)

# --- Exception handlers ---
register_exception_handlers(app)

# --- Routers ---
API_PREFIX = settings.api_v1_prefix
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(users.router, prefix=API_PREFIX)
app.include_router(goals.router, prefix=API_PREFIX)
app.include_router(emergency_contacts.router, prefix=API_PREFIX)
app.include_router(payments.router, prefix=API_PREFIX)
app.include_router(transactions.router, prefix=API_PREFIX)
app.include_router(withdrawals.router, prefix=API_PREFIX)
app.include_router(notifications.router, prefix=API_PREFIX)
app.include_router(achievements.router, prefix=API_PREFIX)
app.include_router(challenges.router, prefix=API_PREFIX)
app.include_router(dashboard.router, prefix=API_PREFIX)
app.include_router(public_approvals.router, prefix=API_PREFIX)
app.include_router(settings_api.router, prefix=API_PREFIX)
app.include_router(calendar.router, prefix=API_PREFIX)
app.include_router(auto_save.router, prefix=API_PREFIX)
app.include_router(account.router, prefix=API_PREFIX)
app.include_router(meta.router, prefix=API_PREFIX)
app.include_router(admin.router, prefix=API_PREFIX)
app.include_router(admin_security.router, prefix=API_PREFIX)


@app.get("/")
def root():
    return {"message": "SaveUp API is running 🚀", "version": settings.app_version}


def _dependency_status() -> tuple[bool, bool]:
    db_ok = True
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
    except Exception:
        db_ok = False
    return db_ok, redis_module.ping()


@app.get("/health/live")
def health_live():
    """Liveness: the process is up and serving. Never touches dependencies,
    so an orchestrator doesn't restart the API just because MySQL blipped.
    """
    return {"status": "alive"}


@app.get("/health/ready")
@app.get("/health", include_in_schema=False)
def health_ready():
    """Readiness: MySQL and Redis are reachable. Returns 503 when either
    is down so load balancers stop routing traffic here.
    """
    db_ok, redis_ok = _dependency_status()
    healthy = db_ok and redis_ok
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "ok" if healthy else "degraded",
            "database": "up" if db_ok else "down",
            "redis": "up" if redis_ok else "down",
            "version": settings.app_version,
            "environment": settings.environment,
        },
    )
