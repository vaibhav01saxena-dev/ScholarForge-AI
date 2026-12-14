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
    PlacedScreenshot,
    ReportChapterResponse,
    ReportChapterUpdateRequest,
    ReportDraftResponse,
    ReportGenerateRequest,
    ReportOutlineCreateRequest,
    ReportOutlineUpdateRequest,
)
from app.services.llm_service import LLMError, get_ai_status, validate_provider_ready
from app.services.paper_generator import summarize_section_deterministically
from app.services.report_generator import (
    build_initial_outline,
    generate_single_chapter,
    identify_missing_information,
    load_project_context,
)

router = APIRouter(tags=["reports"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fetch_draft_response(draft_id: str, user_id: str) -> ReportDraftResponse:
    with get_db() as conn:
        draft = conn.execute(
            "SELECT * FROM report_drafts WHERE id = ? AND user_id = ?",
            (draft_id, user_id),
        ).fetchone()
        if not draft:
            raise HTTPException(status_code=404, detail="Report draft not found.")
        ch_rows = conn.execute(
            "SELECT * FROM report_chapters WHERE draft_id = ? ORDER BY order_index ASC",
            (draft_id,),
        ).fetchall()

    chapters = [
        ReportChapterResponse(
            id=c["id"],
            draft_id=c["draft_id"],
            order_index=c["order_index"],
            section_key=c["section_key"],
            title=c["title"],
            include_in_report=bool(c["include_in_report"]),
            status=c["status"],
            content_markdown=c["content_markdown"],
            mermaid_diagram=c["mermaid_diagram"],
            placed_screenshots=[
                PlacedScreenshot.model_validate(item)
                for item in json.loads(c["placed_screenshots_json"])
            ],
            missing_flags=json.loads(c["missing_flags_json"]),
            error_message=c["error_message"],
            prompt_tokens=c["prompt_tokens"],
            completion_tokens=c["completion_tokens"],
            revision=int(c["revision"]) if "revision" in c.keys() else 1,
            updated_at=c["updated_at"],
        )
        for c in ch_rows
    ]

    proj_row = None
    with get_db() as conn:
        proj_row = conn.execute(
            "SELECT title FROM projects WHERE id = ?", (draft["project_id"],)
        ).fetchone()
    eff_title = (draft["title"] if "title" in draft.keys() and draft["title"] else None) or (
        proj_row["title"] if proj_row else ""
    )

    return ReportDraftResponse(
        id=draft["id"],
        project_id=draft["project_id"],
        title=eff_title,
        revision=int(draft["revision"]) if "revision" in draft.keys() else 1,
        status=draft["status"],
        tone=draft["tone"],
        target_pages=draft["target_pages"],
        content_length=draft["content_length"],
        writing_sample=draft["writing_sample"],
        missing_info=json.loads(draft["missing_info_json"]),
        total_prompt_tokens=draft["total_prompt_tokens"],
        total_completion_tokens=draft["total_completion_tokens"],
        cancel_requested=bool(draft["cancel_requested"]),
        chapters=chapters,
        created_at=draft["created_at"],
        updated_at=draft["updated_at"],
    )


def _recompute_draft_totals(draft_id: str) -> None:
    with get_db() as conn:
        sums = conn.execute(
            """
            SELECT
                COALESCE(SUM(prompt_tokens), 0) AS pt,
                COALESCE(SUM(completion_tokens), 0) AS ct
            FROM report_chapters WHERE draft_id = ?
            """,
            (draft_id,),
        ).fetchone()
        conn.execute(
            """
            UPDATE report_drafts
            SET total_prompt_tokens = ?, total_completion_tokens = ?, updated_at = ?
            WHERE id = ?
            """,
            (sums["pt"], sums["ct"], _now_iso(), draft_id),
        )


async def _run_chapter_loop(
    draft_id: str,
    user_id: str,
    provider: str | None,
    only_failed: bool = False,
    attempt_id: str = "",
) -> None:
    cancelled = False
    final_status = "failed"
    try:
        draft_data = _fetch_draft_response(draft_id, user_id)
        ctx = load_project_context(draft_data.project_id, user_id)
        all_ch_dicts = [c.model_dump() for c in draft_data.chapters]
        prior_summaries: list[str] = []

        included_num = 0
        for ch in draft_data.chapters:
            if not ch.include_in_report:
                continue
            included_num += 1

            if only_failed and ch.status not in {"failed", "cancelled"}:
                if ch.status == "completed" and ch.content_markdown.strip():
                    s_txt = summarize_section_deterministically(ch.title, ch.content_markdown)
                    if s_txt:
                        prior_summaries.append(s_txt)
                continue
            if not only_failed and ch.status == "completed" and ch.content_markdown.strip():
                s_txt = summarize_section_deterministically(ch.title, ch.content_markdown)
                if s_txt:
                    prior_summaries.append(s_txt)
                continue

            if is_draft_cancelled("project_report", draft_id):
                cancelled = True
                with get_db() as conn:
                    conn.execute(
                        "UPDATE report_chapters SET status = 'cancelled', updated_at = ? WHERE id = ? AND status IN ('pending', 'generating')",
                        (_now_iso(), ch.id),
                    )
                continue

            with get_db() as conn:
                conn.execute(
                    "UPDATE report_chapters SET status = 'generating', error_message = '', updated_at = ? WHERE id = ?",
                    (_now_iso(), ch.id),
                )

            try:
                tok_res_id = reserve_tokens(user_id, 1800, attempt_id=attempt_id)
            except HTTPException as exc:
                with get_db() as conn:
                    conn.execute(
                        "UPDATE report_chapters SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
                        (str(exc.detail), _now_iso(), ch.id),
                    )
                _recompute_draft_totals(draft_id)
                continue

            result = None
            try:
                result = await generate_single_chapter(
                    chapter=ch.model_dump(),
                    chapter_num=included_num,
                    ctx=ctx,
                    all_chapters=all_ch_dicts,
                    tone=draft_data.tone,
                    target_pages=draft_data.target_pages,
                    content_length=draft_data.content_length,
                    writing_sample=draft_data.writing_sample,
                    provider=provider,
                    prior_summaries=prior_summaries,
                )
            except Exception as exc:
                release_tokens(tok_res_id)
                with get_db() as conn:
                    conn.execute(
                        "UPDATE report_chapters SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
                        (f"Unexpected generation error: {str(exc)[:240]}", _now_iso(), ch.id),
                    )
                _recompute_draft_totals(draft_id)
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
            if result["status"] != "failed" and (result.get("content_markdown") or "").strip():
                s_txt = summarize_section_deterministically(ch.title, result["content_markdown"])
                if s_txt:
                    prior_summaries.append(s_txt)

            if (
                result["status"] != "failed"
                and pt > 0
                and result["content_markdown"].strip()
                and not is_draft_cancelled("project_report", draft_id)
            ):
                should_ref, reasons = needs_auto_refinement(
                    result["content_markdown"], draft_data.writing_sample
                )
                if should_ref:
                    ref_tok_id = ""
                    try:
                        ref_tok_id = reserve_tokens(user_id, 800, attempt_id=attempt_id)
                        polished, r_pt, r_ct = await auto_refine_section_text(
                            section_title=ch.title,
                            content_markdown=result["content_markdown"],
                            writing_sample=draft_data.writing_sample,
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

            with get_db() as conn:
                upd = conn.execute(
                    """
                    UPDATE report_chapters
                    SET status = ?, content_markdown = ?, mermaid_diagram = ?,
                        placed_screenshots_json = ?, missing_flags_json = ?,
                        error_message = ?, prompt_tokens = ?, completion_tokens = ?,
                        revision = revision + 1, updated_at = ?
                    WHERE id = ? AND revision = ?
                    """,
                    (
                        result["status"],
                        result["content_markdown"],
                        result["mermaid_diagram"],
                        json.dumps(result["placed_screenshots"]),
                        json.dumps(result["missing_flags"]),
                        result["error_message"],
                        result["prompt_tokens"],
                        result["completion_tokens"],
                        _now_iso(),
                        ch.id,
                        ch.revision,
                    ),
                )
            if upd.rowcount == 0 and result["content_markdown"].strip():
                save_section_version(
                    "project_report",
                    draft_id,
                    ch.id,
                    result["content_markdown"],
                    "Background generation (preserved newer manual edit)",
                    user_id=user_id,
                )
            _recompute_draft_totals(draft_id)
    except asyncio.CancelledError:
        cancelled = True
        with get_db() as conn:
            conn.execute(
                "UPDATE report_chapters SET status = 'cancelled', updated_at = ? WHERE draft_id = ? AND status = 'generating'",
                (_now_iso(), draft_id),
            )
    except Exception as exc:
        with get_db() as conn:
            conn.execute(
                "UPDATE report_chapters SET status = 'failed', error_message = ?, updated_at = ? WHERE draft_id = ? AND status = 'generating'",
                (f"Worker error: {str(exc)[:240]}", _now_iso(), draft_id),
            )
    finally:
        with get_db() as conn:
            final_status = recompute_draft_status(
                conn, "project_report", draft_id, cancelled=cancelled
            )
        _recompute_draft_totals(draft_id)
        finish_ai_job(attempt_id, final_status)
        unregister_active_task(draft_id)


@router.get("/ai/status")
def ai_provider_status() -> dict[str, object]:
    """Return server-side AI provider readiness (never exposes API keys)."""
    return get_ai_status()


@router.get("/reports/by-project/{project_id}", response_model=ReportDraftResponse | None)
def get_latest_report_for_project(
    project_id: str,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM report_drafts WHERE project_id = ? AND user_id = ? ORDER BY created_at DESC LIMIT 1",
            (project_id, user.id),
        ).fetchone()
    if not row:
        return None
    return _fetch_draft_response(row["id"], user.id)


@router.post(
    "/reports/outline",
    response_model=ReportDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_report_outline(
    payload: ReportOutlineCreateRequest,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    try:
        ctx = load_project_context(payload.project_id, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if ctx.project.get("workspace_type") != "project_report":
        raise HTTPException(
            status_code=400,
            detail="Report generation is only supported for Project Report projects.",
        )

    missing_info = identify_missing_information(ctx)
    outline_items = build_initial_outline(ctx)

    draft_id = f"drf_{uuid4().hex[:12]}"
    now = _now_iso()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO report_drafts (
                id, user_id, project_id, status, tone, target_pages, content_length,
                writing_sample, missing_info_json, created_at, updated_at
            ) VALUES (?, ?, ?, 'outline_ready', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                draft_id,
                user.id,
                payload.project_id,
                payload.tone,
                payload.target_pages,
                payload.content_length,
                payload.writing_sample,
                json.dumps(missing_info),
                now,
                now,
            ),
        )
        for idx, item in enumerate(outline_items):
            ch_id = f"chp_{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO report_chapters (
                    id, draft_id, order_index, section_key, title,
                    include_in_report, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    ch_id,
                    draft_id,
                    idx,
                    item["section_key"],
                    item["title"],
                    1 if item["include_in_report"] else 0,
                    now,
                ),
            )

    return _fetch_draft_response(draft_id, user.id)


@router.patch("/reports/{draft_id}/outline", response_model=ReportDraftResponse)
def update_report_outline(
    draft_id: str,
    payload: ReportOutlineUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id, revision FROM report_drafts WHERE id = ? AND user_id = ?",
            (draft_id, user.id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Report draft not found.")
        if payload.expected_revision is not None and int(existing["revision"]) != payload.expected_revision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This draft changed in another tab or job. Reload before saving the outline.",
            )

        now = _now_iso()
        updates: dict[str, object] = {"updated_at": now, "revision": int(existing["revision"]) + 1}
        if payload.tone is not None:
            updates["tone"] = payload.tone
        if payload.target_pages is not None:
            updates["target_pages"] = payload.target_pages
        if payload.content_length is not None:
            updates["content_length"] = payload.content_length
        if payload.writing_sample is not None:
            updates["writing_sample"] = payload.writing_sample

        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        conn.execute(
            f"UPDATE report_drafts SET {set_clause} WHERE id = ?",
            list(updates.values()) + [draft_id],
        )

        # Preserve existing generated content for retained chapter IDs
        old_rows = conn.execute(
            "SELECT * FROM report_chapters WHERE draft_id = ?", (draft_id,)
        ).fetchall()
        old_by_id = {r["id"]: dict(r) for r in old_rows}

        conn.execute("DELETE FROM report_chapters WHERE draft_id = ?", (draft_id,))
        for idx, ch in enumerate(payload.chapters):
            old = old_by_id.get(ch.id) if ch.id else None
            ch_id = old["id"] if old else f"chp_{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO report_chapters (
                    id, draft_id, order_index, section_key, title, include_in_report,
                    status, content_markdown, mermaid_diagram, placed_screenshots_json,
                    missing_flags_json, error_message, prompt_tokens, completion_tokens,
                    revision, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ch_id,
                    draft_id,
                    idx,
                    ch.section_key,
                    ch.title.strip(),
                    1 if ch.include_in_report else 0,
                    old["status"] if old else "pending",
                    old["content_markdown"] if old else "",
                    old["mermaid_diagram"] if old else "",
                    old["placed_screenshots_json"] if old else "[]",
                    old["missing_flags_json"] if old else "[]",
                    old["error_message"] if old else "",
                    old["prompt_tokens"] if old else 0,
                    old["completion_tokens"] if old else 0,
                    int(old["revision"]) if old and "revision" in old.keys() else 1,
                    now,
                ),
            )

    return _fetch_draft_response(draft_id, user.id)


@router.get("/reports/{draft_id}", response_model=ReportDraftResponse)
def get_report_draft(
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    return _fetch_draft_response(draft_id, user.id)


@router.post("/reports/{draft_id}/generate", response_model=ReportDraftResponse)
async def start_report_generation(
    draft_id: str,
    payload: ReportGenerateRequest | None = None,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    current = _fetch_draft_response(draft_id, user.id)
    if payload and payload.expected_revision is not None and current.revision != payload.expected_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft revision changed before generation started. Reload and review before continuing.",
        )
    if has_active_task(draft_id) or is_draft_job_running("project_report", draft_id):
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
    attempt_id = reserve_ai_job(user.id, "project_report", draft_id, "generate")

    overwrite = bool(payload.overwrite_existing) if payload else False
    for ch in current.chapters:
        if ch.include_in_report and ch.content_markdown.strip() and (overwrite or ch.status != "completed"):
            save_section_version(
                "project_report",
                draft_id,
                ch.id,
                ch.content_markdown,
                "Before full generation",
                user_id=user.id,
            )

    with get_db() as conn:
        conn.execute(
            "UPDATE report_drafts SET status = 'generating', cancel_requested = 0, revision = revision + 1, updated_at = ? WHERE id = ? AND user_id = ?",
            (_now_iso(), draft_id, user.id),
        )
        if overwrite:
            conn.execute(
                "UPDATE report_chapters SET status = 'pending', error_message = '' WHERE draft_id = ? AND include_in_report = 1",
                (draft_id,),
            )
        else:
            conn.execute(
                "UPDATE report_chapters SET status = 'pending', error_message = '' WHERE draft_id = ? AND include_in_report = 1 AND (status != 'completed' OR TRIM(content_markdown) = '')",
                (draft_id,),
            )

    task = asyncio.create_task(
        _run_chapter_loop(
            draft_id,
            user_id=user.id,
            provider=provider,
            only_failed=False,
            attempt_id=attempt_id,
        )
    )
    register_active_task(draft_id, task)
    return _fetch_draft_response(draft_id, user.id)


@router.post("/reports/{draft_id}/cancel", response_model=ReportDraftResponse)
def cancel_report_generation(
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    _fetch_draft_response(draft_id, user.id)
    with get_db() as conn:
        conn.execute(
            "UPDATE report_drafts SET cancel_requested = 1, updated_at = ? WHERE id = ? AND user_id = ?",
            (_now_iso(), draft_id, user.id),
        )
    return _fetch_draft_response(draft_id, user.id)


@router.post("/reports/{draft_id}/retry-failed", response_model=ReportDraftResponse)
async def retry_failed_chapters(
    draft_id: str,
    payload: ReportGenerateRequest | None = None,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    current = _fetch_draft_response(draft_id, user.id)
    if has_active_task(draft_id) or is_draft_job_running("project_report", draft_id):
        raise HTTPException(status_code=409, detail="Generation is already in progress.")
    ensure_retryable_units(current.chapters, "include_in_report")
    provider = payload.provider if payload else None
    try:
        validate_provider_ready(provider)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, "project_report", draft_id, "retry")

    with get_db() as conn:
        conn.execute(
            "UPDATE report_drafts SET status = 'generating', cancel_requested = 0, updated_at = ? WHERE id = ? AND user_id = ?",
            (_now_iso(), draft_id, user.id),
        )

    task = asyncio.create_task(
        _run_chapter_loop(
            draft_id,
            user_id=user.id,
            provider=provider,
            only_failed=True,
            attempt_id=attempt_id,
        )
    )
    register_active_task(draft_id, task)
    return _fetch_draft_response(draft_id, user.id)


@router.post(
    "/reports/{draft_id}/chapters/{chapter_id}/regenerate",
    response_model=ReportDraftResponse,
)
async def regenerate_single_chapter(
    draft_id: str,
    chapter_id: str,
    payload: ReportGenerateRequest | None = None,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    draft = _fetch_draft_response(draft_id, user.id)
    if has_active_task(draft_id) or is_draft_job_running("project_report", draft_id):
        raise HTTPException(status_code=409, detail="Generation is already in progress for this draft.")
    target = None
    chapter_num = 0
    for ch in draft.chapters:
        if ch.include_in_report:
            chapter_num += 1
        if ch.id == chapter_id:
            target = ch
            break
    if not target:
        raise HTTPException(status_code=404, detail="Chapter not found in draft.")
    provider = payload.provider if payload else None
    try:
        validate_provider_ready(provider)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_and_consume_generation_quota(user.id)
    attempt_id = reserve_ai_job(user.id, "project_report", draft_id, "regenerate")
    try:
        ctx = load_project_context(draft.project_id, user.id)
        all_ch_dicts = [c.model_dump() for c in draft.chapters]
        if target.content_markdown.strip():
            save_section_version(
                "project_report", draft_id, chapter_id, target.content_markdown, "Before regenerate", user_id=user.id
            )

        tok_res_id = reserve_tokens(user.id, 1800, attempt_id=attempt_id)
        try:
            result = await generate_single_chapter(
                chapter=target.model_dump(),
                chapter_num=max(1, chapter_num),
                ctx=ctx,
                all_chapters=all_ch_dicts,
                tone=draft.tone,
                target_pages=draft.target_pages,
                content_length=draft.content_length,
                writing_sample=draft.writing_sample,
                provider=provider,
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
                UPDATE report_chapters
                SET status = ?, content_markdown = ?, mermaid_diagram = ?,
                    placed_screenshots_json = ?, missing_flags_json = ?,
                    error_message = ?, prompt_tokens = ?, completion_tokens = ?,
                    updated_at = ?
                WHERE id = ? AND draft_id = ?
                """,
                (
                    result["status"],
                    result["content_markdown"],
                    result["mermaid_diagram"],
                    json.dumps(result["placed_screenshots"]),
                    json.dumps(result["missing_flags"]),
                    result["error_message"],
                    result["prompt_tokens"],
                    result["completion_tokens"],
                    _now_iso(),
                    chapter_id,
                    draft_id,
                ),
            )
            recompute_draft_status(conn, "project_report", draft_id)
        _recompute_draft_totals(draft_id)
        finish_ai_job(
            attempt_id, "completed" if result["status"] == "completed" else "failed"
        )
        return _fetch_draft_response(draft_id, user.id)
    except Exception:
        finish_ai_job(attempt_id, "failed")
        raise


@router.patch(
    "/reports/{draft_id}/chapters/{chapter_id}",
    response_model=ReportDraftResponse,
)
def update_chapter_content(
    draft_id: str,
    chapter_id: str,
    payload: ReportChapterUpdateRequest,
    user: AuthUser = Depends(get_current_user),
) -> ReportDraftResponse:
    _fetch_draft_response(draft_id, user.id)
    with get_db() as conn:
        row = conn.execute(
            "SELECT content_markdown, revision FROM report_chapters WHERE id = ? AND draft_id = ?",
            (chapter_id, draft_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Chapter not found.")
        if payload.expected_revision is not None and int(row["revision"]) != payload.expected_revision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This chapter was updated in another session or background job. Reload to avoid overwriting.",
            )
        old_md = row["content_markdown"]
        now = _now_iso()
        conn.execute(
            "UPDATE report_chapters SET content_markdown = ?, revision = revision + 1, updated_at = ? WHERE id = ?",
            (payload.content_markdown, now, chapter_id),
        )
        conn.execute(
            "UPDATE report_drafts SET revision = revision + 1, updated_at = ? WHERE id = ?",
            (now, draft_id),
        )
    if old_md.strip() and old_md != payload.content_markdown:
        save_section_version(
            "project_report", draft_id, chapter_id, old_md, "Autosave / edit", user_id=user.id
        )
    return _fetch_draft_response(draft_id, user.id)
