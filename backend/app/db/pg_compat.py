"""Minimal sqlite3-compatible wrapper around psycopg for Neon PostgreSQL.

Keeps local SQLite untouched when DATABASE_URL is unset while running all 19 tables,
advisory-locked transactions, and dict/index row access cleanly on PostgreSQL.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Sequence


class CompatRow(dict):
    """Row supporting both sqlite3.Row-style integer indexing and column-name access."""

    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)

    def __iter__(self):
        return iter(super().keys())


_INSERT_OR_IGNORE_RE = re.compile(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", re.IGNORECASE)
_INSERT_OR_REPLACE_CACHE_RE = re.compile(
    r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+research_search_cache\s*\(([^)]+)\)\s*VALUES\s*\(([^)]+)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _replace_qmarks(sql: str) -> str:
    """Convert SQLite '?' placeholders to psycopg '%s', ignoring single-quoted literals."""
    out: list[str] = []
    in_str = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_str and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_str = not in_str
        elif ch == "?" and not in_str:
            out.append("%s")
        elif ch == "%" and not in_str:
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def translate_sql(sql: str) -> str | None:
    """Translate small SQLite-only idioms into PostgreSQL equivalents."""
    stripped = sql.strip()
    upper = stripped.upper().rstrip(";")
    if upper.startswith("PRAGMA "):
        return None
    if upper == "BEGIN IMMEDIATE":
        return "SELECT pg_advisory_xact_lock(7842109)"

    m_cache = _INSERT_OR_REPLACE_CACHE_RE.match(stripped.rstrip(";"))
    if m_cache:
        cols, vals = m_cache.group(1), m_cache.group(2)
        return _replace_qmarks(
            f"INSERT INTO research_search_cache ({cols}) VALUES ({vals}) "
            "ON CONFLICT (cache_key) DO UPDATE SET "
            "results_json = EXCLUDED.results_json, created_at = EXCLUDED.created_at"
        )

    if _INSERT_OR_IGNORE_RE.match(stripped):
        rewritten = _INSERT_OR_IGNORE_RE.sub("INSERT INTO ", stripped.rstrip(";"), count=1)
        return _replace_qmarks(rewritten + " ON CONFLICT DO NOTHING")

    rewritten = re.sub(r"datetime\(\s*'now'\s*\)", "CURRENT_TIMESTAMP::text", stripped, flags=re.IGNORECASE)
    return _replace_qmarks(rewritten)


class CompatCursor:
    def __init__(self, cur: Any = None, noop: bool = False) -> None:
        self._cur = cur
        self._noop = noop
        self._columns = [d.name for d in (cur.description or [])] if cur is not None else []
        self.rowcount: int = 0 if noop else (cur.rowcount if cur is not None else 0)

    def fetchone(self) -> CompatRow | None:
        if self._noop or self._cur is None:
            return None
        row = self._cur.fetchone()
        if row is None:
            return None
        return CompatRow(self._columns, row)

    def fetchall(self) -> list[CompatRow]:
        if self._noop or self._cur is None:
            return []
        return [CompatRow(self._columns, r) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    def __init__(self, dsn: str) -> None:
        import psycopg

        self._conn = psycopg.connect(dsn, autocommit=False)

    def execute(self, sql: str, params: Sequence[Any] | Iterable[Any] = ()) -> CompatCursor:
        translated = translate_sql(sql)
        if translated is None:
            return CompatCursor(noop=True)
        cur = self._conn.cursor()
        param_tuple = tuple(params) if params is not None else ()
        if param_tuple:
            cur.execute(translated, param_tuple)
        else:
            cur.execute(translated)
        return CompatCursor(cur)

    def executemany(self, sql: str, seq_of_params: Iterable[Sequence[Any]]) -> CompatCursor:
        translated = translate_sql(sql)
        if translated is None:
            return CompatCursor(noop=True)
        cur = self._conn.cursor()
        cur.executemany(translated, list(seq_of_params))
        return CompatCursor(cur)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


POSTGRES_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS reference_documents (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        workspace_scope TEXT NOT NULL DEFAULT 'shared',
        original_filename TEXT NOT NULL,
        stored_filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        file_size BIGINT NOT NULL,
        sha256 TEXT NOT NULL,
        page_count INTEGER NOT NULL DEFAULT 0,
        is_scanned INTEGER NOT NULL DEFAULT 0,
        extraction_status TEXT NOT NULL DEFAULT 'completed',
        template_profile_json TEXT NOT NULL,
        extracted_preview_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        workspace_type TEXT NOT NULL CHECK(workspace_type IN ('project_report', 'research_paper')),
        title TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        objectives TEXT NOT NULL DEFAULT '',
        problem_statement TEXT NOT NULL DEFAULT '',
        tech_stack TEXT NOT NULL DEFAULT '',
        implemented_features TEXT NOT NULL DEFAULT '',
        student_name TEXT NOT NULL DEFAULT '',
        student_id TEXT NOT NULL DEFAULT '',
        university TEXT NOT NULL DEFAULT '',
        department TEXT NOT NULL DEFAULT '',
        supervisor_name TEXT NOT NULL DEFAULT '',
        custom_instructions TEXT NOT NULL DEFAULT '',
        venue_format TEXT NOT NULL DEFAULT 'ieee',
        citation_style TEXT NOT NULL DEFAULT 'ieee',
        report_template TEXT NOT NULL DEFAULT 'engineering-capstone',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS project_references (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        reference_id TEXT NOT NULL REFERENCES reference_documents(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        PRIMARY KEY (project_id, reference_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS project_supporting_docs (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        original_filename TEXT NOT NULL,
        stored_filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        file_size BIGINT NOT NULL,
        mime_type TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS screenshots (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        workspace_type TEXT NOT NULL DEFAULT 'shared',
        project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
        source_type TEXT NOT NULL CHECK(source_type IN ('captured', 'uploaded')),
        page_url TEXT NOT NULL DEFAULT '',
        page_path TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        headings_json TEXT NOT NULL DEFAULT '[]',
        ui_features_json TEXT NOT NULL DEFAULT '[]',
        content_excerpt TEXT NOT NULL DEFAULT '',
        stored_filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        file_size BIGINT NOT NULL,
        mime_type TEXT NOT NULL DEFAULT 'image/png',
        selected INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS repository_analyses (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        workspace_type TEXT NOT NULL CHECK(workspace_type IN ('project_report', 'research_paper')),
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        source_type TEXT NOT NULL CHECK(source_type IN ('github_url', 'zip_upload')),
        source_label TEXT NOT NULL,
        readme_summary TEXT NOT NULL DEFAULT '',
        directory_tree_json TEXT NOT NULL DEFAULT '[]',
        dependencies_json TEXT NOT NULL DEFAULT '[]',
        architecture_summary TEXT NOT NULL DEFAULT '',
        api_endpoints_json TEXT NOT NULL DEFAULT '[]',
        database_models_json TEXT NOT NULL DEFAULT '[]',
        implemented_features_json TEXT NOT NULL DEFAULT '[]',
        files_scanned INTEGER NOT NULL DEFAULT 0,
        files_skipped INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS report_drafts (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        title TEXT NOT NULL DEFAULT '',
        revision INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'outline_ready',
        tone TEXT NOT NULL DEFAULT 'formal_academic',
        target_pages INTEGER NOT NULL DEFAULT 25,
        content_length TEXT NOT NULL DEFAULT 'standard',
        writing_sample TEXT NOT NULL DEFAULT '',
        missing_info_json TEXT NOT NULL DEFAULT '[]',
        total_prompt_tokens INTEGER NOT NULL DEFAULT 0,
        total_completion_tokens INTEGER NOT NULL DEFAULT 0,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS report_chapters (
        id TEXT PRIMARY KEY,
        draft_id TEXT NOT NULL REFERENCES report_drafts(id) ON DELETE CASCADE,
        order_index INTEGER NOT NULL,
        section_key TEXT NOT NULL,
        title TEXT NOT NULL,
        include_in_report INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'pending',
        content_markdown TEXT NOT NULL DEFAULT '',
        mermaid_diagram TEXT NOT NULL DEFAULT '',
        placed_screenshots_json TEXT NOT NULL DEFAULT '[]',
        missing_flags_json TEXT NOT NULL DEFAULT '[]',
        error_message TEXT NOT NULL DEFAULT '',
        prompt_tokens INTEGER NOT NULL DEFAULT 0,
        completion_tokens INTEGER NOT NULL DEFAULT 0,
        revision INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS research_search_cache (
        cache_key TEXT PRIMARY KEY,
        results_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_citations (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        source TEXT NOT NULL CHECK(source IN ('crossref', 'openalex', 'manual')),
        title TEXT NOT NULL,
        authors_json TEXT NOT NULL DEFAULT '[]',
        year INTEGER,
        doi TEXT NOT NULL DEFAULT '',
        venue TEXT NOT NULL DEFAULT '',
        abstract TEXT NOT NULL DEFAULT '',
        approved INTEGER NOT NULL DEFAULT 0,
        has_full_text INTEGER NOT NULL DEFAULT 0,
        citation_key TEXT NOT NULL DEFAULT '',
        full_text_excerpt TEXT NOT NULL DEFAULT '',
        pdf_path TEXT NOT NULL DEFAULT '',
        extraction_status TEXT NOT NULL DEFAULT 'metadata_only',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_drafts (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        title TEXT NOT NULL DEFAULT '',
        revision INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'outline_ready',
        venue_format TEXT NOT NULL DEFAULT 'ieee',
        citation_style TEXT NOT NULL DEFAULT 'ieee',
        research_questions TEXT NOT NULL DEFAULT '',
        datasets TEXT NOT NULL DEFAULT '',
        experimental_methodology TEXT NOT NULL DEFAULT '',
        user_results TEXT NOT NULL DEFAULT '',
        keywords TEXT NOT NULL DEFAULT '',
        ai_disclosure INTEGER NOT NULL DEFAULT 1,
        missing_info_json TEXT NOT NULL DEFAULT '[]',
        total_prompt_tokens INTEGER NOT NULL DEFAULT 0,
        total_completion_tokens INTEGER NOT NULL DEFAULT 0,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        citation_snapshot_json TEXT NOT NULL DEFAULT '{}',
        last_validated_digest TEXT NOT NULL DEFAULT '',
        last_validated_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS paper_sections (
        id TEXT PRIMARY KEY,
        draft_id TEXT NOT NULL REFERENCES paper_drafts(id) ON DELETE CASCADE,
        order_index INTEGER NOT NULL,
        section_key TEXT NOT NULL,
        title TEXT NOT NULL,
        include_in_paper INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'pending',
        content_markdown TEXT NOT NULL DEFAULT '',
        data_table_markdown TEXT NOT NULL DEFAULT '',
        mermaid_chart TEXT NOT NULL DEFAULT '',
        missing_flags_json TEXT NOT NULL DEFAULT '[]',
        error_message TEXT NOT NULL DEFAULT '',
        prompt_tokens INTEGER NOT NULL DEFAULT 0,
        completion_tokens INTEGER NOT NULL DEFAULT 0,
        revision INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS section_versions (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'dev-local-user',
        workspace_type TEXT NOT NULL CHECK(workspace_type IN ('project_report', 'research_paper')),
        draft_id TEXT NOT NULL,
        section_id TEXT NOT NULL,
        content_markdown TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS demo_sessions (
        user_id TEXT PRIMARY KEY,
        resume_hash TEXT UNIQUE NOT NULL,
        expires_at BIGINT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS usage_daily (
        user_id TEXT NOT NULL,
        date_utc TEXT NOT NULL,
        generations_count INTEGER NOT NULL DEFAULT 0,
        tokens_used BIGINT NOT NULL DEFAULT 0,
        uploads_count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, date_utc)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS invite_codes (
        code TEXT PRIMARY KEY,
        max_uses INTEGER NOT NULL DEFAULT 10,
        uses_count INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        expires_at TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS approved_users (
        user_id TEXT PRIMARY KEY,
        email TEXT NOT NULL DEFAULT '',
        invite_code TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ai_jobs (
        attempt_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        workspace_type TEXT NOT NULL,
        draft_id TEXT NOT NULL,
        operation TEXT NOT NULL,
        status TEXT NOT NULL,
        lease_expires_at BIGINT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS token_reservations (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        date_utc TEXT NOT NULL,
        attempt_id TEXT NOT NULL DEFAULT '',
        reserved_tokens INTEGER NOT NULL,
        settled_tokens INTEGER,
        status TEXT NOT NULL,
        expires_at BIGINT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
)
