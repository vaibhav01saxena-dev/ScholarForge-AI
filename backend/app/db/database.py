import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.core.config import settings


def ensure_storage_dirs(data_dir: Path | None = None) -> None:
    root = data_dir or settings.data_dir
    (root / "uploads" / "references").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "projects" / "project_report").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "projects" / "research_paper").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "screenshots" / "project_report").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "screenshots" / "research_paper").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "screenshots" / "shared").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "repositories").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "citations").mkdir(parents=True, exist_ok=True)
    (root / "exports").mkdir(parents=True, exist_ok=True)


def init_db(db_path: Path | None = None) -> None:
    if settings.use_postgres and db_path is None:
        from app.db.pg_compat import POSTGRES_SCHEMA_STATEMENTS, PgConnection

        conn = PgConnection(settings.database_url.strip())
        try:
            for stmt in POSTGRES_SCHEMA_STATEMENTS:
                conn.execute(stmt)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        recover_interrupted_generations(None)
        return

    target = db_path or settings.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(target) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS reference_documents (
                id TEXT PRIMARY KEY,
                workspace_scope TEXT NOT NULL DEFAULT 'shared',
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                page_count INTEGER NOT NULL DEFAULT 0,
                is_scanned INTEGER NOT NULL DEFAULT 0,
                extraction_status TEXT NOT NULL DEFAULT 'completed',
                template_profile_json TEXT NOT NULL,
                extracted_preview_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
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
            );

            CREATE TABLE IF NOT EXISTS project_references (
                project_id TEXT NOT NULL,
                reference_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (project_id, reference_id),
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
                FOREIGN KEY (reference_id) REFERENCES reference_documents(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS project_supporting_docs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                mime_type TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS screenshots (
                id TEXT PRIMARY KEY,
                workspace_type TEXT NOT NULL DEFAULT 'shared',
                project_id TEXT,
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
                file_size INTEGER NOT NULL,
                mime_type TEXT NOT NULL DEFAULT 'image/png',
                selected INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS repository_analyses (
                id TEXT PRIMARY KEY,
                workspace_type TEXT NOT NULL CHECK(workspace_type IN ('project_report', 'research_paper')),
                project_id TEXT NOT NULL,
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
                updated_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS report_drafts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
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
                updated_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS report_chapters (
                id TEXT PRIMARY KEY,
                draft_id TEXT NOT NULL,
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
                updated_at TEXT NOT NULL,
                FOREIGN KEY (draft_id) REFERENCES report_drafts(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS research_search_cache (
                cache_key TEXT PRIMARY KEY,
                results_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS paper_citations (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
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
                created_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS paper_drafts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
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
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS paper_sections (
                id TEXT PRIMARY KEY,
                draft_id TEXT NOT NULL,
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
                updated_at TEXT NOT NULL,
                FOREIGN KEY (draft_id) REFERENCES paper_drafts(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS section_versions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL DEFAULT 'dev-local-user',
                workspace_type TEXT NOT NULL CHECK(workspace_type IN ('project_report', 'research_paper')),
                draft_id TEXT NOT NULL,
                section_id TEXT NOT NULL,
                content_markdown TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS demo_sessions (
                user_id TEXT PRIMARY KEY,
                resume_hash TEXT UNIQUE NOT NULL,
                expires_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS usage_daily (
                user_id TEXT NOT NULL,
                date_utc TEXT NOT NULL,
                generations_count INTEGER NOT NULL DEFAULT 0,
                tokens_used INTEGER NOT NULL DEFAULT 0,
                uploads_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, date_utc)
            );

            CREATE TABLE IF NOT EXISTS invite_codes (
                code TEXT PRIMARY KEY,
                max_uses INTEGER NOT NULL DEFAULT 10,
                uses_count INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS approved_users (
                user_id TEXT PRIMARY KEY,
                email TEXT NOT NULL DEFAULT '',
                invite_code TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ai_jobs (
                attempt_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                workspace_type TEXT NOT NULL,
                draft_id TEXT NOT NULL,
                operation TEXT NOT NULL,
                status TEXT NOT NULL,
                lease_expires_at INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS token_reservations (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                date_utc TEXT NOT NULL,
                attempt_id TEXT NOT NULL DEFAULT '',
                reserved_tokens INTEGER NOT NULL,
                settled_tokens INTEGER,
                status TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

        invite_columns = {row[1] for row in conn.execute("PRAGMA table_info(invite_codes)")}
        if "expires_at" not in invite_columns:
            conn.execute("ALTER TABLE invite_codes ADD COLUMN expires_at TEXT")

        # Safe additive migration for existing SQLite databases missing user_id
        for tbl in (
            "reference_documents",
            "projects",
            "screenshots",
            "repository_analyses",
            "report_drafts",
            "paper_citations",
            "paper_drafts",
            "section_versions",
        ):
            cols = {
                row[1]
                for row in conn.execute(f"PRAGMA table_info({tbl})").fetchall()
            }
            if "user_id" not in cols:
                conn.execute(
                    f"ALTER TABLE {tbl} ADD COLUMN user_id TEXT NOT NULL DEFAULT 'dev-local-user'"
                )

        cit_cols = {
            row[1] for row in conn.execute("PRAGMA table_info(paper_citations)").fetchall()
        }
        if "full_text_excerpt" not in cit_cols:
            conn.execute(
                "ALTER TABLE paper_citations ADD COLUMN full_text_excerpt TEXT NOT NULL DEFAULT ''"
            )
        if "pdf_path" not in cit_cols:
            conn.execute(
                "ALTER TABLE paper_citations ADD COLUMN pdf_path TEXT NOT NULL DEFAULT ''"
            )
        if "extraction_status" not in cit_cols:
            conn.execute(
                "ALTER TABLE paper_citations ADD COLUMN extraction_status TEXT NOT NULL DEFAULT 'metadata_only'"
            )

        for tbl in ("report_drafts", "paper_drafts"):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            if "title" not in cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN title TEXT NOT NULL DEFAULT ''")
            if "revision" not in cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")

        paper_cols = {r[1] for r in conn.execute("PRAGMA table_info(paper_drafts)").fetchall()}
        if "citation_snapshot_json" not in paper_cols:
            conn.execute(
                "ALTER TABLE paper_drafts ADD COLUMN citation_snapshot_json TEXT NOT NULL DEFAULT '{}'"
            )
        if "last_validated_digest" not in paper_cols:
            conn.execute(
                "ALTER TABLE paper_drafts ADD COLUMN last_validated_digest TEXT NOT NULL DEFAULT ''"
            )
        if "last_validated_json" not in paper_cols:
            conn.execute(
                "ALTER TABLE paper_drafts ADD COLUMN last_validated_json TEXT NOT NULL DEFAULT '{}'"
            )

        for tbl in ("report_chapters", "paper_sections"):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            if "revision" not in cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
        conn.commit()

    recover_interrupted_generations(db_path)


def recover_interrupted_generations(db_path: Path | None = None) -> dict[str, int]:
    """Recover report/paper drafts left in 'generating' state after a backend restart."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    msg = "Generation interrupted by server restart. Retry failed sections to resume."
    recovered_reports = 0
    recovered_papers = 0

    with get_db(db_path) as conn:
        conn.execute(
            "UPDATE ai_jobs SET status = 'interrupted', updated_at = ? WHERE status = 'running'",
            (now,),
        )
        abandoned_res = conn.execute(
            "SELECT id, user_id, date_utc, reserved_tokens FROM token_reservations WHERE status = 'reserved'"
        ).fetchall()
        from app.services.usage_limits import settle_uncertain_reservation_rows

        settle_uncertain_reservation_rows(conn, abandoned_res)
        stuck_reports = conn.execute(
            "SELECT id FROM report_drafts WHERE status = 'generating'"
        ).fetchall()
        for row in stuck_reports:
            did = row["id"]
            conn.execute(
                """
                UPDATE report_chapters
                SET status = 'failed', error_message = ?, updated_at = ?
                WHERE draft_id = ? AND status IN ('generating', 'pending')
                """,
                (msg, now, did),
            )
            completed_cnt = conn.execute(
                "SELECT COUNT(*) FROM report_chapters WHERE draft_id = ? AND status = 'completed'",
                (did,),
            ).fetchone()[0]
            new_status = "partial_failure" if completed_cnt > 0 else "failed"
            conn.execute(
                "UPDATE report_drafts SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, now, did),
            )
            recovered_reports += 1

        stuck_papers = conn.execute(
            "SELECT id FROM paper_drafts WHERE status = 'generating'"
        ).fetchall()
        for row in stuck_papers:
            did = row["id"]
            conn.execute(
                """
                UPDATE paper_sections
                SET status = 'failed', error_message = ?, updated_at = ?
                WHERE draft_id = ? AND status IN ('generating', 'pending')
                """,
                (msg, now, did),
            )
            completed_cnt = conn.execute(
                "SELECT COUNT(*) FROM paper_sections WHERE draft_id = ? AND status = 'completed'",
                (did,),
            ).fetchone()[0]
            new_status = "partial_failure" if completed_cnt > 0 else "failed"
            conn.execute(
                "UPDATE paper_drafts SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, now, did),
            )
            recovered_papers += 1

    return {"reports": recovered_reports, "papers": recovered_papers}


@contextmanager
def get_db(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    if settings.use_postgres and db_path is None:
        from app.db.pg_compat import PgConnection

        pg_conn = PgConnection(settings.database_url.strip())
        try:
            yield pg_conn  # type: ignore[misc]
            pg_conn.commit()
        except Exception:
            pg_conn.rollback()
            raise
        finally:
            pg_conn.close()
        return

    target = db_path or settings.db_path
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
