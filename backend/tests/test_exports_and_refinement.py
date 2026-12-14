import io
import json
import zipfile
from pathlib import Path

import fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import ensure_storage_dirs, init_db
from app.main import app
from app.services.export_engine import escape_latex, sanitize_html_fragment
from app.services.llm_service import LLMResponse


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    ensure_storage_dirs(tmp_path)
    init_db(tmp_path / "scholarforge.db")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 4000)) as test_client:
        yield test_client


def test_sanitization_and_quality_checks(client: TestClient, monkeypatch):
    dirty = '<p>Safe</p><script>alert(1)</script><img src="https://evil.com/x.png" onclick="bad()"/>'
    clean = sanitize_html_fragment(dirty)
    assert "<script>" not in clean
    assert "onclick" not in clean
    assert "https://evil.com" not in clean

    assert r"\&" in escape_latex("A & B 100% #1")

    q_res = client.post(
        "/api/v1/quality-check",
        json={
            "text": (
                "Our system is state-of-the-art and always achieves perfection. "
                "The proposed architecture works well. The proposed architecture works well. "
                "The proposed architecture works well.\n[REVIEW REQUIRED: Add dataset size]"
            )
        },
    )
    assert q_res.status_code == 200
    q = q_res.json()
    assert len(q["missing_evidence"]) >= 1
    assert len(q["unsupported_claims"]) >= 1
    assert len(q["repetitive_phrases"]) >= 1

    async def _mock_refine(**kwargs):
        return LLMResponse(
            text="The proposed system demonstrates strong accuracy [1].",
            provider="gemini",
            model="gemini-2.5-flash",
            prompt_tokens=30,
            completion_tokens=15,
            total_tokens=45,
        )

    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    monkeypatch.setattr("app.services.writing_refiner.generate_text", _mock_refine)
    ref_res = client.post(
        "/api/v1/refine",
        json={"selected_text": "Our system is very good [1].", "action": "academic"},
    )
    assert ref_res.status_code == 200
    assert ref_res.json()["revised_text"] == "The proposed system demonstrates strong accuracy [1]."


def test_documents_crud_versions_and_real_exports(client: TestClient):
    # 1. Create a Project Report with a real PNG screenshot and a Mermaid diagram
    proj = client.post(
        "/api/v1/projects",
        json={
            "workspace_type": "project_report",
            "title": "ScholarForge Export Verification Report",
            "student_name": "Alice Smith",
            "university": "State University",
            "department": "Computer Science",
        },
    ).json()
    project_id = proj["id"]

    # Valid 10x10 PNG via PyMuPDF
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), 0)
    pix.clear_with(180)
    png_bytes = pix.tobytes("png")
    shot = client.post(
        "/api/v1/screenshots/upload",
        data={
            "title": "System Dashboard",
            "description": "Captured dashboard view",
            "workspace_type": "project_report",
            "project_id": project_id,
        },
        files={"file": ("dash.png", png_bytes, "image/png")},
    ).json()

    draft = client.post(
        "/api/v1/reports/outline",
        json={"project_id": project_id},
    ).json()
    draft_id = draft["id"]

    keep = {"title_page", "system_architecture", "implementation"}
    kept = [
        {
            "id": c["id"],
            "section_key": c["section_key"],
            "title": c["title"],
            "include_in_report": c["section_key"] in keep,
        }
        for c in draft["chapters"]
    ]
    client.patch(f"/api/v1/reports/{draft_id}/outline", json={"chapters": kept})

    arch_ch = next(c for c in draft["chapters"] if c["section_key"] == "system_architecture")
    impl_ch = next(c for c in draft["chapters"] if c["section_key"] == "implementation")

    # Populate content + version history
    client.patch(
        f"/api/v1/reports/{draft_id}/chapters/{arch_ch['id']}",
        json={"content_markdown": "Initial architecture draft."},
    )
    client.patch(
        f"/api/v1/reports/{draft_id}/chapters/{arch_ch['id']}",
        json={"content_markdown": "Updated architecture with API and SQLite.\n\n| Layer | Tech |\n|---|---|\n| API | FastAPI |"},
    )
    vers = client.get(f"/api/v1/versions/project_report/{draft_id}/{arch_ch['id']}").json()
    assert len(vers) >= 1

    # Attach grounded mermaid & screenshot to chapters in SQLite for export test
    from app.db.database import get_db

    with get_db() as conn:
        conn.execute(
            "UPDATE report_chapters SET mermaid_diagram = ?, status = 'completed' WHERE id = ?",
            ('flowchart TD\n    Client["Next.js UI"] --> API["FastAPI"]', arch_ch["id"]),
        )
        conn.execute(
            "UPDATE report_chapters SET content_markdown = ?, placed_screenshots_json = ?, status = 'completed' WHERE id = ?",
            (
                "Implementation details with figure.\n[REVIEW REQUIRED: Add benchmark]",
                json.dumps([{"id": shot["id"], "figure_label": "Figure 3.1", "title": "System Dashboard", "caption": "Captured dashboard view"}]),
                impl_ch["id"],
            ),
        )

    # My Documents CRUD
    docs = client.get("/api/v1/documents").json()
    assert len(docs) == 1
    assert client.patch(
        f"/api/v1/documents/project_report/{draft_id}/rename",
        json={"title": "Renamed Verification Report"},
    ).status_code == 200
    dup = client.post(f"/api/v1/documents/project_report/{draft_id}/duplicate").json()
    assert len(client.get("/api/v1/documents").json()) == 2
    assert client.delete(f"/api/v1/documents/project_report/{dup['draft_id']}").status_code == 204

    # Export Preflight
    pf = client.get(f"/api/v1/exports/project_report/{draft_id}/preflight").json()
    assert pf["ready"] is True
    assert pf["unresolved_review_flags"] >= 1

    # Export PDF, DOCX, LaTeX ZIP & write sample artifacts to backend/data/exports/
    sample_dir = Path(__file__).resolve().parents[1] / "data" / "exports"
    sample_dir.mkdir(parents=True, exist_ok=True)

    pdf_res = client.get(f"/api/v1/exports/project_report/{draft_id}/pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")
    pdf_doc = fitz.open(stream=pdf_res.content, filetype="pdf")
    assert len(pdf_doc) >= 1
    pdf_doc.close()
    (sample_dir / "sample_project_report.pdf").write_bytes(pdf_res.content)

    docx_res = client.get(f"/api/v1/exports/project_report/{draft_id}/docx")
    assert docx_res.status_code == 200
    docx_obj = Document(io.BytesIO(docx_res.content))
    assert len(docx_obj.inline_shapes) >= 2  # screenshot + rasterized diagram
    assert len(docx_obj.tables) >= 1
    (sample_dir / "sample_project_report.docx").write_bytes(docx_res.content)

    zip_res = client.get(f"/api/v1/exports/project_report/{draft_id}/latex")
    assert zip_res.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_res.content), "r") as zf:
        names = zf.namelist()
        assert "main.tex" in names
        assert "references.bib" in names
        assert any(n.startswith("assets/") and n.endswith(".png") for n in names)
    (sample_dir / "sample_project_report_latex.zip").write_bytes(zip_res.content)


def test_mermaid_topology_ascii_table_guard_and_transient_retry(monkeypatch):
    from app.services.export_engine import (
        _clean_markdown_for_export,
        _mermaid_to_inline_svg,
        _parse_markdown_tables,
    )

    # 1. Branched Mermaid LR graph preserves nodes, edges, and labels
    svg = _mermaid_to_inline_svg(
        'flowchart LR\n'
        '    UI["Web Client"] -->|REST| API["FastAPI"]\n'
        '    API --> DB[("SQLite")]\n'
        '    API --> ML["ONNX"]'
    )
    assert "<marker id=\"arrow\"" in svg
    assert svg.count("<line ") == 3
    assert "REST" in svg
    assert "Web Client" in svg and "SQLite" in svg and "ONNX" in svg

    # 2. Duplicate raw mermaid and ### Figures stripped
    cleaned = _clean_markdown_for_export(
        "Prose.\n```mermaid\nflowchart TD\nA-->B\n```\n### Figures\n- **Figure 1.1**: Shot — desc\n",
        strip_mermaid=True,
    )
    assert "```mermaid" not in cleaned
    assert "### Figures" not in cleaned

    # 3. ASCII diagram not parsed as Markdown table
    ascii_art = "| Client | --> | Server |\n+--------+-----+--------+"
    assert _parse_markdown_tables(ascii_art) == []

    # 4. Bounded transient 503 retry in _call_gemini (mocked httpx)
    import asyncio
    import httpx
    from app.services.llm_service import _call_gemini

    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    calls = {"n": 0}

    class _FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(503, text="overloaded")
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "Recovered text"}]}}],
                    "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3, "totalTokenCount": 8},
                },
            )

    monkeypatch.setattr("app.services.llm_service.httpx.AsyncClient", _FakeClient)
    res = asyncio.run(_call_gemini("sys", "usr", 0.2, 100))
    assert calls["n"] == 2
    assert res.text == "Recovered text"


def test_math_rendering_ieee_formatting_and_citation_renumbering(client):
    """Verify offline math rendering, duplicate heading stripping, IEEE Roman numerals/no-TOC, and first-appearance citation order."""
    import asyncio
    import io
    import zipfile
    from docx import Document as DocxDocument
    from app.services.export_engine import (
        ExportBundle,
        ExportSection,
        _add_markdown_to_docx,
        _clean_markdown_for_export,
        _escape_latex_preserving_math,
        _render_markdown_with_math_html,
        _render_pdf_html,
        build_export_bundle,
        build_latex_zip_bytes,
    )

    # 1. Offline HTML math rendering strips raw delimiters and renders Greek/sub/sup
    rendered = _render_markdown_with_math_html(
        "Score $x_i^2$ with threshold.\n\n$$\\frac{\\alpha}{\\beta}$$"
    )
    assert "$" not in rendered
    assert "<sub>i</sub>" in rendered and "<sup>2</sup>" in rendered
    assert "α" in rendered and "β" in rendered

    # 2. LaTeX export preserves math verbatim while escaping prose
    tex = _escape_latex_preserving_math("Gain is 50% for $x_i^2$.")
    assert r"50\%" in tex and "$x_i^2$" in tex

    # 3. DOCX math rendering avoids raw $ delimiters
    doc = DocxDocument()
    _add_markdown_to_docx(doc, "Inline $\\alpha_1$ and block:\n\n$$x^2 + y_0$$")
    full_docx_text = "\n".join(p.text for p in doc.paragraphs)
    assert "$" not in full_docx_text
    assert "α" in full_docx_text

    # 4. Duplicate leading heading stripped
    cleaned = _clean_markdown_for_export(
        "## Introduction\nActual intro text.",
        strip_mermaid=True,
        section_title="Introduction",
    )
    assert not cleaned.startswith("## Introduction")
    assert "Actual intro text." in cleaned

    # 5. IEEE bundle HTML + LaTeX: Roman numerals and no TOC
    bundle = ExportBundle(
        workspace_type="research_paper",
        draft_id="drf_test",
        draft_status="completed",
        is_draft=False,
        include_branding=False,
        title="IEEE Test Paper",
        authors="Test Author",
        institution="Test Inst",
        venue_format="ieee",
        citation_style="ieee",
        paper_size="A4",
        margins_pt=(50.0, 50.0, 45.0, 45.0),
        body_font_pt=10.0,
        sections=[
            ExportSection("abstract", "Abstract", "Abstract uses $x_1$."),
            ExportSection("introduction", "Introduction", "Intro text."),
            ExportSection("methodology", "Methodology", "Method text."),
        ],
        bibliography_entries=["[1] B. Two, 2024.", "[2] A. One, 2022."],
        bibtex_entries=[],
        warnings=[],
        unsupported_notes=[],
        unresolved_flags=0,
    )
    pdf_html = _render_pdf_html(bundle)
    assert "I. Introduction" in pdf_html
    assert "II. Methodology" in pdf_html
    assert "Table of Contents" not in pdf_html

    ltx_zip = build_latex_zip_bytes(bundle)
    with zipfile.ZipFile(io.BytesIO(ltx_zip), "r") as zf:
        main_tex = zf.read("main.tex").decode("utf-8")
    assert "\\tableofcontents" not in main_tex
    assert "$x_1$" in main_tex

    # 6. First-appearance citation renumbering in build_export_bundle
    proj = client.post(
        "/api/v1/projects",
        json={"title": "Citation Order Test", "workspace_type": "research_paper"},
    ).json()
    for title, doi in [("First DB Paper", "10.1000/1"), ("Second DB Paper", "10.1000/2")]:
        client.post(
            "/api/v1/citations",
            json={
                "project_id": proj["id"],
                "source": "crossref",
                "title": title,
                "authors": ["A. Author"],
                "year": 2024,
                "doi": doi,
                "approved": True,
            },
        )
    draft = client.post(
        "/api/v1/papers/outline",
        json={"project_id": proj["id"], "venue_format": "ieee", "citation_style": "ieee"},
    ).json()
    intro = next(s for s in draft["sections"] if s["section_key"] == "introduction")
    client.patch(
        f"/api/v1/papers/{draft['id']}/sections/{intro['id']}",
        json={"content_markdown": "First cites [2], then [1].", "status": "completed"},
    )
    re_bundle = asyncio.run(build_export_bundle("research_paper", draft["id"]))
    re_intro = next(s for s in re_bundle.sections if s.section_key == "introduction")
    assert "First cites [1], then [2]." in re_intro.content_markdown
    assert "Second DB Paper" in re_bundle.bibliography_entries[0]
    assert "First DB Paper" in re_bundle.bibliography_entries[1]


def test_targeted_document_fixes_and_deterministic_math_fixture(client):
    """Verify prefix stripping, DOCX list restart, continuous IEEE section, stable source IDs, and deterministic math export."""
    import asyncio
    import io
    import zipfile
    import fitz
    from docx import Document as DocxDocument
    from docx.enum.section import WD_SECTION
    from docx.oxml.ns import qn
    from app.services.export_engine import (
        ExportBundle,
        ExportSection,
        _add_markdown_to_docx,
        _clean_markdown_for_export,
        build_docx_bytes,
        build_export_bundle,
        build_latex_zip_bytes,
        build_pdf_bytes,
    )

    # 1. Internal schema:/orm: prefixes stripped at export time
    cleaned = _clean_markdown_for_export(
        "The schema:UserProfile and orm:ProjectRecord models persist state.",
        strip_mermaid=True,
    )
    assert "schema:" not in cleaned and "orm:" not in cleaned
    assert "UserProfile" in cleaned and "ProjectRecord" in cleaned

    # 2. Ordered lists restart numbering across separate blocks in DOCX
    doc = DocxDocument()
    _add_markdown_to_docx(doc, "1. Alpha\n2. Beta\n\nIntervening paragraph.\n\n1. First again\n2. Second again")
    num_ids = []
    for p in doc.paragraphs:
        nids = p._p.xpath("./w:pPr/w:numPr/w:numId/@w:val")
        if nids:
            num_ids.append(str(nids[0]))
    assert len(num_ids) == 4
    assert num_ids[0] == num_ids[1]
    assert num_ids[2] == num_ids[3]
    assert num_ids[0] != num_ids[2]

    # 3. Deterministic mathematical export fixture (fractions, Greek symbols, subscripts, superscripts)
    math_prose = (
        "We compute the weighted score $s_i = \\alpha \\cdot x_i^2 + \\beta \\cdot y_i$ "
        "over the candidate set $\\Sigma$:\n\n"
        "$$S(r, j) = \\frac{\\alpha \\cdot \\Sigma_{i=1}^{n} w_i^2}{\\beta + \\gamma_0}$$"
    )
    math_bundle = ExportBundle(
        workspace_type="research_paper",
        draft_id="drf_math_fixture",
        draft_status="completed",
        is_draft=False,
        include_branding=False,
        title="Deterministic Math Fixture",
        authors="Test Author",
        institution="Test Institute",
        venue_format="ieee",
        citation_style="ieee",
        paper_size="A4",
        margins_pt=(50.0, 50.0, 45.0, 45.0),
        body_font_pt=10.0,
        sections=[
            ExportSection("abstract", "Abstract", "Summary with $\\alpha_1^2$."),
            ExportSection("methodology", "Methodology", math_prose),
        ],
        bibliography_entries=[],
        bibtex_entries=[],
        warnings=[],
        unsupported_notes=[],
        unresolved_flags=0,
    )

    # PDF: rendered math with no raw $ delimiters
    pdf_bytes = asyncio.run(build_pdf_bytes(math_bundle))
    pdf_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pdf_text = "\n".join(pg.get_text("text") for pg in pdf_doc)
    pdf_doc.close()
    assert "$" not in pdf_text
    assert "α" in pdf_text and "β" in pdf_text and "Σ" in pdf_text

    # DOCX: continuous IEEE section (no title-only page break) and rendered math without $
    docx_bytes = build_docx_bytes(math_bundle)
    docx_out = DocxDocument(io.BytesIO(docx_bytes))
    assert len(docx_out.sections) >= 2
    assert docx_out.sections[1].start_type == WD_SECTION.CONTINUOUS
    docx_text = "\n".join(p.text for p in docx_out.paragraphs)
    assert "$" not in docx_text
    assert "α" in docx_text and "β" in docx_text

    # LaTeX ZIP: math delimiters preserved verbatim
    ltx_bytes = build_latex_zip_bytes(math_bundle)
    with zipfile.ZipFile(io.BytesIO(ltx_bytes), "r") as zf:
        main_tex = zf.read("main.tex").decode("utf-8")
    assert r"\frac{\alpha \cdot \Sigma_{i=1}^{n} w_i^2}{\beta + \gamma_0}" in main_tex
    assert "$s_i =" in main_tex

    # 4. Stable source identity citation renumbering across [cit_id] and [2, 1]
    proj = client.post(
        "/api/v1/projects",
        json={"title": "Stable Source ID Test", "workspace_type": "research_paper"},
    ).json()
    c1 = client.post(
        "/api/v1/citations",
        json={
            "project_id": proj["id"],
            "source": "crossref",
            "title": "Source Alpha",
            "authors": ["A. One"],
            "year": 2021,
            "doi": "10.1000/a",
            "approved": True,
        },
    ).json()
    c2 = client.post(
        "/api/v1/citations",
        json={
            "project_id": proj["id"],
            "source": "crossref",
            "title": "Source Beta",
            "authors": ["B. Two"],
            "year": 2024,
            "doi": "10.1000/b",
            "approved": True,
        },
    ).json()
    draft = client.post(
        "/api/v1/papers/outline",
        json={"project_id": proj["id"], "venue_format": "ieee", "citation_style": "ieee"},
    ).json()
    intro = next(s for s in draft["sections"] if s["section_key"] == "introduction")
    client.patch(
        f"/api/v1/papers/{draft['id']}/sections/{intro['id']}",
        json={
            "content_markdown": f"Claim B [{c2['id']}] precedes Claim A and B [1, 2].",
            "status": "completed",
        },
    )
    bundle = asyncio.run(build_export_bundle("research_paper", draft["id"]))
    re_intro = next(s for s in bundle.sections if s.section_key == "introduction")
    assert "Claim B [1] precedes Claim A and B [2, 1]." in re_intro.content_markdown
    assert "Source Beta" in bundle.bibliography_entries[0]
    assert "Source Alpha" in bundle.bibliography_entries[1]


def test_deterministic_writing_quality_and_auto_refinement(client, monkeypatch):
    """Verify deterministic quality diagnostics skip clean prose and refine-all preserves facts/citations/math/markers."""
    from app.services.llm_service import LLMResponse
    from app.services.writing_refiner import needs_auto_refinement

    clean_prose = (
        "CareerMatch parses uploaded resumes into normalized JSON schemas [1]. "
        "Each skill token is matched deterministically before computing cosine similarity."
    )
    should_clean, _ = needs_auto_refinement(clean_prose)
    assert should_clean is False

    filler_prose = (
        "In today's rapidly evolving landscape, CareerMatch plays a pivotal role [1]. "
        "The system computes $s_i = x_i^2$ as shown in Figure 1. "
        "The system stores results in SQLite. The system exports PDFs. "
        "[REVIEW REQUIRED: Add benchmark F1 score.]"
    )
    should_filler, reasons = needs_auto_refinement(filler_prose)
    assert should_filler is True
    assert "generic_filler" in reasons

    proj = client.post(
        "/api/v1/projects",
        json={"title": "Refine All Test", "workspace_type": "project_report"},
    ).json()
    draft = client.post("/api/v1/reports/outline", json={"project_id": proj["id"]}).json()
    draft_id = draft["id"]
    ch_intro = next(c for c in draft["chapters"] if c["section_key"] == "introduction")
    ch_arch = next(c for c in draft["chapters"] if c["section_key"] == "system_architecture")

    client.patch(
        f"/api/v1/reports/{draft_id}/chapters/{ch_intro['id']}",
        json={"content_markdown": filler_prose},
    )
    client.patch(
        f"/api/v1/reports/{draft_id}/chapters/{ch_arch['id']}",
        json={"content_markdown": clean_prose},
    )
    from app.db.database import get_db

    with get_db() as conn:
        conn.execute(
            "UPDATE report_chapters SET status = 'completed' WHERE id IN (?, ?)",
            (ch_intro["id"], ch_arch["id"]),
        )

    calls = {"n": 0}

    async def _mock_refine(**kwargs):
        calls["n"] += 1
        return LLMResponse(
            text=(
                "CareerMatch evaluates candidate resumes via structured parsing [1], "
                "computing $s_i = x_i^2$ (Figure 1) and persisting outputs in SQLite. "
                "[REVIEW REQUIRED: Add benchmark F1 score.]"
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=30,
            completion_tokens=20,
            total_tokens=50,
        )

    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    monkeypatch.setattr("app.services.writing_refiner.generate_text", _mock_refine)
    res = client.post(f"/api/v1/documents/project_report/{draft_id}/refine-all", json={})
    assert res.status_code == 200
    data = res.json()
    assert calls["n"] == 1
    assert data["refined_count"] == 1
    assert "introduction" in data["refined_sections"]
    assert "system_architecture" in data["skipped_sections"]
    assert data["prompt_tokens"] == 30 and data["completion_tokens"] == 20



