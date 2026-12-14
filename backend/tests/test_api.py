import fitz
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import ensure_storage_dirs, init_db
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    ensure_storage_dirs(tmp_path)
    init_db(tmp_path / "scholarforge.db")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 4000)) as test_client:
        yield test_client


def _make_sample_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595.28, height=841.89)  # A4
    page.insert_text((72, 72), "1. Introduction", fontsize=16)
    page.insert_text(
        (72, 110),
        "This paper investigates automated formatting [1] and structural analysis [2].",
        fontsize=11,
    )
    page.insert_text((72, 145), "1.1 Background", fontsize=13)
    page.insert_text(
        (72, 175),
        "Previous work (Smith, 2023) established baseline guidelines.",
        fontsize=11,
    )
    data = doc.tobytes()
    doc.close()
    return data


def _make_scanned_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)  # US Letter
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 100), 0)
    pix.clear_with(240)
    page.insert_image(fitz.Rect(72, 72, 272, 272), pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


def test_health_and_status(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    status_res = client.get("/api/v1/status")
    assert status_res.status_code == 200
    assert status_res.json()["storage"]["database"] == "sqlite"


def test_pdf_upload_validation(client: TestClient):
    # Reject non-PDF extension
    res = client.post(
        "/api/v1/references/upload",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert res.status_code == 400

    # Reject fake PDF without %PDF- magic bytes
    res = client.post(
        "/api/v1/references/upload",
        files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
    )
    assert res.status_code == 400


def test_pdf_extraction_edit_preview_and_delete(client: TestClient):
    pdf_bytes = _make_sample_pdf_bytes()
    res = client.post(
        "/api/v1/references/upload",
        data={"workspace_scope": "research_paper"},
        files={"file": ("../../evil name.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 201
    body = res.json()
    ref_id = body["id"]
    assert body["page_count"] == 1
    assert body["is_scanned"] is False
    assert "evil_name.pdf" in body["original_filename"]
    profile = body["template_profile"]
    assert profile["page_dimensions"]["paper_size"] == "A4"
    assert profile["typography"]["body_font_size_pt"] == 11.0
    assert len(profile["detected_sections"]) >= 2

    # Preview file inline
    preview_res = client.get(f"/api/v1/references/{ref_id}/file")
    assert preview_res.status_code == 200
    assert preview_res.headers["content-type"] == "application/pdf"
    assert preview_res.headers["x-content-type-options"] == "nosniff"

    # Edit detected structure
    edited_sections = [
        {"id": "sec-custom", "level": 1, "number": "01", "title": "Edited Chapter", "page": 1}
    ]
    patch_res = client.patch(
        f"/api/v1/references/{ref_id}/structure",
        json={"document_class": "project_report", "detected_sections": edited_sections},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["template_profile"]["detected_sections"][0]["title"] == "Edited Chapter"

    # Delete
    del_res = client.delete(f"/api/v1/references/{ref_id}")
    assert del_res.status_code == 204
    assert client.get(f"/api/v1/references/{ref_id}").status_code == 404


def test_scanned_pdf_detection(client: TestClient):
    scanned_bytes = _make_scanned_pdf_bytes()
    res = client.post(
        "/api/v1/references/upload",
        files={"file": ("scan.pdf", scanned_bytes, "application/pdf")},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["is_scanned"] is True
    assert len(body["template_profile"]["extraction_limitations"]) >= 1


def test_project_persistence_isolation_and_supporting_docs(client: TestClient):
    # Upload a reference to associate
    ref_res = client.post(
        "/api/v1/references/upload",
        files={"file": ("ref.pdf", _make_sample_pdf_bytes(), "application/pdf")},
    )
    ref_id = ref_res.json()["id"]

    # Create a Project Report
    rep_res = client.post(
        "/api/v1/projects",
        json={
            "workspace_type": "project_report",
            "title": "Edge Vision Attendance",
            "objectives": "Real-time classroom attendance",
            "problem_statement": "Manual roll calls waste time",
            "tech_stack": "Next.js, FastAPI, OpenCV",
            "implemented_features": "Camera capture, SQLite persistence",
            "student_name": "Jane Doe",
            "university": "State University",
            "supervisor_name": "Dr. Alan",
            "custom_instructions": "Use formal IEEE tone",
            "reference_ids": [ref_id],
        },
    )
    assert rep_res.status_code == 201
    rep_id = rep_res.json()["id"]
    assert rep_res.json()["reference_ids"] == [ref_id]

    # Create a Research Paper
    pap_res = client.post(
        "/api/v1/projects",
        json={"workspace_type": "research_paper", "title": "Sparse Attention Study"},
    )
    assert pap_res.status_code == 201

    # Verify strict module separation
    reports = client.get("/api/v1/projects?workspace_type=project_report").json()
    papers = client.get("/api/v1/projects?workspace_type=research_paper").json()
    assert len(reports) == 1 and reports[0]["title"] == "Edge Vision Attendance"
    assert len(papers) == 1 and papers[0]["title"] == "Sparse Attention Study"

    # Upload supporting doc isolated to rep_id
    sup_res = client.post(
        f"/api/v1/projects/{rep_id}/supporting-docs",
        data={"notes": "Architecture notes"},
        files={"file": ("notes.md", b"# Architecture\nDetails", "text/markdown")},
    )
    assert sup_res.status_code == 201
    doc_id = sup_res.json()["id"]

    # Delete supporting doc
    del_sup = client.delete(f"/api/v1/projects/{rep_id}/supporting-docs/{doc_id}")
    assert del_sup.status_code == 204
