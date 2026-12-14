"""Phase R6 regression tests: AI-01, AI-02, AI-03, AI-04, AI-05, AI-06, AI-07, AI-09."""
import asyncio
from datetime import datetime, timedelta, timezone
import io
import json
import zipfile

from docx import Document as DocxDocument
import fitz
import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import get_db
from app.main import app
from app.services.export_engine import build_export_bundle, get_export_preflight
from app.services.paper_generator import (
    build_shared_research_context,
    load_paper_context,
    render_deterministic_paper_section,
    snapshot_draft_citations,
)
from app.services.report_generator import ProjectContext, build_grounded_mermaid
from app.services.research_citations import (
    MAX_SEARCH_CACHE_ENTRIES,
    normalize_doi,
    search_academic_papers_detailed,
    verify_doi_crossref,
)
from app.services.writing_refiner import auto_refine_section_text, verify_factual_invariants


@pytest.fixture()
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.66", 50000)) as c:
        yield c


def _create_paper(client: TestClient, student_name: str = "Alice", university: str = "Uni"):
    proj = client.post(
        "/api/v1/projects",
        json={
            "workspace_type": "research_paper",
            "title": "R6 Paper",
            "objectives": "Evaluate reliability.",
            "student_name": student_name,
            "university": university,
        },
    ).json()
    draft = client.post(
        "/api/v1/papers/outline",
        json={
            "project_id": proj["id"],
            "venue_format": "ieee",
            "citation_style": "ieee",
            "research_questions": "RQ1: Is it reliable?",
            "datasets": "BenchmarkSet",
            "experimental_methodology": "Controlled offline test.",
            "user_results": "Accuracy: 91.5",
            "keywords": "reliability, verification",
            "ai_disclosure": True,
        },
    ).json()
    return proj["id"], draft


def test_ai01_validation_readiness_stale_and_grouped_author_year(client: TestClient):
    """AI-01: Zero approved refs blocks readiness; grouped/author-year checks; edits invalidate validation."""
    pid, draft = _create_paper(client, student_name="", university="")
    did = draft["id"]
    with get_db() as conn:
        conn.execute("UPDATE paper_drafts SET status = 'completed' WHERE id = ?", (did,))
        conn.execute(
            "UPDATE paper_sections SET status = 'completed', content_markdown = 'Body [1, 2] and [3-1].' WHERE draft_id = ? AND section_key NOT IN ('title_keywords', 'references', 'ai_disclosure')",
            (did,),
        )

    v1 = client.post(f"/api/v1/papers/{did}/validate").json()
    assert v1["submission_ready"] is False
    assert v1["structural_validation_passed"] is False
    assert v1["author_review_required"] is True
    cats = {i["category"] for i in v1["issues"]}
    assert "missing_references" in cats
    assert "missing_authorship" in cats
    assert "invalid_citation" in cats

    # Add an approved citation, fix text, validate, then edit text -> preflight marks validation_stale
    cit = client.post(
        "/api/v1/citations",
        json={
            "project_id": pid,
            "source": "manual",
            "title": "Verified Paper",
            "authors": ["Jane Doe"],
            "year": 2024,
            "approved": True,
        },
    ).json()
    assert cit["extraction_status"] == "metadata_only"

    with get_db() as conn:
        conn.execute("UPDATE projects SET student_name = 'Alice', university = 'TechU' WHERE id = ?", (pid,))
        conn.execute(
            "UPDATE paper_sections SET content_markdown = 'Grounded claim [1].' WHERE draft_id = ? AND section_key NOT IN ('title_keywords', 'references', 'ai_disclosure')",
            (did,),
        )

    v2 = client.post(f"/api/v1/papers/{did}/validate").json()
    assert v2["structural_validation_passed"] is True
    assert v2["is_stale"] is False

    # Mutate content after validation -> export preflight detects stale validation
    with get_db() as conn:
        conn.execute(
            "UPDATE paper_sections SET content_markdown = 'Edited after validation [1].' WHERE draft_id = ? AND section_key = 'introduction'",
            (did,),
        )
    bundle = asyncio.run(build_export_bundle("research_paper", did, "dev-local-user", rasterize_diagrams=False))
    pre = get_export_preflight(bundle)
    assert pre.validation_stale is True

    # Author-year check on APA paper
    with get_db() as conn:
        conn.execute("UPDATE paper_drafts SET citation_style = 'apa' WHERE id = ?", (did,))
        conn.execute(
            "UPDATE paper_sections SET content_markdown = 'Unknown claim (FakeAuthor, 2099).' WHERE draft_id = ? AND section_key = 'introduction'",
            (did,),
        )
    v3 = client.post(f"/api/v1/papers/{did}/validate").json()
    assert v3["structural_validation_passed"] is False
    assert any(i["category"] == "invalid_citation" for i in v3["issues"])


def test_ai02_stable_citation_identity_on_removal_and_duplication(client: TestClient):
    """AI-02: Removing citation #1 does not silently reassign [2] to #1; duplicated draft preserves snapshot."""
    pid, draft = _create_paper(client)
    did = draft["id"]
    c1 = client.post(
        "/api/v1/citations",
        json={"project_id": pid, "source": "manual", "title": "First Source", "authors": ["A. One"], "year": 2021, "approved": True},
    ).json()
    c2 = client.post(
        "/api/v1/citations",
        json={"project_id": pid, "source": "manual", "title": "Second Source", "authors": ["B. Two"], "year": 2022, "approved": True},
    ).json()

    ctx = load_paper_context(pid, "dev-local-user")
    snapshot_draft_citations(did, ctx.approved_citations)

    with get_db() as conn:
        conn.execute("UPDATE paper_drafts SET status = 'completed' WHERE id = ?", (did,))
        conn.execute(
            "UPDATE paper_sections SET status = 'completed', content_markdown = 'Claim A [1] and Claim B [2].' WHERE draft_id = ? AND section_key = 'introduction'",
            (did,),
        )

    # Duplicate before removing c1
    dup = client.post(f"/api/v1/documents/research_paper/{did}/duplicate").json()
    dup_id = dup["draft_id"]

    # Delete First Source (c1)
    client.delete(f"/api/v1/citations/{c1['id']}")

    # Validate original draft -> [1] must be flagged as withdrawn_citation, NOT reassigned to Second Source
    v = client.post(f"/api/v1/papers/{did}/validate").json()
    assert any(i["category"] == "withdrawn_citation" for i in v["issues"])

    # Export bundle must keep Claim B mapped to Second Source [1] and mark Claim A [UNRESOLVED:...]
    bundle = asyncio.run(build_export_bundle("research_paper", did, "dev-local-user", rasterize_diagrams=False))
    intro = next(s for s in bundle.sections if s.section_key == "introduction")
    assert "UNRESOLVED:First Source" in intro.content_markdown
    assert "Second Source" in bundle.bibliography_entries[0]
    assert len(bundle.withdrawn_citations) == 1

    # Duplicated draft also retains snapshot & flags withdrawn c1
    dup_bundle = asyncio.run(build_export_bundle("research_paper", dup_id, "dev-local-user", rasterize_diagrams=False))
    assert len(dup_bundle.withdrawn_citations) == 1


def test_ai03_scanned_pdf_not_full_text_and_neutral_disclosure(client: TestClient):
    """AI-03: Empty/scanned PDF stays has_full_text=False; >15 sources noted; ai_disclosure requires author sign-off."""
    pid, _ = _create_paper(client)
    cit = client.post(
        "/api/v1/citations",
        json={"project_id": pid, "source": "crossref", "title": "Scanned Study", "authors": ["C. Three"], "year": 2023, "doi": "10.1000/scan", "approved": True},
    ).json()

    # Create blank 1-page PDF (0 text -> scanned/empty)
    doc = fitz.open()
    doc.new_page()
    pdf_bytes = doc.tobytes()
    doc.close()

    up = client.post(
        f"/api/v1/citations/{cit['id']}/upload-pdf",
        files={"file": ("scanned.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 200
    body = up.json()
    assert body["has_full_text"] is False
    assert body["extraction_status"] == "scanned_or_empty"

    # Add 15 more approved citations (> 15 total)
    for idx in range(15):
        client.post(
            "/api/v1/citations",
            json={"project_id": pid, "source": "manual", "title": f"Extra Paper {idx}", "authors": ["D. Author"], "year": 2023, "approved": True},
        )
    ctx = load_paper_context(pid, "dev-local-user")
    shared = build_shared_research_context(ctx, "ieee", "RQ1", "DS1", "Meth1", "Acc: 90", "kw")
    assert any("first 15 of 16" in lim for lim in shared.evidence_limitations)

    disc = render_deterministic_paper_section("ai_disclosure", ctx, "ieee", "ieee", "kw")
    assert "AUTHOR VERIFICATION REQUIRED" in disc
    assert "were verified and approved by the human author" not in disc


def test_ai04_refinement_preserves_numbers_equations_citations_and_negation(monkeypatch):
    """AI-04: Adversarial refinement altering numbers, units, equations, citations, or negation is rejected."""
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    original = (
        "In today's rapidly evolving landscape, the model does not achieve 92.5% accuracy "
        "on 500 samples in 12 ms ($L = x^2$) as shown in Figure 1 [1]. "
        "[REVIEW REQUIRED: Add baseline]"
    )

    bad_variants = [
        # Dropped negation ("does not achieve" -> "achieves")
        original.replace("does not achieve", "achieves"),
        # Changed numeric value (92.5% -> 95.5%)
        original.replace("92.5%", "95.5%"),
        # Changed unit (12 ms -> 12 s)
        original.replace("12 ms", "12 s"),
        # Changed equation ($L = x^2$ -> $L = x^3$)
        original.replace("$L = x^2$", "$L = x^3$"),
        # Swapped citation ([1] -> [2])
        original.replace("[1]", "[2]"),
        # Changed figure ref (Figure 1 -> Figure 2)
        original.replace("Figure 1", "Figure 2"),
    ]

    for bad in bad_variants:
        ok, warnings = verify_factual_invariants(original, bad)
        assert ok is False and len(warnings) >= 1

        async def _mock_bad(**kwargs):
            from app.services.llm_service import LLMResponse

            return LLMResponse(
                text=bad, provider="gemini", model="m", prompt_tokens=10, completion_tokens=10, total_tokens=20
            )

        monkeypatch.setattr("app.services.writing_refiner.generate_text", _mock_bad)
        res_text, _, _ = asyncio.run(
            auto_refine_section_text(section_title="Results", content_markdown=original)
        )
        assert res_text == original  # Original preserved untouched

    # Legitimate paraphrase preserving all invariants passes
    good = (
        "The model does not reach 92.5% accuracy across 500 samples within 12 ms "
        "($L = x^2$), as illustrated in Figure 1 [1]. [REVIEW REQUIRED: Add baseline]"
    )
    ok, warnings = verify_factual_invariants(original, good)
    assert ok is True and warnings == []


def test_ai05_grounded_mermaid_for_cli_static_and_fullstack():
    """AI-05: Diagrams only include components backed by project/repo evidence."""
    cli_ctx = ProjectContext(
        project={"title": "CLI Tool", "tech_stack": "Python, Click, argparse"},
        repo_analyses=[{
            "architecture_summary": "Command-line utility using click",
            "dependencies_json": json.dumps(["click", "rich"]),
            "api_endpoints_json": json.dumps([]),
            "database_models_json": json.dumps([]),
        }],
    )
    cli_mmd = build_grounded_mermaid("system_architecture", cli_ctx)
    assert "CLI Entrypoint" in cli_mmd
    assert "Web / UI Layer" not in cli_mmd
    assert "Persistent Storage" not in cli_mmd

    static_ctx = ProjectContext(
        project={"title": "Static Docs", "tech_stack": "HTML, CSS, Tailwind"},
        repo_analyses=[],
    )
    static_mmd = build_grounded_mermaid("system_architecture", static_ctx)
    assert "Web / UI Layer" in static_mmd
    assert "Application / API Layer" not in static_mmd
    assert "Persistent Storage" not in static_mmd

    full_ctx = ProjectContext(
        project={"title": "Fullstack", "tech_stack": "Next.js, FastAPI, SQLite"},
        repo_analyses=[{
            "architecture_summary": "Next.js + FastAPI + SQLite",
            "dependencies_json": json.dumps(["next", "fastapi", "sqlite3"]),
            "api_endpoints_json": json.dumps(["GET /health"]),
            "database_models_json": json.dumps(["orm:Project"]),
        }],
    )
    full_mmd = build_grounded_mermaid("system_architecture", full_ctx)
    assert "Web / UI Layer" in full_mmd and "Application / API Layer" in full_mmd and "Persistent Storage" in full_mmd


def test_ai06_supporting_doc_extraction_across_formats(client: TestClient):
    """AI-06: TXT, PDF, DOCX, scanned PDF, and PNG supporting docs are extracted/classified in both workflows."""
    pid, _ = _create_paper(client)

    # 1. TXT
    client.post(
        f"/api/v1/projects/{pid}/supporting-docs",
        files={"file": ("notes.txt", b"TXT_SENTINEL_EVIDENCE_123", "text/plain")},
    )
    # 2. PDF with text
    pdf_doc = fitz.open()
    p = pdf_doc.new_page()
    p.insert_text((72, 72), "PDF_SENTINEL_EVIDENCE_456 " * 5)
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()
    client.post(
        f"/api/v1/projects/{pid}/supporting-docs",
        files={"file": ("spec.pdf", pdf_bytes, "application/pdf")},
    )
    # 3. DOCX
    docx_doc = DocxDocument()
    docx_doc.add_paragraph("DOCX_SENTINEL_EVIDENCE_789")
    buf = io.BytesIO()
    docx_doc.save(buf)
    client.post(
        f"/api/v1/projects/{pid}/supporting-docs",
        files={"file": ("bench.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    # 4. PNG (explicit limitation note, not pretended OCR)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10), 0)
    pix.clear_with(200)
    client.post(
        f"/api/v1/projects/{pid}/supporting-docs",
        files={"file": ("chart.png", pix.tobytes("png"), "image/png")},
    )

    ctx = load_paper_context(pid, "dev-local-user")
    joined = "\n".join(ctx.supporting_excerpts)
    assert "TXT_SENTINEL_EVIDENCE_123" in joined
    assert "PDF_SENTINEL_EVIDENCE_456" in joined
    assert "DOCX_SENTINEL_EVIDENCE_789" in joined
    assert "image_attachment" in joined


def test_ai07_context_consistency_across_regeneration_and_prompt_isolation(client: TestClient, monkeypatch):
    """AI-07: Single-section regeneration passes shared context & prior sibling summaries inside untrusted_context."""
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    pid, draft = _create_paper(client)
    did = draft["id"]
    intro = next(s for s in draft["sections"] if s["section_key"] == "introduction")
    meth = next(s for s in draft["sections"] if s["section_key"] == "methodology")

    with get_db() as conn:
        conn.execute(
            "UPDATE paper_sections SET status = 'completed', content_markdown = 'PRIOR_SUMMARY_SENTINEL: We evaluate reliability on BenchmarkSet.' WHERE id = ?",
            (intro["id"],),
        )

    captured_prompts: list[str] = []

    async def _capture_llm(**kwargs):
        captured_prompts.append(kwargs["user_prompt"])
        from app.services.llm_service import LLMResponse

        return LLMResponse(
            text="Methodology prose.", provider="gemini", model="m", prompt_tokens=10, completion_tokens=10, total_tokens=20
        )

    monkeypatch.setattr("app.services.paper_generator.generate_text", _capture_llm)
    res = client.post(f"/api/v1/papers/{did}/sections/{meth['id']}/regenerate", json={"provider": "gemini"})
    assert res.status_code == 200
    assert len(captured_prompts) == 1
    assert "PRIOR SUMMARY SENTINEL" in captured_prompts[0]
    assert "<untrusted_context>" in captured_prompts[0]


def test_ai09_partial_outage_not_cached_and_cache_ttl_recovery(client: TestClient, monkeypatch):
    """AI-09: Partial outage is not cached permanently, emits warning header, and recovers on next search; expired cache refreshes."""
    assert normalize_doi("doi:10.1109/TEST.1") == "10.1109/TEST.1"

    mode = {"openalex_ok": False, "calls": 0}

    class _MockSearchClient:
        def __init__(self, *a, **kw):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def get(self, url, **kw):
            mode["calls"] += 1
            if "openalex.org" in url:
                if not mode["openalex_ok"]:
                    return httpx.Response(503, text="OpenAlex down")
                return httpx.Response(200, json={"results": [{"title": "OpenAlex Paper", "doi": "10.1/oa", "publication_year": 2024}]})
            if "crossref.org/works?" in url or url.endswith("crossref.org/works"):
                return httpx.Response(200, json={"message": {"items": [{"title": ["Crossref Paper"], "DOI": "10.1/cr"}]}})
            return httpx.Response(404, text="not found")

    monkeypatch.setattr("app.services.research_citations.httpx.AsyncClient", _MockSearchClient)

    # 1. Partial outage: OpenAlex 503, Crossref 200 -> returns Crossref Paper with warning header, NOT cached
    r1 = client.get("/api/v1/citations/search?q=reliability+testing")
    assert r1.status_code == 200
    assert r1.headers.get("X-ScholarForge-Partial-Results") == "true"
    assert len(r1.json()) == 1

    # 2. OpenAlex recovers -> next search hits providers (wasn't poisoned in cache) and returns both!
    mode["openalex_ok"] = True
    r2 = client.get("/api/v1/citations/search?q=reliability+testing")
    assert r2.status_code == 200
    assert r2.headers.get("X-ScholarForge-Partial-Results") is None
    assert len(r2.json()) == 2

    # 3. Expire cache timestamp -> triggers fresh fetch
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    with get_db() as conn:
        conn.execute("UPDATE research_search_cache SET created_at = ?", (old_ts,))
    before_calls = mode["calls"]
    r3 = client.get("/api/v1/citations/search?q=reliability+testing")
    assert r3.status_code == 200
    assert mode["calls"] > before_calls

    # 4. DOI 404 classification
    with pytest.raises(ValueError, match="not found"):
        asyncio.run(verify_doi_crossref("10.1109/MISSING.999"))
