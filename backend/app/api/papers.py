import asyncio
import json
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.documents import save_section_version
from app.core.auth import AuthUser, get_current_user
from app.db.database import get_db
from app.services.job_lifecycle import (
    ensure_retryable_units,
    has_active_task,
    is_draft_cancelled,
    recompute_draft_status,
    register_active_task,
    unregister_active_task,
)
from app.services.llm_service import LLMError, validate_provider_ready
from app.services.usage_limits import (
    check_and_consume_generation_quota,
    finish_ai_job,
    is_draft_job_running,
    release_tokens,
    reserve_ai_job,
    reserve_tokens,
    settle_tokens,
)
from app.services.writing_refiner import auto_refine_section_text, needs_auto_refinement
from app.schemas.models import (
    PaperDraftResponse,
    PaperOutlineCreateRequest,
    PaperOutlineUpdateRequest,
    PaperSectionResponse,
    PaperSectionUpdateRequest,
    PaperValidationResponse,
    ReportGenerateRequest,
)
from app.services.paper_generator import (
    build_paper_outline,
    build_shared_research_context,
    generate_single_paper_section,
    identify_paper_missing_info,
    load_paper_context,
    snapshot_draft_citations,
    summarize_section_deterministically,
)
from app.services.paper_validator import validate_paper_manuscript

router = APIRouter(prefix="/papers", tags=["papers"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fetch_paper_response(draft_id: str, user_id: str) -> PaperDraftResponse:
    with get_db() as conn:
        draft = conn.execute(
            "SELECT * FROM paper_drafts WHERE id = ? AND user_id = ?",
            (draft_id, user_id),
        ).fetchone()
        if not draft:
            raise HTTPException(status_code=404, detail="Research paper draft not found.")
        sec_rows = conn.execute(
            "SELECT * FROM paper_sections WHERE draft_id = ? ORDER BY order_index ASC",
            (draft_id,),
        ).fetchall()

    sections = [
        PaperSectionResponse(
            id=s["id"],
            draft_id=s["draft_id"],
            order_index=s["order_index"],
            section_key=s["section_key"],
            title=s["title"],
            include_in_paper=bool(s["include_in_paper"]),
            status=s["status"],
            content_markdown=s["content_markdown"],
            data_table_markdown=s["data_table_markdown"],
            mermaid_chart=s["mermaid_chart"],
            missing_flags=json.loads(s["missing_flags_json"]),
            error_message=s["error_message"],
            prompt_tokens=s["prompt_tokens"],
            completion_tokens=s["completion_tokens"],
            revision=int(s["revision"]) if "revision" in s.keys() else 1,
            updated_at=s["updated_at"],
        )
        for s in sec_rows
    ]

    with get_db() as conn:
        proj_row = conn.execute(
            "SELECT title FROM projects WHERE id = ?", (draft["project_id"],)
        ).fetchone()
    eff_title = (draft["title"] if "title" in draft.keys() and draft["title"] else None) or (
        proj_row["title"] if proj_row else ""
    )

    return PaperDraftResponse(
        id=draft["id"],
        project_id=draft["project_id"],
        title=eff_title,
        revision=int(draft["revision"]) if "revision" in draft.keys() else 1,
        status=draft["status"],
        venue_format=draft["venue_format"],
        citation_style=draft["citation_style"],
        research_questions=draft["research_questions"],
        datasets=draft["datasets"],
        experimental_methodology=draft["experimental_methodology"],
        user_results=draft["user_results"],
        keywords=draft["keywords"],
        ai_disclosure=bool(draft["ai_disclosure"]),
        missing_info=json.loads(draft["missing_info_json"]),
        total_prompt_tokens=draft["total_prompt_tokens"],
        total_completion_tokens=draft["total_completion_tokens"],
        cancel_requested=bool(draft["cancel_requested"]),
        sections=sections,
        created_at=draft["created_at"],
        updated_at=draft["updated_at"],
    )


def _recompute_paper_totals(draft_id: str) -> None:
    with get_db() as conn:
        sums = conn.execute(
            "SELECT COALESCE(SUM(prompt_tokens), 0) AS pt, COALESCE(SUM(completion_tokens), 0) AS ct FROM paper_sections WHERE draft_id = ?",
            (draft_id,),
        ).fetchone()
        conn.execute(
            "UPDATE paper_drafts SET total_prompt_tokens = ?, total_completion_tokens = ?, updated_at = ? WHERE id = ?",
            (sums["pt"], sums["ct"], _now_iso(), draft_id),
        )


async def _run_paper_loop(
    draft_id: str,
    user_id: str,
    provider: str | None,
    only_failed: bool = False,
    attempt_id: str = "",
) -> None:
    cancelled = False
    final_status = "failed"
    try:
        draft_data = _fetch_paper_response(draft_id, user_id)
        ctx = load_paper_context(draft_data.project_id, user_id)
        snapshot_draft_citations(draft_id, ctx.approved_citations)
        shared_ctx = build_shared_research_context(
            ctx=ctx,
            citation_style=draft_data.citation_style,
            research_questions=draft_data.research_questions,
            datasets=draft_data.datasets,
            experimental_methodology=draft_data.experimental_methodology,
            user_results=draft_data.user_results,
            keywords=draft_data.keywords,
        )
        prior_summaries: list[str] = []

        for sec in draft_data.sections:
            if not sec.include_in_paper:
                continue
            if (only_failed and sec.status not in {"failed", "cancelled"}) or (
                not only_failed and sec.status == "completed" and sec.content_markdown.strip()
            ):
                if sec.status == "completed" and sec.content_markdown.strip():
                    s_txt = summarize_section_deterministically(sec.title, sec.content_markdown)
                    if s_txt:
                        prior_summaries.append(s_txt)
                continue

            if is_draft_cancelled("research_paper", draft_id):
                cancelled = True
                with get_db() as conn:
                    conn.execute(
                        "UPDATE paper_sections SET status = 'cancelled', updated_at = ? WHERE id = ? AND status IN ('pending', 'generating')",
                        (_now_iso(), sec.id),
                    )
                continue

            with get_db() as conn:
                conn.execute(
                    "UPDATE paper_sections SET status = 'generating', error_message = '', updated_at = ? WHERE id = ?",
                    (_now_iso(), sec.id),
                )

            try:
                tok_res_id = reserve_tokens(user_id, 1800, attempt_id=attempt_id)
            except HTTPException as exc:
                with get_db() as conn:
                    conn.execute(
                        "UPDATE paper_sections SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
                        (str(exc.detail), _now_iso(), sec.id),
                    )
                _recompute_paper_totals(draft_id)
                continue

            result = None
            try:
                result = await generate_single_paper_section(
                    section=sec.model_dump(),
                    ctx=ctx,
                    venue_format=draft_data.venue_format,
                    citation_style=draft_data.citation_style,
                    research_questions=draft_data.research_questions,
                    datasets=draft_data.datasets,
                    experimental_methodology=draft_data.experimental_methodology,
                    user_results=draft_data.user_results,
                    keywords=draft_data.keywords,
                    provider=provider,
                    shared_ctx=shared_ctx,
                    prior_summaries=prior_summaries,
                )
            except Exception as exc:
                release_tokens(tok_res_id)
                with get_db() as conn:
                    conn.execute(
                        "UPDATE paper_sections SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
                        (f"Unexpected generation error: {str(exc)[:240]}", _now_iso(), sec.id),
                    )
                _recompute_paper_totals(draft_id)
                continue

            pt = int(result.get("prompt_tokens", 0) or 0)
            ct = int(result.get("completion_tokens", 0) or 0)
            if (pt + ct) > 0:
                settle_tokens(tok_res_id, pt + ct)
            elif result.get("uncertain_usage"):
                settle_tokens(tok_res_id, None, conservative_fallback=600)
            elif result["status"] == "failed":
                release_tokens(tok_res_id)
            else:
                settle_tokens(tok_res_id, pt + ct)

            if result["status"] != "failed":
                if (
                    pt > 0
                    and result["content_markdown"].strip()
                    and not is_draft_cancelled("research_paper", draft_id)
                ):
                    should_ref, reasons = needs_auto_refinement(result["content_markdown"])
                    if should_ref:
                        ref_tok_id = ""
                        try:
                            ref_tok_id = reserve_tokens(user_id, 800, attempt_id=attempt_id)
                            polished, r_pt, r_ct = await auto_refine_section_text(
                                section_title=sec.title,
                                content_markdown=result["content_markdown"],
                                provider=provider,
                                reasons=reasons,
                            )
                            settle_tokens(ref_tok_id, int(r_pt) + int(r_ct))
                            result["content_markdown"] = polished
                            result["prompt_tokens"] = pt + int(r_pt)
                            result["completion_tokens"] = ct + int(r_ct)
                        except Exception:
                            if ref_tok_id:
                                release_tokens(ref_tok_id)
                if result["content_markdown"].strip():
                    s_txt = summarize_section_deterministically(
                        sec.title, result["content_markdown"]
                    )
                    if s_txt:
                        prior_summaries.append(s_txt)

            with get_db() as conn:
                upd = conn.execute(
                    """
                    UPDATE paper_sections
                    SET status = ?, content_markdown = ?, data_table_markdown = ?,
                        mermaid_chart = ?, missing_flags_json = ?, error_message = ?,
                        prompt_tokens = ?, completion_tokens = ?, revision = revision + 1,
                        updated_at = ?
                    WHERE id = ? AND revision = ?
                    """,
                    (
                        result["status"],
                        result["content_markdown"],
                        result["data_table_markdown"],
                        result["mermaid_chart"],
                        json.dumps(result["missing_flags"]),
                        result["error_message"],
                        result["prompt_tokens"],
                        result["completion_tokens"],
                        _now_iso(),
                        sec.id,
                        sec.revision,
                    ),
                )
            if upd.rowcount == 0 and result["content_markdown"].strip():
                save_section_version(
                    "research_paper",
                    draft_id,
                    sec.id,
                    result["content_markdown"],
                    "Background generation (preserved newer manual edit)",
                    user_id=user_id,
                )
            _recompute_paper_totals(draft_id)
    except asyncio.CancelledError:
        cancelled = True
        with get_db() as conn:
            conn.execute(
                "UPDATE paper_sections SET status = 'cancelled', updated_at = ? WHERE draft_id = ? AND status = 'generating'",
                (_now_iso(), draft_id),
            )
    except Exception as exc:
        with get_db() as conn:
            conn.execute(
                "UPDATE paper_sections SET status = 'failed', error_message = ?, updated_at = ? WHERE draft_id = ? AND status = 'generating'",
                (f"Worker error: {str(exc)[:240]}", _now_iso(), draft_id),
            )
    finally:
        with get_db() as conn:
            final_status = recompute_draft_status(
                conn, "research_paper", draft_id, cancelled=cancelled
            )
        _recompute_paper_totals(draft_id)
        finish_ai_job(attempt_id, final_status)
        unregister_active_task(draft_id)


@router.get("/by-project/{project_id}", response_model=PaperDraftResponse | None)
def get_latest_paper_for_project(
    project_id: str,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM paper_drafts WHERE project_id = ? AND user_id = ? ORDER BY created_at DESC LIMIT 1",
            (project_id, user.id),
        ).fetchone()
    if not row:
        return None
    return _fetch_paper_response(row["id"], user.id)


@router.post(
    "/outline",
    response_model=PaperDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_paper_outline(
    payload: PaperOutlineCreateRequest,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    try:
        ctx = load_paper_context(payload.project_id, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if ctx.project.get("workspace_type") != "research_paper":
        raise HTTPException(
            status_code=400,
            detail="Research paper generation is only supported for Research Paper projects.",
        )

    missing = identify_paper_missing_info(
        ctx, payload.research_questions, payload.datasets, payload.user_results
    )
    sections = build_paper_outline(payload.ai_disclosure)
    draft_id = f"pdr_{uuid4().hex[:12]}"
    now = _now_iso()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO paper_drafts (
                id, user_id, project_id, status, venue_format, citation_style,
                research_questions, datasets, experimental_methodology, user_results,
                keywords, ai_disclosure, missing_info_json, created_at, updated_at
            ) VALUES (?, ?, ?, 'outline_ready', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                draft_id,
                user.id,
                payload.project_id,
                payload.venue_format,
                payload.citation_style,
                payload.research_questions,
                payload.datasets,
                payload.experimental_methodology,
                payload.user_results,
                payload.keywords,
                1 if payload.ai_disclosure else 0,
                json.dumps(missing),
                now,
                now,
            ),
        )
        for idx, item in enumerate(sections):
            sec_id = f"psc_{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO paper_sections (
                    id, draft_id, order_index, section_key, title,
                    include_in_paper, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    sec_id,
                    draft_id,
                    idx,
                    item["section_key"],
                    item["title"],
                    1 if item["include_in_paper"] else 0,
                    now,
                ),
            )

    return _fetch_paper_response(draft_id, user.id)


@router.patch("/{draft_id}/outline", response_model=PaperDraftResponse)
def update_paper_outline(
    draft_id: str,
    payload: PaperOutlineUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id, revision FROM paper_drafts WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Research paper draft not found.")
        if payload.expected_revision is not None and int(existing["revision"]) != payload.expected_revision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This paper draft changed in another tab or job. Reload before saving.",
            )

        now = _now_iso()
        updates: dict[str, object] = {"updated_at": now, "revision": int(existing["revision"]) + 1}
        for field in (
            "venue_format",
            "citation_style",
            "research_questions",
            "datasets",
            "experimental_methodology",
            "user_results",
            "keywords",
        ):
            val = getattr(payload, field)
            if val is not None:
                updates[field] = val
        if payload.ai_disclosure is not None:
            updates["ai_disclosure"] = 1 if payload.ai_disclosure else 0

        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        conn.execute(
            f"UPDATE paper_drafts SET {set_clause} WHERE id = ?",
            list(updates.values()) + [draft_id],
        )

        old_rows = conn.execute(
            "SELECT * FROM paper_sections WHERE draft_id = ?", (draft_id,)
        ).fetchall()
        old_by_id = {r["id"]: dict(r) for r in old_rows}

        conn.execute("DELETE FROM paper_sections WHERE draft_id = ?", (draft_id,))
        for idx, sec in enumerate(payload.sections):
            old = old_by_id.get(sec.id) if sec.id else None
            sec_id = old["id"] if old else f"psc_{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO paper_sections (
                    id, draft_id, order_index, section_key, title, include_in_paper,
                    status, content_markdown, data_table_markdown, mermaid_chart,
                    missing_flags_json, error_message, prompt_tokens, completion_tokens,
                    revision, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sec_id,
                    draft_id,
                    idx,
                    sec.section_key,
                    sec.title.strip(),
                    1 if sec.include_in_paper else 0,
                    old["status"] if old else "pending",
                    old["content_markdown"] if old else "",
                    old["data_table_markdown"] if old else "",
                    old["mermaid_chart"] if old else "",
                    old["missing_flags_json"] if old else "[]",
                    old["error_message"] if old else "",
                    old["prompt_tokens"] if old else 0,
                    old["completion_tokens"] if old else 0,
                    int(old["revision"]) if old and "revision" in old.keys() else 1,
                    now,
                ),
            )

    return _fetch_paper_response(draft_id, user.id)


@router.get("/{draft_id}", response_model=PaperDraftResponse)
def get_paper_draft(
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    return _fetch_paper_response(draft_id, user.id)


@router.post("/{draft_id}/generate", response_model=PaperDraftResponse)
async def start_paper_generation(
    draft_id: str,
    payload: ReportGenerateRequest | None = None,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    current = _fetch_paper_response(draft_id, user.id)
    if payload and payload.expected_revision is not None and current.revision != payload.expected_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Paper revision changed before generation started. Reload and review before continuing.",
        )
    if has_active_task(draft_id) or is_draft_job_running("research_paper", draft_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Generation is already in progress for this draft.",
        )
    provider = payload.provider if payload else None
    try:
        validate_provider_ready(provider)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, "research_paper", draft_id, "generate")

    overwrite = bool(payload.overwrite_existing) if payload else False
    for sec in current.sections:
        if sec.include_in_paper and sec.content_markdown.strip() and (overwrite or sec.status != "completed"):
            save_section_version(
                "research_paper",
                draft_id,
                sec.id,
                sec.content_markdown,
                "Before full generation",
                user_id=user.id,
            )

    with get_db() as conn:
        conn.execute(
            "UPDATE paper_drafts SET status = 'generating', cancel_requested = 0, revision = revision + 1, updated_at = ? WHERE id = ? AND user_id = ?",
            (_now_iso(), draft_id, user.id),
        )
        if overwrite:
            conn.execute(
                "UPDATE paper_sections SET status = 'pending', error_message = '' WHERE draft_id = ? AND include_in_paper = 1",
                (draft_id,),
            )
        else:
            conn.execute(
                "UPDATE paper_sections SET status = 'pending', error_message = '' WHERE draft_id = ? AND include_in_paper = 1 AND (status != 'completed' OR TRIM(content_markdown) = '')",
                (draft_id,),
            )

    task = asyncio.create_task(
        _run_paper_loop(
            draft_id,
            user_id=user.id,
            provider=provider,
            only_failed=False,
            attempt_id=attempt_id,
        )
    )
    register_active_task(draft_id, task)
    return _fetch_paper_response(draft_id, user.id)


@router.post("/{draft_id}/cancel", response_model=PaperDraftResponse)
def cancel_paper_generation(
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    _fetch_paper_response(draft_id, user.id)
    with get_db() as conn:
        conn.execute(
            "UPDATE paper_drafts SET cancel_requested = 1, updated_at = ? WHERE id = ? AND user_id = ?",
            (_now_iso(), draft_id, user.id),
        )
    return _fetch_paper_response(draft_id, user.id)


@router.post("/{draft_id}/retry-failed", response_model=PaperDraftResponse)
async def retry_failed_paper_sections(
    draft_id: str,
    payload: ReportGenerateRequest | None = None,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    current = _fetch_paper_response(draft_id, user.id)
    if has_active_task(draft_id) or is_draft_job_running("research_paper", draft_id):
        raise HTTPException(status_code=409, detail="Generation is already in progress.")
    ensure_retryable_units(current.sections, "include_in_paper")
    provider = payload.provider if payload else None
    try:
        validate_provider_ready(provider)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, "research_paper", draft_id, "retry")

    with get_db() as conn:
        conn.execute(
            "UPDATE paper_drafts SET status = 'generating', cancel_requested = 0, updated_at = ? WHERE id = ? AND user_id = ?",
            (_now_iso(), draft_id, user.id),
        )

    task = asyncio.create_task(
        _run_paper_loop(
            draft_id,
            user_id=user.id,
            provider=provider,
            only_failed=True,
            attempt_id=attempt_id,
        )
    )
    register_active_task(draft_id, task)
    return _fetch_paper_response(draft_id, user.id)


@router.post(
    "/{draft_id}/sections/{section_id}/regenerate",
    response_model=PaperDraftResponse,
)
async def regenerate_paper_section(
    draft_id: str,
    section_id: str,
    payload: ReportGenerateRequest | None = None,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    draft = _fetch_paper_response(draft_id, user.id)
    if has_active_task(draft_id) or is_draft_job_running("research_paper", draft_id):
        raise HTTPException(status_code=409, detail="Generation is already in progress for this draft.")
    target = next((s for s in draft.sections if s.id == section_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Section not found in draft.")
    provider = payload.provider if payload else None
    try:
        validate_provider_ready(provider)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, "research_paper", draft_id, "regenerate")
    try:
        ctx = load_paper_context(draft.project_id, user.id)
        snapshot_draft_citations(draft_id, ctx.approved_citations)
        shared_ctx = build_shared_research_context(
            ctx=ctx,
            citation_style=draft.citation_style,
            research_questions=draft.research_questions,
            datasets=draft.datasets,
            experimental_methodology=draft.experimental_methodology,
            user_results=draft.user_results,
            keywords=draft.keywords,
        )
        prior_summaries = [
            summarize_section_deterministically(s.title, s.content_markdown)
            for s in draft.sections
            if s.id != section_id and s.include_in_paper and s.status == "completed" and s.content_markdown.strip()
        ]
        prior_summaries = [s for s in prior_summaries if s]
        if target.content_markdown.strip():
            save_section_version(
                "research_paper", draft_id, section_id, target.content_markdown, "Before regenerate", user_id=user.id
            )

        tok_res_id = reserve_tokens(user.id, 1800, attempt_id=attempt_id)
        try:
            result = await generate_single_paper_section(
                section=target.model_dump(),
                ctx=ctx,
                venue_format=draft.venue_format,
                citation_style=draft.citation_style,
                research_questions=draft.research_questions,
                datasets=draft.datasets,
                experimental_methodology=draft.experimental_methodology,
                user_results=draft.user_results,
                keywords=draft.keywords,
                provider=provider,
                shared_ctx=shared_ctx,
                prior_summaries=prior_summaries,
            )
        except Exception:
            release_tokens(tok_res_id)
            raise

        pt = int(result.get("prompt_tokens", 0) or 0)
        ct = int(result.get("completion_tokens", 0) or 0)
        if (pt + ct) > 0:
            settle_tokens(tok_res_id, pt + ct)
        elif result.get("uncertain_usage"):
            settle_tokens(tok_res_id, None, conservative_fallback=600)
        elif result["status"] == "failed":
            release_tokens(tok_res_id)
        else:
            settle_tokens(tok_res_id, pt + ct)

        with get_db() as conn:
            conn.execute(
                """
                UPDATE paper_sections
                SET status = ?, content_markdown = ?, data_table_markdown = ?,
                    mermaid_chart = ?, missing_flags_json = ?, error_message = ?,
                    prompt_tokens = ?, completion_tokens = ?, updated_at = ?
                WHERE id = ? AND draft_id = ?
                """,
                (
                    result["status"],
                    result["content_markdown"],
                    result["data_table_markdown"],
                    result["mermaid_chart"],
                    json.dumps(result["missing_flags"]),
                    result["error_message"],
                    result["prompt_tokens"],
                    result["completion_tokens"],
                    _now_iso(),
                    section_id,
                    draft_id,
                ),
            )
            recompute_draft_status(conn, "research_paper", draft_id)
        _recompute_paper_totals(draft_id)
        finish_ai_job(
            attempt_id, "completed" if result["status"] == "completed" else "failed"
        )
        return _fetch_paper_response(draft_id, user.id)
    except Exception:
        finish_ai_job(attempt_id, "failed")
        raise


@router.patch("/{draft_id}/sections/{section_id}", response_model=PaperDraftResponse)
def update_paper_section_content(
    draft_id: str,
    section_id: str,
    payload: PaperSectionUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> PaperDraftResponse:
    _fetch_paper_response(draft_id, user.id)
    with get_db() as conn:
        row = conn.execute(
            "SELECT content_markdown, revision FROM paper_sections WHERE id = ? AND draft_id = ?",
            (section_id, draft_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Section not found.")
        if payload.expected_revision is not None and int(row["revision"]) != payload.expected_revision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This section was updated in another session or background job. Reload to avoid overwriting.",
            )
        old_md = row["content_markdown"]
        now = _now_iso()
        conn.execute(
            "UPDATE paper_sections SET content_markdown = ?, revision = revision + 1, updated_at = ? WHERE id = ?",
            (payload.content_markdown, now, section_id),
        )
        conn.execute(
            "UPDATE paper_drafts SET revision = revision + 1, updated_at = ? WHERE id = ?",
            (now, draft_id),
        )
    if old_md.strip() and old_md != payload.content_markdown:
        save_section_version(
            "research_paper", draft_id, section_id, old_md, "Autosave / edit", user_id=user.id
        )
    return _fetch_paper_response(draft_id, user.id)


@router.post("/{draft_id}/validate", response_model=PaperValidationResponse)
async def validate_paper_endpoint(
    draft_id: str,
    llm_review: bool = False,
    provider: str | None = None,
    user: AuthUser = Depends(get_current_user),
) -> PaperValidationResponse:
    draft = _fetch_paper_response(draft_id, user.id)
    if not llm_review:
        return await validate_paper_manuscript(
            draft, user_id=user.id, llm_review=False, provider=provider
        )
    try:
        validate_provider_ready(provider)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, "research_paper", draft_id, "validate_review")
    tok_res_id = reserve_tokens(user.id, 600, attempt_id=attempt_id)
    token_tracker: dict[str, int] = {"total_tokens": 0}
    try:
        res = await validate_paper_manuscript(
            draft,
            user_id=user.id,
            llm_review=True,
            provider=provider,
            token_tracker=token_tracker,
        )
        if token_tracker["total_tokens"] > 0:
            settle_tokens(tok_res_id, token_tracker["total_tokens"])
        else:
            release_tokens(tok_res_id)
        finish_ai_job(attempt_id, "completed")
        return res
    except Exception:
        release_tokens(tok_res_id)
        finish_ai_job(attempt_id, "failed")
        raise
