import hashlib
import json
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
    resolve_draft_citation_slots,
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
AUTHOR_YEAR_RE = re.compile(
    r"\(([A-Z][A-Za-z'-]+(?:\s+(?:&|and)\s+[A-Z][A-Za-z'-]+|\s+et\s+al\.)?),\s*(\d{4}|n\.d\.)\)"
)


def compute_paper_content_digest(draft: PaperDraftResponse, approved_citations: list[dict], project: dict | None = None) -> str:
    """Compute a deterministic digest binding validation to draft content, metadata, and approved sources (AI-01)."""
    proj = project or {}
    payload = {
        "draft_status": draft.status,
        "citation_style": draft.citation_style,
        "research_questions": draft.research_questions,
        "datasets": draft.datasets,
        "experimental_methodology": draft.experimental_methodology,
        "user_results": draft.user_results,
        "student_name": proj.get("student_name", ""),
        "university": proj.get("university", ""),
        "sections": [
            {
                "key": s.section_key,
                "include": bool(s.include_in_paper),
                "status": s.status,
                "md": s.content_markdown or "",
            }
            for s in draft.sections
        ],
        "citations": [
            {
                "id": c.get("id", ""),
                "has_full_text": bool(c.get("has_full_text")),
                "title": c.get("title", ""),
            }
            for c in approved_citations
        ],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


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

    # Check unapproved citations in library and authorship details (AI-01)
    if not (ctx.project.get("student_name") or "").strip() or not (ctx.project.get("university") or "").strip():
        issues.append(
            ValidationIssue(
                severity="warning",
                category="missing_authorship",
                section_key="title_keywords",
                section_title="Title & Keywords",
                message="Author name or institution/university is missing.",
                suggestion="Complete Student/Author Name and University in Project Details.",
            )
        )

    if len(ctx.approved_citations) == 0:
        issues.append(
            ValidationIssue(
                severity="error",
                category="missing_references",
                section_key="references",
                section_title="References",
                message="No approved academic references are attached to this paper.",
                suggestion="Search, verify, and approve at least one source in Citations & Discovery.",
            )
        )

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
    slot_to_entry, withdrawn_slots = resolve_draft_citation_slots(draft.id, ctx.approved_citations)
    id_to_slot = {
        entry["id"]: slot
        for slot, entry in slot_to_entry.items()
        if entry.get("resolution_status") == "approved"
    }
    max_cit = len(ctx.approved_citations)
    max_fig = len(ctx.screenshots)
    max_sec = len(included)
    used_cit_nums: set[int] = set()
    used_cit_ids: set[str] = set()
    approved_author_years: set[tuple[str, str]] = set()
    approved_bib_keys: dict[str, str] = {}
    for c in ctx.approved_citations:
        if c.get("citation_key"):
            approved_bib_keys[str(c["citation_key"]).strip()] = str(c.get("id") or "")
        authors = json.loads(c["authors_json"]) if isinstance(c.get("authors_json"), str) else c.get("authors", [])
        yr = str(c.get("year") or "n.d.")
        if authors:
            parts = authors[0].strip().split()
            for idx_p in range(len(parts)):
                approved_author_years.add((" ".join(parts[idx_p:]).lower(), yr))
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

        # 4. Citation range, grouped, canonical-ID, withdrawn & author-year checks (AI-01, AI-02)
        for m in re.finditer(r"\[(?:SRC:)?(cit_[A-Za-z0-9_]+)\]", text):
            cid = m.group(1)
            if cid not in id_to_slot:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        category="withdrawn_citation",
                        section_key=sec.section_key,
                        section_title=sec.title,
                        message=f"Citation [{cid}] refers to a removed or unapproved source.",
                        suggestion="Restore/approve the original source or update the claim.",
                    )
                )
            else:
                used_cit_ids.add(cid)
                used_cit_nums.add(id_to_slot[cid])

        for gm in re.finditer(r"\[(\d+(?:\s*[-,]\s*\d+)*)\]", text):
            raw_group = gm.group(1)
            expanded: list[int] = []
            bad_range = False
            for part in raw_group.split(","):
                part = part.strip()
                if "-" in part:
                    bounds = [b.strip() for b in part.split("-", 1)]
                    a, b = int(bounds[0]), int(bounds[1])
                    if a > b or (b - a) > 50:
                        bad_range = True
                    else:
                        expanded.extend(range(a, b + 1))
                else:
                    expanded.append(int(part))
            if bad_range:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        category="invalid_citation",
                        section_key=sec.section_key,
                        section_title=sec.title,
                        message=f"Malformed grouped citation range [{raw_group}].",
                        suggestion="Fix the citation range order.",
                    )
                )
                continue
            for num in expanded:
                entry = slot_to_entry.get(num)
                if entry and entry.get("resolution_status") == "withdrawn":
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            category="withdrawn_citation",
                            section_key=sec.section_key,
                            section_title=sec.title,
                            message=f"Citation [{num}] points to removed/unapproved source '{entry.get('title', 'Unknown')}'.",
                            suggestion="Re-approve the original source or remove/replace the claim.",
                        )
                    )
                elif entry and entry.get("resolution_status") == "approved":
                    used_cit_nums.add(num)
                    used_cit_ids.add(str(entry.get("id", "")))
                elif num < 1 or num > max_cit:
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

        if draft.citation_style == "apa":
            for am in AUTHOR_YEAR_RE.finditer(text):
                raw_auth = am.group(1).strip()
                norm_auth = re.sub(r"\s+(?:et\s+al\.|(?:&|and)\s+.*)$", "", raw_auth, flags=re.IGNORECASE).strip().lower()
                yr_tok = am.group(2)
                if (norm_auth, yr_tok) not in approved_author_years:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            category="invalid_citation",
                            section_key=sec.section_key,
                            section_title=sec.title,
                            message=f"Author-year citation '({am.group(1)}, {yr_tok})' does not match any approved reference.",
                            suggestion="Ensure the cited author and year match an approved source.",
                        )
                    )
                else:
                    for slot, entry in slot_to_entry.items():
                        e_auths = json.loads(entry["authors_json"]) if isinstance(entry.get("authors_json"), str) else entry.get("authors", [])
                        e_yr = str(entry.get("year") or "n.d.")
                        if e_auths and e_yr == yr_tok:
                            e_parts = e_auths[0].strip().split()
                            if any(" ".join(e_parts[idx_p:]).lower() == norm_auth for idx_p in range(len(e_parts))):
                                used_cit_nums.add(slot)
                                used_cit_ids.add(str(entry.get("id", "")))

        if draft.citation_style == "bibtex":
            for bm in re.finditer(r"\[@([A-Za-z0-9_:-]+)\]", text):
                bkey = bm.group(1)
                if bkey not in approved_bib_keys:
                    issues.append(
                        ValidationIssue(
                            severity="error",
                            category="invalid_citation",
                            section_key=sec.section_key,
                            section_title=sec.title,
                            message=f"BibTeX citation [@{bkey}] does not match any approved citation key.",
                            suggestion="Use a valid citation key from your approved bibliography.",
                        )
                    )
                else:
                    used_cit_ids.add(approved_bib_keys[bkey])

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
            entry = slot_to_entry.get(c_idx)
            if entry and not entry.get("has_full_text"):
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
    unused = [
        slot
        for slot, entry in slot_to_entry.items()
        if entry.get("resolution_status") == "approved"
        and slot not in used_cit_nums
        and entry.get("id") not in used_cit_ids
    ]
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
    generation_completed = draft.status == "completed"
    structural_validation_passed = err_cnt == 0
    human_review_ready = generation_completed and structural_validation_passed
    blocking_submission_cats = {
        "empty_section",
        "invalid_citation",
        "withdrawn_citation",
        "missing_references",
        "missing_authorship",
        "missing_objectives",
        "missing_methodology",
        "missing_evidence",
        "unresolved_review_marker",
        "unsupported_quantitative_claim",
    }
    evidence_requires_review = (unresolved_flags > 0) or any(
        i.category in blocking_submission_cats for i in issues
    )
    submission_ready = human_review_ready and not evidence_requires_review
    content_digest = compute_paper_content_digest(draft, ctx.approved_citations, ctx.project)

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

    resp = PaperValidationResponse(
        draft_id=draft.id,
        generation_status=draft.status,
        review_ready=human_review_ready,
        human_review_ready=human_review_ready,
        submission_ready=submission_ready,
        generation_completed=generation_completed,
        structural_validation_passed=structural_validation_passed,
        evidence_requires_review=evidence_requires_review,
        author_review_required=True,
        content_digest=content_digest,
        is_stale=False,
        unresolved_review_flags=unresolved_flags,
        error_count=err_cnt,
        warning_count=warn_cnt,
        heuristic_count=heur_cnt,
        issues=issues,
        llm_consistency_notes=llm_notes,
    )
    with get_db() as conn:
        conn.execute(
            "UPDATE paper_drafts SET last_validated_digest = ?, last_validated_json = ? WHERE id = ?",
            (content_digest, resp.model_dump_json(), draft.id),
        )
    return resp
