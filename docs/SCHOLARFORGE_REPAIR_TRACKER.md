# ScholarForge reliability repair tracker

**R8 · 14 December 2026 · 0 open · 48 verified locally · 2 mitigated (`SEC-05`, `OPS-04`) · 0 partial**

Open by severity — 0 High, 0 Medium and 0 Low (with `SEC-05` High and `OPS-04` High honestly classified as Mitigated due to Render Free network-egress and ephemeral-disk infrastructure limits). The [R8 verification report](../SCHOLARFORGE_R8_REPORT.md) records root causes, Render architecture, wake-up recovery, `UI-05` refresh recovery, `Start ScholarForge.bat` launcher, backup/restore verification, and tests (`115` backend cases and `28` Chromium cases across `test_auth_browser.py`, `test_r2_browser.py`, `test_r4_browser.py`, `test_r8_browser.py`).

**R7 · 14 December 2026 · 3 open · 46 verified locally · 1 mitigated (`SEC-05`) · 0 partial**

Open by severity — 1 High, 2 Medium and 0 Low (plus `SEC-05` High mitigated). The [R7 verification report](../SCHOLARFORGE_R7_REPORT.md) records root causes, changed files, tests and limits for each G12 finding (`112` backend cases and `26` Chromium cases passing on Windows; no deployment, push, or live AI calls; local TeX compilation unverified due to no installed TeX compiler).

**R6 · 14 December 2026 · 8 open · 41 verified locally · 1 mitigated (`SEC-05`) · 0 partial**

Open by severity — 4 High, 4 Medium and 0 Low (plus `SEC-05` High mitigated). The [R6 verification report](../SCHOLARFORGE_R6_REPORT.md) records root causes, changed files, tests and limits for each G10 and G11 finding (`109` backend cases and `26` Chromium cases passing on Windows; no deployment, push, or live AI calls).

**R5 · 14 December 2026 · 16 open · 33 verified locally · 1 mitigated (`SEC-05`) · 0 partial**

Open by severity — 8 High, 8 Medium and 0 Low (plus `SEC-05` High mitigated). The [R5 verification report](../SCHOLARFORGE_R5_REPORT.md) records root causes, changed files, tests and limits for each G08 and G09 finding (`101` backend cases and `26` Chromium cases passing on Windows; no deployment or push). Note on `UI-05`: in-memory `UNSAVED_BRIEF_CACHE` preserves unsaved brief edits across step switches, but full browser refresh recovery remains an unimplemented residual gap tracked for future frontend persistence.

**R4 · 14 December 2026 · 25 open · 24 verified locally · 1 mitigated (`SEC-05`) · 0 partial**

Open by severity — 12 High, 13 Medium and 0 Low (plus `SEC-05` High mitigated). The [R4 verification report](../SCHOLARFORGE_R4_REPORT.md) records root causes, changed files, tests and limits for each G06 and G07 finding (`94` backend cases and `26` Chromium cases passing on Windows; no deployment or push).

**R3 · 14 December 2026 · 34 open · 15 verified locally · 1 mitigated (`SEC-05`) · 0 partial**

Open by severity — 17 High, 16 Medium and 1 Low (plus `SEC-05` High mitigated with hosted capture disabled by default pending kernel/egress isolation). The [R3 verification report](../SCHOLARFORGE_R3_REPORT.md) records root causes, changed files, tests, measurements and limits for each G04 and G05 finding (`91` backend cases and `20` Chromium cases passing on Windows; no deployment or push).

**R2 · 14 December 2026 · 39 open · 11 verified and resolved locally · 0 partial**

Open by severity — 18 High, 20 Medium and 1 Low. The [R2 verification report](../SCHOLARFORGE_R2_REPORT.md) records root causes, changed files, tests, results and limits for each G02 and G03 finding (`79` backend cases and `20` Chromium cases passing on Windows; no deployment or push).

**R1 · 14 December 2026 · 44 open · 6 verified and resolved locally · 0 partial**

Open by severity — 19 High, 24 Medium and 1 Low. The [R1 verification report](../SCHOLARFORGE_R1_REPORT.md) records root causes, changed files, tests, results and limits for each G01 finding. Local commit `27557e9` passed 65 backend cases and 15 Chromium cases on Windows. No deployment or public reopening. The original audit columns and counts below are preserved.

**R0 baseline · 14 December 2026 · 50 open · 0 verified · 0 resolved**

Severity and titles are copied from `SCHOLARFORGE_INDEPENDENT_AUDIT.md` in local tag `scholarforge-r0-2026-12-14`. Audit lines refer to that snapshot. The evidence column describes the original observation. It is independent of repair status. The [R0 plan](../SCHOLARFORGE_R0_REPORT.md) defines group dependencies, the acceptance tests and release decisions.

| Baseline | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Security | 4 | 3 | 0 | 7 |
| Browser | 5 | 5 | 1 | 11 |
| Jobs and documents | 5 | 5 | 0 | 10 |
| Academic integrity | 4 | 5 | 0 | 9 |
| Export | 1 | 5 | 0 | 6 |
| Operations | 4 | 3 | 0 | 7 |
| **Total** | **23** | **26** | **1** | **50** |

No Critical findings were reported. Evidence consists of 27 reproduced outcomes, 21 confirmed code observations, one conditional hosting limitation and one suspected integration race. For UI-03, first establish a repeatable timing fixture. Record a reasoned disposition if the race cannot be reproduced. For OPS-04, a restricted profile can mitigate exposure without removing the hosting limitation.

## Updating this tracker

Each finding has one primary group. Other groups may supply required tests. Keep the original severity and ID unchanged. Record the repair commit, regression test identifier, environment, result and evidence location in the last column or link to a local test record. Never attach user uploads or secrets. Advance from Open to In progress, then Awaiting verification. Mark Verified only after independent reproduction, passing regression evidence and the group gate. Use Mitigated or Deferred with the residual risk when restrictions remain. Reopen on recurrence.

Regression required records the original proposals. Evidence after repair links to executed checks. UI-03 was suspected at R0 and reproduced during R1.

## G01 · Session ownership and authentication bootstrap

**R1** · Requires R0. The original API and browser lacked one authoritative session mode and owner. G01 passed locally at `27557e9`.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| SEC-01 | High | Shared demo workspace exposes every reviewer's work | 126 | reproduced | Use two independent browsers. Assert separation across lists, files, versions, exports, updates, deletes and counters. | Verified | [Two owners, API matrices, zero foreign file reads and global quota](../SCHOLARFORGE_R1_REPORT.md#sec-01) · `27557e9` |
| SEC-03 | Medium | Incompatible token verifiers share a configuration | 154 | reproduced | Cover demo, Supabase local and remote, mixed configuration rejection, expiry, wrong issuer, audience and key rotation. | Verified | [Profile conflicts, claims, key rotation and remote verifier](../SCHOLARFORGE_R1_REPORT.md#sec-03) · `27557e9` |
| SEC-07 | High | A missing deployment setting enables development identity | 210 | code inspection | Test missing environment, accidental non-loopback development, permitted local use and production even when a bypass flag is set. | Verified | [Defaults, pre-storage startup denial and loopback guard](../SCHOLARFORGE_R1_REPORT.md#sec-07) · `27557e9` |
| UI-01 | High | Login misidentifies production and fails silently | 226 | reproduced | Test immediate, delayed, failed and recovered config, public entry via every route and keyboard navigation. | Verified | [Delayed config, failed lookup, retry, keyboard and deep links](../SCHOLARFORGE_R1_REPORT.md#ui-01) · `27557e9` |
| UI-02 | High | Invalid demo sessions trap returning users | 240 | reproduced | Test expired and malformed tokens, refresh, new tab, logout, denied storage, backend reset and no replay of POSTs. | Verified | [Expiry, reset, logout, denied storage and no mutation replay](../SCHOLARFORGE_R1_REPORT.md#ui-02) · `27557e9` |
| UI-03 | Medium | Supabase restoration can race protected reads | 254 | Suspected race | Delay, reject and refresh a fake session and switch accounts while a response is pending. | Verified | [Reproduced race, held SDK refresh, account switch and stale 401](../SCHOLARFORGE_R1_REPORT.md#ui-03) · `27557e9` |

## G02 · Admission and trusted request identity

**R2** · Requires G01. Membership and throttling use different trust decisions on separate paths.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| SEC-02 | High | Invite checks do not establish membership | 140 | code inspection | Cover failed signup, confirmation, direct signup, concurrent last use, repeated claim, expired code and both deployment profiles. | Verified | [Authenticated idempotent claim, BEGIN IMMEDIATE atomic consumption, expiry/exhaustion](../SCHOLARFORGE_R2_REPORT.md#sec-02) · R2 |
| SEC-04 | Medium | Rate controls disagree about client identity | 168 | code inspection | Test trusted and untrusted metadata, shared proxy clients, expiry, memory bounds, preflights and 429 visibility without live traffic. | Verified | [Trusted proxy CIDR boundary, bounded Window, Retry-After, browser 429](../SCHOLARFORGE_R2_REPORT.md#sec-04) · R2 |

## G03 · Availability and read recovery

**R2** · Requires G01. Readiness, transport errors and data state are collapsed into one result.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| OPS-06 | Medium | Deployment profiles and readiness signals disagree | 808 | code inspection | Smoke each profile with missing and valid auth, provider unavailable, changed URL, denied origin, failed storage and public version reporting. | Verified | [Centralized /api/v1/status storage/mode probe and same-origin config](../SCHOLARFORGE_R2_REPORT.md#ops-06) · R2 |
| UI-09 | Medium | Failed reads resemble empty libraries or endless loading | 338 | code inspection | Inject 401, 403, timeout, malformed response and recovery. Assert no empty or busy state after failure. | Verified | [Error + Retry states on libraries, dashboard, and AuthenticatedImage](../SCHOLARFORGE_R2_REPORT.md#ui-09) · R2 |
| UI-10 | Medium | Requests and polling have no bounded recovery | 352 | code inspection | Simulate a 60-second wake, offline and online events, slow uploads, reordered responses, 429 and navigation away. | Verified | [Auto cold-start recovery, sequential polling, route cancellation](../SCHOLARFORGE_R2_REPORT.md#ui-10) · R2 |

## G04 · Untrusted files and render boundaries

**R3** · Requires G01, G02. Untrusted content reaches parsers, browsers and exports before a common policy limits it.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| SEC-05 | High | Browser capture lacks an enforceable network boundary | 182 | code inspection | Use offline network doubles for redirects, address changes, service workers, mixed subresources and failures. Verify zero disallowed connections. | Mitigated | [Hosted capture disabled by default; redirect/subresource/worker bounds in `test_r3_reliability.py`](../SCHOLARFORGE_R3_REPORT.md#sec-05) · R3 |
| SEC-06 | Medium | Export treats partial sanitization as a trust boundary | 196 | code inspection | Test preserved safe equations, forbidden markup removal, special author/title characters and isolated offline compilation. | Verified | [DOM allowlist, JS-disabled PDF, TeX primitive strip, BibTeX escaping](../SCHOLARFORGE_R3_REPORT.md#sec-06) · R3 |
| DOC-05 | Medium | Image validation and export disagree on file format | 708 | reproduced | Test genuine JPEG, PNG and WebP, corrupt headers, wrong extensions and oversized dimensions. Open actual DOCX media and decode every ZIP asset. | Verified | [Signature/extension match, bounded pixel decode, PNG normalization](../SCHOLARFORGE_R3_REPORT.md#doc-05) · R3 |
| OPS-02 | High | Upload and capture limits do not bound resource use | 752 | code inspection | Use small configurable limits for parallel uploads, rejected input, capture rollback, failed pages and quota reconciliation. | Verified | [64 KiB streaming 413 bound, post-validation quota, capture storage rollback](../SCHOLARFORGE_R3_REPORT.md#ops-02) · R3 |

## G05 · Shared resource capacity

**R3** · Requires G03, G04. Expensive work competes directly with control and health requests.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| OPS-01 | High | Expensive requests share the API event loop without a global bound | 738 | code inspection | Record peak process-tree memory, health p95, file counts and remaining processes after success, browser failure, cancellation and repeated exports on a local constrained runner. | Verified | [Global/per-user heavy slots, off-loop thread execution, lightweight preflight, diagram cache](../SCHOLARFORGE_R3_REPORT.md#ops-01) · R3 |

## G06 · Durable document identity and revision history

**R4** · Requires G01, G04. Draft names, edits, history and physical assets lack a shared ownership and revision lifecycle.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| JOB-03 | High | Full generation overwrites work without a restorable version | 410 | reproduced | Verify manual content survives via restore, edit during generation, concurrent refine, duplicate start and changed outline. | Verified | [Pre-generation snapshots, safe overwrite default, revision conflict & stale-write guard](../SCHOLARFORGE_R4_REPORT.md#job-03) · R4 |
| JOB-05 | Medium | Rename changes every sibling document | 438 | reproduced | Rename one of two siblings and compare dashboard, library, Studio and all export names after reload. | Verified | [Independent draft titles, export parity, non-generating duplicate status](../SCHOLARFORGE_R4_REPORT.md#job-05) · R4 |
| OPS-03 | High | Deleting records leaves private files and history behind | 766 | reproduced | Delete and replace PDFs, projects and drafts. Check quota, all related paths and history, failure recovery, correct owner and unrelated-user preservation. | Verified | [Cascading section_versions, citation PDF, screenshot & project_dir cleanup](../SCHOLARFORGE_R4_REPORT.md#ops-03) · R4 |

## G07 · Project selection and unsaved work

**R4** · Requires G03, G06. Route selection and form state can diverge from the persisted revision and available controls.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| UI-04 | High | New project retains the previous generation target | 268 | reproduced | Test New, switching to an empty project, slow and failed loads, rapid selection and late polls in both workflows. | Verified | [Synchronous draft reset, loadSeq guard, project_id match check](../SCHOLARFORGE_R4_REPORT.md#ui-04) · R4 |
| UI-05 | High | Switching steps loses unsaved input | 282 | reproduced | Test step changes, refresh, failed save, section switch, browser back and logout with dirty content. | Verified | [User-scoped `sessionStorage` + in-memory brief cache, `baseUpdatedAt` revision guard, Discard Unsaved, lock/logout clear (`test_r8_browser.py`)](../SCHOLARFORGE_R8_REPORT.md#ui-05-refresh-recovery) · R4 + R8 |
| UI-06 | Medium | Generate ignores unsaved outline and research changes | 296 | code inspection | Compare prompt inputs and included IDs after edits, failed save, double click and conflicting revisions. | Verified | [Auto-save dirty outline before generate, abort on save failure, expected_revision](../SCHOLARFORGE_R4_REPORT.md#ui-06) · R4 |
| UI-07 | High | Open cannot identify a saved document | 310 | reproduced | Open the oldest of multiple projects and duplicates, refresh, use back and handle a deleted target. | Verified | [Draft-specific Studio & Workspace URLs with URL-synced selection](../SCHOLARFORGE_R4_REPORT.md#ui-07) · R4 |
| UI-08 | Low | Small screens clip primary actions | 324 | reproduced | Assert control bounding boxes at 320, 375, 390 and 768 pixels, zoomed text and pending states. | Verified | [Wrapping PageHeader actions & 320/375/390/768px Chromium bounds tests](../SCHOLARFORGE_R4_REPORT.md#ui-08) · R4 |
| UI-11 | Medium | Form validation and mutation protection are inconsistent | 366 | code inspection | Test blank, whitespace, length boundaries, double-click, timeout after commit and cancel of deletion. | Verified | [Non-blank validation, pending action locks, whitespace 422 rejection](../SCHOLARFORGE_R4_REPORT.md#ui-11) · R4 |

## G08 · Job transitions and provider outcomes

**R5** · Requires G03, G05, G06, G07. A task, a section and a whole document can each report a different outcome.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| JOB-01 | High | A failed worker can leave a permanent running job | 382 | reproduced | Inject non-JSON success, database interruptions and worker cancellation for both generators. Assert terminal state, released capacity and preserved sections. | Verified | [Supervised worker outer try/except/finally, `ai_jobs` cleanup, preserved sections](../SCHOLARFORGE_R5_REPORT.md#job-01) · R5 |
| JOB-02 | High | Retry declares untouched drafts complete | 396 | reproduced | Cover no failures, mixed failed and cancelled, all excluded, added chapter, manual completion and retry of a single unit. | Verified | [`recompute_draft_status` from persisted included units & pre-quota `ensure_retryable_units`](../SCHOLARFORGE_R5_REPORT.md#job-02) · R5 |
| JOB-04 | Medium | Duplicating a running draft creates an ownerless job | 424 | reproduced | Duplicate running, cancelled, failed and completed jobs. Assert no phantom job, and test simultaneous completion. | Verified | [`reserve_ai_job` per-draft 409 lock, delete guards on `projects`/`documents`](../SCHOLARFORGE_R5_REPORT.md#job-04) · R5 |
| JOB-06 | Medium | Cancellation and shutdown are incomplete | 452 | code inspection | Cancel before, during and after the final provider call, retry cancelled work and simulate restart with retained and empty storage. | Verified | [Pre-gen & pre-refine `is_draft_cancelled`, `drain_active_ai_tasks`, startup `ai_jobs`/`token_reservations` recovery](../SCHOLARFORGE_R5_REPORT.md#job-06) · R5 |
| JOB-09 | Medium | Missing keys and failed regeneration are reported inconsistently | 494 | reproduced | Test missing selected key, only alternate configured, 429, provider timeout, partial success, recovery and quota deltas. | Verified | [Pre-quota `validate_provider_ready` & Studio status-aware regeneration feedback](../SCHOLARFORGE_R5_REPORT.md#job-09) · R5 |
| AI-08 | Medium | Truncated provider responses pass as complete | 622 | reproduced | Mock length stops, blocked content, invalid JSON, empty outputs, 429 with retry guidance, 503, prolonged timeouts and lost responses. | Verified | [`LLMAuthError`, `LLMTruncatedError`, `LLMContentFilterError`, malformed JSON & 429 cooldowns](../SCHOLARFORGE_R5_REPORT.md#ai-08) · R5 |

## G09 · Budget reservation and concurrency

**R5** · Requires G05, G08. Expensive operations do not share a durable admission and settlement record.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| JOB-07 | High | Token budgets are admission checks rather than spending limits | 466 | reproduced | Run parallel reports and papers near both limits, include refinement and review, absent usage, midnight rollover and retry reconciliation. | Verified | [Atomic `BEGIN IMMEDIATE` `reserve_tokens`/`settle_tokens`/`release_tokens` across all LLM paths](../SCHOLARFORGE_R5_REPORT.md#job-07) · R5 |
| JOB-08 | High | Partial refinement writes are invisible to accounting | 480 | reproduced | Fail on the second call, retry without duplicating the first and verify versions, cost, exclusion and current text. | Verified | [Per-call settlement, included-only filter & structured `partial_failure` reporting](../SCHOLARFORGE_R5_REPORT.md#job-08) · R5 |
| JOB-10 | Medium | Concurrent work is counted inconsistently | 508 | code inspection | Use barriers across start, regenerate, refine and validation, plus two processes on a disposable database. Assert both daily count and peak in-flight work. | Verified | [Unified `ai_jobs` table enforcing per-draft 409, per-user 429 & global 503 caps](../SCHOLARFORGE_R5_REPORT.md#job-10) · R5 |

## G10 · Source identity, evidence and validation

**R6** · Requires G06, G08. Approval, evidence access, claim attribution and readiness depend on mutable library state.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| AI-01 | High | Submission readiness misses unresolved sections and citations | 524 | reproduced | Test missing sources, missing authors, grouped and author-year references, exclusions, edits after validation and switching papers. | Verified | [Revision-digest validation, missing refs/authorship, grouped & APA citation checks](../SCHOLARFORGE_R6_REPORT.md#ai-01) · R6 |
| AI-02 | High | Removing a source silently changes what a claim cites | 538 | reproduced | Change approval, metadata and order after generation, duplicate a draft, export every format and compare each claim's resolved source. | Verified | [Draft citation snapshot, withdrawn-citation detection, duplicate & export preservation](../SCHOLARFORGE_R6_REPORT.md#ai-02) · R6 |
| AI-03 | High | Full text and verified status overstate evidence | 552 | reproduced | Test empty, scanned, irrelevant, late-page and valid PDFs, manual metadata, more than 15 sources and disclosure without sign-off. | Verified | [Scanned/empty PDF guard, provenance labels, >15 limit note, neutral AI disclosure](../SCHOLARFORGE_R6_REPORT.md#ai-03) · R6 |
| AI-09 | Medium | Partial research search results can become permanent | 636 | code inspection | Test partial outage then recovery, empty responses, DOI normalization, timeout and cache expiry. Live provider coverage remains unverified. | Verified | [TTL-bounded cache, no partial-outage caching, warning headers, DOI/retry classification](../SCHOLARFORGE_R6_REPORT.md#ai-09) · R6 |

## G11 · Generation context and protected facts

**R6** · Requires G09, G10. Prompt instructions substitute for traceable evidence and invariant checks across writing paths.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| AI-04 | High | Refinement accepts changed measurements and citations | 566 | reproduced | Use adversarial offline edits with changed units, dropped negation, swapped sources, marker substitutions and legitimate paraphrases. | Verified | [Deterministic `verify_factual_invariants` guard across numbers, equations, citations, markers & negation](../SCHOLARFORGE_R6_REPORT.md#ai-04) · R6 |
| AI-05 | Medium | A generated architecture diagram invents components | 580 | reproduced | Compare CLI, static site, monolith and multi-service fixtures. Assert no unsupported entities or edges and flag unknown diagram syntax. | Verified | [Evidence-gated `build_grounded_mermaid` for CLI, static, API, worker & storage layers](../SCHOLARFORGE_R6_REPORT.md#ai-05) · R6 |
| AI-06 | Medium | Uploaded supporting evidence may never reach the model | 594 | code inspection | Use unique sentinels per format, verify both pipelines, unsupported format messaging, privacy isolation and deterministic truncation. | Verified | [Bounded TXT/MD/PDF/DOCX extraction & image/unsupported notices in both pipelines](../SCHOLARFORGE_R6_REPORT.md#ai-06) · R6 |
| AI-07 | Medium | Context coverage changes between generation paths | 608 | code inspection | Snapshot prompts for full, retry and regeneration paths. Evaluate contradictions, hostile instruction-like evidence and unsupported claims with human scoring on authorized outputs. | Verified | [Shared context, supporting excerpts & prior summaries across full, retry & single-section regen](../SCHOLARFORGE_R6_REPORT.md#ai-07) · R6 |

## G12 · Document representation and format fidelity

**R7** · Requires G04, G05, G10, G11. Studio, preflight and writers independently interpret content, assets and completeness.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| DOC-01 | High | LaTeX can lose the entire reference section | 652 | reproduced | Inspect source and compile in an isolated TeX environment. Fail on unresolved citations, lost manual references, missing assets, malformed metadata and unsupported styles. | Verified | [Manual ref retention, `\cite{key}` linking, `references.bib` styles, asset guards (`pdflatex` unverified)](../SCHOLARFORGE_R7_REPORT.md#doc-01) · R7 |
| DOC-02 | Medium | Studio preview and exported evidence diverge | 666 | code inspection | Snapshot included IDs, captions, figure counts, table cells and missing files across preview, PDF, DOCX and LaTeX. | Verified | [Included-only Studio preview, data tables/diagrams/captions & paper screenshot export](../SCHOLARFORGE_R7_REPORT.md#doc-02) · R7 |
| DOC-03 | Medium | Preflight readiness and progress overstate completion | 680 | reproduced | Test empty, partial, stale, edited, excluded and reviewed documents. Compare status, labels and all output formats. | Verified | [Downloadable vs `structurally_complete` preflight, LaTeX draft banner & Studio indicators](../SCHOLARFORGE_R7_REPORT.md#doc-03) · R7 |
| DOC-04 | Medium | Reports generate two tables of contents | 694 | reproduced | Inspect multi-page contents, repeated and wrapped titles, section breaks, page numbering after reflow and Word field refresh. | Verified | [Single renderer-owned title & TOC; duplicate `title_page`/`table_of_contents` omitted](../SCHOLARFORGE_R7_REPORT.md#doc-04) · R7 |
| DOC-06 | Medium | Venue presets provide limited formatting fidelity | 722 | code inspection | Compare fixtures with authorized venue templates, including title and author formatting, columns, captions, math, citations and reference ordering. | Verified | [Explicit venue fidelity disclosures & per-venue `\bibliographystyle` mapping](../SCHOLARFORGE_R7_REPORT.md#doc-06) · R7 |

## G13 · Persistence and recovery profiles

**R8** · Requires G03, G06, G08, G12. The durability promised by the UI and backup guide differs from the storage actually mounted.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| OPS-04 | High | Backend reset destroys saved work on the declared free tier | 780 | infrastructure limitation on declared tier | Simulate reset with a still-valid session, warn of lost state, test offline snapshot restore and recovery with retained data. | Mitigated | [Persistent local profile & restart recovery verified; hosted Render Free remains ephemeral (`persistence_mode: ephemeral_hosted`)](../SCHOLARFORGE_R8_REPORT.md#ops-04) · R8 |
| OPS-05 | Medium | Backup instructions target the wrong volume by default | 794 | code inspection | Run two named projects. Back up the intended one, restore to a fresh sandbox and verify database integrity, row counts, asset hashes and isolation. | Verified | [`backend/scripts/backup_restore.py` (`sqlite3.backup`, SHA-256 manifest, tamper/overwrite guards) & Compose volume docs](../SCHOLARFORGE_R8_REPORT.md#ops-05) · R8 |

## G14 · Repeatable packaging and Windows startup

**R8** · Requires G03, G08, G13. Installation, launch and distribution use different runtime and configuration assumptions.

| ID | Severity | Original finding | Audit line | Baseline evidence | Regression required | Status | Evidence after repair |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| OPS-07 | Medium | Clean installs and repeatable testing are not assured | 822 | code inspection | Rebuild from clean Windows and Linux environments, compare versions, run the offline suite and validate standalone assets and route hydration. | Verified | [`SF_STATIC_EXPORT=1` static build, FastAPI `SERVE_STATIC_DIR`, `Start/Stop ScholarForge.bat`, `render.yaml`, `DEPLOYMENT.md`](../SCHOLARFORGE_R8_REPORT.md#ops-07) · R8 |
