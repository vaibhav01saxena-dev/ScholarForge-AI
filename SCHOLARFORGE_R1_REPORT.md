# ScholarForge AI · R1 authentication and session isolation

14 December 2026 · Windows · local verification only

**Decision.** Six G01 findings are resolved on the repair branch. Keep the existing public deployment closed to reviewers pending containment and separate release approval. The public build has received none of these changes. The strongest ₹0 demonstration is a prepared, persistent local installation on the owner's machine with synthetic work and previously reviewed examples.

## Scope and outcome

| Disposition | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Original audit | 23 | 26 | 1 | 50 |
| Verified in R1 | 4 | 2 | 0 | 6 |
| Still open | 19 | 24 | 1 | 44 |

No R1 items are partial or unresolved. All 44 items outside G01 retain their original status in the [tracker](docs/SCHOLARFORGE_REPAIR_TRACKER.md). Verification means the local implementation passed its regression gate. It makes no claim of a hosted fix, a safe public beta or a project rating.

**Git record.** Branch `codex/reliability-repair` started R1 at `970fdc467c0569a6d4bd541290fd1a6a39050be7`. Implementation and tests are in `27557e986219b5f7571a33b9ccc87af34772060d` (32 files). This report and the tracker follow in a documentation commit. Local `main` stayed at `2628821cf5675fa3328fb6ccf596c83db3fc3b36`. The original unstaged `frontend/.gitignore` and untracked audit retained their R0 SHA-256 digests. The R0 checkpoint and external backup were left alone. No user database, uploads or environment files were used as fixtures. No push, hosting change, live account, paid service, AI request, package installation, launcher or R2 implementation.

**Data preservation check.** A read-only comparison with the R0 online backup passed SQLite integrity on both copies. Both still contain 117 application rows. The SQL dumps, all bytes after the SQLite header and all three upload paths and file hashes matched. The backup file digest matches R0. The live database and backup differ only at header offsets 27, 43 and 95, so a direct whole-file hash comparison between them is inappropriate. No restore was performed.

## Authentication contract

Before R1 the group passcode gave every visitor the same subject. A secret preference decided how to verify unrelated JWTs. A missing setting allowed development access. Login, API requests and workspace pages could each infer a different state.

The server now checks one [profile](README.md#authentication-profiles-on-the-reliability-branch) before opening SQLite. The frontend loads public mode metadata, obtains a candidate credential from that mode and calls `/api/v1/auth/me`. Only an accepted owner can mount a new workspace or send protected requests. The existing sign-in design appears in place on deep links. The API still checks the owner on each request. Browser route visibility supplies no authorization.

| Situation | Result |
| --- | --- |
| No configuration, unsupported environment, mixed or incomplete keys | Startup fails with a profile diagnostic. No automatic development identity. A failed or inconsistent browser configuration offers retry. |
| Explicit development | Direct loopback peer and host required. Forwarding metadata and alternate credentials are rejected. Caller-supplied development identities cannot switch owners. All local users share the existing single-user workspace. Use loopback binding and no tunnels. |
| Fresh demo sign-in | The passcode admits a visitor. The server assigns a random 128-bit subject and a separate 256-bit resume credential. SQLite stores the subject, SHA-256 digest and deadline. No shared login fallback or legacy row reassignment. |
| Same-tab refresh and server restart | Tab storage restores a candidate. A valid JWT, matching signing key, active server row and retained database restore access. An unavailable service offers retry. Lost server state requires explicit sign-in to a new workspace after a reset message. |
| Four-hour access timeout | Clear the rejected access token. Require the passcode and the same tab's resume credential to renew the **same** owner. Each token ends at the earlier of four hours or the original deadline. An incorrect passcode leaves the resume opportunity intact. |
| Absolute expiry | R1 design choice — cap resumption at 24 hours from initial sign-in. The deadline never slides. A missing or expired row denies access even before cleanup. Remove expired authentication rows on subsequent successful demo sign-ins. Do not erase manuscripts or historical files. Those need the separate retention and cleanup work in OPS-03. |
| New tab or restricted storage | Independent tabs start signed out. On initial opener navigation the app discards the inherited copy. Browsers can clone or restore tab state, so duplicated or restored tabs may share credentials. Use separate browser profiles for different people. With storage blocked, a visible warning explains that an in-memory session ends on reload. See [browser tab storage semantics](https://developer.mozilla.org/en-US/docs/Web/API/Window/sessionStorage). |
| Sign-out | The browser drops access and unmounts the editor. A successful signed-in demo logout removes the server row, invalidating that owner's outstanding tokens and resume capability. Closing the tab, clearing a locked session or failing to contact the server cannot guarantee revocation. Copied credentials may remain usable until their respective deadlines. Sign out online before handing over a device. |
| Supabase | Use one configured project. HS256 checks the project issuer, authenticated audience, subject, signature and expiry. The alternate remote profile asks that project's user endpoint to validate the token. Provider outages are distinct from invalid credentials. The SDK owns account persistence and refresh across tabs. Sign-out requests local SDK scope. A valid access JWT can outlive SDK logout. No real provider was contacted. |

Demo JWTs use a dedicated issuer, audience, subject format, signature, issued-at and expiry checks plus the active row. Old shared tokens fail. Verification follows the [PyJWT decoding contract](https://pyjwt.readthedocs.io/en/stable/api.html) and [Supabase JWT guidance](https://supabase.com/docs/guides/auth/jwts). The browser reads the validated demo expiry to schedule the lock. Server time remains authoritative.

The provider uses [Supabase auth events](https://supabase.com/docs/reference/javascript/auth-onauthstatechange) and ignores obsolete verification results. Requests retain the grant that issued them. JSON, media, downloads and XHR uploads reject obsolete grants. The first current 401 locks the session. A forbidden operation leaves the verified session intact. A recoverable lock hides the current owner’s mounted editor and makes it inert. Reauthentication by that owner can recover its input. A different owner receives a fresh component tree. No mutation queue or automatic replay exists. Reconcile a potentially completed write manually before retrying. A full reload, route change, reset, logout or different owner can lose unsaved input. A hidden editor is still in device memory.

## Finding evidence

All six entries below are **Verified · resolved locally** at `27557e9`. Backend identifiers refer to [test_session_isolation.py](backend/tests/test_session_isolation.py) and [test_auth_and_security.py](backend/tests/test_auth_and_security.py). Browser identifiers refer to [test_auth_browser.py](backend/browser/test_auth_browser.py). File paths below are relative to `backend/app/` and `frontend/src/` unless marked otherwise.

### SEC-01

**High.** A shared subject collapsed ownership and quota checks. The old two-login test reproduced equal subjects. The audit also observed a second visitor listing the first draft. During R1 a separate guard test showed that a foreign outline request returned 404 only after reading a private fixture.

**Change.** Introduced the demo session lifecycle, owner-scoped screenshot directories, explicit version authorship and required owner checks before loading project evidence and drafts. Private API responses use no-store. Existing version records remain accessible only through their owned parent draft. Existing per-user and global counters remain in force.

**Files.** `api/auth_usage.py`, `core/auth.py`, `db/database.py`, `core/rate_limit.py` (response cache policy only), `api/screenshots.py`, `api/documents.py`, `api/reports.py`, `api/papers.py`, `services/report_generator.py`, `services/paper_generator.py`, `services/paper_validator.py`, `lib/auth-session.ts`, `components/auth-provider.tsx`.

**Passed.** `test_separate_visitors`, both `test_owner_matrix_and_usage` cases, `test_foreign_outline_denied_before_reading_supporting_data`, `test_demo_token_accounting_and_global_limit`, `test_two_contexts_tabs_logout_and_reload`. Foreign lists were empty. Foreign reads, modifications, version restore, duplication, deletion, supporting attachments, screenshot and reference files, preflight, PDF, DOCX and LaTeX access were denied. Owner DOCX and LaTeX returned archives. A foreign request read zero supporting files and the owner's request read one. Synthetic usage stayed separate and the aggregate budget still denied a second owner at capacity.

**Limits.** A passcode holder can open multiple workspaces. Per-visitor limits cannot guarantee per-person fairness. No aggregate resource or token accuracy finding is closed. Legacy shared rows remain quarantined by identity, with no trustworthy way to attribute them individually.

### SEC-03

**Medium.** The old verifier could reject its own demo JWT when both signing authorities were present. The audit reproduced a 401 in mixed mode and 200 in demo-only mode. The pre-fix server also accepted conflicting startup profiles.

**Change and files.** `core/config.py`, `core/auth.py`, `api/auth_usage.py`, `main.py`. Choose exactly one verifier. Separate signed demo claims from Supabase claims. Restrict reserved subjects. Reject expired, malformed, misissued or incorrectly signed credentials without returning internal exceptions.

**Passed.** `test_invalid_profiles_fail_before_storage`, `test_invalid_demo_claims`, `test_legacy_and_malformed_credentials_cannot_reach_owners`, `test_supabase_local_requires_issuer_audience_expiry_and_signature` including key rotation, `test_remote_verifier_and_error_redaction` and `test_demo_passcode_session_in_production`. **Limit.** Remote verification was mocked. Local verification supports HS256 only. Changing the signing secret invalidates access JWTs but does not itself delete demo resume rows.

### SEC-07

**High.** Implicit development defaults and request-selected development subjects exposed local access when settings were absent. The pre-fix defaults and invalid-profile tests failed.

**Change and files.** `core/config.py`, `main.py`, `core/auth.py`, `api/auth_usage.py` and root `.env.example`, `README.md`, `DEPLOYMENT.md`. Default production with bypass disabled, validate before storage and constrain explicit local bypass to direct loopback.

**Passed.** `test_fail_closed_defaults`, 14 invalid-profile cases, `test_loopback_only`, `test_production_rejects_unauthenticated_and_dev_bypass`. Checks include a non-loopback peer, public host, forwarding header, attempted alternate identity and missing authorization. **Limit.** Do not expose a loopback service through port forwarding or a proxy. The example file deliberately opts into local development.

### UI-01

**High.** Missing frontend cloud variables were treated as development. Config failures were swallowed. Failed configuration produced no retry control in the original Chromium fixture.

**Change and files.** `components/auth-provider.tsx`, `components/login-panel.tsx`, `app/login/page.tsx`, `app/settings/page.tsx`, `lib/api.ts`, `lib/supabase/client.ts`, server `api/auth_usage.py`. The server selects the profile. Loading, sign-in, retry and ready states use the existing visual design. Direct navigation keeps the intended route.

**Passed.** `test_config_failure_retry_and_protected_link`, `test_delayed_config_and_owner_then_keyboard_login`, `test_browser_route_smoke`, invalid passcode and independent context scenarios. No protected documents request occurred before both gates succeeded. **Limit.** Current and previous frontend/backend versions are incompatible. Coordinate a future release. General read retries remain open.

### UI-02

**High.** A cached string was considered authenticated. The original stale-value test failed to offer a usable demo prompt. Denial had no central recovery path.

**Change and files.** `lib/auth-session.ts`, `lib/api.ts`, `components/auth-provider.tsx`, `components/login-panel.tsx`, `app/settings/page.tsx`, server `api/auth_usage.py`, `db/database.py`, `core/auth.py`. Validate stored sessions, discard pre-R1 credentials, handle rejection once per grant, lock in place and require explicit resubmission.

**Passed.** `test_stale_demo_value`, `test_storage_denied`, `test_malformed_saved_jwt_and_clock_expiry`, `test_missing_session_after_backend_reset`, `test_reauthentication_restart_logout_and_expiry`, `test_expired_write_preserves_buffer_without_replay`, `test_rejected_upload_no_automatic_replay`, `test_rejected_delete_is_not_replayed` and the two-context test. Exactly one rejected PATCH, POST and DELETE in their respective cases. The unsaved title survived same-owner sign-in and the saved title remained unchanged on reload. **Limit.** Browser clock acceleration, signed expired claims and forced row expiry replace a day-long wait. Lost tab credentials cannot be recovered by passcode alone.

### UI-03

**Medium.** The previously suspected race is reproduced. In the original build the real SDK was waiting for a simulated refresh while Documents sent a request without a bearer credential. Separate session lookups and ungated children allowed that ordering.

**Change and files.** `components/auth-provider.tsx`, `lib/supabase/client.ts`, `lib/auth-session.ts`, `lib/api.ts`. Use one SDK subscription, an initialization sequence number, a verified owner boundary and per-request grant checks.

| Timing case | Observed after repair |
| --- | --- |
| Held SDK refresh, then successful response | Zero early requests, one authorized documents read after verification |
| Rejected restored credential | Sign-in visible, no workspace or raw diagnostic |
| Second account arrives while the first verification is held | Only the second credential reads documents. Late success cannot replace it |
| Old 401 delivered after successful reauthentication | Current workspace remains active |
| Forbidden operation | No forced logout |

**Passed.** `test_delayed_supabase_restore`, `test_cloud_owner_change_during_verification`, `test_out_of_order_unauthorized`, `test_rejected_cloud_restore_and_forbidden_action`. **Limit.** The actual SDK ran against synthetic events and intercepted replies. Hosted network behavior, provider policy and cross-device revocation were not tested.

## Verification record

| Check | Measured result |
| --- | --- |
| Original backend baseline | 31 passed before implementation |
| Initial regression probes against original code | 21 failed and 4 passed in the initial backend subset. Three targeted Chromium probes failed for configuration recovery, stale sign-in and delayed restoration. Later cases extend these probes. These are separate runs, not a claim that every final assertion was run on the old build. |
| Final backend suite | **65 passed** in 54.43 s, comprising 31 existing and 34 new parameterized test cases |
| Final Playwright Chromium suite | **15 passed** in 36.66 s on the production frontend build with a loopback API |
| TypeScript | `tsc --noEmit --incremental false` exited 0 |
| ESLint | `eslint src --no-cache` and full `npm run lint -- --no-cache` exited 0 |
| Production build | Next 16.5.0 standalone configuration succeeded, 16/16 build entries generated. All 73 checked source, asset and configuration inputs in the isolated build matched the project. |
| Total | **80 automated cases passed, including 49 new**. No live AI or provider account. Separate static experiment below is excluded. |

Test environment used Python 3.14.7, FastAPI 0.165.2, PyJWT 2.15.1, Playwright 1.65.3 and Node 24.19.0. Starlette reported a TestClient/httpx deprecation and PyMuPDF warned about the legacy fitz import. Browser testing used the Next production build through the Next CLI, not a clean installation of the packaged standalone server. Packaging remains OPS-07.

**Existing test adaptations.** `backend/tests/conftest.py` supplies explicit offline settings and temporary storage. `test_analyzers.py`, `test_api.py`, `test_exports_and_refinement.py`, `test_papers_mocked.py` and `test_reports_mocked_ai.py` use a loopback test peer and host. `test_auth_and_security.py` supplies issuer and matching project settings. Production bypass is now rejected before startup and tested there. Existing denial and ownership assertions remain. A single in-memory limiter window initially caused unrelated 429s across independent scenarios. Fixtures now start independent windows while retaining the real limits within each case. No production throttle threshold changed.

### Repeat the checks offline

Use an isolated copy with installed dependencies, a disposable data directory and no real environment files or provider keys. Start from the repository root. Set the Playwright browser path for the installed local Chromium if required. Reserve loopback ports 48761 and 48762. The browser suite starts its own temporary Uvicorn and Next processes and intercepts the simulated Supabase traffic. It skips without the explicit test build path. The following PowerShell assumes a disposable checkout where the frontend build output may be replaced.

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:NEXT_TELEMETRY_DISABLED = "1"
$env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:48761"
$env:NEXT_PUBLIC_SUPABASE_URL = "http://127.0.0.1:48762"
$env:NEXT_PUBLIC_SUPABASE_ANON_KEY = "test-only-placeholder"
$env:SF_BROWSER_BUILD = (Resolve-Path frontend).Path
backend\.venv\Scripts\python.exe -m pytest backend/tests -q -p no:cacheprovider --tb=line
Push-Location frontend
node node_modules/typescript/bin/tsc --noEmit --incremental false
npm.cmd run lint -- --no-cache
npm.cmd run build
Pop-Location
backend\.venv\Scripts\python.exe -m pytest backend/browser/test_auth_browser.py -q -p no:cacheprovider --tb=line
```

The measured run used a short disposable pytest base directory on Windows and a separate frontend copy. Never ship these test endpoint values.

## Deployment evaluation

### What the application actually needs

The browser calls FastAPI directly for JSON, file transfers and jobs. SQLite, uploaded assets, local filesystem paths, session metadata and in-process generation tasks depend on the API host. PDF rendering and web capture require Playwright Chromium and its OS libraries. Moving HTML cannot preserve server state or work in progress. No hosted benchmark, card signup or production traffic was used for this comparison.

The configured application limits are 20 MiB per reference PDF, 10 MiB per supporting file or screenshot and 30 MiB per repository archive with 60 MiB extracted. Multipart overhead adds bytes. DOCX, PDF and LaTeX downloads vary with assets. These are application settings in `backend/app/core/config.py`, not guaranteed end-to-end capacity. OPS-01 and OPS-02 cover actual resource bounds. No authoritative end-to-end upload or download size guarantee was established for Render, external Vercel rewrites or Spaces. Validate boundary files, streamed responses and cancellation before any public release.

### Free-plan facts checked 14 December 2026

- [Render Free](https://render.com/docs/free) gives a workspace 750 free instance hours per month. An idle backend sleeps after 15 minutes. A request wakes it in roughly a minute. Local disk contents can disappear on sleep, restart or redeploy. Free web services lack persistent disks. No-payment-method accounts can face suspension or stopped builds at limits. The [free compute allocation](https://render.com/docs/compute-plans) is 0.1 CPU and 512 MB. The [100-minute HTTP response ceiling](https://render.com/articles/why-does-my-render-app-time-out-after-30-seconds) provides no guarantee a background process survives.
- [Vercel Hobby](https://vercel.com/docs/plans/hobby) is for eligible personal, noncommercial work under the [service terms](https://vercel.com/legal/terms). Static delivery has no dedicated user-controlled API RAM. Hobby Functions have 2 GB and 1 vCPU. [External rewrites](https://vercel.com/docs/routing/rewrites) have a [120-second proxy timeout](https://vercel.com/docs/limits). The [Functions limits](https://vercel.com/docs/functions/limitations) of 4.5 MB by default for request bodies and nonstreamed responses apply to Functions. Selected runtimes have a 20 MiB request beta. Do not assume either limit for an external rewrite or direct Render request. A Function proxy adds avoidable transfer constraints.
- [Hugging Face eligibility](https://huggingface.co/docs/hub/spaces-overview) requires PRO for a new personal Docker Space or Team/Enterprise for an organization. The free personal exception is up to two qualifying Gradio Spaces on ZeroGPU. Static Spaces cannot run this API. [CPU Basic](https://huggingface.co/docs/hub/spaces-gpus) lists 2 vCPU, 16 GB RAM, 50 GB ephemeral disk and no hourly charge. It sleeps after 48 hours of inactivity and wakes on a visit. The paid creation requirement disqualifies this option. A [Docker Space](https://huggingface.co/docs/hub/spaces-sdks-docker) would normally expose one app port, default 7860.
- “Conditional” below means use only the existing eligible free accounts while they permit operation with no card, paid subscription or billable overage. Free pricing does not guarantee account-specific verification. Stop if a provider requires a card, including for verification. No new free Docker provider with guaranteed persistent storage, no card and adequate resources was established.

### Six alternatives

| Option | Eligibility, CPU and RAM | Startup, idle and persistence | Chromium, file transfers and long jobs |
| --- | --- | --- | --- |
| 1. Vercel UI + direct Render API | Conditional ₹0. Static UI on Vercel. Render 0.1 CPU / 512 MB for API. | UI available during API sleep. API wakes on request. 15-minute idle and ephemeral disk. | Chromium can be packaged but has little margin. Files go directly to Render. Jobs can be interrupted even after an accepted start. |
| 2. Vercel UI + rewrite to Render | Same conditional accounts and API resources. No extra worker from a rewrite. | Same independent wake, sleep and data loss. The proxy must wait through startup. | Same Chromium pressure. Extra proxy and unverified file envelope. A slow synchronous response can reach 120 s. A short job submission and polling still require a surviving worker. |
| 3. Next server + FastAPI in one Render container | Conditional ₹0. Node, Python, proxy and Chromium share 0.1 CPU / 512 MB. | Both start together and both disappear on sleep. Same disk loss. | Highest memory pressure here on Render. Proxy limits must cover uploads and downloads. Background work dies with the container. |
| 4. Both in a Hugging Face Docker Space | **Ineligible**. Paid creation plan. CPU Basic resources as above. | Image startup, 48-hour idle sleep, automatic wake, ephemeral files. | More headroom for packaged Chromium. Public port and proxy need transfer tests. Sleep/rebuild can terminate long jobs. |
| 5. FastAPI + exported UI on Render | Conditional ₹0. Same 0.1 CPU / 512 MB, no resident Node process. | One service wakes for the first page. UI unavailable during cold start. Same 15-minute idle and storage loss. | More memory left for Python than option 3. Chromium still risky. Direct API transfer path. Same in-process job risks. |
| 6. Persistent local Windows installation | **Preferred**. Existing hardware and disk, no hosting fee or card. CPU/RAM depend on the machine. | A future launcher can start services, wait for readiness and open a browser. No provider sleep. Keep data outside build folders with verified backups. | Installed Chromium available locally. No cloud ingress or proxy limit. Application limits apply. Sleep, reboot and crashes can interrupt jobs. Use reviewed fixtures for offline demonstrations. |

| Option | Authentication, connectivity and security | Deployment consistency and maintenance |
| --- | --- | --- |
| 1 | Hosted authentication on API. Explicit HTTPS origin allowlist, correct baked API URL, bearer headers and preflight handling. | Smallest change. Two releases can drift. Test frontend/backend compatibility and wake recovery together. |
| 2 | Browser uses relative URLs. Forward Authorization and methods, preserve 401/403 and private no-store responses. The upstream remains reachable. Establish proxy trust separately. | Two releases plus rewrite rules, error mapping, timeout and file-size tests. No automatic origin lockdown. |
| 3 | One public origin. Route health and API to internal FastAPI. Block direct internal ports. Keep real hosted authentication. | One rollback unit but multiple processes, supervision, readiness and log paths. Unattractive on this free instance. |
| 4 | One public port with internal routing. Review platform origin, iframe storage, secrets and user authentication separately. | One image but two processes unless exported. Adds provider migration and eligibility risk. |
| 5 | One origin with relative requests. Keep public assets separate from authenticated API paths and user files. Avoid caching private responses. | One artifact, static path mappings and Next version checks. Fewer production processes. Needs full route and export parity testing. |
| 6 | Loopback single user on a trusted device, or isolated demo profile for visitors. Restrict both listeners. Two ports still need exact local CORS unless unified later. | Pin one release, test installed dependencies, back up user storage. Launcher supervision and shutdown remain future work. |

### Static export experiment

**Node is required by the current standalone delivery configuration and the build toolchain. The tested pages can run without a production Node process after a deliberate export change.** This is a feasibility result. No migration was committed.

1. In a clean temporary copy, switched `output` from `standalone` to `export`. Next 16.5.0 failed at finalization with Cache Components enabled. Disabling `cacheComponents` and `partialPrefetching` produced all 16 build entries. See the [Next static export guide](https://nextjs.org/docs/app/guides/static-exports).
2. The current API base expression converts a single slash to an empty string and then falls back to localhost. The test copy used a nullish fallback with `NEXT_PUBLIC_API_URL=/`. This preserved a relative base for `/health` and `/api/v1`, including uploads and downloads. Plan for [build-time public variables](https://nextjs.org/docs/app/guides/environment-variables).
3. Serving trailing-slash folders directly lost route labels and produced 404s for some Next page payloads. Exporting without trailing slashes and explicitly mapping known routes to their HTML and matching page payload files restored navigation. Passing assets through the API limiter caused 429s during navigation. The final local ASGI experiment routed static assets separately in the same Uvicorn process, leaving the API limiter in place.
4. With no Next server, Chromium exercised all 12 named application routes including login, project creation, refresh with the saved value, correct header labels and a client-side link to Documents. **66 API requests were same-origin, with zero observed HTTP errors or uncaught page errors** in the final trial. The initial routing trials are excluded from those counts. No hosted transfer, full manuscript workflow, real cloud auth, model generation, stress, capture or all-format export parity was established on the static variant. Require those appropriate offline checks and version-specific path tests before switching.

**Impact on findings.** A genuine single origin with relative requests removes the cross-origin preflight and baked wrong-host failure paths. One release artifact removes independent frontend/backend rollout skew. These are parts of OPS-06. No complete audit ID is eliminated by co-location alone. Simpler connectivity can reduce UI-01, UI-09 and UI-10 failure paths. A single artifact may simplify OPS-07. Serving assets through the API can worsen SEC-04. Persistent local disk avoids the specific free-host reset in OPS-04 for that profile only. Co-location does not address ownership, invite trust, SSRF, unsafe rendering, resource limits, backups, concurrency, revisions, job recovery, citations, refinement, export fidelity or accounting.

**Recommendation.** Prefer option 6 for interviews on the existing computer. At ₹0 use synthetic work, prevalidated examples and offline tests. Until the launcher is built and verified, use the existing local startup steps. For public viewing limit the surface to a reviewed, static, noninteractive sample. If a disposable interactive preview is approved later, retain option 1 initially with recovery and containment gates. Consider option 5 after parity, memory, cold-start and routing checks. Avoid adding a live Node server to the free API container. None of the eligible public combinations establishes persistent, uninterrupted, confidential operation at this budget.

## Immediate containment for the existing public deployment

**Recommendation only. No production action taken.** Treat the existing shared workspace as potentially exposed. Exposure of any particular real record has not been established.

1. Stop sharing the URL and passcode. With owner approval, deny public API access at the service boundary, including the direct Render origin. Cover reads, file and export downloads, writes and new sessions. A frontend warning or passcode change alone leaves existing JWTs and direct routes available.
2. Preserve any recoverable evidence and records privately before a restart, suspension or redeploy that could erase ephemeral storage. Where possible restrict traffic without restarting first. If no independent access block is available, the owner must weigh immediate suspension against possible data loss. Quarantine historical rows, restrict access to the owner, review access records without logging credentials and assess any notification obligations.
3. With approval, invalidate old signing credentials and passcodes, disable live provider access and keep uploads, archive/repository ingestion, URL capture, rendering and untrusted exports inaccessible. A static sample must contain only reviewed synthetic data, no private metadata, embedded credentials or live API calls.
4. Reopening needs a separate decision. Require matched frontend and backend, verified hosted ownership, invite and proxy controls, safe evidence and rendering boundaries, bounded resources and an honest retention policy. Do not reuse the old shared workspace or promise persistence on Render Free.

## Remaining risks and proposed R2

The 44 open findings include unenforced or inconsistent membership, proxy trust, evidence ingestion, rendering, orphaned files, data loss on free hosting, uncontrolled job lifetimes, incomplete token accounting, document revision errors, academic integrity and export correctness. Temporary credentials are bearer secrets accessible to same-origin JavaScript. Local storage of session data does not protect a compromised browser. The shared passcode is unsuitable for confidential or individually accountable use. The signed-in response gate cannot cancel work already accepted by the server.

**Only after a separate instruction, begin G02 and G03 using the six R1 regressions as release gates.**

| Group | Findings | Proposed work and exit check |
| --- | --- | --- |
| G02 | SEC-02, SEC-04 | Bind invite consumption to membership atomically. Test confirmation, failed signup, concurrent last use, repeat claims and unapproved accounts. Resolve client identity from a declared proxy trust boundary, bound limiter memory and verify readable cross-origin 429s. |
| G03 | OPS-06, UI-09, UI-10 | Align deployment profiles, endpoint selection and readiness. Distinguish loading, empty, denied, unavailable and timed-out reads. Test a 60-second wake, offline recovery, reordered responses, 429, unavailable storage, denied origins and navigation away. Bound safe reads and polling, reconcile consequential writes without automatic replay. |

R2 has not started. Keep deployment migration, Windows launcher implementation, job supervision, retention cleanup and document or model changes in their assigned phases.
