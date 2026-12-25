# ScholarForge AI

ScholarForge AI is an evidence-grounded academic documentation platform for generating structured **engineering project reports** and **research paper drafts** from user-supplied project briefs, reference PDFs, source-code repositories, website captures, and verified scholarly citations.

Manual writing is optional: users supply inputs and evidence, generate an editable outline, run section-by-section AI generation with deterministic quality checks, review the formatted output in the Document Review Studio, and export downloadable **PDF**, **DOCX**, and **LaTeX** artifacts.

---

## Live Demo (Free-Tier Portfolio Deployment)

- **Frontend (Render Static Site)**: https://scholarforge-web.onrender.com
- **Backend API (Render Free)**: https://scholarforge-api-obge.onrender.com

> **Important Free-Tier & Demo Disclosures**:
> - **Persistent Cloud Storage**: Hosted deployments use **Neon Free PostgreSQL** and a **private S3-compatible Neon Object Storage bucket** (`5 GB` free allowance), so guest projects, drafts, and uploaded files survive Render backend restarts and redeploys.
> - **Automatic Backend Wake-Up & Cold Starts**: After ~15 minutes of inactivity, the Render backend spins down and takes ~30–60 seconds to wake on the first request. Opening the frontend automatically polls `/api/v1/status`, displays startup progress, and enters the workspace once ready.
> - **Isolated Guest Sessions**: Visitors automatically receive an isolated guest workspace backed by short-lived JWT authentication, per-guest and global daily quotas, and rate limiting.
> - **Resource Limits**: Runs on a single Render Free instance (`512 MB` RAM) with bounded Playwright/export concurrency. Automated website capture is disabled in the hosted demo profile (`ALLOW_WEBSITE_CAPTURE=false`); manual screenshot uploads are supported.

---

## Problem Statement & Motivation

Academic project reports and research papers require strict structural formatting, grounded technical descriptions, verifiable citations, and visual architecture artifacts. Generic chat interfaces produce ungrounded prose, fabricate references, lose consistency across long chapters, and lack native multi-format academic export. ScholarForge separates deterministic engineering tasks (template parsing, repository AST/regex extraction, citation formatting, validation, diagram rasterization, and document export) from bounded LLM generation.

---

## Key Capabilities

- **Two Independent Workflows**: Dedicated pipelines for **Project Reports** (chapters, system architecture diagrams, application screenshots, university/reference templates) and **Research Papers** (IEEE, ACM, APA, Springer LNCS templates, Crossref/OpenAlex discovery, DOI verification, manuscript validation).
- **Evidence Extraction Pipelines**:
  - **Reference PDF Analyzer**: Extracts page dimensions, margins, font sizes, headings, tables, and citation patterns via PyMuPDF while flagging scanned PDFs.
  - **GitHub & ZIP Repository Analyzer**: Extracts README, tech stack, directory layout, API endpoints, and ORM models/schemas while excluding `node_modules`, `.venv`, binaries, and secrets.
  - **Website Screenshot Agent**: Bounded headless Chromium capture with SSRF protection, editable captions, and manual screenshot upload fallback.
- **Bounded Context & Selective Refinement**: Section-by-section generation using concise prior-section summaries, deterministic quality diagnostics (`needs_auto_refinement`), selective polish (`auto_refine_section_text`), and a document-wide `refine-all` endpoint.
- **Document Review Studio**: Preview-first editorial workspace (Midnight Atelier dark default and Editorial Desk light theme, switched exclusively in Settings → Appearance) with full-document preview, optional editing, version history, and evidence inspection.
- **Multi-Format Export Engine**: Generates downloadable PDF (headless Chromium), editable DOCX (`python-docx` with continuous two-column IEEE sections and per-list numbering restarts), and LaTeX source ZIP (`main.tex`, `references.bib`, `assets/*.png`), including offline Mermaid SVG→PNG diagrams and offline math rendering.

---

## Architecture Overview

```mermaid
flowchart LR
  UI["Next.js 16 Frontend\n(Midnight Atelier / Editorial Desk)"] -->|REST + Bearer JWT| API["FastAPI Backend"]
  API --> AUTH["Supabase JWT / Dev Bypass\n+ Invite Allowlist"]
  API --> QUOTA["Atomic Quotas & Storage\n(SQLite BEGIN IMMEDIATE)"]
  API --> ING["Evidence Pipelines\nPyMuPDF · Repo AST/ZIP · Playwright"]
  API --> GEN["Generation & Refinement\nGemini / OpenAI + Deterministic Checks"]
  API --> VAL["Citation & Manuscript Validator\nCrossref · OpenAlex · Rules"]
  API --> EXP["Export Engine\nPDF · DOCX · LaTeX ZIP"]
  ING --> DB[("SQLite + Isolated Uploads")]
  GEN --> DB
  VAL --> DB
  EXP --> DB
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for detailed module responsibilities, [DESIGN.md](DESIGN.md) for design tokens, and [DEPLOYMENT.md](DEPLOYMENT.md) for hosting and backup procedures.

---

## Workflows

### 1. Project Report Workflow (`/project-report` / `/reports`)
1. Enter project brief, objectives, tech stack, student/university metadata, and custom instructions.
2. *(Optional)* Upload a reference PDF to extract structural and formatting guidance.
3. *(Optional)* Analyze a public GitHub repository or source ZIP, capture website screenshots, and attach supporting documents.
4. Generate an editable chapter outline, then run chapter-wise AI generation (with cancellation, retry-failed, and Mermaid/screenshot placement).
5. Review formatted chapters in `/studio` and export PDF, DOCX, or LaTeX ZIP.

### 2. Research Paper Workflow (`/research-paper` / `/papers`)
1. Enter research questions, datasets, methodology notes, and venue format (`ieee`, `acm`, `apa`, `springer`).
2. Search Crossref/OpenAlex or verify DOIs, approve sources, and optionally upload authorized full-text PDFs.
3. *(Optional)* Attach repository analysis and screenshots.
4. Generate an IMRaD outline, run section-wise generation with deterministic bibliography/disclosure sections, and run manuscript validation (`generation_status`, `human_review_ready`, `submission_ready`).
5. Review in `/studio` and export two-column IEEE (or single-column) PDF, DOCX, or LaTeX ZIP.

---

## Technology Stack

- **Frontend**: Next.js 16.5 (App Router, Turbopack), React 19, TypeScript, Tailwind CSS v4, Lucide icons, Supabase JS client.
- **Backend**: Python 3.12+/3.14, FastAPI, Uvicorn, Pydantic Settings, PyMuPDF (`pymupdf`), Playwright (Chromium), `python-docx`, `markdown`, `PyJWT`, `httpx`, SQLite (`sqlite3`).
- **AI Providers**: Configurable server-side Gemini (`gemini-3.5-flash-lite` default) and OpenAI (`gpt-4o-mini` default).

---

## Screenshots & Sample Outputs

| Midnight Atelier (Default) | Editorial Desk (Light) |
|---|---|
| ![Midnight Atelier Dashboard](docs/screenshots/01-dashboard-midnight.png) | ![Editorial Desk Dashboard](docs/screenshots/02-dashboard-editorial.png) |

| Document Review Studio | Project Report Workspace |
|---|---|
| ![Document Review Studio](docs/screenshots/05-document-review-studio.png) | ![Project Report Workspace](docs/screenshots/03-project-report-workspace.png) |

| Research Paper Workspace | Reference Library | Export & Validation |
|---|---|---|
| ![Research Paper Workspace](docs/screenshots/04-research-paper-workspace.png) | ![Reference Library](docs/screenshots/06-references-and-evidence.png) | ![Export & Validation](docs/screenshots/07-export-and-validation.png) |

Sanitized demonstration exports generated during controlled testing:
- [Sample Project Report PDF](docs/samples/scholarforge_final_project_report.pdf)
- [Sample Research Paper PDF](docs/samples/scholarforge_final_research_paper.pdf)

---

## Local Installation

### Prerequisites
- Python 3.12+ (tested locally on Python 3.14)
- Node.js 20+ and npm
- Gemini or OpenAI API key

### Windows (PowerShell)
```powershell
# 1. Backend setup
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium

# 2. Configure environment (edit backend\.env with your API key)
Copy-Item ..\.env.example .env

# 3. Start backend on port 8002
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8002

# 4. In a second terminal, start frontend on port 3000
cd ..\frontend
npm.cmd install
Set-Content .env.local "NEXT_PUBLIC_API_URL=http://localhost:8002"
npm.cmd run dev
```

### Linux / macOS
```bash
# 1. Backend setup
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium

# 2. Configure environment (edit backend/.env with your API key)
cp ../.env.example .env

# 3. Start backend on port 8002
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8002

# 4. In a second terminal, start frontend on port 3000
cd ../frontend
npm install
echo "NEXT_PUBLIC_API_URL=http://localhost:8002" > .env.local
npm run dev
```

---

## Environment Variables (Placeholders Only)

See [.env.example](.env.example) for the full template. Never commit `.env` or `.env.local` files.

### Authentication profiles on the reliability branch

The API checks the profile before opening storage. With no settings it refuses startup. Preserve existing environment files. Edit only the profile fields required for your intended environment.

- **Local single user** requires `APP_ENV=development`, `DEV_AUTH_BYPASS=true`, empty demo and Supabase settings and no strict invite enforcement. Bind directly to loopback. Every local client shares the local workspace. Never forward or tunnel this server.
- **Temporary demo** uses `APP_ENV=production`, `DEV_AUTH_BYPASS=false`, a private `DEMO_ACCESS_CODE` and an independent random `DEMO_JWT_SECRET` of at least 32 bytes. Leave Supabase settings and strict invite enforcement off. Use synthetic samples only. The same tab can reauthenticate with the passcode for up to 24 hours. Signing out ends access.
- **Supabase** uses production with bypass off, `SUPABASE_URL` set to the project HTTPS origin and exactly one backend verifier. Use `SUPABASE_JWT_SECRET` for HS256 or `SUPABASE_SERVICE_ROLE_KEY` for remote user verification. Leave demo keys empty. Build the frontend with matching `NEXT_PUBLIC_SUPABASE_URL` and the public `NEXT_PUBLIC_SUPABASE_ANON_KEY`. Keep both server keys private. Invite enforcement remains under review.

The following example is for local use only. Set the frontend API URL to the actual listening port.

```env
NEXT_PUBLIC_API_URL=http://localhost:8002
APP_ENV=development
DEV_AUTH_BYPASS=true
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000

AI_PROVIDER=gemini
GEMINI_API_KEY=<YOUR_GEMINI_API_KEY>
GEMINI_MODEL=gemini-3.5-flash-lite
OPENAI_API_KEY=<OPTIONAL_OPENAI_API_KEY>

DAILY_GENERATION_LIMIT=20
DAILY_TOKEN_BUDGET=100000
GLOBAL_DAILY_TOKEN_BUDGET=1000000
MAX_STORAGE_BYTES_PER_USER=262144000
INVITE_ONLY_SIGNUP=true
BETA_INVITE_CODES=<YOUR_BETA_INVITE_CODE>
```

---

## Testing & Verification

Run the automated suites:
```powershell
# Backend (30 mocked/unit/security/export tests)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend typecheck, lint, and production build
cd ..\frontend
npx.cmd tsc --noEmit
npm.cmd run lint
npm.cmd run build
```

Verified results on the current codebase:
- **Backend `pytest`**: `30 passed` (analyzers, SSRF/ZIP-slip guards, PDF extraction, auth/isolation, atomic quotas, storage accounting, interrupted recovery, mocked generation, deterministic math/citation export tests).
- **Frontend**: `tsc --noEmit`, `eslint`, and `next build` exited with code `0` (`16` static routes).
- **Controlled Live Gemini Evaluation**: 4-chapter Project Report + 4-section IEEE Research Paper generated (`12,962` combined tokens) and exported to PDF/DOCX.

---

## Docker Deployment

Static configurations are provided in [docker-compose.yml](docker-compose.yml), [backend/Dockerfile](backend/Dockerfile), [frontend/Dockerfile](frontend/Dockerfile), and [DEPLOYMENT.md](DEPLOYMENT.md).

> **Note**: Docker container builds, Chromium-in-Docker execution, persistent `/app/data` volume restarts, and live Supabase Auth have **not** been runtime-verified on this local host because Docker is not installed here. Verify them on the target Linux VPS before opening a private beta.

---

## Known Limitations

- Single-instance SQLite + in-memory `asyncio` background generation loop (interrupted jobs recover on startup to `partial_failure`/`failed`, but horizontal multi-replica scaling requires migrating to PostgreSQL + a distributed job queue).
- Offline math rendering covers common LaTeX fractions, roots, Greek symbols, subscripts/superscripts, and operators; multi-line equation environments and matrices require compiling the exported LaTeX ZIP.
- Scanned reference PDFs are detected and flagged rather than OCR'd.
- Generated manuscripts are drafts requiring human review (`submission_ready` remains `false` when `[REVIEW REQUIRED]` markers or missing empirical evidence exist).

---

## V2 Roadmap

- Inline Mermaid SVG rendering inside the `/studio` browser preview.
- Distributed task queue (e.g., ARQ/Redis) and PostgreSQL/Supabase Storage migration for multi-replica hosting.
- Optional OCR support for scanned reference PDFs and semantic claim-to-evidence verification.
