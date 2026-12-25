from datetime import datetime, timezone
import os
from pathlib import Path
import time
from uuid import uuid4

from fastapi import HTTPException, status

from app.core.config import settings
from app.db.database import get_db


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _ensure_usage_row(conn, user_id: str, date_utc: str) -> dict:
    row = conn.execute(
        "SELECT * FROM usage_daily WHERE user_id = ? AND date_utc = ?",
        (user_id, date_utc),
    ).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO usage_daily (user_id, date_utc, generations_count, tokens_used, uploads_count) VALUES (?, ?, 0, 0, 0)",
            (user_id, date_utc),
        )
        row = conn.execute(
            "SELECT * FROM usage_daily WHERE user_id = ? AND date_utc = ?",
            (user_id, date_utc),
        ).fetchone()
    return dict(row)


def settle_uncertain_reservation_rows(conn, rows) -> None:
    """Conservatively settle abandoned/expired token reservations instead of zeroing budgets (NEW-05)."""
    for row in rows:
        settled = min(int(row["reserved_tokens"]), 600)
        if settled > 0:
            conn.execute(
                """
                INSERT OR IGNORE INTO usage_daily (user_id, date_utc, generations_count, tokens_used, uploads_count)
                VALUES (?, ?, 0, 0, 0)
                """,
                (row["user_id"], row["date_utc"]),
            )
            conn.execute(
                "UPDATE usage_daily SET tokens_used = tokens_used + ? WHERE user_id = ? AND date_utc = ?",
                (settled, row["user_id"], row["date_utc"]),
            )
        conn.execute(
            "UPDATE token_reservations SET status = 'settled', settled_tokens = ? WHERE id = ?",
            (settled, row["id"]),
        )


def _expire_stale_leases(conn, now_epoch: int, now_iso: str) -> None:
    conn.execute(
        "UPDATE ai_jobs SET status = 'interrupted', updated_at = ? WHERE status = 'running' AND lease_expires_at <= ?",
        (now_iso, now_epoch),
    )
    expired_res = conn.execute(
        "SELECT id, user_id, date_utc, reserved_tokens FROM token_reservations WHERE status = 'reserved' AND expires_at <= ?",
        (now_epoch,),
    ).fetchall()
    settle_uncertain_reservation_rows(conn, expired_res)


def count_active_jobs(user_id: str) -> int:
    now_epoch = int(time.time())
    with get_db() as conn:
        ai_cnt = conn.execute(
            "SELECT COUNT(*) FROM ai_jobs WHERE user_id = ? AND status = 'running' AND lease_expires_at > ?",
            (user_id, now_epoch),
        ).fetchone()[0]
        rep = conn.execute(
            "SELECT COUNT(*) FROM report_drafts WHERE user_id = ? AND status = 'generating'",
            (user_id,),
        ).fetchone()[0]
        pap = conn.execute(
            "SELECT COUNT(*) FROM paper_drafts WHERE user_id = ? AND status = 'generating'",
            (user_id,),
        ).fetchone()[0]
    return max(int(ai_cnt), int(rep) + int(pap))


def is_draft_job_running(workspace_type: str, draft_id: str) -> bool:
    now_epoch = int(time.time())
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT 1 FROM ai_jobs
            WHERE workspace_type = ? AND draft_id = ? AND status = 'running' AND lease_expires_at > ?
            LIMIT 1
            """,
            (workspace_type, draft_id, now_epoch),
        ).fetchone()
    return bool(row)


def reserve_ai_job(
    user_id: str,
    workspace_type: str,
    draft_id: str,
    operation: str,
    *,
    lease_seconds: int = 300,
) -> str:
    """Atomically claim a per-draft, per-user, and global AI execution slot (JOB-04, JOB-10)."""
    now_epoch = int(time.time())
    now_iso = datetime.now(timezone.utc).isoformat()
    attempt_id = f"job_{uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _expire_stale_leases(conn, now_epoch, now_iso)
        if draft_id:
            busy_draft = conn.execute(
                "SELECT 1 FROM ai_jobs WHERE workspace_type = ? AND draft_id = ? AND status = 'running' LIMIT 1",
                (workspace_type, draft_id),
            ).fetchone()
            if busy_draft:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Another AI operation is already in progress for this document.",
                )
        user_running = conn.execute(
            "SELECT COUNT(*) FROM ai_jobs WHERE user_id = ? AND status = 'running'",
            (user_id,),
        ).fetchone()[0]
        if int(user_running) >= settings.max_concurrent_jobs_per_user:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Concurrent AI limit reached ({settings.max_concurrent_jobs_per_user} active jobs max).",
            )
        global_cap = max(2, settings.heavy_task_concurrency * 2)
        global_running = conn.execute(
            "SELECT COUNT(*) FROM ai_jobs WHERE status = 'running'",
        ).fetchone()[0]
        if int(global_running) >= global_cap:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service is busy with other requests. Please try again shortly.",
                headers={"Retry-After": "5"},
            )
        conn.execute(
            """
            INSERT INTO ai_jobs (
                attempt_id, user_id, workspace_type, draft_id, operation,
                status, lease_expires_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?)
            """,
            (
                attempt_id,
                user_id,
                workspace_type,
                draft_id,
                operation,
                now_epoch + lease_seconds,
                now_iso,
                now_iso,
            ),
        )
    return attempt_id


def finish_ai_job(attempt_id: str, final_status: str) -> None:
    if not attempt_id:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        conn.execute(
            "UPDATE ai_jobs SET status = ?, updated_at = ? WHERE attempt_id = ?",
            (final_status, now_iso, attempt_id),
        )


def reserve_tokens(
    user_id: str,
    estimated_max_tokens: int,
    *,
    attempt_id: str = "",
    ttl_seconds: int = 120,
) -> str:
    """Atomically reserve user and global token budget before an LLM call (JOB-07)."""
    est = max(1, int(estimated_max_tokens))
    today = _today_utc()
    now_epoch = int(time.time())
    now_iso = datetime.now(timezone.utc).isoformat()
    res_id = f"tok_{uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _expire_stale_leases(conn, now_epoch, now_iso)
        usage = _ensure_usage_row(conn, user_id, today)
        user_reserved = conn.execute(
            "SELECT COALESCE(SUM(reserved_tokens), 0) FROM token_reservations WHERE user_id = ? AND date_utc = ? AND status = 'reserved'",
            (user_id, today),
        ).fetchone()[0]
        if int(usage["tokens_used"]) + int(user_reserved) + est > settings.daily_token_budget:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Insufficient daily token budget ({settings.daily_token_budget} tokens/day).",
            )
        global_used = conn.execute(
            "SELECT COALESCE(SUM(tokens_used), 0) FROM usage_daily WHERE date_utc = ?",
            (today,),
        ).fetchone()[0]
        global_reserved = conn.execute(
            "SELECT COALESCE(SUM(reserved_tokens), 0) FROM token_reservations WHERE date_utc = ? AND status = 'reserved'",
            (today,),
        ).fetchone()[0]
        if int(global_used) + int(global_reserved) + est > settings.global_daily_token_budget:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Global daily token capacity reached. Please try again tomorrow.",
            )
        conn.execute(
            """
            INSERT INTO token_reservations (
                id, user_id, date_utc, attempt_id, reserved_tokens,
                settled_tokens, status, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, NULL, 'reserved', ?, ?)
            """,
            (res_id, user_id, today, attempt_id, est, now_epoch + ttl_seconds, now_iso),
        )
    return res_id


def settle_tokens(
    reservation_id: str,
    actual_total_tokens: int | None,
    *,
    conservative_fallback: int | None = None,
) -> int:
    """Settle a token reservation once with actual or conservative token usage (JOB-07)."""
    if not reservation_id:
        return 0
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT user_id, date_utc, reserved_tokens, status FROM token_reservations WHERE id = ?",
            (reservation_id,),
        ).fetchone()
        if not row or row["status"] != "reserved":
            return 0
        if actual_total_tokens is not None and actual_total_tokens > 0:
            settled = int(actual_total_tokens)
        elif conservative_fallback is not None and conservative_fallback > 0:
            settled = int(conservative_fallback)
        else:
            settled = int(row["reserved_tokens"])
        _ensure_usage_row(conn, row["user_id"], row["date_utc"])
        conn.execute(
            "UPDATE usage_daily SET tokens_used = tokens_used + ? WHERE user_id = ? AND date_utc = ?",
            (settled, row["user_id"], row["date_utc"]),
        )
        conn.execute(
            "UPDATE token_reservations SET status = 'settled', settled_tokens = ? WHERE id = ?",
            (settled, reservation_id),
        )
    return settled


def release_tokens(reservation_id: str) -> None:
    if not reservation_id:
        return
    with get_db() as conn:
        conn.execute(
            "UPDATE token_reservations SET status = 'released', settled_tokens = 0 WHERE id = ? AND status = 'reserved'",
            (reservation_id,),
        )


def check_and_consume_generation_quota(user_id: str) -> None:
    if count_active_jobs(user_id) >= settings.max_concurrent_jobs_per_user:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Concurrent generation limit reached ({settings.max_concurrent_jobs_per_user} active jobs max).",
        )

    today = _today_utc()
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        usage = _ensure_usage_row(conn, user_id, today)
        if usage["tokens_used"] >= settings.daily_token_budget:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily token budget exhausted ({settings.daily_token_budget} tokens/day).",
            )
        global_tokens = conn.execute(
            "SELECT COALESCE(SUM(tokens_used), 0) FROM usage_daily WHERE date_utc = ?",
            (today,),
        ).fetchone()[0]
        if int(global_tokens) >= settings.global_daily_token_budget:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Global daily token capacity reached. Please try again tomorrow.",
            )
        cur = conn.execute(
            """
            UPDATE usage_daily
            SET generations_count = generations_count + 1
            WHERE user_id = ? AND date_utc = ? AND generations_count < ?
            """,
            (user_id, today, settings.daily_generation_limit),
        )
        if cur.rowcount != 1:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily generation limit reached ({settings.daily_generation_limit}/day).",
            )


def get_user_storage_bytes(user_id: str) -> int:
    """Sum unique physical bytes stored for user_id across references, screenshots, supporting docs, and citations."""
    total = 0
    seen_paths: set[str] = set()

    def _add_entry(path_str: str | None, fallback_size: int | None = 0) -> None:
        nonlocal total
        if not path_str:
            return
        try:
            real_p = os.path.realpath(path_str)
        except OSError:
            real_p = path_str
        if real_p in seen_paths:
            return
        seen_paths.add(real_p)
        p = Path(real_p)
        if p.is_file():
            try:
                total += p.stat().st_size
                return
            except OSError:
                pass
        total += int(fallback_size or 0)

    with get_db() as conn:
        for table in ("reference_documents", "screenshots"):
            try:
                rows = conn.execute(
                    f"SELECT file_path, file_size FROM {table} WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
                for row in rows:
                    _add_entry(row["file_path"], row["file_size"])
            except Exception:
                pass

        try:
            sup_rows = conn.execute(
                """
                SELECT d.file_path, d.file_size
                FROM project_supporting_docs d
                JOIN projects p ON p.id = d.project_id
                WHERE p.user_id = ?
                """,
                (user_id,),
            ).fetchall()
            for row in sup_rows:
                _add_entry(row["file_path"], row["file_size"])
        except Exception:
            pass

    for sub in ("citations", "exports"):
        user_dir = settings.uploads_dir / sub / user_id
        if user_dir.is_dir():
            for fp in user_dir.rglob("*"):
                if fp.is_file():
                    _add_entry(str(fp), 0)

    return total


def check_storage_quota(user_id: str, incoming_bytes: int) -> None:
    if incoming_bytes <= 0:
        return
    used_bytes = get_user_storage_bytes(user_id)
    if used_bytes + incoming_bytes > settings.max_storage_bytes_per_user:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Per-user storage quota exceeded. Delete unused references, supporting files, or screenshots.",
        )


def check_and_consume_upload_quota(user_id: str, incoming_bytes: int = 0) -> None:
    if incoming_bytes > 0:
        check_storage_quota(user_id, incoming_bytes)
    today = _today_utc()
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _ensure_usage_row(conn, user_id, today)
        cur = conn.execute(
            """
            UPDATE usage_daily
            SET uploads_count = uploads_count + 1
            WHERE user_id = ? AND date_utc = ? AND uploads_count < ?
            """,
            (user_id, today, settings.daily_upload_limit),
        )
        if cur.rowcount != 1:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily upload limit reached ({settings.daily_upload_limit}/day).",
            )


def record_tokens_used(user_id: str, tokens: int) -> None:
    if tokens <= 0:
        return
    today = _today_utc()
    with get_db() as conn:
        _ensure_usage_row(conn, user_id, today)
        conn.execute(
            "UPDATE usage_daily SET tokens_used = tokens_used + ? WHERE user_id = ? AND date_utc = ?",
            (tokens, user_id, today),
        )


def get_user_usage_summary(user_id: str) -> dict[str, int]:
    today = _today_utc()
    with get_db() as conn:
        usage = _ensure_usage_row(conn, user_id, today)
    active_jobs = count_active_jobs(user_id)
    return {
        "generations_used": usage["generations_count"],
        "generations_limit": settings.daily_generation_limit,
        "tokens_used": usage["tokens_used"],
        "token_budget": settings.daily_token_budget,
        "uploads_used": usage["uploads_count"],
        "upload_limit": settings.daily_upload_limit,
        "active_jobs": active_jobs,
        "max_concurrent_jobs": settings.max_concurrent_jobs_per_user,
    }


def _available_invite(conn, code: str) -> bool:
    # A database record (including inactive or exhausted) always takes precedence.
    row = conn.execute("""
        SELECT active = 1 AND uses_count < max_uses AND
               (expires_at IS NULL OR julianday(expires_at) > julianday('now')) AS valid
        FROM invite_codes WHERE code = ?
    """, (code,)).fetchone()
    if row:
        return bool(row["valid"])
    return bool(code) and code in {item.strip() for item in settings.beta_invite_codes.split(",")}


def invite_available(code: str) -> bool:
    with get_db() as conn:
        return _available_invite(conn, code.strip())


def claim_membership(user_id: str, email: str, code: str) -> None:
    code = code.strip()
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM approved_users WHERE user_id = ?", (user_id,)).fetchone():
            return
        if not code or not _available_invite(conn, code):
            raise HTTPException(403, "Invitation unavailable.")
        # Environment-only codes acquire a persistent, single-use ledger on first claim.
        conn.execute("""
            INSERT OR IGNORE INTO invite_codes(code, max_uses, created_at)
            VALUES (?, 1, datetime('now'))
        """, (code,))
        changed = conn.execute("""
            UPDATE invite_codes SET uses_count = uses_count + 1
            WHERE code = ? AND active = 1 AND uses_count < max_uses
              AND (expires_at IS NULL OR expires_at > ?)
        """, (code, datetime.now(timezone.utc).isoformat()))
        if changed.rowcount != 1:
            raise HTTPException(403, "Invitation unavailable.")
        conn.execute("""
            INSERT INTO approved_users(user_id, email, invite_code, created_at)
            VALUES (?, ?, ?, datetime('now'))
        """, (user_id, email, code))
