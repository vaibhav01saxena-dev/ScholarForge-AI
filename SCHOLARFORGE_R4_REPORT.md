# ScholarForge AI · R4 durable document identity, manual-edit protection and workspace reliability

14 December 2026 · Windows · local verification only

**Decision.** All nine G06 and G07 findings (`JOB-03`, `JOB-05`, `OPS-03`, `UI-04`, `UI-05`, `UI-06`, `UI-07`, `UI-08`, `UI-11`) are **Verified** locally on `codex/reliability-repair`. All R1–R3 verifications remain intact. No changes were made to `main`, and no push, deployment, or live AI call was performed.

## Scope and outcome

| Disposition | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Original audit | 23 | 26 | 1 | 50 |
| Verified in R1 (G01) | 4 | 2 | 0 | 6 |
| Verified in R2 (G02 + G03) | 1 | 4 | 0 | 5 |
| Verified in R3 (G04 + G05) | 1 | 3 | 0 | 4 |
| Mitigated in R3 (`SEC-05`) | 1 | 0 | 0 | 1 |
| Verified in R4 (G06 + G07) | 5 | 3 | 1 | 9 |
| **Still open** | **12** | **13** | **0** | **25** |

## Finding evidence

### JOB-03
- **Root cause**: Full generation reset all included sections unconditionally without saving prior versions or checking revisions.
- **Repair**: Added `revision` columns on drafts and chapters/sections (`database.py`), `overwrite_existing` defaulting to `False` (preserving completed manual content unless explicitly overwritten), pre-generation `save_section_version` snapshots, `expected_revision` `409 Conflict` checks, and `WHERE id = ? AND revision = ?` stale-write protection in background loops (`reports.py`, `papers.py`).
- **Evidence**: `test_job03_manual_edit_protection_version_snapshots_and_revision_conflict` in `backend/tests/test_r4_reliability.py`.

### JOB-05
- **Root cause**: Document titles were stored on `projects` rather than drafts, so renaming one copy renamed all siblings, and duplicating a `generating` draft copied the `generating` status.
- **Repair**: Added independent `title` columns on `report_drafts` and `paper_drafts` (`database.py`) with project-title fallback, updated `documents.py` rename/duplicate/list and `export_engine.py` bundle titles, and normalized `generating` status to `partial_failure` on duplication.
- **Evidence**: `test_job05_independent_sibling_rename_and_duplicate_status` in `backend/tests/test_r4_reliability.py`.

### OPS-03
- **Root cause**: `paper_citations` did not persist `pdf_path` for cleanup, `delete_citation` did not unlink files, and `delete_document`/`delete_project` left `section_versions` and project-scoped files behind.
- **Repair**: Persisted `pdf_path` on `paper_citations`, unlinked unreferenced citation PDFs and screenshot files on deletion, cascaded `section_versions` cleanup on draft/project deletion, and preserved files still referenced by other records (`citations.py`, `projects.py`, `documents.py`).
- **Evidence**: `test_ops03_cascading_cleanup_preserves_shared_and_unrelated_files` in `backend/tests/test_r4_reliability.py`.

### UI-04, UI-05, UI-06, UI-07, UI-08, UI-11
- **Repairs**:
  - `UI-04`: Synchronous draft/state reset on `New` or project change, `loadSeqRef` out-of-order response guard, and `draft.project_id === activeProjectId` enforcement on `Generate Report` / `Generate Paper` (`project-report/page.tsx`, `research-paper/page.tsx`, `project-brief-panel.tsx`).
  - `UI-05`: User/project-scoped unsaved brief cache (`UNSAVED_BRIEF_CACHE`) cleared on save/delete/logout, plus Studio unsaved-edit switch and `beforeunload` guards (`studio/page.tsx`, `auth-provider.tsx`).
  - `UI-06`: `outlineDirty` tracking that auto-saves the reviewed outline before starting generation and aborts if save fails, passing `expected_revision`.
  - `UI-07`: Draft-specific `/studio?workspace=...&draftId=...` and workspace `?projectId=...&draftId=...` URLs in `documents/page.tsx` and URL-synced selection.
  - `UI-08`: Wrapping `PageHeader` actions and verified zero horizontal overflow / button clipping at `320px`, `375px`, `390px`, and `768px`.
  - `UI-11`: Client/server non-blank title validation (`422` on whitespace rename), pending action locks (`busyDraftId`, `saving`), and explicit overwrite confirmation.
- **Evidence**: `test_ui04_ui05_ui06_new_project_unsaved_steps_and_outline_sync`, `test_ui07_documents_open_links_target_specific_drafts`, and `test_ui08_narrow_viewports_never_clip_primary_actions` (`320`, `375`, `390`, `768`) in `backend/browser/test_r4_browser.py`.

## Verification record

- **Backend (`pytest backend/tests`)**: **94 passed** in `28.88 s` (`91` R0–R3 + `3` R4).
- **Chromium (`test_auth_browser.py` + `test_r2_browser.py` + `test_r4_browser.py`)**: **26 passed** in `40.16 s` (`15` R1 + `5` R2 + `6` R4).
- **Frontend**: `tsc --noEmit --incremental false`, `npm run lint -- --no-cache`, and `npm run build` (`16/16` static routes) exited `0`.
- **Total automated tests**: **120 passed** (`0` failed, `0` skipped).
