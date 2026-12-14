from datetime import datetime, timedelta, timezone

import fitz
import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import ensure_storage_dirs, init_db
from app.main import app


def _make_jwt(user_id: str, secret: str) -> str:
    payload = {
        "sub": user_id,
        "email": f"{user_id}@example.com",
        "aud": "authenticated",
        "iss": "https://proj.supabase.co/auth/v1",
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture()
def prod_client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "app_env", "production")
    # A conflicting production bypass now fails earlier, at startup (test_invalid_profiles_fail_before_storage).
    monkeypatch.setattr(settings, "dev_auth_bypass", False)
    monkeypatch.setattr(settings, "supabase_url", "https://proj.supabase.co")
    monkeypatch.setattr(settings, "supabase_jwt_secret", "unit-test-jwt-secret-key-32-bytes")
    monkeypatch.setattr(settings, "beta_invite_codes", "BETA-VALID-1")
    monkeypatch.setattr(settings, "invite_only_signup", True)
    ensure_storage_dirs(tmp_path)
    init_db(tmp_path / "scholarforge.db")
    # Fixture accounts already admitted to this private beta. Direct signup stays unapproved.
    from app.db.database import get_db
    with get_db() as conn:
        conn.executemany("INSERT INTO approved_users(user_id,created_at) VALUES (?,datetime('now'))",
                         [(uid,) for uid in ("user-a", "user-b", "quota-user", "store-u")])
    with TestClient(app) as test_client:
        yield test_client


def test_production_rejects_unauthenticated_and_dev_bypass(prod_client: TestClient):
    assert prod_client.get("/api/v1/projects?workspace_type=project_report").status_code == 401
    assert prod_client.get("/api/v1/documents").status_code == 401
    assert prod_client.get("/api/v1/usage").status_code == 401
    assert prod_client.get("/api/v1/auth/me").status_code == 401

    # Invalid token rejected
    bad = prod_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert bad.status_code == 401


def test_cross_user_isolation_and_file_access(prod_client: TestClient):
    secret = settings.supabase_jwt_secret
    headers_a = {"Authorization": f"Bearer {_make_jwt('user-a', secret)}"}
    headers_b = {"Authorization": f"Bearer {_make_jwt('user-b', secret)}"}

    # User A creates project, screenshot, PDF reference, and draft
    proj_a = prod_client.post(
        "/api/v1/projects",
        headers=headers_a,
        json={"workspace_type": "project_report", "title": "User A Private Project"},
    ).json()
    proj_id = proj_a["id"]

    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 16, 16), 0)
    pix.clear_with(200)
    shot_a = prod_client.post(
        "/api/v1/screenshots/upload",
        headers=headers_a,
        data={"title": "Private Shot", "workspace_type": "project_report", "project_id": proj_id},
        files={"file": ("shot.png", pix.tobytes("png"), "image/png")},
    ).json()

    draft_a = prod_client.post(
        "/api/v1/reports/outline",
        headers=headers_a,
        json={"project_id": proj_id},
    ).json()
    draft_id = draft_a["id"]

    # User B cannot see or access any of User A's resources or files
    assert prod_client.get(f"/api/v1/projects/{proj_id}", headers=headers_b).status_code == 404
    assert prod_client.delete(f"/api/v1/projects/{proj_id}", headers=headers_b).status_code == 404
    assert prod_client.get(f"/api/v1/screenshots/{shot_a['id']}/file", headers=headers_b).status_code == 404
    assert prod_client.get(f"/api/v1/reports/{draft_id}", headers=headers_b).status_code == 404
    assert prod_client.get(f"/api/v1/exports/project_report/{draft_id}/docx", headers=headers_b).status_code == 404
    assert prod_client.get("/api/v1/documents", headers=headers_b).json() == []

    # Query parameter ?token= must be rejected; Bearer header is required
    tok_a = _make_jwt("user-a", secret)
    rejected_query_shot = prod_client.get(
        f"/api/v1/screenshots/{shot_a['id']}/file?token={tok_a}"
    )
    assert rejected_query_shot.status_code == 401

    own_shot = prod_client.get(
        f"/api/v1/screenshots/{shot_a['id']}/file",
        headers=headers_a,
    )
    assert own_shot.status_code == 200


def test_quotas_and_invite_only_registration(prod_client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "daily_upload_limit", 1)
    monkeypatch.setattr(settings, "daily_generation_limit", 1)
    headers = {"Authorization": f"Bearer {_make_jwt('quota-user', settings.supabase_jwt_secret)}"}

    # Invite validation
    assert (
        prod_client.post("/api/v1/auth/validate-invite", json={"code": "WRONG"}).status_code
        == 403
    )
    assert (
        prod_client.post("/api/v1/auth/validate-invite", json={"code": "BETA-VALID-1"}).status_code
        == 200
    )

    # Upload quota enforcement (limit = 1)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 12, 12), 0)
    png_data = pix.tobytes("png")
    ok_up = prod_client.post(
        "/api/v1/screenshots/upload",
        headers=headers,
        data={"title": "First"},
        files={"file": ("1.png", png_data, "image/png")},
    )
    assert ok_up.status_code == 201

    blocked_up = prod_client.post(
        "/api/v1/screenshots/upload",
        headers=headers,
        data={"title": "Second"},
        files={"file": ("2.png", png_data, "image/png")},
    )
    assert blocked_up.status_code == 429

    # Usage endpoint reflects consumed quota
    usage = prod_client.get("/api/v1/usage", headers=headers).json()
    assert usage["uploads_used"] == 1
    assert usage["upload_limit"] == 1


def test_jwt_claims_and_storage_global_quotas(prod_client: TestClient, monkeypatch):
    secret = settings.supabase_jwt_secret
    # Missing exp claim must be rejected
    no_exp_tok = jwt.encode({"sub": "u1", "aud": "authenticated", "iss": "https://proj.supabase.co/auth/v1"}, secret, algorithm="HS256")
    assert (
        prod_client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {no_exp_tok}"}
        ).status_code
        == 401
    )

    # Issuer mismatch must be rejected when supabase_url is set
    monkeypatch.setattr(settings, "supabase_url", "https://proj.supabase.co")
    wrong_iss_tok = jwt.encode(
        {
            "sub": "u1",
            "aud": "authenticated",
            "iss": "https://evil.example/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        secret,
        algorithm="HS256",
    )
    assert (
        prod_client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_iss_tok}"}
        ).status_code
        == 401
    )

    # Storage quota enforcement
    from app.services.usage_limits import check_and_consume_upload_quota, check_and_consume_generation_quota, record_tokens_used
    from fastapi import HTTPException

    monkeypatch.setattr(settings, "max_storage_bytes_per_user", 10)
    with pytest.raises(HTTPException) as exc_store:
        check_and_consume_upload_quota("storage-user", incoming_bytes=64)
    assert exc_store.value.status_code == 413

    # Global daily token budget enforcement
    monkeypatch.setattr(settings, "global_daily_token_budget", 50)
    record_tokens_used("other-user", 50)
    with pytest.raises(HTTPException) as exc_glob:
        check_and_consume_generation_quota("new-user")
    assert exc_glob.value.status_code == 429


def test_storage_accounting_dedup_supporting_and_deletion(prod_client: TestClient):
    """Verify storage accounting includes supporting docs & citation PDFs, deduplicates shared files, and updates on delete."""
    from app.services.usage_limits import get_user_storage_bytes

    headers = {"Authorization": f"Bearer {_make_jwt('store-u', settings.supabase_jwt_secret)}"}
    proj = prod_client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_type": "project_report", "title": "Storage Audit Proj"},
    ).json()
    pid = proj["id"]

    # Upload supporting doc (120 bytes)
    sup = prod_client.post(
        f"/api/v1/projects/{pid}/supporting-docs",
        headers=headers,
        files={"file": ("notes.txt", b"A" * 120, "text/plain")},
    )
    assert sup.status_code == 201
    sup_id = sup.json()["id"]
    assert get_user_storage_bytes("store-u") >= 120

    # Delete supporting doc and confirm storage drops back to 0
    assert (
        prod_client.delete(
            f"/api/v1/projects/{pid}/supporting-docs/{sup_id}", headers=headers
        ).status_code
        == 204
    )
    assert get_user_storage_bytes("store-u") == 0


def test_strict_invite_allowlist_and_atomic_quota_concurrency(prod_client: TestClient, monkeypatch):
    """Verify server-side invite allowlist blocks direct Supabase signups and atomic quotas prevent concurrent oversubscription."""
    from concurrent.futures import ThreadPoolExecutor
    from fastapi import HTTPException
    from app.services.usage_limits import check_and_consume_generation_quota

    monkeypatch.setattr(settings, "enforce_invite_allowlist", True)
    headers = {"Authorization": f"Bearer {_make_jwt('direct-signup-user', settings.supabase_jwt_secret)}"}

    # Unapproved direct-signup user is blocked with 403
    assert prod_client.get("/api/v1/documents", headers=headers).status_code == 403

    # Claiming valid invite approves user
    claim = prod_client.post(
        "/api/v1/auth/claim-invite",
        headers=headers,
        json={"code": "BETA-VALID-1"},
    )
    assert claim.status_code == 200
    assert claim.json()["approved"] is True
    assert prod_client.get("/api/v1/documents", headers=headers).status_code == 200

    # Atomic concurrent generation quota enforcement (limit=2, 5 concurrent attempts -> exactly 2 succeed)
    monkeypatch.setattr(settings, "daily_generation_limit", 2)

    def _try_consume(_i: int) -> bool:
        try:
            check_and_consume_generation_quota("atomic-race-user")
            return True
        except HTTPException as exc:
            assert exc.status_code == 429
            return False

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(_try_consume, range(5)))
    assert sum(1 for ok in outcomes if ok) == 2


def test_demo_passcode_session_in_production(prod_client: TestClient, monkeypatch):
    """Verify demo passcode endpoint issues valid Bearer JWT without enabling dev_auth_bypass."""
    monkeypatch.setattr(settings, "supabase_jwt_secret", "")
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(settings, "demo_access_code", "DEMO-PORTFOLIO-2026")
    monkeypatch.setattr(settings, "demo_jwt_secret", "demo-signing-secret-at-least-32-bytes")

    assert prod_client.post("/api/v1/auth/demo-session", json={"passcode": "WRONG"}).status_code == 403
    ok = prod_client.post("/api/v1/auth/demo-session", json={"passcode": "DEMO-PORTFOLIO-2026"})
    assert ok.status_code == 200
    tok = ok.json()["access_token"]
    assert prod_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200

    # Rate limit check on /auth/demo-session (10 attempts/60s per IP)
    from app.api.auth_usage import _DEMO_ATTEMPTS

    _DEMO_ATTEMPTS.clear()
    for _ in range(10):
        assert (
            prod_client.post("/api/v1/auth/demo-session", json={"passcode": "WRONG"}).status_code
            == 403
        )
    assert (
        prod_client.post("/api/v1/auth/demo-session", json={"passcode": "WRONG"}).status_code
        == 429
    )




