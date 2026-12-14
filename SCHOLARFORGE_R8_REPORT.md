# ScholarForge AI · R8 persistence, backups, Render architecture, Windows launcher and packaging

14 December 2026 · Windows · local verification only

**Decision.** `OPS-05` and `OPS-07` (plus the `UI-05` refresh-recovery gap) are **Verified** locally on `codex/reliability-repair`. `OPS-04` is classified honestly as **Mitigated** (persistent local authoring is verified, while Render Free public hosting remains ephemeral without a paid persistent disk). `SEC-05` remains **Mitigated**. All R1–R7 verifications remain intact. No changes were made to `main`, and no push, deployment, or live AI call was performed.

## Scope and outcome

| Disposition | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Original audit | 23 | 26 | 1 | 50 |
| Verified in R1–R7 | 21 | 24 | 1 | 46 |
| Verified in R8 (`OPS-05`, `OPS-07`) | 0 | 2 | 0 | 2 |
| Mitigated (`SEC-05`, `OPS-04`) | 2 | 0 | 0 | 2 |
| **Still open** | **0** | **0** | **0** | **0** |

## Finding evidence

### OPS-04
- **Root cause**: Render Free instances have no durable mounted disk, so SQLite and uploads are lost on spin-down, restart, or redeploy.
- **Implementation**: Added `hosted_demo_mode` (`persistence_mode: "ephemeral_hosted"` vs `"persistent_local"` in `/api/v1/status`), established a persistent local authoring profile (`Start ScholarForge.bat` + `backend/data`), and documented Render Free ephemeral limits in `DEPLOYMENT.md`.
- **Regression evidence**: `test_ops04_persistence_mode_and_local_restart_preservation` in `backend/tests/test_r8_reliability.py`.
- **Remaining limitations**: Hosted Render Free storage remains ephemeral (`₹0/month` budget); confidential manuscripts should be authored locally or downloaded before leaving the demo.
- **Status**: Mitigated.

### OPS-05
- **Root cause**: Prior backup instructions referenced unscoped volume names and lacked consistent SQLite snapshot/checksum verification.
- **Implementation**: Added `backend/scripts/backup_restore.py` (`sqlite3.Connection.backup()`, `uploads/` copy, `manifest.json` with SHA-256 hashes & row counts, `PRAGMA integrity_check`, `--force` overwrite guard, zero `.env` copying) and updated `DEPLOYMENT.md` with exact local and Compose volume inspection/backup commands.
- **Regression evidence**: `test_ops05_backup_verify_and_isolated_restore` in `backend/tests/test_r8_reliability.py`.
- **Remaining limitations**: Docker CLI execution was not run in this local Windows sandbox; Compose volume commands are documented by inspection.
- **Status**: Verified.

### OPS-07
- **Root cause**: Frontend lacked a static export switch, launcher scripts did not exist, and deployment profiles lacked a unified Blueprint.
- **Implementation**: Added conditional `SF_STATIC_EXPORT=1` static export in `frontend/next.config.ts`, `SERVE_STATIC_DIR` static route mounting in `backend/app/main.py` (with static asset exemption in `rate_limit.py`), `Start ScholarForge.bat` / `Stop ScholarForge.bat` (port conflict check, existing-instance detection, non-destructive `.env` creation, readiness wait), and `render.yaml` + `DEPLOYMENT.md`.
- **Regression evidence**: `test_ops07_static_serving_and_launcher_files` in `backend/tests/test_r8_reliability.py` and `SF_STATIC_EXPORT=1 npx next build` (`16/16` static routes).
- **Remaining limitations**: Full clean-VM Linux/Windows bootstrap was not executed in an external VM.
- **Status**: Verified.

### UI-05 Refresh Recovery
- **Root cause**: In-memory `UNSAVED_BRIEF_CACHE` did not survive full browser page reloads.
- **Implementation**: Upgraded `project-brief-panel.tsx` to persist unsaved brief drafts in user/project-scoped `window.sessionStorage` (`sf-brief:<userKey>:<workspaceType>:<pid>`) with `baseUpdatedAt` revision matching, a `Discard Unsaved` action, and automatic clearing on `signOut` and `lock` (`auth-provider.tsx`).
- **Regression evidence**: `test_ui05_refresh_recovery_and_discard` in `backend/browser/test_r8_browser.py`.
- **Status**: Verified.

### Automatic Render Wake-Up
- **Implementation**: Reused `frontend/src/lib/connection.ts` (`connect`, `probe` with 105s window and backoff, `waitForService`, `serviceText`) with `render.yaml` static frontend + Docker FastAPI backend.
- **Regression evidence**: `test_render_automatic_wakeup_recovery` in `backend/browser/test_r8_browser.py` (simulated 503 cold starts recovering automatically without manual refresh).

## Verification record

- **Backend (`pytest tests -q`)**: **115 passed** in `47.42 s` (`112` R0–R7 + `3` R8).
- **Chromium**: `test_auth_browser.py` (`15`), `test_r2_browser.py` (`5`), `test_r4_browser.py` (`6`), `test_r8_browser.py` (`2`) — **28 total Chromium cases**.
- **Frontend**: `npx tsc --noEmit`, `npx eslint --no-cache src`, `npx next build` (standalone `16/16`), and `SF_STATIC_EXPORT=1 npx next build` (static `16/16`) all exited `0`.
- **Total automated tests**: **143** (`115` backend + `28` Chromium).
