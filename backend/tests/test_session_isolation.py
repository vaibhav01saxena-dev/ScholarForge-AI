"""R1. Each client uses disposable data and locally generated credentials."""
import hashlib
import secrets
import time
from pathlib import Path

import httpx
import jwt
import pymupdf
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.auth_usage import _DEMO_ATTEMPTS
from app.core.config import Settings, settings
from app.db.database import get_db
from app.main import app
from app.services.usage_limits import check_and_consume_generation_quota, record_tokens_used


@pytest.fixture
def demo(tmp_path, monkeypatch):
    # Each fixture starts a distinct server with its own in-memory limiter window.
    monkeypatch.setattr(app, "middleware_stack", None)
    for field, value in dict(
        data_dir=tmp_path, app_env="production", dev_auth_bypass=False,
        demo_access_code=secrets.token_hex(10), demo_jwt_secret=secrets.token_hex(32),
        supabase_url="", supabase_jwt_secret="", supabase_service_role_key="",
        enforce_invite_allowlist=False,
    ).items():
        monkeypatch.setattr(settings, field, value)
    _DEMO_ATTEMPTS.clear()
    yield
    _DEMO_ATTEMPTS.clear()


def login(client, **fields):
    result = client.post("/api/v1/auth/demo-session", json={
        "passcode": settings.demo_access_code, **fields,
    })
    assert result.status_code == 200
    return result.json()


def headers(session):
    return {"Authorization": "Bearer " + session["access_token"]}


def test_separate_visitors(demo):
    with TestClient(app) as client:
        first, second = login(client), login(client)
        a, b = [client.get("/api/v1/auth/me", headers=headers(s)).json()["id"] for s in (first, second)]
        assert a != b and "demo-reviewer" not in (a, b)


def test_fail_closed_defaults(monkeypatch):
    for name in ("APP_ENV", "DEV_AUTH_BYPASS"):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings(_env_file=None)
    assert not defaults.dev_auth_bypass and defaults.app_env == "production"


@pytest.mark.parametrize("invalid", [
    {"dev_auth_bypass": True},
    {"app_env": "staging-typo"},
    {"demo_access_code": ""},
    {"demo_jwt_secret": ""},
    {"demo_jwt_secret": "short"},
    {"demo_access_code": "", "demo_jwt_secret": ""},
    {"supabase_jwt_secret": "s" * 40, "supabase_url": "https://unit.invalid"},
    {"demo_access_code": "", "demo_jwt_secret": "", "supabase_url": "https://unit.invalid"},
    {"demo_access_code": "", "demo_jwt_secret": "", "supabase_jwt_secret": "s" * 40},
    {"demo_access_code": "", "demo_jwt_secret": "", "supabase_url": "http://unit.invalid",
     "supabase_service_role_key": "test"},
    {"demo_access_code": "", "demo_jwt_secret": "", "supabase_url": "https://unit.invalid:bad",
     "supabase_service_role_key": "test"},
    {"demo_access_code": "", "demo_jwt_secret": "", "supabase_url": "https://unit.invalid",
     "supabase_jwt_secret": "s" * 40, "supabase_service_role_key": "test"},
    {"demo_access_code": "s" * 40, "demo_jwt_secret": "s" * 40},
    {"enforce_invite_allowlist": True},
])
def test_invalid_profiles_fail_before_storage(demo, invalid, monkeypatch):
    for name, value in invalid.items():
        monkeypatch.setattr(settings, name, value)
    with pytest.raises(RuntimeError, match="Authentication configuration"):
        with TestClient(app):
            pass
    assert not settings.db_path.exists()


@pytest.mark.parametrize("claim,value", [
    ("iss", "other"), ("aud", "authenticated"), ("exp", 1), ("sub", "demo-reviewer"),
    ("iss", None), ("aud", None), ("exp", None), ("iat", None), ("sub", None),
])
def test_invalid_demo_claims(demo, claim, value):
    with TestClient(app) as client:
        session = login(client)
        payload = jwt.decode(session["access_token"], settings.demo_jwt_secret,
                             algorithms=["HS256"], options={"verify_aud": False})
        if value is None:
            payload.pop(claim, None)
        else:
            payload[claim] = value
        session["access_token"] = jwt.encode(payload, settings.demo_jwt_secret, algorithm="HS256")
        response = client.get("/api/v1/auth/me", headers=headers(session))
        assert response.status_code == 401
        assert "jwt" not in response.text.lower()


def test_reauthentication_restart_logout_and_expiry(demo):
    with TestClient(app) as client:
        first = login(client)
        owner = client.get("/api/v1/auth/me", headers=headers(first)).json()["id"]
        project = client.post("/api/v1/projects", headers=headers(first),
                              json={"workspace_type": "project_report", "title": "Saved"}).json()
        with get_db() as db:
            row = db.execute("SELECT * FROM demo_sessions WHERE user_id=?", (owner,)).fetchone()
            assert row["resume_hash"] == hashlib.sha256(first["resume_token"].encode()).hexdigest()
            assert 0 < row["expires_at"] - time.time() <= 86400
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/me", headers=headers(first)).status_code == 200
        claims = jwt.decode(first["access_token"], settings.demo_jwt_secret,
                            algorithms=["HS256"], options={"verify_aud": False})
        assert claims["exp"] - claims["iat"] == 14400
        claims.update(exp=int(time.time()) - 1, iat=int(time.time()) - 14401)
        expired = jwt.encode(claims, settings.demo_jwt_secret, algorithm="HS256")
        assert client.get("/api/v1/documents", headers={"Authorization": "Bearer " + expired}).status_code == 401
        assert client.post("/api/v1/auth/demo-session", json={
            "passcode": "incorrect", "resume_token": first["resume_token"]}).status_code == 403
        renewed = login(client, resume_token=first["resume_token"])
        assert client.get("/api/v1/auth/me", headers=headers(renewed)).json()["id"] == owner
        assert client.get("/api/v1/projects/" + project["id"], headers=headers(renewed)).status_code == 200
        assert client.post("/api/v1/auth/demo-logout", headers=headers(renewed)).status_code == 204
        assert client.get("/api/v1/auth/me", headers=headers(first)).status_code == 401
        fresh = login(client)
        with get_db() as db:
            db.execute("UPDATE demo_sessions SET expires_at=1")
        assert client.get("/api/v1/auth/me", headers=headers(fresh)).status_code == 401
        for session in (first, fresh):
            result = client.post("/api/v1/auth/demo-session", json={
                "passcode": settings.demo_access_code, "resume_token": session["resume_token"]})
            assert result.status_code == 401
        login(client)
        with get_db() as db:
            assert db.execute("SELECT COUNT(*) FROM demo_sessions").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1


def test_remote_verifier_and_error_redaction(demo, monkeypatch):
    for field, value in dict(demo_access_code="", demo_jwt_secret="", supabase_url="https://unit.invalid",
                             supabase_service_role_key="local-test-only").items():
        monkeypatch.setattr(settings, field, value)
    async def mock_user(self, url, headers):
        assert url == "https://unit.invalid/auth/v1/user"
        if headers["Authorization"] == "Bearer valid":
            return httpx.Response(200, json={"id": "cloud-owner"}, request=httpx.Request("GET", url))
        raise httpx.ConnectError("private diagnostic")
    monkeypatch.setattr(httpx.AsyncClient, "get", mock_user)
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer valid"}).json()["id"] == "cloud-owner"
        failed = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer other"})
        assert failed.status_code == 503 and "private diagnostic" not in failed.text


def test_loopback_only(demo, monkeypatch):
    for field, value in dict(app_env="development", dev_auth_bypass=True,
                             demo_access_code="", demo_jwt_secret="").items():
        monkeypatch.setattr(settings, field, value)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 123)) as client:
        assert client.get("/api/v1/auth/me", headers={"X-Dev-User": "other"}).json()["id"] == "dev-local-user"
        assert client.get("/api/v1/auth/me", headers={"Host": "external.invalid"}).status_code == 403
        assert client.get("/api/v1/auth/me", headers={"X-Forwarded-For": "192.0.2.8"}).status_code == 403
        assert client.get("/api/v1/auth/me", headers={"Authorization": "malformed"}).status_code == 401
    with TestClient(app, base_url="http://localhost", client=("192.0.2.8", 123)) as client:
        assert client.get("/api/v1/auth/me").status_code == 403


@pytest.mark.parametrize("kind,ws,parts", [
    ("reports", "project_report", "chapters"),
    ("papers", "research_paper", "sections"),
])
def test_owner_matrix_and_usage(demo, kind, ws, parts):
    with TestClient(app) as client:
        owner, visitor = headers(login(client)), headers(login(client))
        client.base_url = "http://localhost/api/v1/"
        uid = client.get("auth/me", headers=owner).json()["id"]
        project = client.post("projects", headers=owner, json={
            "title": "Private", "workspace_type": ws}).json()["id"]
        with pymupdf.open() as doc:
            doc.new_page().insert_text((50, 50), "Synthetic reference")
            ref = client.post("references/upload", headers=owner,
                              files={"file": ("fixture.pdf", doc.tobytes(), "application/pdf")}).json()["id"]
        supporting = f"projects/{project}/supporting-docs"
        file = {"file": ("fixture.txt", b"private text", "text/plain")}
        attachment = client.post(supporting, headers=owner, files=file).json()["id"]
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
        pix.clear_with(120)
        shot = client.post("screenshots/upload", headers=owner, data={
            "workspace_type": ws, "project_id": project},
            files={"file": ("fixture.png", pix.tobytes("png"), "image/png")}).json()["id"]
        draft = client.post(f"{kind}/outline", headers=owner, json={"project_id": project}).json()
        did, sid = draft["id"], draft[parts][0]["id"]
        section = f"{kind}/{did}/{parts}/{sid}"
        for text in ("Original", "Updated"):
            assert client.patch(section, headers=owner, json={"content_markdown": text}).status_code == 200
        versions = f"versions/{ws}/{did}/{sid}"
        vid = client.get(versions, headers=owner).json()[0]["id"]
        with get_db() as db:
            assert db.execute("SELECT user_id FROM section_versions WHERE id=?", (vid,)).fetchone()[0] == uid
            path = db.execute("SELECT file_path FROM screenshots WHERE id=?", (shot,)).fetchone()[0]
            assert uid in Path(path).parts
        assert client.get(f"projects?workspace_type={ws}", headers=visitor).json() == []
        for route in ("documents", "screenshots", "references"):
            assert client.get(route, headers=visitor).json() == []
        assert client.get("usage", headers=visitor).json()["uploads_used"] == 0
        assert client.get("usage", headers=owner).json()["uploads_used"] == 3
        for path in (f"projects/{project}", f"references/{ref}", f"references/{ref}/file",
                     f"screenshots/{shot}/file", f"{kind}/{did}", versions):
            own = client.get(path, headers=owner)
            assert own.status_code == 200 and "no-store" in own.headers["cache-control"]
            assert client.get(path, headers=visitor).status_code == 404
        for fmt in ("preflight", "pdf", "docx", "latex"):
            export = f"exports/{ws}/{did}/{fmt}"
            assert client.get(export, headers=visitor).status_code == 404
            if fmt in ("docx", "latex"):
                assert client.get(export, headers=owner).content.startswith(b"PK")
        assert client.post(supporting, headers=visitor, files=file).status_code == 404
        assert client.post(f"{kind}/outline", headers=visitor, json={"project_id": project}).status_code == 404
        for path, body in (
            (f"projects/{project}", {"title": "Foreign"}),
            (section, {"content_markdown": "Foreign"}),
            (f"references/{ref}/structure", {"detected_sections": []}),
            (f"screenshots/{shot}", {"title": "Foreign"}),
            (f"documents/{ws}/{did}/rename", {"title": "Foreign"}),
        ):
            assert client.patch(path, headers=visitor, json=body).status_code == 404
        for path in (f"{versions}/restore/{vid}", f"documents/{ws}/{did}/duplicate"):
            assert client.post(path, headers=visitor).status_code == 404
        for path in (f"projects/{project}", f"references/{ref}", f"screenshots/{shot}",
                     f"{supporting}/{attachment}", f"documents/{ws}/{did}"):
            assert client.delete(path, headers=visitor).status_code == 404
        assert client.get(f"{kind}/{did}", headers=owner).json()[parts][0]["content_markdown"] == "Updated"
        assert client.get("usage", headers=owner).json()["uploads_used"] == 3


def test_legacy_and_malformed_credentials_cannot_reach_owners(demo):
    with TestClient(app) as client:
        legacy = jwt.encode({"sub": "demo-reviewer", "aud": "authenticated", "exp": int(time.time())+60},
                            settings.demo_jwt_secret, algorithm="HS256")
        for token in ("", "not-a-token", legacy):
            response = client.get("/api/v1/documents", headers={"Authorization": "Bearer " + token})
            assert response.status_code == 401
            assert response.json()["detail"] == "Please sign in again."
        valid = login(client)
        assert client.get("/api/v1/documents", headers=headers(valid)).status_code == 200


def test_foreign_outline_denied_before_reading_supporting_data(demo, monkeypatch):
    with TestClient(app) as client:
        owner, visitor = headers(login(client)), headers(login(client))
        project = client.post("/api/v1/projects", headers=owner, json={
            "title": "Private", "workspace_type": "project_report"}).json()["id"]
        assert client.post(f"/api/v1/projects/{project}/supporting-docs", headers=owner,
                           files={"file": ("fixture.txt", b"Private", "text/plain")}).is_success
        original = Path.read_text
        reads = []
        def record(path, *args, **kwargs):
            if settings.uploads_dir in path.parents:
                reads.append(path.name)
            return original(path, *args, **kwargs)
        monkeypatch.setattr(Path, "read_text", record)
        response = client.post("/api/v1/reports/outline", headers=visitor, json={"project_id": project})
        assert response.status_code == 404
        assert not reads
        assert client.post("/api/v1/reports/outline", headers=owner, json={"project_id": project}).is_success
        assert len(reads) == 1


def test_supabase_local_requires_issuer_audience_expiry_and_signature(demo, monkeypatch):
    key = secrets.token_hex(32)
    for field, value in dict(demo_access_code="", demo_jwt_secret="", supabase_url="https://unit.invalid",
                             supabase_jwt_secret=key).items():
        monkeypatch.setattr(settings, field, value)
    claims = {"sub": "cloud-user", "iss": "https://unit.invalid/auth/v1", "aud": "authenticated",
              "exp": int(time.time()) + 300}
    with TestClient(app) as client:
        def status(payload, secret=key):
            signed = jwt.encode(payload, secret, algorithm="HS256")
            return client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + signed}).status_code
        assert status(claims) == 200
        assert status(claims, secrets.token_hex(32)) == 401
        for change in ({"aud": "other"}, {"iss": "https://other.invalid"}, {"exp": 1}, {"sub": "demo-reviewer"}):
            assert status({**claims, **change}) == 401
        rotated = secrets.token_hex(32)
        monkeypatch.setattr(settings, "supabase_jwt_secret", rotated)
        assert status(claims) == 401 and status(claims, rotated) == 200


def test_demo_token_accounting_and_global_limit(demo, monkeypatch):
    monkeypatch.setattr(settings, "global_daily_token_budget", 123)
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/config").json() == {
            "mode": "demo", "dev_bypass_active": False, "supabase_configured": False,
            "demo_access_enabled": True, "guest_access_enabled": False, "invite_only": settings.invite_only_signup,
        }
        one, two = headers(login(client)), headers(login(client))
        a, b = [client.get("/api/v1/auth/me", headers=h).json()["id"] for h in (one, two)]
        check_and_consume_generation_quota(a)
        record_tokens_used(a, 123)
        for h, expected in ((one, (1, 123)), (two, (0, 0))):
            usage = client.get("/api/v1/usage", headers=h).json()
            assert (usage["generations_used"], usage["tokens_used"]) == expected
        with pytest.raises(HTTPException) as denied:
            check_and_consume_generation_quota(b)
        assert denied.value.status_code == 429 and "Global" in denied.value.detail


def test_hosted_guest_sessions_isolated_without_passcode(demo, monkeypatch):
    from app.api.auth_usage import _DEMO_ATTEMPTS, _GUEST_DAILY
    _DEMO_ATTEMPTS.clear()
    _GUEST_DAILY.clear()
    monkeypatch.setattr(settings, "hosted_demo_mode", True)
    monkeypatch.setattr(settings, "demo_access_code", "")
    with TestClient(app) as client:
        cfg = client.get("/api/v1/auth/config").json()
        assert cfg["mode"] == "demo"
        assert cfg["guest_access_enabled"] is True

        g1 = client.post("/api/v1/auth/demo-session", json={"passcode": ""})
        g2 = client.post("/api/v1/auth/demo-session", json={"passcode": ""})
        assert g1.status_code == 200 and g2.status_code == 200
        h1 = {"Authorization": "Bearer " + g1.json()["access_token"]}
        h2 = {"Authorization": "Bearer " + g2.json()["access_token"]}
        id1 = client.get("/api/v1/auth/me", headers=h1).json()["id"]
        id2 = client.get("/api/v1/auth/me", headers=h2).json()["id"]
        assert id1 != id2 and id1.startswith("demo-") and id2.startswith("demo-")

        proj = client.post("/api/v1/projects", headers=h1, json={
            "title": "Guest 1 Project", "workspace_type": "project_report", "description": "Isolated",
        }).json()["id"]
        assert client.get(f"/api/v1/projects/{proj}", headers=h1).status_code == 200
        assert client.get(f"/api/v1/projects/{proj}", headers=h2).status_code == 404


def test_hosted_guest_trusted_proxy_and_daily_cap(demo, monkeypatch):
    from app.api.auth_usage import _DEMO_ATTEMPTS, _GUEST_DAILY
    from app.core.rate_limit import Window, trusted_networks

    _DEMO_ATTEMPTS.clear()
    _GUEST_DAILY.clear()
    trusted_networks.cache_clear()
    monkeypatch.setattr(settings, "hosted_demo_mode", True)
    monkeypatch.setattr(settings, "demo_access_code", "")
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "127.0.0.1/32,10.0.0.0/8")
    monkeypatch.setattr("app.api.auth_usage._GUEST_DAILY", Window(2, 100, 128, seconds=86400))

    with TestClient(app, client=("127.0.0.1", 5000)) as client:
        # Attacker spoofs left-most XFF hop while proxy appends real IP 198.51.100.1
        spoof1 = {"X-Forwarded-For": "203.0.113.1, 198.51.100.1"}
        spoof2 = {"X-Forwarded-For": "203.0.113.2, 198.51.100.1"}
        spoof3 = {"X-Forwarded-For": "203.0.113.3, 198.51.100.1"}
        r1 = client.post("/api/v1/auth/demo-session", headers=spoof1, json={})
        r2 = client.post("/api/v1/auth/demo-session", headers=spoof2, json={})
        assert r1.status_code == 200 and r2.status_code == 200
        blocked = client.post("/api/v1/auth/demo-session", headers=spoof3, json={})
        assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0

        # Resuming an existing valid session bypasses new-session daily cap
        resumed = client.post(
            "/api/v1/auth/demo-session",
            headers=spoof3,
            json={"resume_token": r1.json()["resume_token"]},
        )
        assert resumed.status_code == 200

        # A distinct legitimate visitor IP is unaffected
        other = client.post(
            "/api/v1/auth/demo-session",
            headers={"X-Forwarded-For": "198.51.100.2, 10.222.0.5"},
            json={},
        )
        assert other.status_code == 200
    trusted_networks.cache_clear()
