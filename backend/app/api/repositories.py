import asyncio
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.core.auth import AuthUser, get_current_user
from app.core.config import settings
from app.core.resources import acquire_heavy_slot, read_upload_bounded
from app.db.database import ensure_storage_dirs, get_db
from app.services.usage_limits import check_and_consume_upload_quota, check_storage_quota
from app.schemas.models import (
    RepoAnalysisResponse,
    RepoAnalysisUpdateRequest,
    RepoAnalyzeUrlRequest,
    WorkspaceType,
)
from app.services.pdf_analyzer import sanitize_filename
from app.services.repo_analyzer import (
    analyze_extracted_repo,
    download_github_zip,
    safe_extract_zip,
)
from app.services.security import require_authorization

router = APIRouter(prefix="/repositories", tags=["repositories"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_response(row: dict) -> RepoAnalysisResponse:
    return RepoAnalysisResponse(
        id=row["id"],
        workspace_type=row["workspace_type"],
        project_id=row["project_id"],
        source_type=row["source_type"],
        source_label=row["source_label"],
        readme_summary=row["readme_summary"],
        directory_tree=json.loads(row["directory_tree_json"]),
        dependencies=json.loads(row["dependencies_json"]),
        architecture_summary=row["architecture_summary"],
        api_endpoints=json.loads(row["api_endpoints_json"]),
        database_models=json.loads(row["database_models_json"]),
        implemented_features=json.loads(row["implemented_features_json"]),
        files_scanned=row["files_scanned"],
        files_skipped=row["files_skipped"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _verify_project(project_id: str, workspace_type: WorkspaceType, user_id: str) -> None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT workspace_type FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Associated project not found.")
    if row["workspace_type"] != workspace_type:
        raise HTTPException(
            status_code=400,
            detail="Project does not belong to the specified workspace.",
        )


def _store_analysis(
    user_id: str,
    workspace_type: WorkspaceType,
    project_id: str,
    result,
) -> RepoAnalysisResponse:
    repo_id = f"repo_{uuid4().hex[:12]}"
    now = _now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO repository_analyses (
                id, user_id, workspace_type, project_id, source_type, source_label,
                readme_summary, directory_tree_json, dependencies_json,
                architecture_summary, api_endpoints_json, database_models_json,
                implemented_features_json, files_scanned, files_skipped,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                repo_id,
                user_id,
                workspace_type,
                project_id,
                result.source_type,
                result.source_label,
                result.readme_summary,
                json.dumps(result.directory_tree),
                json.dumps(result.dependencies),
                result.architecture_summary,
                json.dumps(result.api_endpoints),
                json.dumps(result.database_models),
                json.dumps(result.implemented_features),
                result.files_scanned,
                result.files_skipped,
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM repository_analyses WHERE id = ?", (repo_id,)
        ).fetchone()
    return _row_to_response(dict(row))


@router.get("", response_model=list[RepoAnalysisResponse])
def list_repository_analyses(
    workspace_type: WorkspaceType = Query(...),
    project_id: str = Query(...),
    user: AuthUser = Depends(get_current_user),
) -> list[RepoAnalysisResponse]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM repository_analyses
            WHERE user_id = ? AND workspace_type = ? AND project_id = ?
            ORDER BY created_at DESC
            """,
            (user.id, workspace_type, project_id),
        ).fetchall()
        return [_row_to_response(dict(r)) for r in rows]


@router.post(
    "/analyze-url",
    response_model=RepoAnalysisResponse,
    status_code=status.HTTP_201_CREATED,
)
async def analyze_github_url(
    payload: RepoAnalyzeUrlRequest,
    user: AuthUser = Depends(get_current_user),
) -> RepoAnalysisResponse:
    ensure_storage_dirs()
    _verify_project(payload.project_id, payload.workspace_type, user.id)
    check_and_consume_upload_quota(user.id)

    async with acquire_heavy_slot(user.id, "repository analysis"):
        with tempfile.TemporaryDirectory(dir=settings.uploads_dir / "repositories") as tmp_dir:
            tmp_path = Path(tmp_dir)
            zip_path = tmp_path / "repo.zip"
            extract_dir = tmp_path / "extracted"

            try:
                owner, repo = await download_github_zip(
                    payload.repo_url, zip_path, payload.authorized
                )

                def _extract_and_analyze():
                    scanned, skipped = safe_extract_zip(zip_path, extract_dir)
                    return analyze_extracted_repo(
                        extract_dir=extract_dir,
                        source_type="github_url",
                        source_label=f"github.com/{owner}/{repo}",
                        files_scanned=scanned,
                        files_skipped=skipped,
                    )

                result = await asyncio.wait_for(
                    anyio.to_thread.run_sync(_extract_and_analyze),
                    timeout=settings.heavy_operation_timeout_seconds,
                )
            except TimeoutError as exc:
                raise HTTPException(status_code=504, detail="Repository analysis timed out.") from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(
                    status_code=500, detail=f"Repository analysis failed: {exc}"
                ) from exc

    return _store_analysis(user.id, payload.workspace_type, payload.project_id, result)


@router.post(
    "/upload-zip",
    response_model=RepoAnalysisResponse,
    status_code=status.HTTP_201_CREATED,
)
async def analyze_uploaded_zip(
    file: UploadFile = File(...),
    workspace_type: WorkspaceType = Form(...),
    project_id: str = Form(...),
    authorized: bool = Form(default=False),
    user: AuthUser = Depends(get_current_user),
) -> RepoAnalysisResponse:
    ensure_storage_dirs()
    _verify_project(project_id, workspace_type, user.id)

    try:
        require_authorization(authorized, "this source code archive")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    original_name = sanitize_filename(file.filename or "source.zip", "source.zip")
    if not original_name.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip archives are accepted.")

    raw_bytes = await read_upload_bounded(file, settings.max_repo_zip_bytes, "ZIP archive")
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded ZIP archive is empty.")
    check_storage_quota(user.id, len(raw_bytes))
    check_and_consume_upload_quota(user.id)

    def _run_zip_analysis(zip_file: Path, out_dir: Path) -> dict:
        scanned, skipped = safe_extract_zip(zip_file, out_dir)
        return analyze_extracted_repo(
            extract_dir=out_dir,
            source_type="zip_upload",
            source_label=original_name,
            files_scanned=scanned,
            files_skipped=skipped,
        )

    with tempfile.TemporaryDirectory(dir=settings.uploads_dir / "repositories") as tmp_dir:
        tmp_path = Path(tmp_dir)
        zip_path = tmp_path / original_name
        zip_path.write_bytes(raw_bytes)
        extract_dir = tmp_path / "extracted"

        try:
            async with acquire_heavy_slot(user.id, "repository analysis"):
                result = await asyncio.wait_for(
                    anyio.to_thread.run_sync(_run_zip_analysis, zip_path, extract_dir),
                    timeout=settings.heavy_operation_timeout_seconds,
                )
        except HTTPException:
            raise
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail="Repository analysis timed out.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=500, detail=f"ZIP analysis failed: {exc}"
            ) from exc

    return _store_analysis(user.id, workspace_type, project_id, result)


@router.patch("/{repo_id}", response_model=RepoAnalysisResponse)
def update_repository_analysis(
    repo_id: str,
    payload: RepoAnalysisUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> RepoAnalysisResponse:
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM repository_analyses WHERE id = ? AND user_id = ?",
            (repo_id, user.id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Repository analysis not found.")

        updates: dict[str, object] = {}
        if payload.architecture_summary is not None:
            updates["architecture_summary"] = payload.architecture_summary.strip()
        if payload.dependencies is not None:
            updates["dependencies_json"] = json.dumps(payload.dependencies)
        if payload.api_endpoints is not None:
            updates["api_endpoints_json"] = json.dumps(payload.api_endpoints)
        if payload.database_models is not None:
            updates["database_models_json"] = json.dumps(payload.database_models)
        if payload.implemented_features is not None:
            updates["implemented_features_json"] = json.dumps(payload.implemented_features)

        if updates:
            updates["updated_at"] = _now_iso()
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(
                f"UPDATE repository_analyses SET {set_clause} WHERE id = ?",
                list(updates.values()) + [repo_id],
            )

        row = conn.execute(
            "SELECT * FROM repository_analyses WHERE id = ?", (repo_id,)
        ).fetchone()
    return _row_to_response(dict(row))


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_repository_analysis(
    repo_id: str,
    user: AuthUser = Depends(get_current_user),
) -> None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM repository_analyses WHERE id = ? AND user_id = ?",
            (repo_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Repository analysis not found.")
        conn.execute(
            "DELETE FROM repository_analyses WHERE id = ? AND user_id = ?",
            (repo_id, user.id),
        )
