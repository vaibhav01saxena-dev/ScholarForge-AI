"""Offline R4 reliability tests (JOB-03, JOB-05, OPS-03, UI-06, UI-11)."""
import asyncio
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import get_db
from app.main import app
from app.services.export_engine import build_export_bundle


@pytest.fixture
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as c:
        yield c


def _create_project(client: TestClient, workspace_type: str, title: str) -> str:
    res = client.post(
        "/api/v1/projects",
        json={"workspace_type": workspace_type, "title": title, "objectives": "Test objectives"},
    )
    assert res.status_code == 201
    return res.json()["id"]


def test_job05_independent_sibling_rename_and_duplicate_status(client: TestClient):
    pid = _create_project(client, "project_report", "Original Project")
    out = client.post("/api/v1/reports/outline", json={"project_id": pid})
    assert out.status_code == 201
    d1 = out.json()["id"]

    # Simulate active generation on d1, then duplicate -> copy must NOT be generating
    with get_db() as conn:
        conn.execute("UPDATE report_drafts SET status = 'generating' WHERE id = ?", (d1,))
    dup = client.post(f"/api/v1/documents/project_report/{d1}/duplicate")
    assert dup.status_code == 201
    d2 = dup.json()["draft_id"]
    assert dup.json()["status"] == "partial_failure"
    assert dup.json()["title"] == "Original Project (Copy)"

    # Rename d2 only; d1 and project must keep Original Project
    ren = client.patch(f"/api/v1/documents/project_report/{d2}/rename", json={"title": "Renamed Sibling"})
    assert ren.status_code == 200
    assert ren.json()["title"] == "Renamed Sibling"

    docs = {d["draft_id"]: d for d in client.get("/api/v1/documents").json()}
    assert docs[d1]["title"] == "Original Project"
    assert docs[d2]["title"] == "Renamed Sibling"

    bundle1 = asyncio.run(build_export_bundle("project_report", d1, rasterize_diagrams=False))
    bundle2 = asyncio.run(build_export_bundle("project_report", d2, rasterize_diagrams=False))
    assert bundle1.title == "Original Project"
    assert bundle2.title == "Renamed Sibling"

    # Whitespace-only rename rejected (UI-11)
    bad_ren = client.patch(f"/api/v1/documents/project_report/{d2}/rename", json={"title": "   "})
    assert bad_ren.status_code == 422


def test_job03_manual_edit_protection_version_snapshots_and_revision_conflict(client: TestClient, monkeypatch):
    pid = _create_project(client, "project_report", "Manual Edit Guard")
    out = client.post("/api/v1/reports/outline", json={"project_id": pid})
    draft = out.json()
    did = draft["id"]
    ch0 = draft["chapters"][0]
    cid = ch0["id"]

    # Exclude all chapters except the first for a fast test
    upd = client.patch(
        f"/api/v1/reports/{did}/outline",
        json={
            "expected_revision": draft["revision"],
            "chapters": [
                {
                    "id": c["id"],
                    "section_key": c["section_key"],
                    "title": c["title"],
                    "include_in_report": (c["id"] == cid),
                }
                for c in draft["chapters"]
            ],
        },
    )
    assert upd.status_code == 200
    new_rev = upd.json()["revision"]

    # Stale expected_revision rejected with 409
    stale = client.patch(
        f"/api/v1/reports/{did}/outline",
        json={"expected_revision": draft["revision"], "chapters": []},
    )
    assert stale.status_code == 409

    # Manual edit marks content and bumps chapter revision
    edit = client.patch(
        f"/api/v1/reports/{did}/chapters/{cid}",
        json={"content_markdown": "Manual sentinel prose."},
    )
    assert edit.status_code == 200
    ch_rev = edit.json()["chapters"][0]["revision"]

    # Stale chapter edit rejected with 409
    stale_ch = client.patch(
        f"/api/v1/reports/{did}/chapters/{cid}",
        json={"content_markdown": "Stale overwrite", "expected_revision": ch_rev - 1},
    )
    assert stale_ch.status_code == 409

    # Mark chapter completed; default generate (overwrite_existing=False) preserves it
    with get_db() as conn:
        conn.execute("UPDATE report_chapters SET status = 'completed' WHERE id = ?", (cid,))

    async def _fake_gen(**kwargs):
        return {
            "status": "completed",
            "content_markdown": "Regenerated AI text.",
            "mermaid_diagram": "",
            "placed_screenshots": [],
            "missing_flags": [],
            "error_message": "",
            "prompt_tokens": 10,
            "completion_tokens": 10,
        }

    from app.core.config import settings
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    monkeypatch.setattr("app.api.reports.generate_single_chapter", _fake_gen)
    gen_keep = client.post(
        f"/api/v1/reports/{did}/generate",
        json={"provider": "gemini", "overwrite_existing": False},
    )
    assert gen_keep.status_code == 200
    assert client.get(f"/api/v1/reports/{did}").json()["chapters"][0]["content_markdown"] == "Manual sentinel prose."

    # Explicit overwrite_existing=True snapshots manual prose before replacing
    gen_over = client.post(
        f"/api/v1/reports/{did}/generate",
        json={"provider": "gemini", "overwrite_existing": True},
    )
    assert gen_over.status_code == 200
    versions = client.get(f"/api/v1/versions/project_report/{did}/{cid}").json()
    assert any(v["content_markdown"] == "Manual sentinel prose." for v in versions)


def test_ops03_cascading_cleanup_preserves_shared_and_unrelated_files(client: TestClient):
    p1 = _create_project(client, "research_paper", "Paper One")
    p2 = _create_project(client, "research_paper", "Paper Two")

    c1 = client.post(
        "/api/v1/citations",
        json={"project_id": p1, "source": "manual", "title": "Cit 1", "authors": ["A"], "year": 2025},
    ).json()["id"]
    c2 = client.post(
        "/api/v1/citations",
        json={"project_id": p2, "source": "manual", "title": "Cit 2", "authors": ["B"], "year": 2025},
    ).json()["id"]

    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Citation full text sample.")
    pdf_bytes = doc.tobytes()
    doc.close()

    up1 = client.post(
        f"/api/v1/citations/{c1}/upload-pdf",
        files={"file": ("cit1.pdf", pdf_bytes, "application/pdf")},
    )
    up2 = client.post(
        f"/api/v1/citations/{c2}/upload-pdf",
        files={"file": ("cit2.pdf", pdf_bytes, "application/pdf")},
    )
    assert up1.status_code == 200 and up2.status_code == 200

    with get_db() as conn:
        p1_pdf = Path(conn.execute("SELECT pdf_path FROM paper_citations WHERE id = ?", (c1,)).fetchone()["pdf_path"])
        p2_pdf = Path(conn.execute("SELECT pdf_path FROM paper_citations WHERE id = ?", (c2,)).fetchone()["pdf_path"])
    assert p1_pdf.exists() and p2_pdf.exists()

    # Create outline + version history on p1
    d1 = client.post("/api/v1/papers/outline", json={"project_id": p1}).json()["id"]
    s1 = client.get(f"/api/v1/papers/{d1}").json()["sections"][0]["id"]
    client.patch(f"/api/v1/papers/{d1}/sections/{s1}", json={"content_markdown": "v1 content"})
    client.patch(f"/api/v1/papers/{d1}/sections/{s1}", json={"content_markdown": "v2 content"})
    assert len(client.get(f"/api/v1/versions/research_paper/{d1}/{s1}").json()) == 1

    # Delete p1 -> removes p1's citation PDF and version history, preserves p2's PDF
    del_res = client.delete(f"/api/v1/projects/{p1}")
    assert del_res.status_code == 204
    assert not p1_pdf.exists()
    assert p2_pdf.exists()
    with get_db() as conn:
        rem_vers = conn.execute(
            "SELECT COUNT(*) FROM section_versions WHERE draft_id = ?", (d1,)
        ).fetchone()[0]
    assert rem_vers == 0
