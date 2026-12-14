from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.auth import AuthUser, get_current_user
from app.db.database import get_db
from app.services.llm_service import (
    LLMAuthError,
    LLMConfigurationError,
    LLMContentFilterError,
    LLMError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMTruncatedError,
    validate_provider_ready,
)
from app.services.usage_limits import (
    check_and_consume_generation_quota,
    finish_ai_job,
    is_draft_job_running,
    record_tokens_used,
    release_tokens,
    reserve_ai_job,
    reserve_tokens,
    settle_tokens,
)
from app.schemas.models import (
    QualityCheckRequest,
    QualityCheckResponse,
    RefineTextRequest,
    RefineTextResponse,
    RenameDocumentRequest,
    SavedDocumentSummary,
    SectionVersionResponse,
    WorkspaceType,
)
from app.services.llm_service import (
    LLMConfigurationError,
    LLMError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from app.services.writing_refiner import (
    analyze_text_quality,
    auto_refine_section_text,
    needs_auto_refinement,
    refine_selected_text,
)

router = APIRouter(tags=["documents"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_section_version(
    workspace_type: WorkspaceType,
    draft_id: str,
    section_id: str,
    content_markdown: str,
    note: str = "",
    *,
    user_id: str,
) -> None:
    if not content_markdown.strip():
        return
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO section_versions (
                id, user_id, workspace_type, draft_id, section_id, content_markdown, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"ver_{uuid4().hex[:12]}",
                user_id,
                workspace_type,
                draft_id,
                section_id,
                content_markdown,
                note,
                _now_iso(),
            ),
        )


def _query_saved_documents(
    user_id: str, workspace_type: WorkspaceType | None = None
) -> list[SavedDocumentSummary]:
    results: list[SavedDocumentSummary] = []
    with get_db() as conn:
        if workspace_type in (None, "project_report"):
            rep_rows = conn.execute(
                """
                SELECT d.id AS draft_id, d.project_id,
                       COALESCE(NULLIF(d.title, ''), p.title) AS title,
                       d.status, d.updated_at,
                       (SELECT COUNT(*) FROM report_chapters c WHERE c.draft_id = d.id AND c.include_in_report = 1) AS total_sec,
                       (SELECT COUNT(*) FROM report_chapters c WHERE c.draft_id = d.id AND c.include_in_report = 1 AND c.status = 'completed') AS done_sec
                FROM report_drafts d
                INNER JOIN projects p ON p.id = d.project_id
                WHERE d.user_id = ?
                ORDER BY d.updated_at DESC
                """,
                (user_id,),
            ).fetchall()
            for r in rep_rows:
                results.append(
                    SavedDocumentSummary(
                        draft_id=r["draft_id"],
                        project_id=r["project_id"],
                        workspace_type="project_report",
                        title=r["title"] or "Untitled Project Report",
                        status=r["status"],
                        section_count=r["total_sec"],
                        completed_count=r["done_sec"],
                        updated_at=r["updated_at"],
                    )
                )

        if workspace_type in (None, "research_paper"):
            pap_rows = conn.execute(
                """
                SELECT d.id AS draft_id, d.project_id,
                       COALESCE(NULLIF(d.title, ''), p.title) AS title,
                       d.status, d.updated_at,
                       (SELECT COUNT(*) FROM paper_sections s WHERE s.draft_id = d.id AND s.include_in_paper = 1) AS total_sec,
                       (SELECT COUNT(*) FROM paper_sections s WHERE s.draft_id = d.id AND s.include_in_paper = 1 AND s.status = 'completed') AS done_sec
                FROM paper_drafts d
                INNER JOIN projects p ON p.id = d.project_id
                WHERE d.user_id = ?
                ORDER BY d.updated_at DESC
                """,
                (user_id,),
            ).fetchall()
            for r in pap_rows:
                results.append(
                    SavedDocumentSummary(
                        draft_id=r["draft_id"],
                        project_id=r["project_id"],
                        workspace_type="research_paper",
                        title=r["title"] or "Untitled Research Paper",
                        status=r["status"],
                        section_count=r["total_sec"],
                        completed_count=r["done_sec"],
                        updated_at=r["updated_at"],
                    )
                )

    results.sort(key=lambda item: item.updated_at, reverse=True)
    return results


@router.get("/documents", response_model=list[SavedDocumentSummary])
def list_saved_documents(
    workspace_type: WorkspaceType | None = Query(default=None),
    user: AuthUser = Depends(get_current_user),
) -> list[SavedDocumentSummary]:
    return _query_saved_documents(user.id, workspace_type)


@router.patch("/documents/{workspace_type}/{draft_id}/rename", response_model=SavedDocumentSummary)
def rename_saved_document(
    workspace_type: WorkspaceType,
    draft_id: str,
    payload: RenameDocumentRequest,
    user: AuthUser = Depends(get_current_user),
) -> SavedDocumentSummary:
    table = "report_drafts" if workspace_type == "project_report" else "paper_drafts"
    if is_draft_job_running(workspace_type, draft_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot rename a draft while an AI operation is in progress.",
        )
    with get_db() as conn:
        row = conn.execute(
            f"SELECT id FROM {table} WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Draft not found.")
        now = _now_iso()
        conn.execute(
            f"UPDATE {table} SET title = ?, revision = revision + 1, updated_at = ? WHERE id = ? AND user_id = ?",
            (payload.title.strip(), now, draft_id, user.id),
        )
    docs = _query_saved_documents(user.id, workspace_type)
    found = next((d for d in docs if d.draft_id == draft_id), None)
    if not found:
        raise HTTPException(status_code=404, detail="Draft not found.")
    return found


@router.post("/documents/{workspace_type}/{draft_id}/duplicate", response_model=SavedDocumentSummary, status_code=status.HTTP_201_CREATED)
def duplicate_saved_document(
    workspace_type: WorkspaceType,
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> SavedDocumentSummary:
    now = _now_iso()
    new_draft_id = f"{'drf' if workspace_type == 'project_report' else 'pdr'}_{uuid4().hex[:12]}"

    with get_db() as conn:
        if workspace_type == "project_report":
            d = conn.execute(
                """
                SELECT d.*, p.title AS project_title
                FROM report_drafts d INNER JOIN projects p ON p.id = d.project_id
                WHERE d.id = ? AND d.user_id = ?
                """,
                (draft_id, user.id),
            ).fetchone()
            if not d:
                raise HTTPException(status_code=404, detail="Report draft not found.")
            base_title = (d["title"] or d["project_title"] or "Untitled Project Report").strip()
            copy_title = f"{base_title} (Copy)"
            copy_status = "partial_failure" if d["status"] == "generating" else d["status"]
            conn.execute(
                """
                INSERT INTO report_drafts (
                    id, user_id, project_id, title, revision, status, tone, target_pages, content_length,
                    writing_sample, missing_info_json, total_prompt_tokens,
                    total_completion_tokens, cancel_requested, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    new_draft_id, user.id, d["project_id"], copy_title, copy_status, d["tone"],
                    d["target_pages"], d["content_length"], d["writing_sample"],
                    d["missing_info_json"], d["total_prompt_tokens"],
                    d["total_completion_tokens"], now, now,
                ),
            )
            chs = conn.execute("SELECT * FROM report_chapters WHERE draft_id = ?", (draft_id,)).fetchall()
            for c in chs:
                ch_status = "failed" if c["status"] == "generating" else c["status"]
                conn.execute(
                    """
                    INSERT INTO report_chapters (
                        id, draft_id, order_index, section_key, title, include_in_report,
                        status, content_markdown, mermaid_diagram, placed_screenshots_json,
                        missing_flags_json, error_message, prompt_tokens, completion_tokens, revision, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        f"chp_{uuid4().hex[:12]}", new_draft_id, c["order_index"],
                        c["section_key"], c["title"], c["include_in_report"],
                        ch_status, c["content_markdown"], c["mermaid_diagram"],
                        c["placed_screenshots_json"], c["missing_flags_json"],
                        c["error_message"], c["prompt_tokens"], c["completion_tokens"], now,
                    ),
                )
        else:
            d = conn.execute(
                """
                SELECT d.*, p.title AS project_title
                FROM paper_drafts d INNER JOIN projects p ON p.id = d.project_id
                WHERE d.id = ? AND d.user_id = ?
                """,
                (draft_id, user.id),
            ).fetchone()
            if not d:
                raise HTTPException(status_code=404, detail="Paper draft not found.")
            base_title = (d["title"] or d["project_title"] or "Untitled Research Paper").strip()
            copy_title = f"{base_title} (Copy)"
            copy_status = "partial_failure" if d["status"] == "generating" else d["status"]
            conn.execute(
                """
                INSERT INTO paper_drafts (
                    id, user_id, project_id, title, revision, status, venue_format, citation_style,
                    research_questions, datasets, experimental_methodology, user_results,
                    keywords, ai_disclosure, missing_info_json, citation_snapshot_json,
                    total_prompt_tokens, total_completion_tokens, cancel_requested, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    new_draft_id, user.id, d["project_id"], copy_title, copy_status, d["venue_format"],
                    d["citation_style"], d["research_questions"], d["datasets"],
                    d["experimental_methodology"], d["user_results"], d["keywords"],
                    d["ai_disclosure"], d["missing_info_json"],
                    d["citation_snapshot_json"] if "citation_snapshot_json" in d.keys() else "{}",
                    d["total_prompt_tokens"],
                    d["total_completion_tokens"], now, now,
                ),
            )
            secs = conn.execute("SELECT * FROM paper_sections WHERE draft_id = ?", (draft_id,)).fetchall()
            for s in secs:
                sec_status = "failed" if s["status"] == "generating" else s["status"]
                conn.execute(
                    """
                    INSERT INTO paper_sections (
                        id, draft_id, order_index, section_key, title, include_in_paper,
                        status, content_markdown, data_table_markdown, mermaid_chart,
                        missing_flags_json, error_message, prompt_tokens, completion_tokens, revision, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        f"psc_{uuid4().hex[:12]}", new_draft_id, s["order_index"],
                        s["section_key"], s["title"], s["include_in_paper"],
                        sec_status, s["content_markdown"], s["data_table_markdown"],
                        s["mermaid_chart"], s["missing_flags_json"], s["error_message"],
                        s["prompt_tokens"], s["completion_tokens"], now,
                    ),
                )

    docs = _query_saved_documents(user.id, workspace_type)
    found = next((item for item in docs if item.draft_id == new_draft_id), None)
    if not found:
        raise HTTPException(status_code=500, detail="Duplicated draft could not be loaded.")
    return found


@router.delete("/documents/{workspace_type}/{draft_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_document(
    workspace_type: WorkspaceType,
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> None:
    table = "report_drafts" if workspace_type == "project_report" else "paper_drafts"
    if is_draft_job_running(workspace_type, draft_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot rename a draft while an AI operation is in progress.",
        )
    with get_db() as conn:
        row = conn.execute(
            f"SELECT id FROM {table} WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Draft not found.")
        conn.execute(
            "DELETE FROM section_versions WHERE workspace_type = ? AND draft_id = ? AND user_id = ?",
            (workspace_type, draft_id, user.id),
        )
        conn.execute(
            f"DELETE FROM {table} WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        )


@router.get(
    "/versions/{workspace_type}/{draft_id}/{section_id}",
    response_model=list[SectionVersionResponse],
)
def list_section_versions(
    workspace_type: WorkspaceType,
    draft_id: str,
    section_id: str,
    user: AuthUser = Depends(get_current_user),
) -> list[SectionVersionResponse]:
    draft_tbl = "report_drafts" if workspace_type == "project_report" else "paper_drafts"
    with get_db() as conn:
        owner = conn.execute(
            f"SELECT id FROM {draft_tbl} WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        ).fetchone()
        if not owner:
            raise HTTPException(status_code=404, detail="Draft not found.")
        rows = conn.execute(
            """
            SELECT * FROM section_versions
            WHERE workspace_type = ? AND draft_id = ? AND section_id = ?
            ORDER BY created_at DESC LIMIT 15
            """,
            (workspace_type, draft_id, section_id),
        ).fetchall()
    return [
        SectionVersionResponse(
            id=r["id"],
            workspace_type=r["workspace_type"],
            draft_id=r["draft_id"],
            section_id=r["section_id"],
            content_markdown=r["content_markdown"],
            note=r["note"],
            created_at=r["created_at"],
        )
        for r in rows
    ]


@router.post("/versions/{workspace_type}/{draft_id}/{section_id}/restore/{version_id}")
def restore_section_version(
    workspace_type: WorkspaceType,
    draft_id: str,
    section_id: str,
    version_id: str,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, str]:
    draft_tbl = "report_drafts" if workspace_type == "project_report" else "paper_drafts"
    table = "report_chapters" if workspace_type == "project_report" else "paper_sections"
    with get_db() as conn:
        owner = conn.execute(
            f"SELECT id FROM {draft_tbl} WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        ).fetchone()
        if not owner:
            raise HTTPException(status_code=404, detail="Draft not found.")
        ver = conn.execute(
            "SELECT content_markdown FROM section_versions WHERE id = ? AND draft_id = ? AND section_id = ?",
            (version_id, draft_id, section_id),
        ).fetchone()
        if not ver:
            raise HTTPException(status_code=404, detail="Section version not found.")

        cur = conn.execute(
            f"SELECT content_markdown FROM {table} WHERE id = ? AND draft_id = ?",
            (section_id, draft_id),
        ).fetchone()
        if not cur:
            raise HTTPException(status_code=404, detail="Section not found.")

        conn.execute(
            f"UPDATE {table} SET content_markdown = ?, revision = revision + 1, updated_at = ? WHERE id = ?",
            (ver["content_markdown"], _now_iso(), section_id),
        )
    if cur["content_markdown"].strip():
        save_section_version(
            workspace_type,
            draft_id,
            section_id,
            cur["content_markdown"],
            "Before restore",
            user_id=user.id,
        )
    return {"content_markdown": ver["content_markdown"]}


@router.post("/refine", response_model=RefineTextResponse)
async def refine_text_endpoint(
    payload: RefineTextRequest,
    user: AuthUser = Depends(get_current_user),
) -> RefineTextResponse:
    try:
        validate_provider_ready(payload.provider)
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, "shared", "", "refine_text")
    res_id = ""
    try:
        res_id = reserve_tokens(user.id, 1500, attempt_id=attempt_id)
        res = await refine_selected_text(
            selected_text=payload.selected_text,
            action=payload.action,
            writing_sample=payload.writing_sample,
            provider=payload.provider,
        )
        settle_tokens(res_id, res.prompt_tokens + res.completion_tokens)
        finish_ai_job(attempt_id, "completed")
        return res
    except LLMConfigurationError as exc:
        release_tokens(res_id)
        finish_ai_job(attempt_id, "failed")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMRateLimitError as exc:
        release_tokens(res_id)
        finish_ai_job(attempt_id, "failed")
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMTimeoutError as exc:
        settle_tokens(res_id, None, conservative_fallback=600)
        finish_ai_job(attempt_id, "failed")
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except (LLMTruncatedError, LLMContentFilterError) as exc:
        if exc.total_tokens > 0:
            settle_tokens(res_id, exc.total_tokens)
        else:
            settle_tokens(res_id, None, conservative_fallback=600)
        finish_ai_job(attempt_id, "failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except LLMError as exc:
        release_tokens(res_id)
        finish_ai_job(attempt_id, "failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception:
        release_tokens(res_id)
        finish_ai_job(attempt_id, "failed")
        raise


@router.post("/quality-check", response_model=QualityCheckResponse)
def quality_check_endpoint(
    payload: QualityCheckRequest,
    _user: AuthUser = Depends(get_current_user),
) -> QualityCheckResponse:
    return analyze_text_quality(payload.text)


class RefineAllRequest(BaseModel):
    force: bool = False
    writing_sample: str = Field(default="", max_length=3000)
    provider: str | None = None


@router.post("/documents/{workspace_type}/{draft_id}/refine-all")
async def refine_all_sections_endpoint(
    workspace_type: WorkspaceType,
    draft_id: str,
    payload: RefineAllRequest,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, object]:
    """Deterministically diagnose and selectively refine included completed sections with per-call accounting."""
    try:
        validate_provider_ready(payload.provider)
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    draft_tbl = "report_drafts" if workspace_type == "project_report" else "paper_drafts"
    sec_tbl = "report_chapters" if workspace_type == "project_report" else "paper_sections"
    include_col = "include_in_report" if workspace_type == "project_report" else "include_in_paper"
    skip_keys = {
        "references",
        "table_of_contents",
        "title_page",
        "certificate",
        "declaration",
        "acknowledgement",
        "title_keywords",
        "ai_disclosure",
    }

    with get_db() as conn:
        owner = conn.execute(
            f"SELECT id FROM {draft_tbl} WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        ).fetchone()
        if not owner:
            raise HTTPException(status_code=404, detail="Draft not found.")
        rows = conn.execute(
            f"SELECT id, section_key, title, content_markdown FROM {sec_tbl} "
            f"WHERE draft_id = ? AND {include_col} = 1 AND status = 'completed' ORDER BY order_index ASC",
            (draft_id,),
        ).fetchall()

    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, workspace_type, draft_id, "refine_all")

    refined_sections: list[str] = []
    skipped_sections: list[str] = []
    failed_sections: list[dict[str, str]] = []
    reasons_by_section: dict[str, list[str]] = {}
    total_pt = 0
    total_ct = 0

    try:
        for row in rows:
            if row["section_key"] in skip_keys or not (row["content_markdown"] or "").strip():
                skipped_sections.append(row["section_key"])
                continue
            should_ref, reasons = needs_auto_refinement(
                row["content_markdown"], payload.writing_sample
            )
            if not payload.force and not should_ref:
                skipped_sections.append(row["section_key"])
                continue

            reasons_by_section[row["section_key"]] = reasons or ["requested_polish"]
            res_id = ""
            try:
                res_id = reserve_tokens(user.id, 1800, attempt_id=attempt_id)
                polished, pt, ct = await auto_refine_section_text(
                    section_title=row["title"],
                    content_markdown=row["content_markdown"],
                    writing_sample=payload.writing_sample,
                    provider=payload.provider,
                    reasons=reasons or ["academic_polish"],
                )
                settle_tokens(res_id, pt + ct, conservative_fallback=1800)
                total_pt += pt
                total_ct += ct
                if polished != row["content_markdown"]:
                    save_section_version(
                        workspace_type,
                        draft_id,
                        row["id"],
                        row["content_markdown"],
                        "Before document-wide refinement",
                        user_id=user.id,
                    )
                    with get_db() as conn:
                        conn.execute(
                            f"UPDATE {sec_tbl} SET content_markdown = ?, revision = revision + 1, updated_at = ? WHERE id = ?",
                            (polished, _now_iso(), row["id"]),
                        )
                    refined_sections.append(row["section_key"])
                else:
                    skipped_sections.append(row["section_key"])
            except HTTPException as exc:
                failed_sections.append({"section_key": row["section_key"], "error": str(exc.detail)})
                break
            except (LLMConfigurationError, LLMAuthError, LLMRateLimitError) as exc:
                release_tokens(res_id)
                failed_sections.append({"section_key": row["section_key"], "error": str(exc)})
                break
            except LLMTimeoutError as exc:
                settle_tokens(res_id, None, conservative_fallback=600)
                failed_sections.append({"section_key": row["section_key"], "error": str(exc)})
            except (LLMTruncatedError, LLMContentFilterError) as exc:
                if exc.total_tokens > 0:
                    settle_tokens(res_id, exc.total_tokens)
                else:
                    settle_tokens(res_id, None, conservative_fallback=600)
                failed_sections.append({"section_key": row["section_key"], "error": str(exc)})
            except LLMError as exc:
                release_tokens(res_id)
                failed_sections.append({"section_key": row["section_key"], "error": str(exc)})
            except Exception as exc:
                release_tokens(res_id)
                failed_sections.append({"section_key": row["section_key"], "error": f"Refinement error: {str(exc)[:200]}"})

        batch_status = (
            "partial_failure"
            if failed_sections and refined_sections
            else "failed"
            if failed_sections
            else "completed"
        )
        finish_ai_job(attempt_id, batch_status)
        return {
            "draft_id": draft_id,
            "status": batch_status,
            "refined_count": len(refined_sections),
            "failed_count": len(failed_sections),
            "skipped_count": len(skipped_sections),
            "refined_sections": refined_sections,
            "failed_sections": failed_sections,
            "skipped_sections": skipped_sections,
            "reasons_by_section": reasons_by_section,
            "prompt_tokens": total_pt,
            "completion_tokens": total_ct,
        }
    except Exception:
        finish_ai_job(attempt_id, "failed")
        raise
