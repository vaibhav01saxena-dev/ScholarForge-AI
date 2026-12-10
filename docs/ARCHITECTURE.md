# ScholarForge AI — Technical Architecture Reference

This document summarizes the internal engineering architecture of ScholarForge AI. See [DESIGN.md](../DESIGN.md) for frontend design tokens and [DEPLOYMENT.md](../DEPLOYMENT.md) for hosting and backup procedures.

---

## 1. System Architecture & Module Responsibilities

- **Frontend (`frontend/src/`)**: Next.js 16 App Router application with Tailwind v4 tokens (`app/globals.css`), an auto-hide overlay `NavDrawer` (`components/layout/nav-drawer.tsx`), authenticated media/export helpers (`components/shared/authenticated-media.tsx`), and typed API client (`lib/api.ts`).
- **API Layer (`backend/app/api/`)**: FastAPI routers under `/api/v1` covering `projects`, `references`, `screenshots`, `repositories`, `reports`, `papers`, `citations`, `documents`, `exports`, and `auth_usage`.
- **Domain Services (`backend/app/services/`)**:
  - `pdf_analyzer.py`: PyMuPDF-based structure, dimension, margin, typography, table, and citation-pattern extraction + scanned-PDF detection.
  - `screenshot_agent.py`: Bounded same-origin Playwright Chromium capture with SSRF validation.
  - `repo_analyzer.py`: Safe ZIP extraction (`safe_extract_zip`) and static AST/regex analysis for GitHub URLs and uploaded archives.
  - `llm_service.py`: Provider-agnostic async Gemini/OpenAI client with timeouts and bounded transient 429/5xx retries.
  - `report_generator.py` & `paper_generator.py`: Outline creation, bounded context assembly, section-wise generation, deterministic bibliography/AI-disclosure generation, and Mermaid diagram construction.
  - `writing_refiner.py`: Deterministic quality diagnostics (`needs_auto_refinement`), selective auto-refinement (`auto_refine_section_text`), and user-triggered `refine_selected_text`.
  - `paper_validator.py`: Manuscript-level validation separating `generation_status`, `human_review_ready`, and `submission_ready`.
  - `export_engine.py`: HTML→PDF (Chromium), DOCX (`python-docx`), and LaTeX ZIP (`main.tex` + `references.bib` + `assets/`) builders with offline Mermaid SVG→PNG rasterization and offline math rendering.
  - `usage_limits.py` & `security.py`: Atomic quotas, storage accounting, SSRF/IP checks, and text sanitization.

---

## 2. Frontend–Backend Communication

- All API calls use `Authorization: Bearer <token>` headers via `apiRequest` (`frontend/src/lib/api.ts`).
- Protected file previews (reference PDFs, screenshots) and document exports (PDF, DOCX, LaTeX ZIP) use authenticated `fetch` calls converted to short-lived `blob:` object URLs (`fetchAuthenticatedBlobUrl`, `downloadAuthenticatedFile`). JWTs are never placed in URL query parameters.

---

## 3. Evidence Extraction Pipelines

- **Reference PDFs**: Validated for `.pdf` extension, magic header, and size (`20 MB` max) before analysis. Extracted text is treated as untrusted data.
- **Websites**: `validate_public_http_url` blocks `localhost`, `.local`, embedded credentials, and private/loopback/link-local/reserved IP ranges resolved via DNS. Navigation is bounded to same-origin pages (`max_capture_pages=8`).
- **Repositories**: Excludes `node_modules`, `.venv`, build artifacts, binaries, and `.env`/key files; enforces `30 MB` ZIP, `60 MB` extracted, and `2,000` file caps inside a temporary directory that is deleted immediately after analysis.

---

## 4. LLM Context, Selective Refinement & Token Accounting

- **Bounded Context**: Generation runs section-by-section rather than sending full manuscripts. `paper_generator.py` passes a shared research context plus concise deterministic summaries of prior sections.
- **Selective Refinement**: After each LLM-generated section, `needs_auto_refinement` checks deterministically for generic filler, repeated 4-word phrases, repeated sentence openings, or user writing-sample alignment. Only flagged sections trigger `auto_refine_section_text`, with a guard reverting if `[REVIEW REQUIRED` markers are dropped or content truncates unexpectedly.
- **Token Accounting**: All primary, retry, and refinement tokens are accumulated per section/draft and recorded in `usage_daily` via `record_tokens_used`.

---

## 5. Citation Validation & Generation Recovery

- **Citations**: `research_citations.py` queries Crossref and OpenAlex with timeouts and caching; users must approve sources before generation. `export_engine.py` normalizes IEEE citations by first appearance using stable `cit_...` IDs.
- **Interrupted Generation Recovery**: On startup, `init_db()` invokes `recover_interrupted_generations()` (`backend/app/db/database.py`), transitioning any `report_drafts` or `paper_drafts` left in `generating` after a restart to `partial_failure` (preserving completed sections) or `failed`, and marking interrupted sections `failed` so they can be retried cleanly.

---

## 6. Authentication, Authorization & Quotas

- **Auth (`backend/app/core/auth.py`)**: Production requires `Authorization: Bearer <jwt>` verified against `SUPABASE_JWT_SECRET` (enforcing `exp`, `sub`, `aud`, and `iss` when `SUPABASE_URL` is set) or Supabase `/auth/v1/user`. `DEV_AUTH_BYPASS` is restricted strictly to `APP_ENV=development`.
- **Invite-Only Gate**: `POST /api/v1/auth/claim-invite` binds beta invite codes to authenticated user IDs in `approved_users`; enabling `ENFORCE_INVITE_ALLOWLIST=true` blocks unapproved direct-Supabase signups with `403`.
- **Atomic Quotas (`backend/app/services/usage_limits.py`)**: `check_and_consume_generation_quota` and `check_and_consume_upload_quota` use SQLite `BEGIN IMMEDIATE` + conditional `UPDATE ... WHERE ... AND count < limit`. `get_user_storage_bytes` deduplicates physical file paths via `os.path.realpath` across references, screenshots, supporting documents, citation PDFs, and export directories.

---

## 7. Known Deployment Limitations

- Designed for single-backend-instance private beta deployment with persistent `/app/data` volume (`scholarforge.db` + `uploads/`).
- `RateLimitMiddleware` (`180` req/60s per IP) and SQLite locking assume a single Uvicorn worker process.
- Docker runtime and live Supabase Auth require verification on the target hosting environment before opening beta access.
