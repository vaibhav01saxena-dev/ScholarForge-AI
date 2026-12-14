# ScholarForge AI · R6 academic integrity, citation stability, evidence grounding and discovery reliability

14 December 2026 · Windows · local verification only

**Decision.** All eight G10 and G11 findings (`AI-01`, `AI-02`, `AI-03`, `AI-04`, `AI-05`, `AI-06`, `AI-07`, `AI-09`) are **Verified** locally on `codex/reliability-repair`. All R1–R5 verifications remain intact. No changes were made to `main`, and no push, deployment, or live AI call was performed.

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
| Verified in R6 (G10 + G11) | 4 | 4 | 0 | 8 |
| **Still open** | **4** | **4** | **0** | **8** |

## Finding evidence

### AI-01
- **Root cause**: Paper validation did not enforce approved references or authorship, missed grouped/author-year citation validation, and did not bind results to a content digest.
- **Implementation**: Added `compute_paper_content_digest`, missing-reference/authorship checks, grouped (`[1, 2]`, `[1-3]`) and APA author-year checks, persisted `last_validated_digest` on `paper_drafts`, distinguished `generation_completed`, `structural_validation_passed`, `evidence_requires_review`, and `author_review_required`, and exposed `validation_stale` in `export_engine.py` (`paper_validator.py`, `models.py`, `database.py`).
- **Regression evidence**: `test_ai01_validation_readiness_stale_and_grouped_author_year` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Automated structural validation does not verify factual truth or peer-review acceptance.
- **Status**: Verified.

### AI-02
- **Root cause**: Citation indices `[N]` were resolved purely by live `ORDER BY created_at ASC` query position, so removing or unapproving source `#1` silently reassigned `[2]` to `#1`.
- **Implementation**: Added `citation_snapshot_json` on `paper_drafts`, `snapshot_draft_citations`, and `resolve_draft_citation_slots` (`paper_generator.py`), copied snapshots on duplication (`documents.py`), flagged removed/unapproved sources as `withdrawn_citation` in `paper_validator.py`, and emitted `[UNRESOLVED:...]` + `withdrawn_citations` warnings in `export_engine.py`.
- **Regression evidence**: `test_ai02_stable_citation_identity_on_removal_and_duplication` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Unifies citation identity across validation and export; Studio/preview-export parity alignment remains in R7 (`DOC-02`, `DOC-03`).
- **Status**: Verified.

### AI-03
- **Root cause**: Uploading any PDF set `has_full_text = 1` regardless of extracted text length, truncated >15 citations silently, and `ai_disclosure` claimed human verification without sign-off.
- **Implementation**: Classified `scanned_or_empty` (<30 extracted chars) with `has_full_text = 0`, `partial_text_extracted` (>15 pages), and `full_text_extracted` (`citations.py`); added provenance labels (`_provenance_label`) and >15 source limitation notice (`paper_generator.py`); replaced false verification claim with `[AUTHOR VERIFICATION REQUIRED: ...]` in `ai_disclosure`.
- **Regression evidence**: `test_ai03_scanned_pdf_not_full_text_and_neutral_disclosure` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Scanned PDFs require external OCR before full-text extraction.
- **Status**: Verified.

### AI-04
- **Root cause**: Refinement only checked `[REVIEW REQUIRED` count and total length, allowing numeric, unit, equation, citation, figure/table, or negation changes.
- **Implementation**: Added deterministic `verify_factual_invariants` in `writing_refiner.py` checking numbers/units/percentages, `$...$`/`$$...$$` equations, citation tokens, figure/table references, `[REVIEW REQUIRED` markers, and negation counts; rejected unsafe `auto_refine_section_text` replacements and surfaced `safe_to_apply` / `invariant_warnings` on `RefineTextResponse`.
- **Regression evidence**: `test_ai04_refinement_preserves_numbers_equations_citations_and_negation` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Deterministic invariant checks cannot guarantee full semantic equivalence across arbitrary paraphrases.
- **Status**: Verified.

### AI-05
- **Root cause**: `build_grounded_mermaid` emitted a fixed `Client -> API -> Store` web topology regardless of project evidence.
- **Implementation**: Grounded `build_grounded_mermaid` (`report_generator.py`) in `dependencies`, `endpoints`, `models`, `architecture_summary`, and `tech_stack` so `CLI`, `Client`, `API`/`Core`, `Worker`, and `Store` nodes/edges appear only when backed by evidence.
- **Regression evidence**: `test_ai05_grounded_mermaid_for_cli_static_and_fullstack` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Complex multi-service topologies rely on keyword/endpoint evidence extracted by `repo_analyzer.py`.
- **Status**: Verified.

### AI-06
- **Root cause**: Supporting-document extraction only read `.txt`/`.md` in `load_project_context` and was omitted from `load_paper_context`.
- **Implementation**: Added `extract_supporting_doc_excerpt` and `load_supporting_doc_excerpts` (`report_generator.py`) with bounded extraction for `.txt`/`.md`, `.pdf` (5 pages, scanned detection), `.docx`, and explicit limitation labels for images/unsupported formats; wired into both `load_project_context` and `load_paper_context`.
- **Regression evidence**: `test_ai06_supporting_doc_extraction_across_formats` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Attached images in supporting docs are not OCR/vision-processed unless added as screenshots.
- **Status**: Verified.

### AI-07
- **Root cause**: Single-section paper regeneration omitted `shared_ctx` and `prior_summaries` used in full generation.
- **Implementation**: Passed `shared_ctx` and deterministic sibling `prior_summaries` inside `<untrusted_context>` in `regenerate_paper_section` (`papers.py`) and added `prior_summaries` support to `report_generator.py`.
- **Regression evidence**: `test_ai07_context_consistency_across_regeneration_and_prompt_isolation` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Prompt-level `<untrusted_context>` delimiters reduce but do not mathematically eliminate prompt injection; live LLM prose quality requires a future authorized live evaluation.
- **Status**: Verified.

### AI-09
- **Root cause**: Partial OpenAlex/Crossref outages were cached permanently in `research_search_cache` without TTL or size bounds, and DOI errors lacked classification/retry.
- **Implementation**: Added `SEARCH_CACHE_TTL_SECONDS = 900`, `MAX_SEARCH_CACHE_ENTRIES = 100`, `refresh` bypass, skipped caching whenever `errors` is non-empty, added `X-ScholarForge-Partial-Results` / `X-ScholarForge-Provider-Warnings` headers (`citations.py`), bounded `_get_with_retry`, and `normalize_doi` (`research_citations.py`).
- **Regression evidence**: `test_ai09_partial_outage_not_cached_and_cache_ttl_recovery` in `backend/tests/test_r6_reliability.py`.
- **Remaining limitations**: Live Crossref/OpenAlex network behavior under real outages was not exercised offline.
- **Status**: Verified.

## Verification record

- **Backend (`pytest tests -q`)**: **109 passed** in `38.47 s` (`101` R0–R5 + `8` R6).
- **Chromium (`pytest browser -q`)**: **26 passed** in `38.54 s` (`15` R1 + `5` R2 + `6` R4).
- **Frontend**: `npx tsc --noEmit`, `npx eslint --no-cache src`, and `npx next build` (`16/16` static routes) exited `0`.
- **Total automated tests**: **135 passed** (`0` failed, `0` skipped).
- **Remaining live AI verification**: Controlled live-provider quality scoring of generated manuscripts and refinement outputs remains pending an authorized live-credit test pass.
