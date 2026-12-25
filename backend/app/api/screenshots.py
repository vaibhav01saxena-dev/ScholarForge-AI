import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.core.auth import AuthUser, get_current_user
from app.core.config import settings
from app.core.resources import acquire_heavy_slot, read_upload_bounded
from app.db.database import ensure_storage_dirs, get_db
from app.services.usage_limits import check_and_consume_upload_quota, check_storage_quota
from app.schemas.models import (
    ScreenshotCaptureRequest,
    ScreenshotResponse,
    ScreenshotUpdateRequest,
    WorkspaceScope,
)
from app.services.object_storage import delete_file as obj_delete, ensure_local_file as obj_ensure, put_file as obj_put
from app.services.pdf_analyzer import sanitize_filename
from app.services.screenshot_agent import (
    capture_website_pages,
    validate_and_normalize_image_upload,
)

router = APIRouter(prefix="/screenshots", tags=["screenshots"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_response(row: dict) -> ScreenshotResponse:
    return ScreenshotResponse(
        id=row["id"],
        workspace_type=row["workspace_type"],
        project_id=row["project_id"],
        source_type=row["source_type"],
        page_url=row["page_url"],
        page_path=row["page_path"],
        title=row["title"],
        description=row["description"],
        headings=json.loads(row["headings_json"]),
        ui_features=json.loads(row["ui_features_json"]),
        content_excerpt=row["content_excerpt"],
        file_size=row["file_size"],
        mime_type=row["mime_type"],
        selected=bool(row["selected"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _validate_project_if_present(
    project_id: str | None, workspace_type: WorkspaceScope, user_id: str
) -> None:
    if not project_id:
        return
    with get_db() as conn:
        row = conn.execute(
            "SELECT workspace_type FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Associated project not found.")
    if workspace_type != "shared" and row["workspace_type"] != workspace_type:
        raise HTTPException(
            status_code=400,
            detail="Project does not belong to the specified workspace.",
        )


@router.get("", response_model=list[ScreenshotResponse])
def list_screenshots(
    workspace_type: WorkspaceScope | None = Query(default=None),
    project_id: str | None = Query(default=None),
    source_type: str | None = Query(default=None),
    user: AuthUser = Depends(get_current_user),
) -> list[ScreenshotResponse]:
    clauses: list[str] = ["user_id = ?"]
    params: list[str] = [user.id]
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    elif workspace_type:
        clauses.append("workspace_type = ?")
        params.append(workspace_type)
    if source_type in {"captured", "uploaded"}:
        clauses.append("source_type = ?")
        params.append(source_type)

    where_sql = f"WHERE {' AND '.join(clauses)}"
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT * FROM screenshots {where_sql} ORDER BY created_at DESC",
            params,
        ).fetchall()
        return [_row_to_response(dict(r)) for r in rows]


@router.post(
    "/capture",
    response_model=list[ScreenshotResponse],
    status_code=status.HTTP_201_CREATED,
)
async def capture_screenshots(
    payload: ScreenshotCaptureRequest,
    user: AuthUser = Depends(get_current_user),
) -> list[ScreenshotResponse]:
    if not settings.allow_website_capture:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Automated website capture is disabled in this profile. Please upload screenshots manually.",
        )
    if len(payload.paths) > settings.max_capture_pages:
        raise HTTPException(
            status_code=400,
            detail=f"At most {settings.max_capture_pages} explicit paths are allowed per capture.",
        )
    ensure_storage_dirs()
    _validate_project_if_present(payload.project_id, payload.workspace_type, user.id)

    dest_dir = (
        settings.uploads_dir
        / "screenshots"
        / user.id
        / payload.workspace_type
        / (payload.project_id or "library")
    )

    try:
        async with acquire_heavy_slot(user.id, "website capture"):
            captured = await asyncio.wait_for(
                capture_website_pages(
                    base_url=payload.url,
                    dest_dir=dest_dir,
                    paths=payload.paths,
                    max_pages=payload.max_pages,
                    authorized=payload.authorized,
                ),
                timeout=settings.heavy_operation_timeout_seconds,
            )
    except HTTPException:
        raise
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504, detail="Website capture timed out before completing."
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Capture failed: {exc}") from exc

    total_bytes = sum(item.file_size for item in captured)
    try:
        check_storage_quota(user.id, total_bytes)
        check_and_consume_upload_quota(user.id)
    except Exception:
        for item in captured:
            item.file_path.unlink(missing_ok=True)
        raise

    now = _now_iso()
    created: list[ScreenshotResponse] = []
    with get_db() as conn:
        for item in captured:
            shot_id = f"shot_{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO screenshots (
                    id, user_id, workspace_type, project_id, source_type, page_url, page_path,
                    title, description, headings_json, ui_features_json, content_excerpt,
                    stored_filename, file_path, file_size, mime_type, selected,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    shot_id,
                    user.id,
                    payload.workspace_type,
                    payload.project_id,
                    "captured",
                    item.url,
                    item.path,
                    item.title,
                    item.description,
                    json.dumps(item.headings),
                    json.dumps(item.ui_features),
                    item.content_excerpt,
                    item.stored_filename,
                    str(item.file_path),
                    item.file_size,
                    "image/png",
                    1,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM screenshots WHERE id = ?", (shot_id,)
            ).fetchone()
            created.append(_row_to_response(dict(row)))

    return created


@router.post(
    "/upload",
    response_model=ScreenshotResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_manual_screenshot(
    file: UploadFile = File(...),
    title: str = Form(default=""),
    description: str = Form(default=""),
    workspace_type: WorkspaceScope = Form(default="shared"),
    project_id: str | None = Form(default=None),
    user: AuthUser = Depends(get_current_user),
) -> ScreenshotResponse:
    ensure_storage_dirs()
    clean_pid = project_id.strip() if project_id and project_id.strip() else None
    _validate_project_if_present(clean_pid, workspace_type, user.id)

    original_name = sanitize_filename(file.filename or "screenshot.png", "screenshot.png")
    raw_bytes = await read_upload_bounded(
        file, settings.max_screenshot_size_bytes, "screenshot image"
    )

    try:
        mime_type, normalized_bytes = validate_and_normalize_image_upload(
            raw_bytes, original_name, settings.max_screenshot_size_bytes
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    check_storage_quota(user.id, len(normalized_bytes))
    check_and_consume_upload_quota(user.id)

    shot_id = f"shot_{uuid4().hex[:12]}"
    canonical_name = (
        f"{Path(original_name).stem}.png" if mime_type == "image/png" else original_name
    )
    stored_name = f"{shot_id}_{canonical_name}"
    dest_dir = (
        settings.uploads_dir
        / "screenshots"
        / user.id
        / workspace_type
        / (clean_pid or "library")
    )
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / stored_name
    dest_path.write_bytes(normalized_bytes)
    obj_put(dest_path, mime_type)

    now = _now_iso()
    final_title = title.strip() or Path(original_name).stem

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO screenshots (
                id, user_id, workspace_type, project_id, source_type, page_url, page_path,
                title, description, headings_json, ui_features_json, content_excerpt,
                stored_filename, file_path, file_size, mime_type, selected,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                shot_id,
                user.id,
                workspace_type,
                clean_pid,
                "uploaded",
                "",
                "",
                final_title[:200],
                description.strip()[:1000],
                "[]",
                "[]",
                "",
                stored_name,
                str(dest_path),
                len(raw_bytes),
                mime_type,
                1,
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM screenshots WHERE id = ?", (shot_id,)
        ).fetchone()

    return _row_to_response(dict(row))


@router.get("/{shot_id}/file")
def preview_screenshot_file(
    shot_id: str,
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    with get_db() as conn:
        row = conn.execute(
            "SELECT stored_filename, file_path, mime_type FROM screenshots WHERE id = ? AND user_id = ?",
            (shot_id, user.id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Screenshot not found.")
    file_path = Path(row["file_path"])
    if not obj_ensure(file_path):
        raise HTTPException(status_code=404, detail="Screenshot file missing on disk.")

    return FileResponse(
        path=file_path,
        media_type=row["mime_type"],
        headers={
            "Content-Disposition": f'inline; filename="{row["stored_filename"]}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/{shot_id}", response_model=ScreenshotResponse)
def update_screenshot(
    shot_id: str,
    payload: ScreenshotUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> ScreenshotResponse:
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM screenshots WHERE id = ? AND user_id = ?",
            (shot_id, user.id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Screenshot not found.")

        updates: dict[str, object] = {}
        if payload.title is not None:
            updates["title"] = payload.title.strip()
        if payload.description is not None:
            updates["description"] = payload.description.strip()
        if payload.selected is not None:
            updates["selected"] = 1 if payload.selected else 0

        if updates:
            updates["updated_at"] = _now_iso()
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(
                f"UPDATE screenshots SET {set_clause} WHERE id = ?",
                list(updates.values()) + [shot_id],
            )

        row = conn.execute(
            "SELECT * FROM screenshots WHERE id = ?", (shot_id,)
        ).fetchone()
    return _row_to_response(dict(row))


@router.delete("/{shot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_screenshot(
    shot_id: str,
    user: AuthUser = Depends(get_current_user),
) -> None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT file_path FROM screenshots WHERE id = ? AND user_id = ?",
            (shot_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Screenshot not found.")
        conn.execute(
            "DELETE FROM screenshots WHERE id = ? AND user_id = ?",
            (shot_id, user.id),
        )

    fp = Path(row["file_path"])
    fp.unlink(missing_ok=True)
    obj_delete(fp)
