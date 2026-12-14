"""Phase R7 regression tests: DOC-01, DOC-02, DOC-03, DOC-04, DOC-06."""
import asyncio
import io
import zipfile

from docx import Document as DocxDocument
import fitz
import pytest
from fastapi.testclient import TestClient

from app.db.database import get_db
from app.main import app
from app.services.export_engine import (
    build_docx_bytes,
    build_export_bundle,
    build_latex_zip_bytes,
    build_pdf_bytes,
    get_export_preflight,
)


@pytest.fixture()
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.77", 50000)) as c:
        yield c


def _make_png() -> bytes:
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 24, 24), 0)
    pix.clear_with(160)
    return pix.tobytes("png")


def test_doc01_latex_preserves_manual_refs_and_structured_citations(client: TestClient):
    """DOC-01: Manual report references are preserved; paper citations become \\cite{key} linked to references.bib."""
    # 1. Project report with manual references (no structured paper_citations)
    rep_proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "project_report", "title": "Manual Ref Report", "student_name": "Alice", "university": "Uni"},
    ).json()
    rep_draft = client.post("/api/v1/reports/outline", json={"project_id": rep_proj["id"]}).json()
    rep_id = rep_draft["id"]
    with get_db() as conn:
        conn.execute(
            "UPDATE report_chapters SET include_in_report = CASE WHEN section_key IN ('introduction', 'references') THEN 1 ELSE 0 END WHERE draft_id = ?",
            (rep_id,),
        )
        conn.execute(
            "UPDATE report_chapters SET status = 'completed', content_markdown = 'UNIQUE_MANUAL_REF_2025: Knuth, The Art of Computer Programming.' WHERE draft_id = ? AND section_key = 'references'",
            (rep_id,),
        )
        conn.execute(
            "UPDATE report_chapters SET status = 'completed', content_markdown = 'Intro prose.' WHERE draft_id = ? AND section_key = 'introduction'",
            (rep_id,),
        )

    rep_bundle = asyncio.run(build_export_bundle("project_report", rep_id, "dev-local-user", rasterize_diagrams=False))
    rep_zip = build_latex_zip_bytes(rep_bundle)
    with zipfile.ZipFile(io.BytesIO(rep_zip)) as zf:
        rep_tex = zf.read("main.tex").decode("utf-8")
        assert "UNIQUE\\_MANUAL\\_REF\\_2025" in rep_tex or "UNIQUE_MANUAL_REF_2025" in rep_tex
        assert r"\textbf{DRAFT" in rep_tex  # DOC-03 draft banner in LaTeX

    # 2. Research paper with numeric + grouped citations and 2 approved sources
    pap_proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "research_paper", "title": "Cited Paper", "student_name": "Alice", "university": "Uni"},
    ).json()
    c1 = client.post(
        "/api/v1/citations",
        json={"project_id": pap_proj["id"], "source": "manual", "title": "Alpha Study", "authors": ["A. Smith"], "year": 2022, "approved": True},
    ).json()
    c2 = client.post(
        "/api/v1/citations",
        json={"project_id": pap_proj["id"], "source": "manual", "title": "Beta Study", "authors": ["B. Jones"], "year": 2023, "approved": True},
    ).json()
    pap_draft = client.post("/api/v1/papers/outline", json={"project_id": pap_proj["id"], "venue_format": "ieee", "citation_style": "ieee"}).json()
    pap_id = pap_draft["id"]
    with get_db() as conn:
        conn.execute("UPDATE paper_drafts SET status = 'completed' WHERE id = ?", (pap_id,))
        conn.execute(
            "UPDATE paper_sections SET include_in_paper = CASE WHEN section_key IN ('introduction', 'references') THEN 1 ELSE 0 END WHERE draft_id = ?",
            (pap_id,),
        )
        conn.execute(
            "UPDATE paper_sections SET status = 'completed', content_markdown = 'Prior work [1, 2] shows gains.' WHERE draft_id = ? AND section_key = 'introduction'",
            (pap_id,),
        )
        conn.execute("UPDATE paper_sections SET status = 'completed', content_markdown = 'Refs' WHERE draft_id = ? AND section_key = 'references'", (pap_id,))

    pap_bundle = asyncio.run(build_export_bundle("research_paper", pap_id, "dev-local-user", rasterize_diagrams=False))
    pap_zip = build_latex_zip_bytes(pap_bundle)
    with zipfile.ZipFile(io.BytesIO(pap_zip)) as zf:
        tex = zf.read("main.tex").decode("utf-8")
        bib = zf.read("references.bib").decode("utf-8")
        assert f"\\cite{{{c1['citation_key']},{c2['citation_key']}}}" in tex
        assert c1["citation_key"] in bib and c2["citation_key"] in bib
        assert r"\bibliography{references}" in tex


def test_doc02_doc03_doc04_preflight_screenshots_and_single_toc(client: TestClient):
    """DOC-02, DOC-03, DOC-04: Fresh outline is not structurally_complete; paper screenshots export; report has 1 TOC."""
    # 1. Fresh paper outline preflight -> downloadable (ready=True) but structurally_complete=False
    pap_proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "research_paper", "title": "Paper With Shot", "student_name": "Alice", "university": "Uni"},
    ).json()
    client.post(
        "/api/v1/screenshots/upload",
        data={"title": "Eval Plot", "description": "Accuracy plot", "workspace_type": "research_paper", "project_id": pap_proj["id"]},
        files={"file": ("plot.png", _make_png(), "image/png")},
    )
    pap_draft = client.post("/api/v1/papers/outline", json={"project_id": pap_proj["id"]}).json()
    pre = client.get(f"/api/v1/exports/research_paper/{pap_draft['id']}/preflight").json()
    assert pre["ready"] is True
    assert pre["structurally_complete"] is False
    assert pre["structural_validation_passed"] is False
    assert pre["author_review_required"] is True

    # Paper bundle attaches selected project screenshot to results/methodology & DOCX/LaTeX embed it
    pap_bundle = asyncio.run(build_export_bundle("research_paper", pap_draft["id"], "dev-local-user", rasterize_diagrams=False))
    all_imgs = [img for s in pap_bundle.sections for img in s.images]
    assert len(all_imgs) == 1
    assert all_imgs[0].caption == "Accuracy plot"
    docx_bytes = build_docx_bytes(pap_bundle)
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        assert any(name.startswith("word/media/") for name in zf.namelist())

    # 2. Project report PDF/DOCX/LaTeX omit duplicate Title Page and Table of Contents sections (DOC-04)
    rep_proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "project_report", "title": "Single TOC Report", "student_name": "Alice", "university": "Uni"},
    ).json()
    rep_draft = client.post("/api/v1/reports/outline", json={"project_id": rep_proj["id"]}).json()
    rep_id = rep_draft["id"]
    with get_db() as conn:
        conn.execute("UPDATE report_drafts SET status = 'completed' WHERE id = ?", (rep_id,))
        conn.execute(
            "UPDATE report_chapters SET include_in_report = CASE WHEN section_key IN ('title_page', 'table_of_contents', 'introduction', 'conclusion') THEN 1 ELSE 0 END WHERE draft_id = ?",
            (rep_id,),
        )
        conn.execute(
            "UPDATE report_chapters SET status = 'completed', content_markdown = 'Body paragraph.' WHERE draft_id = ? AND section_key IN ('introduction', 'conclusion')",
            (rep_id,),
        )

    rep_bundle = asyncio.run(build_export_bundle("project_report", rep_id, "dev-local-user", rasterize_diagrams=False))
    sec_keys = [s.section_key for s in rep_bundle.sections]
    assert "title_page" not in sec_keys
    assert "table_of_contents" not in sec_keys

    pdf_bytes = asyncio.run(build_pdf_bytes(rep_bundle))
    pdf_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    full_pdf_text = "\n".join(p.get_text("text") or "" for p in pdf_doc)
    pdf_doc.close()
    assert full_pdf_text.count("Table of Contents") == 1


def test_doc06_venue_presets_disclose_approximations_and_bib_styles(client: TestClient):
    """DOC-06: ACM/APA/LNCS presets disclose layout approximations and emit distinct LaTeX bibliography styles."""
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "research_paper", "title": "Venue Check", "student_name": "Alice", "university": "Uni"},
    ).json()
    client.post(
        "/api/v1/citations",
        json={"project_id": proj["id"], "source": "manual", "title": "Ref 1", "authors": ["A. Author"], "year": 2024, "approved": True},
    )
    for venue, cit_style, expected_bib in [
        ("acm", "acm", "ACM-Reference-Format"),
        ("apa", "apa", "apalike"),
        ("lncs", "lncs", "splncs04"),
    ]:
        draft = client.post(
            "/api/v1/papers/outline",
            json={"project_id": proj["id"], "venue_format": venue, "citation_style": cit_style},
        ).json()
        bundle = asyncio.run(build_export_bundle("research_paper", draft["id"], "dev-local-user", rasterize_diagrams=False))
        assert any(venue.upper() in note for note in bundle.unsupported_notes)
        z = build_latex_zip_bytes(bundle)
        with zipfile.ZipFile(io.BytesIO(z)) as zf:
            tex = zf.read("main.tex").decode("utf-8")
            assert f"\\bibliographystyle{{{expected_bib}}}" in tex
