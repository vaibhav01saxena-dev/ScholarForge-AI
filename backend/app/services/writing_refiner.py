import re
from collections import Counter

from app.schemas.models import QualityCheckResponse, RefineTextResponse
from app.services.llm_service import generate_text
from app.services.security import clean_untrusted_text

ACTION_INSTRUCTIONS: dict[str, str] = {
    "grammar": "Fix grammar, spelling, and punctuation errors while keeping the exact meaning and phrasing style.",
    "academic": "Rewrite in natural, formal academic prose without clichés or generic AI filler.",
    "concise": "Make the passage more concise and direct while retaining every technical fact, citation, and number.",
    "clarity": "Improve sentence flow, transitions, and readability while preserving all technical terms.",
    "precision": "Sharpen technical precision and terminology without inventing new claims, metrics, or citations.",
}

REFINE_SYSTEM_PROMPT = """You are an academic copy-editor refining a user-selected passage.
STRICT RULES:
1. Only edit the provided selected text. Return ONLY the revised text with no preamble or commentary.
2. Preserve all technical meaning, facts, citations (e.g., [1], (Author, 2023), [@key]), and numerical values verbatim.
3. Do NOT fabricate citations, results, or claims.
4. Never promise or report AI-detector scores or originality percentages."""

UNSUPPORTED_CLAIM_RE = re.compile(
    r"\b(state-of-the-art|sota|best-in-class|dramatically\s+outperforms|significantly\s+better|proves\s+that|always\s+achieves|100%\s+accurate)\b",
    re.IGNORECASE,
)
CITATION_OR_NUM_RE = re.compile(r"(\[\d+\]|\([A-Z][^)]*\d{4}\)|\d+(?:\.\d+)?%)")


async def refine_selected_text(
    *,
    selected_text: str,
    action: str,
    writing_sample: str = "",
    provider: str | None = None,
) -> RefineTextResponse:
    instruction = ACTION_INSTRUCTIONS.get(action, ACTION_INSTRUCTIONS["clarity"])
    user_prompt = (
        f"Editing task: {instruction}\n"
        + (
            f"Match the tone of this writing sample: {clean_untrusted_text(writing_sample, 400)}\n"
            if writing_sample.strip()
            else ""
        )
        + f"\n<selected_text>\n{selected_text}\n</selected_text>"
    )
    res = await generate_text(
        system_prompt=REFINE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        provider=provider,
        temperature=0.25,
        max_tokens=1200,
    )
    revised = res.text.strip()
    ok, invariant_warnings = verify_factual_invariants(selected_text, revised)
    return RefineTextResponse(
        original_text=selected_text,
        revised_text=revised,
        action=action,
        provider=res.provider,
        model=res.model,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
        safe_to_apply=ok,
        invariant_warnings=invariant_warnings,
    )


_NUMERIC_UNIT_RE = re.compile(
    r"(?<!\w)\d+(?:\.\d+)?%?(?:\s*(?:ms|s|sec|min|hr|kb|mb|gb|tb|hz|khz|mhz|ghz|fps|px|em|rem|pt|mm|cm|kg|g|mg|samples?|epochs?|layers?|params?|users?|rows?))?(?!\w)",
    re.IGNORECASE,
)
_EQUATION_RE = re.compile(
    r"\$\$.*?\$\$|\$[^$\n]+?\$|\\\(.*?\\\)|\\\[.*?\\\]", re.DOTALL
)
_CIT_TOKEN_RE = re.compile(
    r"\[(?:SRC:)?cit_[A-Za-z0-9_]+\]|\[\d+(?:\s*[-,]\s*\d+)*\]|\([A-Z][A-Za-z'-]+(?:\s+(?:&|and)\s+[A-Z][A-Za-z'-]+|\s+et\s+al\.)?,\s*(?:\d{4}|n\.d\.)\)"
)
_FIG_TABLE_RE = re.compile(r"\b(?:Figure|Fig\.|Table)\s+\d+(?:\.\d+)?", re.IGNORECASE)
_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|neither|nor|without|cannot|can't|won't|didn't|doesn't|isn't|aren't|wasn't|weren't|unable|fails|failed)\b",
    re.IGNORECASE,
)


def verify_factual_invariants(original: str, revised: str) -> tuple[bool, list[str]]:
    """Deterministically verify protected facts, numbers, equations, citations, refs, markers, and negation (AI-04)."""
    warnings: list[str] = []

    if revised.count("[REVIEW REQUIRED") != original.count("[REVIEW REQUIRED"):
        warnings.append("Review-required marker count changed during refinement.")

    orig_nums = [re.sub(r"\s+", "", m.lower()) for m in _NUMERIC_UNIT_RE.findall(original)]
    rev_nums = [re.sub(r"\s+", "", m.lower()) for m in _NUMERIC_UNIT_RE.findall(revised)]
    if orig_nums != rev_nums:
        warnings.append("Numeric values, percentages, or units changed or reordered during refinement.")

    orig_eq = [re.sub(r"\s+", " ", m.strip()) for m in _EQUATION_RE.findall(original)]
    rev_eq = [re.sub(r"\s+", " ", m.strip()) for m in _EQUATION_RE.findall(revised)]
    if orig_eq != rev_eq:
        warnings.append("Mathematical equations changed during refinement.")

    orig_cit = [re.sub(r"\s+", "", m) for m in _CIT_TOKEN_RE.findall(original)]
    rev_cit = [re.sub(r"\s+", "", m) for m in _CIT_TOKEN_RE.findall(revised)]
    if orig_cit != rev_cit:
        warnings.append("Citation markers changed or reordered during refinement.")

    orig_fig = sorted(re.sub(r"\s+", " ", m.lower()) for m in _FIG_TABLE_RE.findall(original))
    rev_fig = sorted(re.sub(r"\s+", " ", m.lower()) for m in _FIG_TABLE_RE.findall(revised))
    if orig_fig != rev_fig:
        warnings.append("Figure or table references changed during refinement.")

    orig_neg = len(_NEGATION_RE.findall(original))
    rev_neg = len(_NEGATION_RE.findall(revised))
    if orig_neg != rev_neg:
        warnings.append("Consequential negation count changed during refinement.")

    return (len(warnings) == 0), warnings


def analyze_text_quality(text: str) -> QualityCheckResponse:
    """Deterministically flag repetitive phrases, unsupported claims, and missing-evidence markers."""
    if not text.strip():
        return QualityCheckResponse()

    # 1. Missing evidence markers
    missing_evidence = [
        line.strip()[:140]
        for line in text.splitlines()
        if "[REVIEW REQUIRED" in line
    ][:10]

    # 2. Repetitive 4-word phrases
    words = re.findall(r"[a-z]{3,}", text.lower())
    ngrams = [" ".join(words[i : i + 4]) for i in range(max(0, len(words) - 3))]
    counts = Counter(ngrams)
    repetitive = [
        f'"{phrase}" (repeated {cnt}x)'
        for phrase, cnt in counts.most_common(10)
        if cnt >= 3
    ][:6]

    # 3. Unsupported claim heuristics (strong claim sentence lacking citation or numeric metric)
    unsupported: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if UNSUPPORTED_CLAIM_RE.search(sentence) and not CITATION_OR_NUM_RE.search(sentence):
            unsupported.append(sentence.strip()[:140])
            if len(unsupported) >= 6:
                break

    return QualityCheckResponse(
        repetitive_phrases=repetitive,
        unsupported_claims=unsupported,
        missing_evidence=missing_evidence,
    )


GENERIC_FILLER_RE = re.compile(
    r"\b(in today's rapidly evolving|plays a pivotal role|delve into|it is worth noting|"
    r"testament to|seamlessly integrates|comprehensive solution|cutting-edge|"
    r"harness the power of|ever-evolving landscape)\b",
    re.IGNORECASE,
)

AUTO_REFINE_SYSTEM_PROMPT = """You are a senior academic editor polishing an AI-generated section.
STRICT RULES:
1. Return ONLY the improved Markdown prose with no preamble or commentary.
2. Preserve EVERY technical fact, citation (e.g. [1], [1, 2]), figure reference (e.g. Figure 1), equation ($...$, $$...$$), numeric value, and [REVIEW REQUIRED ...] marker verbatim.
3. Remove generic AI filler clichés, repetitive sentence openings, and redundant phrasing.
4. Keep headings, lists, and tables intact without fabricating new claims, metrics, or citations."""


def needs_auto_refinement(text: str, writing_sample: str = "") -> tuple[bool, list[str]]:
    """Deterministically detect whether a generated section needs a polish pass."""
    stripped = (text or "").strip()
    if len(stripped) < 120:
        return False, []

    reasons: list[str] = []
    if GENERIC_FILLER_RE.search(stripped):
        reasons.append("generic_filler")

    qc = analyze_text_quality(stripped)
    if qc.repetitive_phrases:
        reasons.append("repetitive_phrases")
    if qc.unsupported_claims:
        reasons.append("unsupported_claim_phrasing")

    # Repeated consecutive sentence openings (3+ sentences starting with same 2 words)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", stripped) if len(s.strip()) > 12]
    openers = [" ".join(re.findall(r"[a-z]+", s.lower())[:2]) for s in sentences]
    opener_counts = Counter(o for o in openers if o)
    if any(cnt >= 3 for cnt in opener_counts.values()):
        reasons.append("repetitive_sentence_openings")

    if writing_sample.strip():
        reasons.append("style_sample_alignment")

    return bool(reasons), reasons


async def auto_refine_section_text(
    *,
    section_title: str,
    content_markdown: str,
    writing_sample: str = "",
    provider: str | None = None,
    reasons: list[str] | None = None,
) -> tuple[str, int, int]:
    """Selectively polish generated prose while preserving facts, citations, math, and markers."""
    reason_note = ", ".join(reasons or ["academic_polish"])
    user_prompt = (
        f"Section: {section_title}\n"
        f"Detected issues to fix: {reason_note}\n"
        + (
            f"Adapt tone to match this writing sample: {clean_untrusted_text(writing_sample, 400)}\n"
            if writing_sample.strip()
            else ""
        )
        + f"\n<section_markdown>\n{content_markdown}\n</section_markdown>"
    )
    res = await generate_text(
        system_prompt=AUTO_REFINE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        provider=provider,
        temperature=0.2,
        max_tokens=1600,
    )
    revised = res.text.strip()
    if not revised:
        return content_markdown, res.prompt_tokens, res.completion_tokens

    # Guard against accidental removal of [REVIEW REQUIRED] markers, truncation, or protected fact changes (AI-04)
    if len(revised) < len(content_markdown) * 0.6:
        return content_markdown, res.prompt_tokens, res.completion_tokens
    ok, _ = verify_factual_invariants(content_markdown, revised)
    if not ok:
        return content_markdown, res.prompt_tokens, res.completion_tokens

    return revised, res.prompt_tokens, res.completion_tokens
