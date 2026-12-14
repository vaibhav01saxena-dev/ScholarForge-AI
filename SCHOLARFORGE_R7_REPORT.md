# ScholarForge AI · R7 document representation, preview parity and export fidelity

14 December 2026 · Windows · local verification only

**Decision.** All five G12 findings (`DOC-01`, `DOC-02`, `DOC-03`, `DOC-04`, `DOC-06`) are **Verified** locally on `codex/reliability-repair` (with TeX compilation noted as unverified because no local TeX compiler is installed). All R1–R6 verifications remain intact. No changes were made to `main`, and no push, deployment, or live AI call was performed.

## Scope and outcome

| Disposition | High | Medium | Low | Total |
| --- | ---: | ---: | ---: | ---: |
| Original audit | 23 | 26 | 1 | 50 |
| Verified in R1–R6 | 21 | 19 | 1 | 41 |
| Mitigated in R3 (`SEC-05`) | 1 | 0 | 0 | 1 |
| Verified in R7 (G12) | 1 | 4 | 0 | 5 |
| **Still open (R8)** | **1** | **2** | **0** | **3** |

## Finding evidence

### DOC-01
- **Root cause**: `build_latex_zip_bytes` skipped every `references` section even when no structured `references.bib` entries existed, left inline `[1]` markers literal, omitted a draft banner, and always emitted `\bibliographystyle{IEEEtran}`.
- **Implementation**: Preserved manual `references` sections when `bibtex_entries` is empty, converted `[1]` / `[1, 2]` into `\cite{key1,key2}` linked to `references.bib`, added `\textbf{DRAFT ...}` banner, emitted explicit `[asset unavailable]` notices when `png_bytes` is empty, and mapped venue bibliography styles (`IEEEtran`, `ACM-Reference-Format`, `apalike`, `splncs04`) (`export_engine.py`).
- **Regression evidence**: `test_doc01_latex_preserves_manual_refs_and_structured_citations` in `backend/tests/test_r7_reliability.py`.
- **Remaining limitations**: Live TeX compilation (`pdflatex`/`xelatex`) is unverified locally because no TeX distribution is installed.
- **Status**: Verified (source-level).

### DOC-02
- **Root cause**: Studio (`studio/page.tsx`) rendered all chapters/sections (including excluded ones) without data tables, diagram notices, or screenshot captions, and research paper exports omitted selected project screenshots.
- **Implementation**: Filtered Studio sections strictly by `include_in_report` / `include_in_paper`, rendered `data_table_markdown`, diagram placeholders, and screenshot captions in full preview with an explicit draft-approximation note (`studio/page.tsx`), and attached selected project screenshots into research paper `ExportBundle` (`export_engine.py`).
- **Regression evidence**: `test_doc02_doc03_doc04_preflight_screenshots_and_single_toc` in `backend/tests/test_r7_reliability.py`.
- **Remaining limitations**: Studio preview remains an HTML/Markdown draft preview rather than pixel-identical PDF pagination.
- **Status**: Verified.

### DOC-03
- **Root cause**: Export preflight set `structural_validation_passed` to `True` on fresh empty outlines, and LaTeX lacked a draft banner.
- **Implementation**: Added `structurally_complete`, `completed_sections`, `total_included_sections`, and `draft_status` to `ExportPreflightResponse` (`models.py`, `export_engine.py`), updated `export-step-panel.tsx` to display section counts and `Draft Only` vs `Structurally Complete` + `Validation Stale`, and added the LaTeX draft banner.
- **Regression evidence**: `test_doc02_doc03_doc04_preflight_screenshots_and_single_toc` in `backend/tests/test_r7_reliability.py`.
- **Remaining limitations**: None for preflight/draft status separation.
- **Status**: Verified.

### DOC-04
- **Root cause**: Project Report outlines included `title_page` and `table_of_contents` sections while PDF/DOCX/LaTeX renderers also generated their own title header and TOC.
- **Implementation**: Designated the export renderer as the single owner of cover header and TOC by omitting `title_page` and `table_of_contents` from numbered body sections in `build_export_bundle` (`export_engine.py`) and Studio full preview (`studio/page.tsx`).
- **Regression evidence**: `test_doc02_doc03_doc04_preflight_screenshots_and_single_toc` (verified `full_pdf_text.count("Table of Contents") == 1`) in `backend/tests/test_r7_reliability.py`.
- **Remaining limitations**: Word `TOC` field dynamic page population requires opening in Microsoft Word (`w:updateFields=true`).
- **Status**: Verified.

### DOC-06
- **Root cause**: Non-IEEE presets (`acm`, `apa`, `lncs`) shared generic single-column article/IEEEtran defaults without explicit fidelity disclosure.
- **Implementation**: Added explicit preset approximation disclosures in `unsupported_notes` and mapped per-venue LaTeX `\bibliographystyle` + `natbib` support (`export_engine.py`).
- **Regression evidence**: `test_doc06_venue_presets_disclose_approximations_and_bib_styles` in `backend/tests/test_r7_reliability.py`.
- **Remaining limitations**: Exact publisher-class compliance (`acmart`, `llncs`, `apa7`) requires compiling with the publisher's `.cls` file.
- **Status**: Verified.

## Verification record

- **Backend (`pytest tests -q`)**: **112 passed** in `47.10 s` (`109` R0–R6 + `3` R7).
- **Chromium (`pytest browser -q`)**: **26 passed** in `42.93 s` (`15` R1 + `5` R2 + `6` R4).
- **Frontend**: `npx tsc --noEmit`, `npx eslint --no-cache src`, and `npx next build` (`16/16` static routes) exited `0`.
- **Total automated tests**: **138 passed** (`0` failed, `0` skipped).
