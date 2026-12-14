import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import ensure_storage_dirs, init_db
from app.main import app
from app.schemas.models import DiscoveredPaper
from app.services.llm_service import LLMResponse
from app.services.research_citations import (
    format_bibliography_entry,
    format_in_text_citation,
)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    ensure_storage_dirs(tmp_path)
    init_db(tmp_path / "scholarforge.db")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 4000)) as test_client:
        yield test_client


def _create_paper_project(client: TestClient) -> str:
    res = client.post(
        "/api/v1/projects",
        json={
            "workspace_type": "research_paper",
            "title": "Grounded Academic Citation Retrieval",
            "student_name": "Jane Doe",
            "university": "State University",
            "department": "AI Lab",
        },
    )
    assert res.status_code == 201
    return res.json()["id"]


def test_deterministic_citation_formatting():
    cit = {
        "title": "Attention Is All You Need",
        "authors": ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar"],
        "year": 2017,
        "doi": "10.5555/3295222.3295349",
        "venue": "NeurIPS",
        "citation_key": "vaswani2017",
    }
    assert format_in_text_citation(1, cit, "ieee") == "[1]"
    assert format_in_text_citation(1, cit, "apa") == "(Vaswani et al., 2017)"
    assert format_in_text_citation(1, cit, "bibtex") == "[@vaswani2017]"
    assert "[1] Ashish Vaswani" in format_bibliography_entry(1, cit, "ieee")
    assert "@article{vaswani2017" in format_bibliography_entry(1, cit, "bibtex")


def test_mocked_citation_search_doi_and_approval(client: TestClient, monkeypatch):
    project_id = _create_paper_project(client)

    async def _mock_search(**kwargs):
        return [
            DiscoveredPaper(
                source="openalex",
                title="Retrieval-Augmented Generation for Knowledge-Intensive NLP",
                authors=["Patrick Lewis", "Ethan Perez"],
                year=2020,
                doi="10.5555/3495724.3496517",
                venue="NeurIPS",
                abstract="RAG combines parametric and non-parametric memory.",
                has_full_text=False,
            )
        ]

    async def _mock_verify(doi: str):
        return DiscoveredPaper(
            source="crossref",
            title="Verified Paper Title",
            authors=["A. Author"],
            year=2023,
            doi=doi,
            venue="IEEE Access",
            abstract="",
            has_full_text=False,
        )

    monkeypatch.setattr("app.api.citations.search_academic_papers", _mock_search)
    monkeypatch.setattr("app.api.citations.verify_doi_crossref", _mock_verify)

    search_res = client.get("/api/v1/citations/search?q=retrieval+augmented")
    assert search_res.status_code == 200
    assert search_res.json()[0]["has_full_text"] is False

    doi_res = client.get("/api/v1/citations/verify-doi?doi=10.1109/ACCESS.2023.1")
    assert doi_res.status_code == 200
    assert doi_res.json()["doi"] == "10.1109/ACCESS.2023.1"

    # Add unapproved citation, then approve it
    add_res = client.post(
        "/api/v1/citations",
        json={
            "project_id": project_id,
            "source": "openalex",
            "title": "Retrieval-Augmented Generation",
            "authors": ["Patrick Lewis"],
            "year": 2020,
            "doi": "10.5555/3495724.3496517",
            "venue": "NeurIPS",
            "abstract": "RAG combines parametric and non-parametric memory.",
            "approved": False,
            "has_full_text": False,
        },
    )
    assert add_res.status_code == 201
    cit_id = add_res.json()["id"]
    assert add_res.json()["approved"] is False

    patch_res = client.patch(f"/api/v1/citations/{cit_id}", json={"approved": True})
    assert patch_res.status_code == 200
    assert patch_res.json()["approved"] is True


def test_paper_generation_separation_and_deterministic_results(
    client: TestClient, monkeypatch
):
    # Ensure project_report project cannot be used in /papers/outline
    rep_proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "project_report", "title": "Report Only"},
    ).json()
    bad_res = client.post(
        "/api/v1/papers/outline",
        json={"project_id": rep_proj["id"]},
    )
    assert bad_res.status_code == 400

    project_id = _create_paper_project(client)
    client.post(
        "/api/v1/citations",
        json={
            "project_id": project_id,
            "source": "manual",
            "title": "Baseline Study",
            "authors": ["A. Researcher"],
            "year": 2023,
            "doi": "10.1000/test",
            "venue": "ICML",
            "abstract": "Baseline abstract.",
            "approved": True,
            "has_full_text": False,
        },
    )

    outline_res = client.post(
        "/api/v1/papers/outline",
        json={
            "project_id": project_id,
            "venue_format": "ieee",
            "citation_style": "ieee",
            "research_questions": "RQ1: Does grounded retrieval reduce hallucination?",
            "datasets": "Internal Benchmark (n=100)",
            "user_results": "Baseline: 72.5\nProposed: 89.1",
            "keywords": "citations, grounding",
            "ai_disclosure": True,
        },
    )
    assert outline_res.status_code == 201
    draft = outline_res.json()
    draft_id = draft["id"]

    # Keep title_keywords, results, references, ai_disclosure (1 LLM call + 3 deterministic)
    keep = {"title_keywords", "results", "references", "ai_disclosure"}
    kept = [
        {
            "id": s["id"],
            "section_key": s["section_key"],
            "title": s["title"],
            "include_in_paper": s["section_key"] in keep,
        }
        for s in draft["sections"]
    ]
    client.patch(f"/api/v1/papers/{draft_id}/outline", json={"sections": kept})

    async def _mock_llm(**kwargs):
        return LLMResponse(
            text="The proposed method achieved 89.1 compared to 72.5 baseline [1].",
            provider="gemini",
            model="gemini-2.5-flash",
            prompt_tokens=90,
            completion_tokens=30,
            total_tokens=120,
        )

    from app.core.config import settings
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    monkeypatch.setattr("app.services.paper_generator.generate_text", _mock_llm)
    client.post(f"/api/v1/papers/{draft_id}/generate", json={"provider": "gemini"})

    final_draft = None
    for _ in range(30):
        poll = client.get(f"/api/v1/papers/{draft_id}").json()
        if poll["status"] != "generating":
            final_draft = poll
            break
        time.sleep(0.1)

    assert final_draft is not None
    assert final_draft["status"] == "completed"
    # Only 1 LLM call (results); title_keywords, references, ai_disclosure are deterministic (0 tokens)
    assert final_draft["total_prompt_tokens"] == 90
    assert final_draft["total_completion_tokens"] == 30

    res_sec = next(s for s in final_draft["sections"] if s["section_key"] == "results")
    assert "| Baseline | 72.5 |" in res_sec["data_table_markdown"]
    assert "xychart-beta" in res_sec["mermaid_chart"]

    ref_sec = next(s for s in final_draft["sections"] if s["section_key"] == "references")
    assert "[1] A. Researcher" in ref_sec["content_markdown"]

    disc_sec = next(
        s for s in final_draft["sections"] if s["section_key"] == "ai_disclosure"
    )
    assert "ScholarForge AI" in disc_sec["content_markdown"]


def test_shared_context_citation_pdf_and_manuscript_validator(client: TestClient):
    import fitz

    project_id = _create_paper_project(client)
    cit = client.post(
        "/api/v1/citations",
        json={
            "project_id": project_id,
            "source": "crossref",
            "title": "Grounded Retrieval Study",
            "authors": ["A. Author"],
            "year": 2024,
            "doi": "10.1000/test2",
            "venue": "ACL",
            "abstract": "Short abstract.",
            "approved": True,
            "has_full_text": False,
        },
    ).json()

    # Upload authorized full-text PDF to citation
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((72, 72), "Full text experimental methodology and findings.")
    pdf_bytes = doc.tobytes()
    doc.close()

    up_res = client.post(
        f"/api/v1/citations/{cit['id']}/upload-pdf",
        files={"file": ("paper.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_res.status_code == 200
    assert up_res.json()["has_full_text"] is True

    # Add a second metadata-only citation and a third unused citation
    for title in ("Metadata Paper", "Unused Paper"):
        client.post(
            "/api/v1/citations",
            json={
                "project_id": project_id,
                "source": "openalex",
                "title": title,
                "authors": ["B. Author"],
                "year": 2023,
                "doi": "10.1000/unused",
                "venue": "EMNLP",
                "abstract": "Abstract only.",
                "approved": True,
                "has_full_text": False,
            },
        )

    draft = client.post(
        "/api/v1/papers/outline",
        json={
            "project_id": project_id,
            "research_questions": "RQ1: Test grounding",
            "experimental_methodology": "Compare A vs B",
            "user_results": "Accuracy: 85.0",
        },
    ).json()
    draft_id = draft["id"]
    intro = next(s for s in draft["sections"] if s["section_key"] == "introduction")
    results = next(s for s in draft["sections"] if s["section_key"] == "results")

    # Inject duplicate heading, prefix leak, invalid citation [99], unsupported claim, and contradictory metric
    client.patch(
        f"/api/v1/papers/{draft_id}/sections/{intro['id']}",
        json={
            "content_markdown": (
                "## Introduction\n"
                "Our schema:UserSchema model achieves 99.4% accuracy and outperforms all baselines [99].\n"
                'As shown in Table 1 [2], accuracy of 85.0% was observed.'
            )
        },
    )
    client.patch(
        f"/api/v1/papers/{draft_id}/sections/{results['id']}",
        json={"content_markdown": "Measured accuracy of 71.2% on test split [1]."},
    )

    val_res = client.post(f"/api/v1/papers/{draft_id}/validate")
    assert val_res.status_code == 200
    val = val_res.json()
    cats = {i["category"] for i in val["issues"]}
    assert "duplicate_heading" in cats
    assert "internal_prefix_leak" in cats
    assert "invalid_citation" in cats
    assert "unused_citations" in cats
    assert "contradictory_numbers" in cats
    assert "exceeds_metadata_evidence" in cats
    assert val["review_ready"] is False
    assert val["human_review_ready"] is False
    assert val["submission_ready"] is False


def test_research_readiness_separates_human_review_and_submission(client: TestClient):
    """Verify [REVIEW REQUIRED] and missing_evidence allow human review if sections exist, but block submission_ready."""
    project_id = _create_paper_project(client)
    draft = client.post(
        "/api/v1/papers/outline",
        json={
            "project_id": project_id,
            "research_questions": "RQ1: Does retrieval improve grounding?",
            "experimental_methodology": "Compare baseline vs grounded pipeline",
        },
    ).json()
    draft_id = draft["id"]
    for sec in draft["sections"]:
        body = "Completed section content."
        if sec["section_key"] == "results":
            body = "[REVIEW REQUIRED: Provide measured evaluation metrics.]"
        client.patch(
            f"/api/v1/papers/{draft_id}/sections/{sec['id']}",
            json={"content_markdown": body, "status": "completed"},
        )

    val_res = client.post(f"/api/v1/papers/{draft_id}/validate")
    assert val_res.status_code == 200
    val = val_res.json()
    cats = {i["category"] for i in val["issues"]}
    assert "unresolved_review_marker" in cats
    assert "missing_evidence" in cats
    assert val["unresolved_review_flags"] >= 1
    assert val["submission_ready"] is False

