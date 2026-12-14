from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router as api_router
from app.core.config import settings
from app.core.rate_limit import RateLimitMiddleware, trusted_networks
from app.db.database import ensure_storage_dirs, init_db
from app.services.job_lifecycle import drain_active_ai_tasks


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Refuse invalid auth profiles before opening or recovering any data.
    _ = settings.auth_mode
    trusted_networks(settings.trusted_proxy_cidrs)
    if "*" in settings.cors_origin_list:
        raise RuntimeError("Configure explicit browser origins.")
    ensure_storage_dirs()
    init_db()
    try:
        yield
    finally:
        await drain_active_ai_tasks(timeout_s=5.0)


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(RateLimitMiddleware, max_requests=180, window_seconds=60)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Retry-After", "X-Request-ID", "Server-Timing"],
)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Lightweight liveness check."""
    return {"status": "ok", "environment": settings.app_env}


app.include_router(api_router, prefix="/api/v1")
