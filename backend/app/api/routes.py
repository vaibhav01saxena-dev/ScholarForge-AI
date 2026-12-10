from fastapi import APIRouter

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
    """Return foundation status and module availability."""
    return {
        "platform": "ScholarForge AI",
        "phase": "reference_and_project_foundation",
        "modules": {
            "project_report": {
                "name": "Project Report Generator",
                "status": "workspace_and_persistence_ready",
                "ai_enabled": False,
            },
            "research_paper": {
                "name": "Research Paper Generator",
                "status": "workspace_and_persistence_ready",
                "ai_enabled": False,
            },
        },
        "storage": {
            "database": "sqlite",
            "migration_target": "supabase",
        },
    }
