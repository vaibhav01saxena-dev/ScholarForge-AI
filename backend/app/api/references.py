import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.core.auth import AuthUser, get_current_user
from app.core.config import settings
from app.core.resources import acquire_heavy_slot, read_upload_bounded
from app.db.database import ensure_storage_dirs, get_db
from app.services.usage_limits import check_and_consume_upload_quota, check_storage_quota
from app.schemas.models import (
    PagePreview,
    ReferenceDocumentResponse,
    TemplateProfile,
    UpdateTemplateStructureRequest,
    WorkspaceScope,
)
from app.services.object_storage import delete_file as obj_delete, ensure_local_file as obj_ensure, put_file as obj_put
from app.services.pdf_analyzer import (
    analyze_pdf,
    compute_sha256,
    sanitize_filename,
    validate_pdf_bytes,
)

router = APIRouter(prefix="/references", tags=["references"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_response(row: dict) -> ReferenceDocumentResponse:
    profile = TemplateProfile.model_validate_json(row["template_profile_json"])
    previews_raw = json.loads(row["extracted_preview_json"])
    previews = [PagePreview.model_validate(item) for item in previews_raw]
    return ReferenceDocumentResponse(
        id=row["id"],
        workspace_scope=row["workspace_scope"],
        original_filename=row["original_filename"],
        file_size=row["file_size"],
        page_count=row["page_count"],
        is_scanned=bool(row["is_scanned"]),
        extraction_status=row["extraction_status"],
        template_profile=profile,
        page_previews=previews,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.get("", response_model=list[ReferenceDocumentResponse])
def list_references(
    scope: WorkspaceScope | None = Query(default=None),
    user: AuthUser = Depends(get_current_user),
) -> list[ReferenceDocumentResponse]:
    with get_db() as conn:
        if scope:
            rows = conn.execute(
                "SELECT * FROM reference_documents WHERE user_id = ? AND workspace_scope IN (?, 'shared') ORDER BY created_at DESC",
                (user.id, scope),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM reference_documents WHERE user_id = ? ORDER BY created_at DESC",
                (user.id,),
            ).fetchall()
        return [_row_to_response(dict(r)) for r in rows]


@router.post(
    "/upload",
    response_model=ReferenceDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_reference_pdf(
    file: UploadFile = File(...),
    workspace_scope: WorkspaceScope = Form(default="shared"),
    user: AuthUser = Depends(get_current_user),
) -> ReferenceDocumentResponse:
    ensure_storage_dirs()
    original_name = sanitize_filename(file.filename or "reference.pdf", "reference.pdf")
    raw_bytes = await read_upload_bounded(file, settings.max_pdf_size_bytes, "reference PDF")

    try:
        validate_pdf_bytes(raw_bytes, original_name, settings.max_pdf_size_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    check_storage_quota(user.id, len(raw_bytes))
    check_and_consume_upload_quota(user.id)

    ref_id = f"ref_{uuid4().hex[:12]}"
    stored_name = f"{ref_id}_{original_name}"
    dest_path = settings.uploads_dir / "references" / stored_name
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(raw_bytes)
    obj_put(dest_path, "application/pdf")

    try:
        async with acquire_heavy_slot(user.id, "PDF analysis"):
            profile, previews = await asyncio.wait_for(
                anyio.to_thread.run_sync(analyze_pdf, dest_path),
                timeout=settings.heavy_operation_timeout_seconds,
            )
    except HTTPException:
        dest_path.unlink(missing_ok=True)
        raise
    except TimeoutError as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=504, detail="PDF analysis timed out.") from exc
    except ValueError as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500, detail=f"Failed to analyze PDF: {exc}"
        ) from exc

    now = _now_iso()
    sha256 = compute_sha256(raw_bytes)
    previews_json = json.dumps([p.model_dump() for p in previews])
    profile_json = profile.model_dump_json()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO reference_documents (
                id, user_id, workspace_scope, original_filename, stored_filename, file_path,
                file_size, sha256, page_count, is_scanned, extraction_status,
                template_profile_json, extracted_preview_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ref_id,
                user.id,
                workspace_scope,
                original_name,
                stored_name,
                str(dest_path),
                len(raw_bytes),
                sha256,
                profile.page_count,
                1 if profile.is_scanned else 0,
                "completed",
                profile_json,
                previews_json,
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM reference_documents WHERE id = ?", (ref_id,)
        ).fetchone()

    return _row_to_response(dict(row))


@router.get("/{ref_id}", response_model=ReferenceDocumentResponse)
def get_reference(
    ref_id: str,
    user: AuthUser = Depends(get_current_user),
) -> ReferenceDocumentResponse:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM reference_documents WHERE id = ? AND user_id = ?",
            (ref_id, user.id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Reference document not found.")
    return _row_to_response(dict(row))


@router.get("/{ref_id}/file")
def preview_reference_pdf(
    ref_id: str,
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    with get_db() as conn:
        row = conn.execute(
            "SELECT original_filename, file_path FROM reference_documents WHERE id = ? AND user_id = ?",
            (ref_id, user.id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Reference document not found.")

    file_path = Path(row["file_path"])
    if not obj_ensure(file_path):
        raise HTTPException(status_code=404, detail="Stored PDF file is missing on disk.")

    return FileResponse(
        path=file_path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{row["original_filename"]}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/{ref_id}/structure", response_model=ReferenceDocumentResponse)
def update_reference_structure(
    ref_id: str,
    payload: UpdateTemplateStructureRequest,
    user: AuthUser = Depends(get_current_user),
) -> ReferenceDocumentResponse:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM reference_documents WHERE id = ? AND user_id = ?",
            (ref_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Reference document not found.")

        profile = TemplateProfile.model_validate_json(row["template_profile_json"])
        if payload.document_class is not None:
            profile.document_class = payload.document_class
        profile.detected_sections = payload.detected_sections

        now = _now_iso()
        conn.execute(
            """
            UPDATE reference_documents
            SET template_profile_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (profile.model_dump_json(), now, ref_id),
        )
        updated = conn.execute(
            "SELECT * FROM reference_documents WHERE id = ?", (ref_id,)
        ).fetchone()

    return _row_to_response(dict(updated))


@router.delete("/{ref_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reference(
    ref_id: str,
    user: AuthUser = Depends(get_current_user),
) -> None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT file_path FROM reference_documents WHERE id = ? AND user_id = ?",
            (ref_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Reference document not found.")
        conn.execute(
            "DELETE FROM reference_documents WHERE id = ? AND user_id = ?",
            (ref_id, user.id),
        )

    fp = Path(row["file_path"])
    fp.unlink(missing_ok=True)
    obj_delete(fp)
