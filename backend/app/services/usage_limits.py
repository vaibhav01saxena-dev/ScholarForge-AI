from datetime import datetime, timezone
import os
from pathlib import Path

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


def count_active_jobs(user_id: str) -> int:
    with get_db() as conn:
        rep = conn.execute(
            "SELECT COUNT(*) FROM report_drafts WHERE user_id = ? AND status = 'generating'",
            (user_id,),
        ).fetchone()[0]
        pap = conn.execute(
            "SELECT COUNT(*) FROM paper_drafts WHERE user_id = ? AND status = 'generating'",
            (user_id,),
        ).fetchone()[0]
    return int(rep) + int(pap)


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
              AND (expires_at IS NULL OR julianday(expires_at) > julianday('now'))
        """, (code,))
        if changed.rowcount != 1:
            raise HTTPException(403, "Invitation unavailable.")
        conn.execute("""
            INSERT INTO approved_users(user_id, email, invite_code, created_at)
            VALUES (?, ?, ?, datetime('now'))
        """, (user_id, email, code))
