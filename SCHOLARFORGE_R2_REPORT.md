# ScholarForge AI · R2 admission, readiness and read recovery

14 December 2026 · Windows · local verification only

**Decision.** Five G02 and G03 findings (`SEC-02`, `SEC-04`, `OPS-06`, `UI-09`, `UI-10`) are verified and resolved locally on `codex/reliability-repair`. All six R1 G01 findings remain verified. No changes were made to `main`, and no push, deployment, or live AI call was performed.

## Scope and outcome

| Disposition | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Original audit | 23 | 26 | 1 | 50 |
| Verified in R1 (G01) | 4 | 2 | 0 | 6 |
| Verified in R2 (G02 + G03) | 1 | 4 | 0 | 5 |
| **Still open** | **18** | **20** | **1** | **39** |

## Summary of R2 changes

- **Reused Codex backend & transport foundation**:
  - `backend/app/api/auth_usage.py`, `backend/app/services/usage_limits.py`, `backend/app/core/auth.py`: Authenticated idempotent invite membership claim (`POST /api/v1/auth/claim-invite`), `BEGIN IMMEDIATE` atomic invite consumption, DB-precedence for exhausted/expired invites, and `approved_users` gate across protected routes.
  - `backend/app/core/rate_limit.py`, `backend/app/core/config.py`, `backend/app/main.py`: Trusted-proxy CIDR boundary (`trusted_networks`), bounded LRU/idle-evicting `Window` limiter, `Retry-After` headers on `429`, outer CORS wrapping `RateLimitMiddleware`, and `expose_headers=["Retry-After", "X-Request-ID", "Server-Timing"]`.
  - `backend/app/api/routes.py`, `.env.example`, `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`: Centralized `GET /api/v1/status` readiness probe (SQLite write-readiness + storage temp-file check) and aligned deployment configuration.
  - `frontend/src/lib/connection.ts`, `frontend/src/lib/transport.ts`, `frontend/src/lib/api.ts`, `frontend/src/lib/auth-session.ts`: Service readiness state machine (`connecting`, `starting`, `ready`, `offline`, `recovering`, `unavailable`, `limited`, `configuration`), `105s` bounded cold-start probe with backoff, `timed()` deadlines, single-retry safe reads, `cancelPageReads()`, and payload shape validation.
- **Completed R2 frontend integration & recovery**:
  - `frontend/src/components/auth-provider.tsx`, `frontend/src/components/login-panel.tsx`: Automatic `connect(true)` readiness probing on mount, `online`/`offline` listeners, automatic recovery from cold starts (`starting` -> `ready`) without manual backend URL visits, and clear `serviceText` messaging.
  - `frontend/src/components/layout/app-shell.tsx`: `cancelPageReads()` on route change and an accessible status banner with manual `Retry connection` when unavailable.
  - `frontend/src/components/shared/authenticated-media.tsx`: Error + `Retry` state in `useAuthenticatedBlobUrl` and `AuthenticatedImage` instead of indefinite loading.
  - `frontend/src/app/documents/page.tsx`, `frontend/src/app/references/page.tsx`, `frontend/src/app/screenshots/page.tsx`, `frontend/src/app/page.tsx`: Distinct error + `Retry` states on failed library/dashboard reads and PDF preview failures instead of false empty states.
  - `frontend/src/app/project-report/page.tsx`, `frontend/src/app/research-paper/page.tsx`: Sequential `setTimeout` polling loops keyed on `[draft?.id, draft?.status]` with cancellation and error surfacing, eliminating overlapping poll requests.

## Finding evidence

### SEC-02
- **Passed**: `test_admission_is_authenticated_and_idempotent`, `test_last_invitation_under_contention[True|False]`, `test_unusable_invite_overrides_environment` (4 parameterized cases), `test_open_profile_has_no_claim_path` in `backend/tests/test_r2_reliability.py`.

### SEC-04
- **Passed**: `test_proxy_boundary`, `test_bounded_limiter`, `test_demo_limiter_proxy_and_cors[False|True]`, `test_outer_cors_and_general_limit` in `backend/tests/test_r2_reliability.py`; `test_offline_online_transition_and_429_message` in `backend/browser/test_r2_browser.py`.

### OPS-06
- **Passed**: `test_storage_provider_and_revision_readiness` in `backend/tests/test_r2_reliability.py`; live `/api/v1/status` readiness exercised across all 20 Chromium tests.

### UI-09
- **Passed**: `test_failed_library_read_shows_retry_instead_of_empty_state`, `test_failed_media_preview_shows_recoverable_error`, `test_offline_online_transition_and_429_message` in `backend/browser/test_r2_browser.py`.

### UI-10
- **Passed**: `test_cold_start_auto_recovery_without_manual_backend_visit`, `test_offline_online_transition_and_429_message`, `test_route_navigation_cancels_in_flight_reads` in `backend/browser/test_r2_browser.py`.

## Verification record

- **Backend `pytest backend/tests`**: **79 passed** in `29.72 s` (`65` existing R0/R1 cases + `14` new R2 cases in `test_r2_reliability.py`).
- **Chromium behavioral suite (`test_auth_browser.py` + `test_r2_browser.py`)**: **20 passed** in `29.12 s` (`15` R1 cases + `5` R2 cases) against an isolated Next.js production build.
- **Frontend checks**: `tsc --noEmit --incremental false`, `npm run lint -- --no-cache`, and `npm run build` (`16/16` static routes) all exited `0`.
- **Total automated tests**: **99 passed** (`0` failed, `0` skipped).
- **Cleanup**: Temporary `sf-r2-q19pd71t/` browser build directory removed; `SCHOLARFORGE_INDEPENDENT_AUDIT.md`, local databases, backups, and `.env` files untouched.

## Remaining production-only verification

- Live Render cold-start wake recovery, trusted-proxy `X-Forwarded-For` header behavior behind Render's load balancer, and Vercel-to-Render `Retry-After` exposure remain to be verified on the hosted environment after separate release approval.
