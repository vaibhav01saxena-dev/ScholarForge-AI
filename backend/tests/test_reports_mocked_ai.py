import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import ensure_storage_dirs, init_db
from app.main import app
from app.services.llm_service import (
    LLMConfigurationError,
    LLMRateLimitError,
    LLMResponse,
    resolve_provider,
)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "gemini_api_key", "test-secret-do-not-leak")
    ensure_storage_dirs(tmp_path)
    init_db(tmp_path / "scholarforge.db")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 4000)) as test_client:
        yield test_client


def _seed_project_with_evidence(client: TestClient) -> str:
    proj = client.post(
        "/api/v1/projects",
        json={
            "workspace_type": "project_report",
            "title": "ScholarForge Report Engine",
            "problem_statement": "Manual academic formatting is error-prone.",
            "objectives": "Automate structured project reporting.",
            "tech_stack": "Next.js, FastAPI, SQLite",
            "student_name": "Alice Smith",
            "university": "Tech University",
            "department": "Computer Science",
            "supervisor_name": "Dr. Bob",
        },
    ).json()
    project_id = proj["id"]

    # Attach a ZIP repo analysis
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("repo/README.md", "# ScholarForge\nReport builder")
        zf.writestr("repo/requirements.txt", "fastapi\n")
        zf.writestr(
            "repo/main.py",
            "@app.get('/reports')\ndef get_reports():\n    return []\n",
        )
    client.post(
        "/api/v1/repositories/upload-zip",
        data={
            "workspace_type": "project_report",
            "project_id": project_id,
            "authorized": "true",
        },
        files={"file": ("repo.zip", buf.getvalue(), "application/zip")},
    )

    # Attach a valid PNG screenshot
    import fitz

    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), False)
    png_bytes = pix.tobytes("png")
    up_res = client.post(
        "/api/v1/screenshots/upload",
        data={
            "title": "Workspace UI",
            "description": "Main report workspace",
            "workspace_type": "project_report",
            "project_id": project_id,
        },
        files={"file": ("ui.png", png_bytes, "image/png")},
    )
    assert up_res.status_code == 201
    return project_id


def test_ai_status_never_exposes_keys(client: TestClient):
    res = client.get("/api/v1/ai/status")
    assert res.status_code == 200
    body = res.json()
    assert body["gemini"]["configured"] is True
    assert "test-secret-do-not-leak" not in res.text


def test_missing_api_key_raises_config_error(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    with pytest.raises(LLMConfigurationError):
        resolve_provider("auto")


def test_outline_generation_customization_and_mocked_chapter_generation(
    client: TestClient, monkeypatch
):
    project_id = _seed_project_with_evidence(client)

    # 1. Generate editable outline
    outline_res = client.post(
        "/api/v1/reports/outline",
        json={
            "project_id": project_id,
            "tone": "formal_academic",
            "target_pages": 20,
            "content_length": "concise",
        },
    )
    assert outline_res.status_code == 201
    draft = outline_res.json()
    draft_id = draft["id"]
    assert len(draft["chapters"]) >= 10

    # Keep only Title Page, System Architecture, Implementation, Conclusion (fast test)
    keep_keys = {"title_page", "system_architecture", "implementation", "conclusion"}
    kept = [
        {
            "id": c["id"],
            "section_key": c["section_key"],
            "title": c["title"],
            "include_in_report": c["section_key"] in keep_keys,
        }
        for c in draft["chapters"]
    ]
    patch_out = client.patch(
        f"/api/v1/reports/{draft_id}/outline",
        json={"chapters": kept},
    )
    assert patch_out.status_code == 200

    # 2. Mock LLM service (no real API calls)
    async def _mock_generate_text(**kwargs):
        return LLMResponse(
            text="Grounded academic prose based strictly on provided context.",
            provider="gemini",
            model="gemini-2.5-flash",
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
        )

    monkeypatch.setattr(
        "app.services.report_generator.generate_text", _mock_generate_text
    )

    gen_res = client.post(f"/api/v1/reports/{draft_id}/generate", json={"provider": "gemini"})
    assert gen_res.status_code == 200

    # Poll until background task completes
    final_draft = None
    for _ in range(30):
        poll = client.get(f"/api/v1/reports/{draft_id}").json()
        if poll["status"] != "generating":
            final_draft = poll
            break
        time.sleep(0.1)

    assert final_draft is not None
    assert final_draft["status"] == "completed"
    # 3 LLM chapters * 100 prompt / 50 completion; Title Page is deterministic (0 tokens)
    assert final_draft["total_prompt_tokens"] == 300
    assert final_draft["total_completion_tokens"] == 150

    arch_ch = next(
        c for c in final_draft["chapters"] if c["section_key"] == "system_architecture"
    )
    assert "flowchart TD" in arch_ch["mermaid_diagram"]
    assert "GET /reports" in arch_ch["mermaid_diagram"]

    impl_ch = next(
        c for c in final_draft["chapters"] if c["section_key"] == "implementation"
    )
    assert len(impl_ch["placed_screenshots"]) == 1
    assert "Figure 3.1" in impl_ch["placed_screenshots"][0]["figure_label"]

    # 3. Regenerate single chapter & manual edit
    regen_res = client.post(
        f"/api/v1/reports/{draft_id}/chapters/{arch_ch['id']}/regenerate",
        json={"provider": "gemini"},
    )
    assert regen_res.status_code == 200

    edit_res = client.patch(
        f"/api/v1/reports/{draft_id}/chapters/{arch_ch['id']}",
        json={"content_markdown": "Manually refined architecture text."},
    )
    assert edit_res.status_code == 200
    edited_arch = next(
        c for c in edit_res.json()["chapters"] if c["id"] == arch_ch["id"]
    )
    assert edited_arch["content_markdown"] == "Manually refined architecture text."


def test_rate_limit_failure_and_retry(client: TestClient, monkeypatch):
    project_id = _seed_project_with_evidence(client)
    draft = client.post(
        "/api/v1/reports/outline", json={"project_id": project_id}
    ).json()
    draft_id = draft["id"]

    # Keep only 1 LLM chapter for deterministic failure/retry test
    kept = [
        {
            "id": c["id"],
            "section_key": c["section_key"],
            "title": c["title"],
            "include_in_report": c["section_key"] == "introduction",
        }
        for c in draft["chapters"]
    ]
    client.patch(f"/api/v1/reports/{draft_id}/outline", json={"chapters": kept})

    async def _mock_rate_limit(**kwargs):
        raise LLMRateLimitError("Rate limit 429")

    monkeypatch.setattr(
        "app.services.report_generator.generate_text", _mock_rate_limit
    )
    client.post(f"/api/v1/reports/{draft_id}/generate", json={"provider": "gemini"})

    failed_draft = None
    for _ in range(20):
        poll = client.get(f"/api/v1/reports/{draft_id}").json()
        if poll["status"] != "generating":
            failed_draft = poll
            break
        time.sleep(0.1)

    assert failed_draft is not None
    assert failed_draft["status"] == "partial_failure"
    intro_ch = next(
        c for c in failed_draft["chapters"] if c["section_key"] == "introduction"
    )
    assert intro_ch["status"] == "failed"
    assert "429" in intro_ch["error_message"]

    # Now retry with working mocked LLM
    async def _mock_ok(**kwargs):
        return LLMResponse(
            text="Recovered chapter content.",
            provider="gemini",
            model="gemini-2.5-flash",
            prompt_tokens=40,
            completion_tokens=20,
            total_tokens=60,
        )

    monkeypatch.setattr("app.services.report_generator.generate_text", _mock_ok)
    client.post(f"/api/v1/reports/{draft_id}/retry-failed", json={"provider": "gemini"})

    recovered = None
    for _ in range(20):
        poll = client.get(f"/api/v1/reports/{draft_id}").json()
        if poll["status"] != "generating":
            recovered = poll
            break
        time.sleep(0.1)

    assert recovered is not None
    assert recovered["status"] == "completed"


def test_interrupted_generation_recovery_preserves_completed(client: TestClient):
    """Verify startup recovery unsticks 'generating' drafts, preserves completed chapters, and marks interrupted ones failed."""
    from app.db.database import get_db, recover_interrupted_generations

    project_id = _seed_project_with_evidence(client)
    draft = client.post("/api/v1/reports/outline", json={"project_id": project_id}).json()
    draft_id = draft["id"]
    ch0 = draft["chapters"][0]["id"]
    ch1 = draft["chapters"][1]["id"]

    with get_db() as conn:
        conn.execute("UPDATE report_drafts SET status = 'generating' WHERE id = ?", (draft_id,))
        conn.execute(
            "UPDATE report_chapters SET status = 'completed', content_markdown = 'Kept text' WHERE id = ?",
            (ch0,),
        )
        conn.execute(
            "UPDATE report_chapters SET status = 'generating' WHERE id = ?",
            (ch1,),
        )

    res = recover_interrupted_generations()
    assert res["reports"] >= 1

    after = client.get(f"/api/v1/reports/{draft_id}").json()
    assert after["status"] == "partial_failure"
    c0_after = next(c for c in after["chapters"] if c["id"] == ch0)
    c1_after = next(c for c in after["chapters"] if c["id"] == ch1)
    assert c0_after["status"] == "completed"
    assert c0_after["content_markdown"] == "Kept text"
    assert c1_after["status"] == "failed"
    assert "interrupted" in c1_after["error_message"].lower()

