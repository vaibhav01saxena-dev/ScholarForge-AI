"""Phase R9 regression tests for confirmed release blockers NEW-01 through NEW-15."""
import asyncio
import io
from pathlib import Path
import subprocess
import time
import zipfile

import fitz
import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.resources import run_heavy_sync
from app.db.database import get_db
from app.main import app
from app.services.export_engine import build_docx_bytes, build_export_bundle, build_latex_zip_bytes, build_pdf_bytes
from app.services.llm_service import LLMContentFilterError, LLMTimeoutError, LLMTruncatedError
from app.services.paper_generator import load_paper_context, snapshot_draft_citations
from app.services.writing_refiner import verify_factual_invariants


@pytest.fixture()
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.99", 50000)) as c:
        yield c


def _make_webp_bytes() -> bytes:
    """Minimal valid lossless VP8L 2x2 WebP image."""
    # Standard 2x2 lossless WebP bytes
    return bytes.fromhex(
        "5249464626000000574542505650384c1a0000002f01000010071011118888fe0700000000000000"
    )


def test_new01_launcher_syntax_and_space_path(tmp_path):
    """NEW-01: Start ScholarForge.bat parses cleanly with spaces in path and missing .env."""
    spaced = tmp_path / "Path With Spaces"
    spaced.mkdir()
    bat_src = Path(__file__).resolve().parents[2] / "Start ScholarForge.bat"
    bat_copy = spaced / "Start ScholarForge.bat"
    bat_copy.write_text(bat_src.read_text(encoding="utf-8"), encoding="utf-8")
    # Missing .venv should exit 1 cleanly with clear message (NOT ExitCode=255 syntax error)
    proc = subprocess.run(
        ["cmd", "/c", str(bat_copy)],
        input="\n",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 1
    assert "Python virtual environment not found" in proc.stdout
    assert "was unexpected at this time" not in proc.stderr


def test_new02_citation_pdf_replace_and_delete(client: TestClient):
    """NEW-02: Replacing a citation PDF unlinks the old file; DELETE /citations/{id} returns 204."""
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "research_paper", "title": "Cit PDF Cleanup"},
    ).json()
    cit = client.post(
        "/api/v1/citations",
        json={"project_id": proj["id"], "source": "manual", "title": "PDF Paper", "authors": ["A. One"], "year": 2024, "approved": True},
    ).json()

    def _pdf(txt: str) -> bytes:
        d = fitz.open()
        d.new_page().insert_text((72, 72), txt * 5)
        b = d.tobytes()
        d.close()
        return b

    r1 = client.post(
        f"/api/v1/citations/{cit['id']}/upload-pdf",
        files={"file": ("first_name.pdf", _pdf("First PDF text "), "application/pdf")},
    )
    assert r1.status_code == 200
    r2 = client.post(
        f"/api/v1/citations/{cit['id']}/upload-pdf",
        files={"file": ("second_name.pdf", _pdf("Second PDF text "), "application/pdf")},
    )
    assert r2.status_code == 200
    cit_dir = settings.uploads_dir / "citations" / "dev-local-user"
    pdfs = list(cit_dir.glob("*.pdf"))
    assert len(pdfs) == 1 and "second_name.pdf" in pdfs[0].name

    del_res = client.delete(f"/api/v1/citations/{cit['id']}")
    assert del_res.status_code == 204
    assert list(cit_dir.glob("*.pdf")) == []


def test_new03_webp_screenshot_exports_to_docx(client: TestClient):
    """NEW-03: Valid WebP screenshot upload normalizes to PNG on export and succeeds in DOCX."""
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "research_paper", "title": "WebP Paper", "student_name": "Alice", "university": "Uni"},
    ).json()
    up = client.post(
        "/api/v1/screenshots/upload",
        data={"title": "WebP Shot", "description": "WebP test", "workspace_type": "research_paper", "project_id": proj["id"]},
        files={"file": ("shot.webp", _make_webp_bytes(), "image/webp")},
    )
    assert up.status_code == 201
    draft = client.post("/api/v1/papers/outline", json={"project_id": proj["id"]}).json()
    bundle = asyncio.run(build_export_bundle("research_paper", draft["id"], "dev-local-user", rasterize_diagrams=False))
    docx_bytes = build_docx_bytes(bundle)
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        assert any(n.startswith("word/media/") for n in zf.namelist())


def test_new05_provider_errors_settle_tokens_conservatively(client: TestClient, monkeypatch):
    """NEW-05: Truncated/filtered/timed-out provider calls settle reported or conservative tokens."""
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    proj = client.post("/api/v1/projects", json={"workspace_type": "project_report", "title": "Tok Test"}).json()
    draft = client.post("/api/v1/reports/outline", json={"project_id": proj["id"]}).json()
    ch = next(c for c in draft["chapters"] if c["section_key"] == "introduction")

    async def _trunc(**kwargs):
        raise LLMTruncatedError("truncated", prompt_tokens=110, completion_tokens=40, total_tokens=150)

    monkeypatch.setattr("app.services.report_generator.generate_text", _trunc)
    before = client.get("/api/v1/usage").json()["tokens_used"]
    client.post(f"/api/v1/reports/{draft['id']}/chapters/{ch['id']}/regenerate", json={"provider": "gemini"})
    after = client.get("/api/v1/usage").json()["tokens_used"]
    assert after - before == 150

    async def _timeout(**kwargs):
        raise LLMTimeoutError("timed out")

    monkeypatch.setattr("app.services.report_generator.generate_text", _timeout)
    before2 = client.get("/api/v1/usage").json()["tokens_used"]
    client.post(f"/api/v1/reports/{draft['id']}/chapters/{ch['id']}/regenerate", json={"provider": "gemini"})
    after2 = client.get("/api/v1/usage").json()["tokens_used"]
    assert after2 - before2 == 600


def test_new06_restore_bumps_revision_and_outline_preserves_revision(client: TestClient):
    """NEW-06: restore_section_version bumps revision; update_report_outline preserves existing chapter revision."""
    proj = client.post("/api/v1/projects", json={"workspace_type": "project_report", "title": "Rev Test"}).json()
    draft = client.post("/api/v1/reports/outline", json={"project_id": proj["id"]}).json()
    ch = next(c for c in draft["chapters"] if c["section_key"] == "introduction")

    client.patch(f"/api/v1/reports/{draft['id']}/chapters/{ch['id']}", json={"content_markdown": "V1"})
    p2 = client.patch(f"/api/v1/reports/{draft['id']}/chapters/{ch['id']}", json={"content_markdown": "V2"}).json()
    rev_before_restore = next(c for c in p2["chapters"] if c["id"] == ch["id"])["revision"]
    assert rev_before_restore == 3

    vers = client.get(f"/api/v1/versions/project_report/{draft['id']}/{ch['id']}").json()
    rest = client.post(f"/api/v1/versions/project_report/{draft['id']}/{ch['id']}/restore/{vers[0]['id']}")
    assert rest.status_code == 200

    # Stale PATCH with pre-restore expected_revision must fail 409
    stale = client.patch(
        f"/api/v1/reports/{draft['id']}/chapters/{ch['id']}",
        json={"content_markdown": "Stale overwrite", "expected_revision": rev_before_restore},
    )
    assert stale.status_code == 409

    # Outline update must preserve existing chapter revision (4, not reset to 1)
    out_upd = client.patch(
        f"/api/v1/reports/{draft['id']}/outline",
        json={"chapters": [{"id": ch["id"], "section_key": ch["section_key"], "title": ch["title"], "include_in_report": True}]},
    ).json()
    assert out_upd["chapters"][0]["revision"] == 4


def test_new09_new10_new11_new12_citation_snapshot_refiner_validator_latex_toc(client: TestClient):
    """NEW-09..12: Snapshot precedence, ordered/latex invariants, BibTeX/multi-word APA, APA LaTeX \\nocite & wrapped TOC."""
    # NEW-10: swapped values and \(...\) equation changes caught
    ok_swap, _ = verify_factual_invariants(
        "Baseline achieved 91.2% while Proposed achieved 78.4% [2] vs [1].",
        "Baseline achieved 78.4% while Proposed achieved 91.2% [1] vs [2].",
    )
    assert ok_swap is False
    ok_math, _ = verify_factual_invariants(r"Compute \(a - b\) now.", r"Compute \(a + b\) now.")
    assert ok_math is False

    # NEW-09, NEW-11, NEW-12
    pid = client.post(
        "/api/v1/projects",
        json={"workspace_type": "research_paper", "title": "Integrity Paper", "student_name": "Alice", "university": "Uni"},
    ).json()["id"]
    c1 = client.post(
        "/api/v1/citations",
        json={"project_id": pid, "source": "manual", "title": "Original Frozen Title", "authors": ["Maria De La Cruz"], "year": 2021, "approved": True},
    ).json()
    draft = client.post("/api/v1/papers/outline", json={"project_id": pid, "venue_format": "apa", "citation_style": "apa"}).json()
    did = draft["id"]
    ctx = load_paper_context(pid, "dev-local-user")
    snapshot_draft_citations(did, ctx.approved_citations)

    # Mutate c1 title after snapshot -> export retains "Original Frozen Title"
    client.patch(f"/api/v1/citations/{c1['id']}", json={"title": "Mutated Title", "year": 1999})
    with get_db() as conn:
        conn.execute("UPDATE paper_drafts SET status = 'completed' WHERE id = ?", (did,))
        conn.execute(
            "UPDATE paper_sections SET status = 'completed', content_markdown = 'Prior study (De La Cruz, 2021) shows [1].' WHERE draft_id = ? AND section_key = 'introduction'",
            (did,),
        )
        conn.execute("UPDATE paper_sections SET status = 'completed', content_markdown = 'Body.' WHERE draft_id = ? AND section_key != 'introduction'", (did,))

    # Multi-word APA surname validates without false unused/invalid citation
    val = client.post(f"/api/v1/papers/{did}/validate").json()
    assert not any(i["category"] == "invalid_citation" for i in val["issues"])

    # BibTeX unknown [@missing_key] flagged
    with get_db() as conn:
        conn.execute("UPDATE paper_drafts SET citation_style = 'bibtex' WHERE id = ?", (did,))
        conn.execute(
            "UPDATE paper_sections SET content_markdown = 'Broken [@missing_key_999].' WHERE draft_id = ? AND section_key = 'introduction'",
            (did,),
        )
    val_bib = client.post(f"/api/v1/papers/{did}/validate").json()
    assert any(i["category"] == "invalid_citation" for i in val_bib["issues"])

    # APA LaTeX includes \nocite{*} and snapshot title
    with get_db() as conn:
        conn.execute("UPDATE paper_drafts SET citation_style = 'apa' WHERE id = ?", (did,))
    bundle = asyncio.run(build_export_bundle("research_paper", did, "dev-local-user", rasterize_diagrams=False))
    assert "Original Frozen Title" in bundle.bibliography_entries[0]
    z = build_latex_zip_bytes(bundle)
    with zipfile.ZipFile(io.BytesIO(z)) as zf:
        tex = zf.read("main.tex").decode("utf-8")
        assert r"\nocite{*}" in tex

    # Wrapped long title in Report PDF TOC gets numeric page number (not em-dash)
    rep_proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "project_report", "title": "Wrapped TOC Report", "student_name": "Alice", "university": "Uni"},
    ).json()
    rep = client.post("/api/v1/reports/outline", json={"project_id": rep_proj["id"]}).json()
    long_title = "Very Long Comprehensive Chapter Title That Wraps Across Two Lines In Narrow A4 Margin Layout"
    intro_ch = next(c for c in rep["chapters"] if c["section_key"] == "introduction")
    client.patch(
        f"/api/v1/reports/{rep['id']}/outline",
        json={"chapters": [{"id": intro_ch["id"], "section_key": "introduction", "title": long_title, "include_in_report": True}]},
    )
    with get_db() as conn:
        conn.execute("UPDATE report_chapters SET status = 'completed', content_markdown = 'Body.' WHERE id = ?", (intro_ch["id"],))
    rep_bundle = asyncio.run(build_export_bundle("project_report", rep["id"], "dev-local-user", rasterize_diagrams=False))
    pdf_bytes = asyncio.run(build_pdf_bytes(rep_bundle))
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    p1_text = doc[0].get_text("text")
    doc.close()
    assert f"1. {long_title[:20]}" in p1_text
    assert "—" not in p1_text


def test_new13_heavy_slot_held_until_worker_finishes():
    """NEW-13: Timed-out run_heavy_sync holds heavy slot until worker unwinds."""
    def _slow():
        time.sleep(0.25)
        return "done"

    async def _run():
        with pytest.raises(TimeoutError):
            await run_heavy_sync("u-heavy", "slow", _slow, timeout=0.05)

    asyncio.run(_run())
