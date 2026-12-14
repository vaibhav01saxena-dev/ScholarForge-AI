# ScholarForge AI · R3 untrusted files, capture boundaries and resource bounds

14 December 2026 · Windows · local verification only

**Decision.** Four G04/G05 findings (`SEC-06`, `DOC-05`, `OPS-01`, `OPS-02`) are **Verified** locally and `SEC-05` is **Mitigated** (hosted remote website capture disabled by default via `ALLOW_WEBSITE_CAPTURE=false`, with application-layer redirect/subresource/worker bounds enforced for controlled local capture). No changes were made to `main`, and no push, deployment, or live AI call was performed.

## Scope and outcome

| Disposition | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Original audit | 23 | 26 | 1 | 50 |
| Verified in R1 (G01) | 4 | 2 | 0 | 6 |
| Verified in R2 (G02 + G03) | 1 | 4 | 0 | 5 |
| Verified in R3 (G04 + G05) | 1 | 3 | 0 | 4 |
| Mitigated in R3 (`SEC-05`) | 1 | 0 | 0 | 1 |
| **Still open** | **17** | **16** | **1** | **34** |

## Finding evidence

### SEC-05
- **Status**: **Mitigated** (application boundaries verified; kernel/egress-firewall isolation on free Render containers without rootless sandbox remains an infrastructure boundary, so `allow_website_capture` defaults to `False`).
- **Root cause**: Python DNS precheck was separate from Chromium connections, `302` redirects bypassed `context.route`, service workers were allowed, and Chromium ran with `--no-sandbox`.
- **Changes**: `backend/app/core/config.py`, `backend/app/api/screenshots.py`, `backend/app/services/screenshot_agent.py`. Disabled capture by default (`403`), added `service_workers="block"`, `accept_downloads=False`, `websocket`/`eventsource`/`manifest` blocking, `route.fetch(max_redirects=0)` redirect-target origin & SSRF validation, attempt cap (`bounded_max * 2`), screenshot size cap, and guaranteed `try/finally` browser/context cleanup.
- **Evidence**: `test_sec05_hosted_profile_disables_capture`, `test_sec05_rejects_unsafe_url_destinations` (5 cases), and `test_sec05_blocks_private_subresources_redirects_and_service_workers` in `backend/tests/test_r3_reliability.py` (`disallowed_hits == []`).

### SEC-06
- **Status**: **Verified** locally.
- **Root cause**: Regex-only HTML filtering, JS enabled during PDF rendering, unguarded TeX math primitives, and unescaped BibTeX fields.
- **Changes**: `backend/app/services/export_engine.py`, `backend/app/services/research_citations.py`. Replaced regex filter with `_AllowlistHTMLSanitizer(HTMLParser)`, disabled JS and service workers in PDF/diagram Chromium contexts (`java_script_enabled=False`), stripped dangerous TeX primitives (`\write18`, `\input`, `\include`, `\openout`, etc.) inside math, and added `escape_bibtex` + `citation_key` sanitization.
- **Evidence**: `test_sec06_html_allowlist_and_bibtex_and_tex_sanitization` in `backend/tests/test_r3_reliability.py`.

### DOC-05
- **Status**: **Verified** locally.
- **Root cause**: Image upload accepted mismatched signature/extension pairs without pixel decoding or dimension bounds.
- **Changes**: `backend/app/services/screenshot_agent.py`, `backend/app/api/screenshots.py`, `backend/app/services/export_engine.py`. Added `validate_and_normalize_image_upload` (magic-to-extension check, bounded `fitz` / WebP pixel-dimension decoding up to `max_image_dimension` / `max_image_pixels`, canonical PNG normalization, and matching `.png`/`.webp` filenames in exports).
- **Evidence**: `test_doc05_rejects_mismatched_corrupt_and_oversized_images` in `backend/tests/test_r3_reliability.py`.

### OPS-01
- **Status**: **Verified** locally.
- **Root cause**: Preflight launched Chromium for diagrams, and heavy PDF/ZIP/export work ran unbounded on the async event loop.
- **Changes**: `backend/app/core/resources.py`, `backend/app/core/config.py`, `backend/app/api/exports.py`, `backend/app/api/references.py`, `backend/app/api/repositories.py`, `backend/app/api/screenshots.py`, `backend/app/services/export_engine.py`. Added `acquire_heavy_slot` (global `heavy_task_concurrency=1` + per-user `heavy_task_per_user=1`, `2s` wait -> `503 Retry-After: 5`, guaranteed `finally` release), `anyio.to_thread.run_sync` off-loop execution, `heavy_operation_timeout_seconds=60s` deadlines, `rasterize_diagrams=False` in preflight, and bounded `_DIAGRAM_CACHE` (`32` entries).
- **Dependency note for R5**: R3 `acquire_heavy_slot` bounds synchronous/subprocess heavy work (exports, PDF/ZIP parsing, captures), whereas R5 will add durable SQLite generation-job lifecycle and transactional token reservations (`G08`/`G09`).
- **Evidence**: `test_ops01_concurrent_heavy_slots_bounded_and_released_on_exception` and `test_ops01_preflight_skips_browser_and_measure_local_pdf_export` in `backend/tests/test_r3_reliability.py`.
- **Local measurement** (Windows, single-section synthetic PDF export): `43,391` bytes rendered in `1.58 s`, Python traced peak `2,308.6 KiB` (excludes external Chromium child process RSS; does not prove Render `512 MB` container headroom).

### OPS-02
- **Status**: **Verified** locally.
- **Root cause**: Uploads materialized full payloads before size rejection and consumed daily upload quota before validation.
- **Changes**: `backend/app/core/resources.py` (`read_upload_bounded` 64 KiB chunked streaming -> `413`), `backend/app/api/references.py`, `backend/app/api/screenshots.py`, `backend/app/api/repositories.py`, `backend/app/api/projects.py`, `backend/app/api/citations.py`. Moved quota consumption after validation and added capture storage checks with file rollback on quota failure.
- **Evidence**: `test_ops02_oversized_upload_does_not_consume_quota` in `backend/tests/test_r3_reliability.py`.

## Verification record

- **Backend (`pytest backend/tests`)**: **91 passed** in `31.48 s` (`79` R0–R2 + `12` R3).
- **Chromium (`test_auth_browser.py` + `test_r2_browser.py`)**: **20 passed** in `31.88 s`.
- **Frontend**: `tsc --noEmit --incremental false`, `npm run lint -- --no-cache`, and `npm run build` (`16/16` static routes) all exited `0`.
- **Total automated tests**: **111 passed** (`0` failed, `0` skipped).
