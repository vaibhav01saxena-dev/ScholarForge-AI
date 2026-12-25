import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.core.auth import AuthUser, get_current_user
from app.core.config import settings
from app.core.resources import read_upload_bounded
from app.db.database import ensure_storage_dirs, get_db
from app.services.usage_limits import (
    check_and_consume_upload_quota,
    check_storage_quota,
    is_draft_job_running,
)
from app.schemas.models import (
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    SupportingDocResponse,
    WorkspaceType,
)
from app.services.object_storage import put_file as obj_put
from app.services.pdf_analyzer import sanitize_filename

router = APIRouter(prefix="/projects", tags=["projects"])

ALLOWED_SUPPORTING_EXTS = {".pdf", ".txt", ".md", ".docx", ".png", ".jpg", ".jpeg"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fetch_project_response(conn, project_id: str, user_id: str) -> ProjectResponse:
    row = conn.execute(
        "SELECT * FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Project not found.")

    ref_rows = conn.execute(
        "SELECT reference_id FROM project_references WHERE project_id = ? ORDER BY created_at ASC",
        (project_id,),
    ).fetchall()
    doc_rows = conn.execute(
        "SELECT * FROM project_supporting_docs WHERE project_id = ? ORDER BY created_at DESC",
        (project_id,),
    ).fetchall()

    return ProjectResponse(
        id=row["id"],
        workspace_type=row["workspace_type"],
        title=row["title"],
        description=row["description"],
        objectives=row["objectives"],
        problem_statement=row["problem_statement"],
        tech_stack=row["tech_stack"],
        implemented_features=row["implemented_features"],
        student_name=row["student_name"],
        student_id=row["student_id"],
        university=row["university"],
        department=row["department"],
        supervisor_name=row["supervisor_name"],
        custom_instructions=row["custom_instructions"],
        venue_format=row["venue_format"],
        citation_style=row["citation_style"],
        report_template=row["report_template"],
        reference_ids=[r["reference_id"] for r in ref_rows],
        supporting_docs=[
            SupportingDocResponse(
                id=d["id"],
                project_id=d["project_id"],
                original_filename=d["original_filename"],
                file_size=d["file_size"],
                mime_type=d["mime_type"],
                notes=d["notes"],
                created_at=d["created_at"],
            )
            for d in doc_rows
        ],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _sync_project_references(
    conn, project_id: str, user_id: str, reference_ids: list[str]
) -> None:
    deduped = list(dict.fromkeys(reference_ids))
    if deduped:
        placeholders = ",".join("?" for _ in deduped)
        existing = conn.execute(
            f"SELECT id FROM reference_documents WHERE user_id = ? AND id IN ({placeholders})",
            [user_id] + deduped,
        ).fetchall()
        found_ids = {r["id"] for r in existing}
        missing = [rid for rid in deduped if rid not in found_ids]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Referenced document(s) not found: {', '.join(missing)}",
            )

    conn.execute("DELETE FROM project_references WHERE project_id = ?", (project_id,))
    now = _now_iso()
    for ref_id in deduped:
        conn.execute(
            "INSERT INTO project_references (project_id, reference_id, created_at) VALUES (?, ?, ?)",
            (project_id, ref_id, now),
        )


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    workspace_type: WorkspaceType = Query(...),
    user: AuthUser = Depends(get_current_user),
) -> list[ProjectResponse]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id FROM projects WHERE user_id = ? AND workspace_type = ? ORDER BY updated_at DESC",
            (user.id, workspace_type),
        ).fetchall()
        return [_fetch_project_response(conn, r["id"], user.id) for r in rows]


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateRequest,
    user: AuthUser = Depends(get_current_user),
) -> ProjectResponse:
    ensure_storage_dirs()
    project_id = f"prj_{uuid4().hex[:12]}"
    now = _now_iso()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO projects (
                id, user_id, workspace_type, title, description, objectives, problem_statement,
                tech_stack, implemented_features, student_name, student_id, university,
                department, supervisor_name, custom_instructions, venue_format,
                citation_style, report_template, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                user.id,
                payload.workspace_type,
                payload.title.strip(),
                payload.description,
                payload.objectives,
                payload.problem_statement,
                payload.tech_stack,
                payload.implemented_features,
                payload.student_name.strip(),
                payload.student_id.strip(),
                payload.university.strip(),
                payload.department.strip(),
                payload.supervisor_name.strip(),
                payload.custom_instructions,
                payload.venue_format,
                payload.citation_style,
                payload.report_template,
                now,
                now,
            ),
        )
        if payload.reference_ids:
            _sync_project_references(conn, project_id, user.id, payload.reference_ids)

        return _fetch_project_response(conn, project_id, user.id)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    user: AuthUser = Depends(get_current_user),
) -> ProjectResponse:
    with get_db() as conn:
        return _fetch_project_response(conn, project_id, user.id)


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> ProjectResponse:
    with get_db() as conn:
        existing = conn.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user.id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Project not found.")

        updates = payload.model_dump(exclude_unset=True, exclude={"reference_ids"})
        if updates:
            updates["updated_at"] = _now_iso()
            set_clause = ", ".join(f"{col} = ?" for col in updates.keys())
            values = list(updates.values()) + [project_id, user.id]
            conn.execute(
                f"UPDATE projects SET {set_clause} WHERE id = ? AND user_id = ?",
                values,
            )

        if payload.reference_ids is not None:
            _sync_project_references(conn, project_id, user.id, payload.reference_ids)
            conn.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ? AND user_id = ?",
                (_now_iso(), project_id, user.id),
            )

        return _fetch_project_response(conn, project_id, user.id)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str,
    user: AuthUser = Depends(get_current_user),
) -> None:
    files_to_unlink: list[Path] = []
    with get_db() as conn:
        row = conn.execute(
            "SELECT workspace_type FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Project not found.")
        workspace_type = row["workspace_type"]

        rep_ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM report_drafts WHERE project_id = ? AND user_id = ?",
                (project_id, user.id),
            ).fetchall()
        ]
        pap_ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM paper_drafts WHERE project_id = ? AND user_id = ?",
                (project_id, user.id),
            ).fetchall()
        ]
        for did in rep_ids:
            if is_draft_job_running("project_report", did):
                raise HTTPException(
                    status_code=409,
                    detail="Cannot delete project while a report generation job is running.",
                )
        for did in pap_ids:
            if is_draft_job_running("research_paper", did):
                raise HTTPException(
                    status_code=409,
                    detail="Cannot delete project while a research paper generation job is running.",
                )
        cit_pdfs = [
            r["pdf_path"]
            for r in conn.execute(
                "SELECT pdf_path FROM paper_citations WHERE project_id = ? AND user_id = ? AND pdf_path != ''",
                (project_id, user.id),
            ).fetchall()
        ]
        shot_paths = [
            r["file_path"]
            for r in conn.execute(
                "SELECT file_path FROM screenshots WHERE project_id = ? AND user_id = ? AND file_path != ''",
                (project_id, user.id),
            ).fetchall()
        ]

        for did in rep_ids:
            conn.execute(
                "DELETE FROM section_versions WHERE workspace_type = 'project_report' AND draft_id = ? AND user_id = ?",
                (did, user.id),
            )
        for did in pap_ids:
            conn.execute(
                "DELETE FROM section_versions WHERE workspace_type = 'research_paper' AND draft_id = ? AND user_id = ?",
                (did, user.id),
            )

        conn.execute(
            "DELETE FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user.id),
        )

        for p in cit_pdfs:
            if not conn.execute("SELECT 1 FROM paper_citations WHERE pdf_path = ? LIMIT 1", (p,)).fetchone():
                files_to_unlink.append(Path(p))
        for p in shot_paths:
            if not conn.execute("SELECT 1 FROM screenshots WHERE file_path = ? LIMIT 1", (p,)).fetchone():
                files_to_unlink.append(Path(p))

    for fp in files_to_unlink:
        try:
            fp.unlink(missing_ok=True)
        except OSError:
            pass

    project_dir = settings.uploads_dir / "projects" / workspace_type / project_id
    if project_dir.exists():
        shutil.rmtree(project_dir, ignore_errors=True)


@router.post(
    "/{project_id}/supporting-docs",
    response_model=SupportingDocResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_supporting_doc(
    project_id: str,
    file: UploadFile = File(...),
    notes: str = Form(default=""),
    user: AuthUser = Depends(get_current_user),
) -> SupportingDocResponse:
    with get_db() as conn:
        project_row = conn.execute(
            "SELECT workspace_type FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user.id),
        ).fetchone()
        if not project_row:
            raise HTTPException(status_code=404, detail="Project not found.")
        workspace_type = project_row["workspace_type"]

    original_name = sanitize_filename(file.filename or "supporting.txt", "supporting.txt")
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_SUPPORTING_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported supporting file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_SUPPORTING_EXTS))}",
        )

    raw_bytes = await read_upload_bounded(
        file, settings.max_supporting_size_bytes, "supporting file"
    )
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded supporting file is empty.")
    check_storage_quota(user.id, len(raw_bytes))
    check_and_consume_upload_quota(user.id)

    doc_id = f"sup_{uuid4().hex[:12]}"
    stored_name = f"{doc_id}_{original_name}"
    project_dir = settings.uploads_dir / "projects" / workspace_type / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    dest_path = project_dir / stored_name
    dest_path.write_bytes(raw_bytes)
    obj_put(dest_path, file.content_type or "application/octet-stream")

    now = _now_iso()
    mime_type = file.content_type or "application/octet-stream"

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO project_supporting_docs (
                id, project_id, original_filename, stored_filename,
                file_path, file_size, mime_type, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                project_id,
                original_name,
                stored_name,
                str(dest_path),
                len(raw_bytes),
                mime_type,
                notes.strip()[:500],
                now,
            ),
        )

    return SupportingDocResponse(
        id=doc_id,
        project_id=project_id,
        original_filename=original_name,
        file_size=len(raw_bytes),
        mime_type=mime_type,
        notes=notes.strip()[:500],
        created_at=now,
    )


@router.delete(
    "/{project_id}/supporting-docs/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_supporting_doc(
    project_id: str,
    doc_id: str,
    user: AuthUser = Depends(get_current_user),
) -> None:
    with get_db() as conn:
        proj = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user.id),
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        row = conn.execute(
            "SELECT file_path FROM project_supporting_docs WHERE id = ? AND project_id = ?",
            (doc_id, project_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Supporting document not found.")
        conn.execute(
            "DELETE FROM project_supporting_docs WHERE id = ? AND project_id = ?",
            (doc_id, project_id),
        )

    Path(row["file_path"]).unlink(missing_ok=True)
