# ScholarForge AI · R5 supervised generation lifecycle, budget reservation and provider outcome reliability

14 December 2026 · Windows · local verification only

**Decision.** All nine G08 and G09 findings (`JOB-01`, `JOB-02`, `JOB-04`, `JOB-06`, `JOB-07`, `JOB-08`, `JOB-09`, `JOB-10`, `AI-08`) are **Verified** locally on `codex/reliability-repair`. All R1–R4 verifications remain intact. No changes were made to `main`, and no push, deployment, or live AI call was performed.

## Scope and outcome

| Disposition | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Original audit | 23 | 26 | 1 | 50 |
| Verified in R1 (G01) | 4 | 2 | 0 | 6 |
| Verified in R2 (G02 + G03) | 1 | 4 | 0 | 5 |
| Verified in R3 (G04 + G05) | 1 | 3 | 0 | 4 |
| Mitigated in R3 (`SEC-05`) | 1 | 0 | 0 | 1 |
| Verified in R4 (G06 + G07) | 5 | 3 | 1 | 9 |
| Verified in R5 (G08 + G09) | 4 | 5 | 0 | 9 |
| **Still open** | **8** | **8** | **0** | **16** |

## Finding evidence

### JOB-01
- **Root cause**: Background generation loops (`_run_chapter_loop`, `_run_paper_loop`) lacked an outer exception handler and durable job records, so unexpected exceptions could leave drafts or sections stuck in `generating`.
- **Repair**: Added `ai_jobs` table (`backend/app/db/database.py`), shared lifecycle helpers (`backend/app/services/job_lifecycle.py`), and outer `try / except asyncio.CancelledError / except Exception / finally` blocks in `reports.py` and `papers.py` that mark interrupted/crashed units `failed`, recompute draft status, and close `ai_jobs`.
- **Evidence**: `test_job01_job02_unexpected_exception_and_accurate_completion` in `backend/tests/test_r5_reliability.py`.

### JOB-02
- **Root cause**: Completion status was derived from an in-memory `any_failed` boolean and empty retry requests consumed quota without checking eligible units.
- **Repair**: Added `recompute_draft_status` in `job_lifecycle.py` to derive terminal draft status strictly from persisted included units (`completed`, `partial_failure`, `failed`, `cancelled`) and `ensure_retryable_units` to reject empty retries (`400`) before charging quota.
- **Evidence**: `test_job01_job02_unexpected_exception_and_accurate_completion` in `backend/tests/test_r5_reliability.py`.

### JOB-04
- **Root cause**: Duplicate generation, document deletion, and project deletion did not share a durable per-draft lock, allowing phantom or orphaned operations.
- **Repair**: Added `reserve_ai_job` (`409` on active per-draft job) and `is_draft_job_running` guards on `delete_saved_document` (`documents.py`) and `delete_project` (`projects.py`).
- **Evidence**: `test_job04_job10_duplicate_and_concurrency_reservations` in `backend/tests/test_r5_reliability.py`.

### JOB-06
- **Root cause**: Cancellation was not checked before post-generation auto-refinement, shutdown did not drain active asyncio tasks, and startup recovery did not clean up `ai_jobs` or `token_reservations`.
- **Repair**: Checked `is_draft_cancelled` before both unit generation and `auto_refine_section_text`, added `drain_active_ai_tasks` to `main.py` lifespan shutdown, and updated `recover_interrupted_generations` (`database.py`) to mark running `ai_jobs` as `interrupted` and release `reserved` `token_reservations`.
- **Evidence**: `test_job06_cancel_skips_refinement_and_startup_recovery` in `backend/tests/test_r5_reliability.py`.

### JOB-07
- **Root cause**: Token budgets were checked only at admission without atomic reservation/settlement, allowing concurrent requests to exceed user or global daily limits.
- **Repair**: Added `token_reservations` table (`database.py`) and `BEGIN IMMEDIATE` `reserve_tokens`, `settle_tokens`, and `release_tokens` (`usage_limits.py`), wired across `reports.py`, `papers.py`, `documents.py` (`refine` & `refine-all`), and `paper_validator.py` (`llm_review`).
- **Evidence**: `test_job07_token_reservation_settlement_and_release` in `backend/tests/test_r5_reliability.py`.

### JOB-08
- **Root cause**: `refine-all` did not filter strictly by `include_in_report`/`include_in_paper = 1`, did not settle tokens per call, and could drop partial failure visibility.
- **Repair**: Filtered `refine_all_sections_endpoint` (`documents.py`) to included sections only, reserved/settled tokens per section call, caught per-section errors to preserve prior edits, and returned `status`, `failed_count`, and `failed_sections`; updated `frontend/src/app/studio/page.tsx` and `frontend/src/lib/api.ts` to surface partial/failed outcomes.
- **Evidence**: `test_job08_refine_all_excludes_non_included_and_preserves_partial_edits` in `backend/tests/test_r5_reliability.py`.

### JOB-09
- **Root cause**: Provider key readiness was checked only inside background generation after charging daily generation quota, and Studio toasted `"Section regenerated"` even when a section returned `status: "failed"`.
- **Repair**: Added `validate_provider_ready` (`llm_service.py`) called prior to quota consumption in `reports.py`, `papers.py`, and `documents.py`, and updated `handleRegenerate` in `frontend/src/app/studio/page.tsx` to inspect `refreshed.status === "failed"` and display `refreshed.error_message`.
- **Evidence**: `test_job09_provider_readiness_checked_before_quota` in `backend/tests/test_r5_reliability.py`.

### JOB-10
- **Root cause**: Concurrency tracking used separate in-memory dicts across reports and papers while omitting refinement and LLM validation.
- **Repair**: Unified all AI operations (`generate`, `retry`, `regenerate`, `refine`, `refine_all`, `validate_review`) onto SQLite `ai_jobs` via `reserve_ai_job` (`409` per-draft, `429` per-user, `503` global with `Retry-After`).
- **Evidence**: `test_job04_job10_duplicate_and_concurrency_reservations` in `backend/tests/test_r5_reliability.py`.

### AI-08
- **Root cause**: Provider wrappers did not classify auth failures (`401`/`403`), truncated responses (`MAX_TOKENS`/`length`), content filters (`SAFETY`/`content_filter`), malformed JSON, or per-provider `429` cooldowns.
- **Repair**: Added `LLMAuthError`, `LLMTruncatedError`, `LLMContentFilterError`, `finish_reason`/`truncated` fields on `LLMResponse`, per-provider cooldown tracking (`_check_cooldown` / `_set_cooldown` / `reset_provider_cooldowns`), and strict response parsing in `backend/app/services/llm_service.py`.
- **Evidence**: `test_ai08_provider_error_classification_and_cooldown` in `backend/tests/test_r5_reliability.py`.

## Known residual gap noted during R5

- **UI-05 browser-refresh recovery**: In-memory `UNSAVED_BRIEF_CACHE` preserves unsaved brief edits across workspace step switches, but does not survive a full browser page reload. Left unchanged under R5 scope and recorded here and in `docs/SCHOLARFORGE_REPAIR_TRACKER.md`.

## Verification record

- **Backend (`pytest tests -q`)**: **101 passed** in `30.55 s` (`94` R0–R4 + `7` R5).
- **Chromium (`pytest browser -q`)**: **26 passed** in `41.62 s` (`15` R1 + `5` R2 + `6` R4).
- **Frontend**: `npx tsc --noEmit`, `npx eslint --no-cache src`, and `npx next build` (`16/16` static routes) exited `0`.
- **Total automated tests**: **127 passed** (`0` failed, `0` skipped).
