import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status

from app.core.auth import AuthUser, get_current_user
from app.core.config import settings
from app.core.resources import read_upload_bounded
from app.db.database import ensure_storage_dirs, get_db
from app.services.object_storage import put_file as obj_put
from app.services.pdf_analyzer import sanitize_filename, validate_pdf_bytes
from app.services.security import clean_untrusted_text
from app.services.usage_limits import check_and_consume_upload_quota, check_storage_quota
from app.schemas.models import (
    CitationCreateRequest,
    CitationResponse,
    CitationUpdateRequest,
    DiscoveredPaper,
)
from app.services.research_citations import (
    make_citation_key,
    search_academic_papers,
    search_academic_papers_detailed,
    verify_doi_crossref,
)

_DEFAULT_SEARCH_PAPERS = search_academic_papers

router = APIRouter(prefix="/citations", tags=["citations"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_response(row: dict) -> CitationResponse:
    return CitationResponse(
        id=row["id"],
        project_id=row["project_id"],
        source=row["source"],
        title=row["title"],
        authors=json.loads(row["authors_json"]),
        year=row["year"],
        doi=row["doi"],
        venue=row["venue"],
        abstract=row["abstract"],
        approved=bool(row["approved"]),
        has_full_text=bool(row["has_full_text"]),
        extraction_status=row.get("extraction_status")
        or ("full_text_extracted" if row["has_full_text"] else ("abstract_only" if row["abstract"] else "metadata_only")),
        citation_key=row["citation_key"],
        created_at=row["created_at"],
    )


@router.get("/search", response_model=list[DiscoveredPaper])
async def search_papers_endpoint(
    response: Response,
    q: str = Query(..., min_length=2, max_length=200),
    year_from: int | None = Query(default=None, ge=1800, le=2100),
    year_to: int | None = Query(default=None, ge=1800, le=2100),
    source: Literal["all", "crossref", "openalex"] = Query(default="all"),
    limit: int = Query(default=8, ge=1, le=15),
    refresh: bool = Query(default=False),
    _user: AuthUser = Depends(get_current_user),
) -> list[DiscoveredPaper]:
    try:
        if search_academic_papers is not _DEFAULT_SEARCH_PAPERS:
            return await search_academic_papers(
                query=q,
                year_from=year_from,
                year_to=year_to,
                source=source,
                limit=limit,
            )
        results, provider_errors = await search_academic_papers_detailed(
            query=q,
            year_from=year_from,
            year_to=year_to,
            source=source,
            limit=limit,
            refresh=refresh,
        )
        if provider_errors:
            response.headers["X-ScholarForge-Partial-Results"] = "true"
            response.headers["X-ScholarForge-Provider-Warnings"] = "; ".join(provider_errors)[:240]
        return results
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/verify-doi", response_model=DiscoveredPaper)
async def verify_doi_endpoint(
    doi: str = Query(..., min_length=5, max_length=200),
    _user: AuthUser = Depends(get_current_user),
) -> DiscoveredPaper:
    try:
        return await verify_doi_crossref(doi)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("", response_model=list[CitationResponse])
def list_project_citations(
    project_id: str = Query(...),
    user: AuthUser = Depends(get_current_user),
) -> list[CitationResponse]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM paper_citations WHERE project_id = ? AND user_id = ? ORDER BY created_at DESC",
            (project_id, user.id),
        ).fetchall()
        return [_row_to_response(dict(r)) for r in rows]


@router.post("", response_model=CitationResponse, status_code=status.HTTP_201_CREATED)
def add_citation(
    payload: CitationCreateRequest,
    user: AuthUser = Depends(get_current_user),
) -> CitationResponse:
    with get_db() as conn:
        proj = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND user_id = ?",
            (payload.project_id, user.id),
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")

        cit_id = f"cit_{uuid4().hex[:12]}"
        cit_key = make_citation_key(payload.authors, payload.year, payload.title)
        now = _now_iso()
        ext_status = "abstract_only" if payload.abstract.strip() else "metadata_only"
        conn.execute(
            """
            INSERT INTO paper_citations (
                id, user_id, project_id, source, title, authors_json, year, doi,
                venue, abstract, approved, has_full_text, extraction_status, citation_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cit_id,
                user.id,
                payload.project_id,
                payload.source,
                payload.title.strip(),
                json.dumps(payload.authors),
                payload.year,
                payload.doi.strip(),
                payload.venue.strip(),
                payload.abstract.strip(),
                1 if payload.approved else 0,
                0,
                ext_status,
                cit_key,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM paper_citations WHERE id = ?", (cit_id,)
        ).fetchone()
    return _row_to_response(dict(row))


@router.patch("/{citation_id}", response_model=CitationResponse)
def update_citation(
    citation_id: str,
    payload: CitationUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> CitationResponse:
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM paper_citations WHERE id = ? AND user_id = ?",
            (citation_id, user.id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Citation not found.")

        updates: dict[str, object] = {}
        if payload.approved is not None:
            updates["approved"] = 1 if payload.approved else 0
        if payload.title is not None:
            updates["title"] = payload.title.strip()
        if payload.authors is not None:
            updates["authors_json"] = json.dumps(payload.authors)
        if payload.year is not None:
            updates["year"] = payload.year
        if payload.doi is not None:
            updates["doi"] = payload.doi.strip()
        if payload.venue is not None:
            updates["venue"] = payload.venue.strip()

        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(
                f"UPDATE paper_citations SET {set_clause} WHERE id = ?",
                list(updates.values()) + [citation_id],
            )
        row = conn.execute(
            "SELECT * FROM paper_citations WHERE id = ?", (citation_id,)
        ).fetchone()
    return _row_to_response(dict(row))


@router.delete("/{citation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_citation(
    citation_id: str,
    user: AuthUser = Depends(get_current_user),
) -> None:
    pdf_to_remove: Path | None = None
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, pdf_path FROM paper_citations WHERE id = ? AND user_id = ?",
            (citation_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Citation not found.")
        raw_pdf = (row["pdf_path"] or "").strip()
        conn.execute(
            "DELETE FROM paper_citations WHERE id = ? AND user_id = ?",
            (citation_id, user.id),
        )
        if raw_pdf:
            still_ref = conn.execute(
                "SELECT 1 FROM paper_citations WHERE pdf_path = ? LIMIT 1",
                (raw_pdf,),
            ).fetchone()
            if not still_ref:
                pdf_to_remove = Path(raw_pdf)
    if pdf_to_remove is not None:
        try:
            pdf_to_remove.unlink(missing_ok=True)
        except OSError:
            pass


@router.post("/{citation_id}/upload-pdf", response_model=CitationResponse)
async def upload_citation_pdf(
    citation_id: str,
    file: UploadFile = File(...),
    user: AuthUser = Depends(get_current_user),
) -> CitationResponse:
    """Attach an authorized full-text PDF to a saved citation and extract bounded excerpts."""
    ensure_storage_dirs()

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM paper_citations WHERE id = ? AND user_id = ?",
            (citation_id, user.id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Citation not found.")

    original_name = sanitize_filename(file.filename or "paper.pdf", "paper.pdf")
    raw_bytes = await read_upload_bounded(file, settings.max_pdf_size_bytes, "citation PDF")
    try:
        validate_pdf_bytes(raw_bytes, original_name, settings.max_pdf_size_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    check_storage_quota(user.id, len(raw_bytes))
    check_and_consume_upload_quota(user.id)

    old_pdf_path = str(row["pdf_path"] or "")
    dest_dir = settings.uploads_dir / "citations" / user.id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / f"{citation_id}_{original_name}"
    dest_path.write_bytes(raw_bytes)
    obj_put(dest_path, "application/pdf")

    import pymupdf

    try:
        doc = pymupdf.open(dest_path)
        total_pages = len(doc)
        snippets = []
        for idx, page in enumerate(doc):
            if idx >= 15:
                break
            snippets.append(page.get_text("text") or "")
        doc.close()
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Unable to extract PDF text: {exc}") from exc

    excerpt = clean_untrusted_text(" ".join(snippets), max_len=6000)
    if len(excerpt.strip()) < 30:
        has_full = 0
        ext_status = "scanned_or_empty"
        excerpt = ""
    elif total_pages > 15:
        has_full = 1
        ext_status = "partial_text_extracted"
    else:
        has_full = 1
        ext_status = "full_text_extracted"

    with get_db() as conn:
        conn.execute(
            "UPDATE paper_citations SET has_full_text = ?, full_text_excerpt = ?, pdf_path = ?, extraction_status = ? WHERE id = ? AND user_id = ?",
            (has_full, excerpt, str(dest_path), ext_status, citation_id, user.id),
        )
        if old_pdf_path and old_pdf_path != str(dest_path):
            still_used = conn.execute(
                "SELECT 1 FROM paper_citations WHERE pdf_path = ? AND id != ? LIMIT 1",
                (old_pdf_path, citation_id),
            ).fetchone()
            if not still_used:
                Path(old_pdf_path).unlink(missing_ok=True)
        updated = conn.execute(
            "SELECT * FROM paper_citations WHERE id = ? AND user_id = ?",
            (citation_id, user.id),
        ).fetchone()
    return _row_to_response(dict(updated))
