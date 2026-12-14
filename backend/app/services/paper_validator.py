import re
from collections import Counter

from app.db.database import get_db
from app.schemas.models import (
    PaperDraftResponse,
    PaperValidationResponse,
    ValidationIssue,
)
from app.services.llm_service import LLMError, generate_text
from app.services.paper_generator import (
    build_shared_research_context,
    load_paper_context,
    summarize_section_deterministically,
)

QUANT_CLAIM_RE = re.compile(
    r"\b(?:outperforms|improves\s+by|achieves|reaches|yields|accuracy\s+of|precision\s+of|recall\s+of|f1\s+of)\s+[^.]{0,40}?\d+(?:\.\d+)?%?",
    re.IGNORECASE,
)
METRIC_NUM_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_-]{2,20})\s*(?:of|=|:)\s*(\d+(?:\.\d+)?%?)")
PREFIX_LEAK_RE = re.compile(r"\b(?:orm|schema|table|prisma):[A-Za-z0-9_]+")
METADATA_OVERCLAIM_RE = re.compile(
    r"(?:as\s+shown\s+in\s+(?:Table|Figure)\s+\d+|the\s+authors\s+prove|\"[^\"]{25,}\")\s*\[(\d+)\]",
    re.IGNORECASE,
)


async def validate_paper_manuscript(
    draft: PaperDraftResponse,
    user_id: str,
    llm_review: bool = False,
    provider: str | None = None,
    token_tracker: dict[str, int] | None = None,
) -> PaperValidationResponse:
    """Run deterministic manuscript-level quality & grounding checks (optional bounded LLM review)."""
    ctx = load_paper_context(draft.project_id, user_id)
    shared = build_shared_research_context(
        ctx=ctx,
        citation_style=draft.citation_style,
        research_questions=draft.research_questions,
        datasets=draft.datasets,
        experimental_methodology=draft.experimental_methodology,
        user_results=draft.user_results,
        keywords=draft.keywords,
    )

    issues: list[ValidationIssue] = []

    # 1. Missing objectives, methodology, or experimental evidence
    if not shared.research_questions.strip() and not shared.objectives.strip():
        issues.append(
            ValidationIssue(
                severity="warning",
                category="missing_objectives",
                message="Neither research questions nor project objectives are specified.",
                suggestion="Add at least one research question or objective in Project Details / Manuscript Configuration.",
            )
        )
    if not shared.experimental_methodology.strip():
        issues.append(
            ValidationIssue(
                severity="warning",
                category="missing_methodology",
                section_key="methodology",
                section_title="Methodology",
                message="Experimental methodology details are empty.",
                suggestion="Describe your evaluation protocol, baselines, and metrics.",
            )
        )
    if not shared.user_results_raw.strip():
        issues.append(
            ValidationIssue(
                severity="warning",
                category="missing_evidence",
                section_key="results",
                section_title="Results",
                message="No user-supplied experimental results are attached.",
                suggestion="Provide measured metrics or explicitly frame evaluation as proposed work.",
            )
        )

    # Check unapproved citations in library
    with get_db() as conn:
        unapproved_cnt = conn.execute(
            "SELECT COUNT(*) FROM paper_citations WHERE project_id = ? AND approved = 0",
            (draft.project_id,),
        ).fetchone()[0]
    if unapproved_cnt > 0:
        issues.append(
            ValidationIssue(
                severity="warning",
                category="unapproved_citations",
                message=f"{unapproved_cnt} saved citation(s) remain unapproved and are excluded from the bibliography.",
                suggestion="Review and approve relevant sources in Citations & Discovery.",
            )
        )

    included = [s for s in draft.sections if s.include_in_paper]
    max_cit = len(ctx.approved_citations)
    max_fig = len(ctx.screenshots)
    max_sec = len(included)
    used_cit_nums: set[int] = set()
    supplied_nums = {f"{v:g}" for v in shared.supplied_metrics.values()}
    metric_values_seen: dict[str, set[str]] = {}
    all_prose_chunks: list[str] = []

    err_cnt = 0
    unresolved_flags = 0
    for sec in included:
        if sec.section_key in {"title_keywords", "references", "ai_disclosure"}:
            continue
        text = sec.content_markdown or ""
        rev_hits = text.count("[REVIEW REQUIRED")
        if rev_hits > 0:
            unresolved_flags += rev_hits
            issues.append(
                ValidationIssue(
                    severity="warning",
                    category="unresolved_review_marker",
                    section_key=sec.section_key,
                    section_title=sec.title,
                    message=f"{rev_hits} unresolved [REVIEW REQUIRED] marker(s) in '{sec.title}'.",
                    suggestion="Supply the missing evidence or resolve the flagged marker before submission.",
                )
            )
        if not text.strip():
            issues.append(
                ValidationIssue(
                    severity="error",
                    category="empty_section",
                    section_key=sec.section_key,
                    section_title=sec.title,
                    message=f"Included section '{sec.title}' has no content (status: {sec.status}).",
                    suggestion="Generate or draft content for this section before final review.",
                )
            )
            continue

        all_prose_chunks.append(text)

        # 2. Duplicate section heading check
        first_line = text.splitlines()[0].strip().lstrip("#").strip().lower()
        if first_line == sec.title.strip().lower():
            issues.append(
                ValidationIssue(
                    severity="warning",
                    category="duplicate_heading",
                    section_key=sec.section_key,
                    section_title=sec.title,
                    message=f"Section '{sec.title}' repeats its own heading on the first line.",
                    suggestion="Remove the redundant leading heading from section markdown.",
                )
            )

        # 3. Internal prefix leakage (orm:, schema:, etc.)
        leaks = PREFIX_LEAK_RE.findall(text)
        if leaks:
            issues.append(
                ValidationIssue(
                    severity="warning",
                    category="internal_prefix_leak",
                    section_key=sec.section_key,
                    section_title=sec.title,
                    message=f"Internal code prefixes leaked into prose: {', '.join(leaks[:4])}.",
                    suggestion="Regenerate or edit to use natural terms (e.g., 'ORM model' or 'API schema').",
                )
            )

        # 4. Citation range check
        for m in re.finditer(r"\[(\d+)\]", text):
            num = int(m.group(1))
            if num < 1 or num > max_cit:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        category="invalid_citation",
                        section_key=sec.section_key,
                        section_title=sec.title,
                        message=f"Citation [{num}] does not exist in approved references (1..{max_cit}).",
                        suggestion="Replace with a valid approved citation marker or approve the missing source.",
                    )
                )
            else:
                used_cit_nums.add(num)

        # 5. Cross-section and figure reference checks
        for fm in re.finditer(r"\bFigure\s+(\d+)", text, re.IGNORECASE):
            fnum = int(fm.group(1))
            if fnum < 1 or fnum > max(1, max_fig):
                issues.append(
                    ValidationIssue(
                        severity="warning",
                        category="invalid_figure_ref",
                        section_key=sec.section_key,
                        section_title=sec.title,
                        message=f"References 'Figure {fnum}', but only {max_fig} selected screenshot(s) exist.",
                        suggestion="Attach the missing figure or correct the figure reference.",
                    )
                )
        for sm in re.finditer(r"\bSection\s+(\d+)", text, re.IGNORECASE):
            snum = int(sm.group(1))
            if snum < 1 or snum > max_sec:
                issues.append(
                    ValidationIssue(
                        severity="warning",
                        category="invalid_section_ref",
                        section_key=sec.section_key,
                        section_title=sec.title,
                        message=f"References 'Section {snum}', which is outside the {max_sec} included sections.",
                        suggestion="Update the cross-section reference.",
                    )
                )

        # 6. Heuristic: unsupported quantitative claims
        for qm in QUANT_CLAIM_RE.finditer(text):
            snippet = qm.group(0).strip()
            nums_in_snip = re.findall(r"\d+(?:\.\d+)?", snippet)
            has_cite_nearby = bool(re.search(r"\[\d+\]", text[qm.start() : qm.end() + 25]))
            matches_supplied = any(n in supplied_nums for n in nums_in_snip)
            if not has_cite_nearby and not matches_supplied:
                issues.append(
                    ValidationIssue(
                        severity="heuristic",
                        category="unsupported_quantitative_claim",
                        section_key=sec.section_key,
                        section_title=sec.title,
                        message=f"Potential unsupported quantitative claim (heuristic): \"{snippet[:90]}\"",
                        suggestion="Verify against user-supplied results or attach an approved citation.",
                    )
                )

        # 7. Heuristic: claims exceeding metadata-only access
        for om in METADATA_OVERCLAIM_RE.finditer(text):
            c_idx = int(om.group(1))
            if 1 <= c_idx <= max_cit and not ctx.approved_citations[c_idx - 1].get("has_full_text"):
                issues.append(
                    ValidationIssue(
                        severity="heuristic",
                        category="exceeds_metadata_evidence",
                        section_key=sec.section_key,
                        section_title=sec.title,
                        message=f"Potential overclaim (heuristic): cites [{c_idx}] with table/figure/quote phrasing, but only metadata/abstract is available.",
                        suggestion="Upload the full-text PDF for this citation or soften phrasing to reflect abstract scope.",
                    )
                )

        # 8. Heuristic: track metric values across sections for contradictions
        for mm in METRIC_NUM_RE.finditer(text):
            key = mm.group(1).lower()
            val = mm.group(2)
            metric_values_seen.setdefault(key, set()).add(val)

    # Unused approved citations
    unused = [i for i in range(1, max_cit + 1) if i not in used_cit_nums]
    if unused:
        issues.append(
            ValidationIssue(
                severity="warning",
                category="unused_citations",
                section_key="references",
                section_title="References",
                message=f"Approved citation(s) {unused} are not cited in any body section.",
                suggestion="Cite them where relevant or unapprove unused entries.",
            )
        )

    # Contradictory numerical values (heuristic)
    for mkey, vals in metric_values_seen.items():
        if len(vals) > 1:
            issues.append(
                ValidationIssue(
                    severity="heuristic",
                    category="contradictory_numbers",
                    message=f"Potential numerical inconsistency (heuristic) for '{mkey}': values {sorted(vals)} appear across sections.",
                    suggestion="Confirm whether these refer to different experiments or harmonize the numbers.",
                )
            )

    # Repetitive 5-word phrases across manuscript (heuristic)
    combined_words = re.findall(r"[a-z]{3,}", " ".join(all_prose_chunks).lower())
    ngrams = [" ".join(combined_words[i : i + 5]) for i in range(max(0, len(combined_words) - 4))]
    rep = [p for p, cnt in Counter(ngrams).most_common(3) if cnt >= 4]
    if rep:
        issues.append(
            ValidationIssue(
                severity="heuristic",
                category="repetitive_phrasing",
                message=f"Repetitive 5-word phrasing detected (heuristic): {', '.join(rep)}.",
                suggestion="Vary phrasing across sections for stronger academic readability.",
            )
        )

    err_cnt = sum(1 for i in issues if i.severity == "error")
    warn_cnt = sum(1 for i in issues if i.severity == "warning")
    heur_cnt = sum(1 for i in issues if i.severity == "heuristic")
    human_review_ready = (draft.status == "completed") and (err_cnt == 0)
    blocking_submission_cats = {
        "empty_section",
        "invalid_citation",
        "missing_objectives",
        "missing_methodology",
        "missing_evidence",
        "unresolved_review_marker",
        "unsupported_quantitative_claim",
    }
    submission_ready = human_review_ready and (unresolved_flags == 0) and not any(
        i.category in blocking_submission_cats for i in issues
    )

    llm_notes = ""
    if llm_review:
        summaries = [
            summarize_section_deterministically(s.title, s.content_markdown)
            for s in included
            if s.content_markdown.strip()
        ]
        if summaries:
            try:
                res = await generate_text(
                    system_prompt="You are an academic reviewer. Identify any logical gaps or contradictions in 3 concise bullet points.",
                    user_prompt="Section summaries:\n" + "\n".join(summaries[:8]),
                    provider=provider,
                    temperature=0.2,
                    max_tokens=300,
                )
                llm_notes = res.text
                if token_tracker is not None:
                    token_tracker["total_tokens"] = int(res.total_tokens or 0)
            except LLMError as exc:
                llm_notes = f"Optional LLM review unavailable: {exc}"

    return PaperValidationResponse(
        draft_id=draft.id,
        generation_status=draft.status,
        review_ready=human_review_ready,
        human_review_ready=human_review_ready,
        submission_ready=submission_ready,
        unresolved_review_flags=unresolved_flags,
        error_count=err_cnt,
        warning_count=warn_cnt,
        heuristic_count=heur_cnt,
        issues=issues,
        llm_consistency_notes=llm_notes,
    )
