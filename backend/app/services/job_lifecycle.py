"""Shared generation lifecycle, completion semantics, and shutdown drain."""
import asyncio
from datetime import datetime, timezone

from fastapi import HTTPException

from app.db.database import get_db

_ACTIVE_TASKS: dict[str, asyncio.Task] = {}


def register_active_task(draft_id: str, task: asyncio.Task) -> None:
    _ACTIVE_TASKS[draft_id] = task


def unregister_active_task(draft_id: str) -> None:
    _ACTIVE_TASKS.pop(draft_id, None)


def has_active_task(draft_id: str) -> bool:
    task = _ACTIVE_TASKS.get(draft_id)
    return bool(task and not task.done())


def is_draft_cancelled(workspace_type: str, draft_id: str) -> bool:
    table = "report_drafts" if workspace_type == "project_report" else "paper_drafts"
    with get_db() as conn:
        row = conn.execute(
            f"SELECT cancel_requested FROM {table} WHERE id = ?", (draft_id,)
        ).fetchone()
    return bool(row and row["cancel_requested"])


def ensure_retryable_units(units: list, include_attr: str) -> None:
    """Reject empty retry requests before consuming quota (JOB-02)."""
    retryable = [
        u
        for u in units
        if getattr(u, include_attr) and u.status in {"failed", "cancelled"}
    ]
    if not retryable:
        raise HTTPException(
            status_code=400,
            detail="No failed or cancelled sections are eligible for retry.",
        )


def recompute_draft_status(
    conn,
    workspace_type: str,
    draft_id: str,
    cancelled: bool = False,
) -> str:
    """Determine final draft status strictly from persisted included unit states (JOB-02)."""
    if workspace_type == "project_report":
        rows = conn.execute(
            "SELECT status, content_markdown FROM report_chapters WHERE draft_id = ? AND include_in_report = 1",
            (draft_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT status, content_markdown FROM paper_sections WHERE draft_id = ? AND include_in_paper = 1",
            (draft_id,),
        ).fetchall()

    if not rows:
        final_status = "cancelled" if cancelled else "failed"
    else:
        completed = sum(
            1
            for r in rows
            if r["status"] == "completed" and bool((r["content_markdown"] or "").strip())
        )
        if completed == len(rows):
            final_status = "completed"
        elif cancelled:
            final_status = "cancelled"
        elif completed > 0:
            final_status = "partial_failure"
        else:
            final_status = "failed"

    table = "report_drafts" if workspace_type == "project_report" else "paper_drafts"
    conn.execute(
        f"UPDATE {table} SET status = ?, cancel_requested = 0, updated_at = ? WHERE id = ?",
        (final_status, datetime.now(timezone.utc).isoformat(), draft_id),
    )
    return final_status


async def drain_active_ai_tasks(timeout_s: float = 5.0) -> None:
    """Request cancellation and drain in-flight generation tasks on shutdown (JOB-06)."""
    tasks = [t for t in _ACTIVE_TASKS.values() if not t.done()]
    if not tasks:
        return
    for t in tasks:
        t.cancel()
    await asyncio.wait(tasks, timeout=timeout_s)
