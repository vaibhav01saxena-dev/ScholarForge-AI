from contextlib import closing
import re
import sqlite3
import tempfile

from fastapi import APIRouter, HTTPException

from app.core.config import settings
from app.services.llm_service import get_ai_status

from app.api.auth_usage import router as auth_usage_router
from app.api.citations import router as citations_router
from app.api.documents import router as documents_router
from app.api.exports import router as exports_router
from app.api.papers import router as papers_router
from app.api.projects import router as projects_router
from app.api.references import router as references_router
from app.api.reports import router as reports_router
from app.api.repositories import router as repositories_router
from app.api.screenshots import router as screenshots_router

router = APIRouter()
router.include_router(auth_usage_router)
router.include_router(references_router)
router.include_router(projects_router)
router.include_router(screenshots_router)
router.include_router(repositories_router)
router.include_router(reports_router)
router.include_router(citations_router)
router.include_router(papers_router)
router.include_router(documents_router)
router.include_router(exports_router)


@router.get("/status")
def get_platform_status() -> dict[str, object]:
    """Workspace readiness. Optional AI configuration is not a live provider probe."""
    try:
        mode = settings.auth_mode
        if settings.use_postgres:
            from app.db.database import get_db

            with get_db() as db:
                for table in ("projects", "demo_sessions", "approved_users", "invite_codes"):
                    db.execute(f"SELECT 1 FROM {table} LIMIT 1")
            db_kind = "postgresql"
        else:
            with closing(sqlite3.connect(settings.db_path.resolve().as_uri() + "?mode=rw", uri=True, timeout=1)) as db:
                try:
                    db.execute("BEGIN IMMEDIATE")
                    for table in ("projects", "demo_sessions", "approved_users", "invite_codes"):
                        db.execute(f"SELECT 1 FROM {table} LIMIT 1")
                finally:
                    db.rollback()
            db_kind = "sqlite"
        if settings.use_object_storage:
            from app.services.object_storage import health_check as storage_health_check

            storage_health_check()
        for directory in (settings.uploads_dir, settings.data_dir / "exports"):
            with tempfile.TemporaryFile(dir=directory) as probe:
                probe.write(b"ok")
                probe.flush()
    except Exception:  # noqa: BLE001
        raise HTTPException(503, "Workspace storage or configuration unavailable.",
                            headers={"Retry-After": "3"}) from None
    providers = get_ai_status()
    configured = any(providers[p]["configured"] for p in ("gemini", "openai"))
    revision = settings.build_revision.strip()
    persistent_cloud = settings.use_postgres and settings.use_object_storage
    return {
        "platform": "ScholarForge AI", "ready": True, "version": settings.app_version,
        "revision": revision if re.fullmatch(r"[0-9a-fA-F]{7,64}", revision) else None,
        "auth_mode": mode,
        "persistence_mode": "persistent_cloud" if persistent_cloud else ("ephemeral_hosted" if settings.hosted_demo_mode else "persistent_local"),
        "website_capture_enabled": settings.allow_website_capture,
        "storage": {"database": db_kind, "object_storage": "s3" if settings.use_object_storage else "local", "ready": True},
        "modules": {k: {"status": "ready", "ai_enabled": configured}
                    for k in ("project_report", "research_paper")},
    }
