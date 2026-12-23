from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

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


_is_prod = settings.app_env.strip().lower() == "production"
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(RateLimitMiddleware, max_requests=180, window_seconds=60)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=[
        "Retry-After",
        "X-Request-ID",
        "Server-Timing",
        "Content-Disposition",
        "X-ScholarForge-Partial-Results",
        "X-ScholarForge-Provider-Warnings",
    ],
)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Lightweight liveness check."""
    return {"status": "ok", "environment": settings.app_env}


app.include_router(api_router, prefix="/api/v1")


def _mount_static_frontend(target_app: FastAPI) -> None:
    raw_dir = (settings.serve_static_dir or "").strip()
    if not raw_dir:
        return
    static_root = Path(raw_dir).resolve()
    if not (static_root.is_dir() and (static_root / "index.html").is_file()):
        return

    next_assets = static_root / "_next"
    if next_assets.is_dir():
        target_app.mount("/_next", StaticFiles(directory=str(next_assets)), name="next_assets")

    @target_app.get("/{full_path:path}", include_in_schema=False)
    def serve_static_route(full_path: str):
        if full_path.startswith(("api/", "health", "docs", "redoc", "openapi.json")):
            raise HTTPException(status_code=404, detail="Not found.")
        rel = full_path.strip("/")
        candidates = (
            [static_root / "index.html"]
            if not rel
            else [
                static_root / rel,
                static_root / f"{rel}.html",
                static_root / rel / "index.html",
            ]
        )
        for cand in candidates:
            try:
                resolved = cand.resolve()
                resolved.relative_to(static_root)
            except (OSError, ValueError):
                continue
            if resolved.is_file():
                return FileResponse(resolved)
        not_found = static_root / "404.html"
        if not_found.is_file():
            return FileResponse(not_found, status_code=404)
        raise HTTPException(status_code=404, detail="Page not found.")


_mount_static_frontend(app)
