"""Phase R5 regression tests: JOB-01, JOB-02, JOB-04, JOB-06, JOB-07, JOB-08, JOB-09, JOB-10, AI-08."""
import asyncio
import time
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import get_db, recover_interrupted_generations
from app.main import app
from app.services.job_lifecycle import drain_active_ai_tasks, register_active_task, unregister_active_task
from app.services.llm_service import (
    LLMAuthError,
    LLMContentFilterError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponse,
    LLMTruncatedError,
    _call_gemini,
    _call_openai,
    generate_text,
    reset_provider_cooldowns,
)
from app.services.usage_limits import (
    finish_ai_job,
    release_tokens,
    reserve_ai_job,
    reserve_tokens,
    settle_tokens,
)


@pytest.fixture()
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.55", 50000)) as c:
        yield c


def _seed_report_with_two_chapters(client: TestClient) -> tuple[str, str, list[str]]:
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "project_report", "title": "R5 Report Test"},
    ).json()
    draft = client.post("/api/v1/reports/outline", json={"project_id": proj["id"]}).json()
    kept = [
        {
            "id": c["id"],
            "section_key": c["section_key"],
            "title": c["title"],
            "include_in_report": c["section_key"] in {"abstract", "introduction"},
        }
        for c in draft["chapters"]
    ]
    updated = client.patch(f"/api/v1/reports/{draft['id']}/outline", json={"chapters": kept}).json()
    included_ids = [c["id"] for c in updated["chapters"] if c["include_in_report"]]
    return proj["id"], draft["id"], included_ids


def _poll_report(client: TestClient, draft_id: str) -> dict:
    for _ in range(40):
        res = client.get(f"/api/v1/reports/{draft_id}").json()
        if res["status"] != "generating":
            return res
        time.sleep(0.05)
    return client.get(f"/api/v1/reports/{draft_id}").json()


def test_job09_provider_readiness_checked_before_quota(client: TestClient):
    """JOB-09: Missing API key must fail 400 before charging daily generation quota or creating ai_jobs."""
    _, draft_id, _ = _seed_report_with_two_chapters(client)
    before = client.get("/api/v1/usage").json()["generations_used"]

    res = client.post(f"/api/v1/reports/{draft_id}/generate", json={"provider": "gemini"})
    assert res.status_code == 400
    after = client.get("/api/v1/usage").json()["generations_used"]
    assert after == before

    with get_db() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM ai_jobs WHERE draft_id = ?", (draft_id,)).fetchone()[0]
    assert jobs == 0


def test_job01_job02_unexpected_exception_and_accurate_completion(client: TestClient, monkeypatch):
    """JOB-01 & JOB-02: Unexpected worker crash never leaves generating; 0/2 -> failed, 1/2 -> partial_failure, empty retry -> 400."""
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    _, draft_id, inc_ids = _seed_report_with_two_chapters(client)

    async def _boom(**kwargs):
        raise RuntimeError("Unexpected boom")

    monkeypatch.setattr("app.api.reports.generate_single_chapter", _boom)
    start = client.post(f"/api/v1/reports/{draft_id}/generate", json={"provider": "gemini"})
    assert start.status_code == 200
    final = _poll_report(client, draft_id)
    assert final["status"] == "failed"
    assert all(c["status"] == "failed" for c in final["chapters"] if c["include_in_report"])

    # Now mock 1 success + 1 failure -> partial_failure
    calls = {"n": 0}

    async def _half_ok(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "status": "completed",
                "content_markdown": "Recovered abstract.",
                "mermaid_diagram": "",
                "placed_screenshots": [],
                "missing_flags": [],
                "error_message": "",
                "prompt_tokens": 12,
                "completion_tokens": 8,
            }
        return {
            "status": "failed",
            "content_markdown": "",
            "mermaid_diagram": "",
            "placed_screenshots": [],
            "missing_flags": [],
            "error_message": "Simulated failure",
            "prompt_tokens": 0,
            "completion_tokens": 0,
        }

    monkeypatch.setattr("app.api.reports.generate_single_chapter", _half_ok)
    retry1 = client.post(f"/api/v1/reports/{draft_id}/retry-failed", json={"provider": "gemini"})
    assert retry1.status_code == 200
    mid = _poll_report(client, draft_id)
    assert mid["status"] == "partial_failure"

    # Retry remaining failed chapter -> completed
    async def _all_ok(**kwargs):
        return {
            "status": "completed",
            "content_markdown": "Recovered introduction.",
            "mermaid_diagram": "",
            "placed_screenshots": [],
            "missing_flags": [],
            "error_message": "",
            "prompt_tokens": 15,
            "completion_tokens": 10,
        }

    monkeypatch.setattr("app.api.reports.generate_single_chapter", _all_ok)
    retry2 = client.post(f"/api/v1/reports/{draft_id}/retry-failed", json={"provider": "gemini"})
    assert retry2.status_code == 200
    done = _poll_report(client, draft_id)
    assert done["status"] == "completed"

    # Empty retry rejected with 400 BEFORE charging quota
    before_q = client.get("/api/v1/usage").json()["generations_used"]
    empty_retry = client.post(f"/api/v1/reports/{draft_id}/retry-failed", json={"provider": "gemini"})
    assert empty_retry.status_code == 400
    assert client.get("/api/v1/usage").json()["generations_used"] == before_q


def test_job04_job10_duplicate_and_concurrency_reservations(client: TestClient, monkeypatch):
    """JOB-04 & JOB-10: Active job blocks duplicate, delete_project, delete_document, and enforces user/global caps."""
    monkeypatch.setattr(settings, "max_concurrent_jobs_per_user", 1)
    proj_id, draft_id, _ = _seed_report_with_two_chapters(client)

    att1 = reserve_ai_job("dev-local-user", "project_report", draft_id, "generate")
    try:
        # Duplicate on same draft -> 409
        with pytest.raises(HTTPException) as dup_exc:
            reserve_ai_job("dev-local-user", "project_report", draft_id, "generate")
        assert dup_exc.value.status_code == 409

        # API generate also returns 409 without charging quota
        before_q = client.get("/api/v1/usage").json()["generations_used"]
        dup_api = client.post(f"/api/v1/reports/{draft_id}/generate", json={"provider": "gemini"})
        assert dup_api.status_code == 409
        assert client.get("/api/v1/usage").json()["generations_used"] == before_q

        # Delete document & project blocked with 409 while job running
        del_doc = client.delete(f"/api/v1/documents/project_report/{draft_id}")
        assert del_doc.status_code == 409
        del_proj = client.delete(f"/api/v1/projects/{proj_id}")
        assert del_proj.status_code == 409

        # Per-user concurrent cap -> 429
        with pytest.raises(HTTPException) as user_exc:
            reserve_ai_job("dev-local-user", "project_report", f"other-{uuid4().hex[:6]}", "generate")
        assert user_exc.value.status_code == 429
    finally:
        finish_ai_job(att1, "completed")


def test_job06_cancel_skips_refinement_and_startup_recovery(client: TestClient, monkeypatch):
    """JOB-06: Cancellation skips auto-refinement; startup recovery clears running ai_jobs & reserved tokens."""
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    _, draft_id, inc_ids = _seed_report_with_two_chapters(client)

    refine_called = {"n": 0}

    async def _gen_and_cancel(**kwargs):
        # Trigger cancel_requested mid-chapter before refinement runs
        with get_db() as conn:
            conn.execute("UPDATE report_drafts SET cancel_requested = 1 WHERE id = ?", (draft_id,))
        return {
            "status": "completed",
            "content_markdown": "In today's rapidly evolving landscape, this system plays a pivotal role.",
            "mermaid_diagram": "",
            "placed_screenshots": [],
            "missing_flags": [],
            "error_message": "",
            "prompt_tokens": 20,
            "completion_tokens": 10,
        }

    async def _mock_auto_ref(**kwargs):
        refine_called["n"] += 1
        return "Refined", 5, 5

    monkeypatch.setattr("app.api.reports.generate_single_chapter", _gen_and_cancel)
    monkeypatch.setattr("app.api.reports.auto_refine_section_text", _mock_auto_ref)

    client.post(f"/api/v1/reports/{draft_id}/generate", json={"provider": "gemini"})
    final = _poll_report(client, draft_id)
    assert final["status"] == "cancelled"
    assert refine_called["n"] == 0

    # Simulate interrupted job + reserved tokens before restart
    att = reserve_ai_job("dev-local-user", "project_report", draft_id, "generate")
    tok_res = reserve_tokens("dev-local-user", 500, attempt_id=att)
    with get_db() as conn:
        conn.execute("UPDATE report_drafts SET status = 'generating' WHERE id = ?", (draft_id,))

    recover_interrupted_generations()
    with get_db() as conn:
        job_row = conn.execute("SELECT status FROM ai_jobs WHERE attempt_id = ?", (att,)).fetchone()
        tok_row = conn.execute("SELECT status, settled_tokens FROM token_reservations WHERE id = ?", (tok_res,)).fetchone()
        draft_row = conn.execute("SELECT status FROM report_drafts WHERE id = ?", (draft_id,)).fetchone()
    assert job_row["status"] == "interrupted"
    assert tok_row["status"] == "settled"
    assert tok_row["settled_tokens"] == 500
    assert draft_row["status"] in {"interrupted", "partial_failure"}

    # Verify drain_active_ai_tasks cancels active asyncio task
    async def _drain_test():
        t = asyncio.create_task(asyncio.sleep(10))
        register_active_task("drain-test-id", t)
        await drain_active_ai_tasks(timeout_s=1.0)
        unregister_active_task("drain-test-id")
        assert t.done()

    asyncio.run(_drain_test())


def test_job07_token_reservation_settlement_and_release(client: TestClient, monkeypatch):
    """JOB-07: Transactional token reservations block over-budget calls, settle exact usage, and release on failure."""
    monkeypatch.setattr(settings, "daily_token_budget", 100)
    monkeypatch.setattr(settings, "global_daily_token_budget", 1000)

    r1 = reserve_tokens("tok-user", 60)
    with pytest.raises(HTTPException) as exc:
        reserve_tokens("tok-user", 50)
    assert exc.value.status_code == 429

    # Settle r1 with 35 actual tokens -> remaining budget is 65
    settled = settle_tokens(r1, 35)
    assert settled == 35

    r2 = reserve_tokens("tok-user", 60)
    release_tokens(r2)
    # Released reservation restores the 65 budget
    r3 = reserve_tokens("tok-user", 65)
    release_tokens(r3)


def test_job08_refine_all_excludes_non_included_and_preserves_partial_edits(client: TestClient, monkeypatch):
    """JOB-08: refine-all skips non-included chapters, settles tokens per call, and returns partial_failure on mid-batch error."""
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    _, draft_id, inc_ids = _seed_report_with_two_chapters(client)

    filler = "In today's rapidly evolving landscape, CareerMatch plays a pivotal role."
    with get_db() as conn:
        conn.execute(
            "UPDATE report_chapters SET status = 'completed', content_markdown = ? WHERE draft_id = ?",
            (filler, draft_id),
        )

    calls = {"n": 0}

    async def _partial_refine(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return "Clean refined prose.", 12, 8
        raise RuntimeError("Provider error on second chapter")

    monkeypatch.setattr("app.api.documents.auto_refine_section_text", _partial_refine)

    res = client.post(
        f"/api/v1/documents/project_report/{draft_id}/refine-all",
        json={"provider": "gemini", "force": True},
    )
    assert res.status_code == 200
    body = res.json()
    assert calls["n"] == 2  # Only the 2 included chapters, not excluded chapters
    assert body["status"] == "partial_failure"
    assert body["refined_count"] == 1
    assert body["failed_count"] == 1
    assert len(body["failed_sections"]) == 1
    assert client.get("/api/v1/usage").json()["tokens_used"] == 20


def test_ai08_provider_error_classification_and_cooldown(monkeypatch):
    """AI-08: Auth 401/403, 429 cooldown, MAX_TOKENS truncation, SAFETY content filter, and malformed JSON."""
    reset_provider_cooldowns()
    monkeypatch.setattr(settings, "gemini_api_key", "mock-key")
    monkeypatch.setattr(settings, "openai_api_key", "mock-key")

    # 1. Gemini 403 -> LLMAuthError (no retry)
    class _Client403:
        def __init__(self, *a, **kw):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, *a, **kw):
            return httpx.Response(403, text="Forbidden")

    monkeypatch.setattr("app.services.llm_service.httpx.AsyncClient", _Client403)
    with pytest.raises(LLMAuthError):
        asyncio.run(_call_gemini("s", "u", 0.2, 50))

    # 2. Gemini SAFETY -> LLMContentFilterError
    class _ClientSafety:
        def __init__(self, *a, **kw):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, *a, **kw):
            return httpx.Response(
                200,
                json={"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]},
            )

    monkeypatch.setattr("app.services.llm_service.httpx.AsyncClient", _ClientSafety)
    with pytest.raises(LLMContentFilterError):
        asyncio.run(_call_gemini("s", "u", 0.2, 50))

    # 3. Gemini MAX_TOKENS -> LLMTruncatedError
    class _ClientTrunc:
        def __init__(self, *a, **kw):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, *a, **kw):
            return httpx.Response(
                200,
                json={
                    "candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "Partial"}]}}]
                },
            )

    monkeypatch.setattr("app.services.llm_service.httpx.AsyncClient", _ClientTrunc)
    with pytest.raises(LLMTruncatedError):
        asyncio.run(_call_gemini("s", "u", 0.2, 50))

    # 4. OpenAI malformed JSON -> LLMProviderError
    class _ClientBadJson:
        def __init__(self, *a, **kw):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, *a, **kw):
            return httpx.Response(200, content=b"not-json")

    monkeypatch.setattr("app.services.llm_service.httpx.AsyncClient", _ClientBadJson)
    with pytest.raises(LLMProviderError):
        asyncio.run(_call_openai("s", "u", 0.2, 50))

    # 5. OpenAI 429 activates provider cooldown
    class _Client429:
        def __init__(self, *a, **kw):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, *a, **kw):
            return httpx.Response(429, headers={"Retry-After": "30"}, text="rate limit")

    monkeypatch.setattr("app.services.llm_service.httpx.AsyncClient", _Client429)
    with pytest.raises(LLMRateLimitError):
        asyncio.run(generate_text(system_prompt="s", user_prompt="u", provider="openai"))
    # Subsequent call fails fast from cooldown without hitting HTTP
    with pytest.raises(LLMRateLimitError, match="cooldown"):
        asyncio.run(generate_text(system_prompt="s", user_prompt="u", provider="openai"))
    reset_provider_cooldowns()
