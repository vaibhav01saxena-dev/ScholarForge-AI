"""All R2 traffic is local, using temporary data and synthetic identities."""
from concurrent.futures import ThreadPoolExecutor
import secrets
import time

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core.config import settings
from app.core.rate_limit import Window, client_identity, demo_attempts, trusted_networks
from app.db.database import get_db
from app.main import app

AUTH = "/api/v1/auth/"
STATUS = "/api/v1/status"


@pytest.fixture
def cloud(monkeypatch):
    for key, value in dict(app_env="production", dev_auth_bypass=False, supabase_url="https://unit.invalid",
                           supabase_jwt_secret=secrets.token_hex(32), invite_only_signup=True,
                           beta_invite_codes="single", enforce_invite_allowlist=False).items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(app, "middleware_stack", None)
    with TestClient(app) as client:
        yield client


def token(uid):
    encoded = jwt.encode(dict(sub=uid, exp=int(time.time())+600, iss=settings.supabase_url+"/auth/v1",
                              aud="authenticated"), settings.supabase_jwt_secret, algorithm="HS256")
    return {"Authorization": "Bearer " + encoded}


def claim(client, uid, code="single"):
    return client.post(AUTH+"claim-invite", json={"code": code}, headers=token(uid)).status_code


def test_admission_is_authenticated_and_idempotent(cloud):
    assert cloud.get(AUTH+"config").json()["invite_only"]
    assert cloud.get("/api/v1/documents", headers=token("direct")).status_code == 403
    assert cloud.post(AUTH+"claim-invite", json={"code": "single"}).status_code == 401
    for _ in range(2):
        assert cloud.post(AUTH+"validate-invite", json={"code": "single", "consume": True}).is_success
    assert claim(cloud, "direct") == claim(cloud, "direct") == 200
    assert claim(cloud, "other") == 403
    assert cloud.get("/api/v1/documents", headers=token("direct")).is_success
    with get_db() as db:
        assert db.execute("SELECT uses_count FROM invite_codes").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM approved_users").fetchone()[0] == 1


@pytest.mark.parametrize("same_user", [True, False])
def test_last_invitation_under_contention(cloud, same_user):
    with get_db() as db:
        db.execute("INSERT INTO invite_codes(code,max_uses,created_at) VALUES ('last',1,datetime('now'))")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda i: claim(cloud, "same" if same_user else f"user{i}", "last"), range(6)))
    assert sorted(results) == ([200]*6 if same_user else [200]+[403]*5)
    with get_db() as db:
        assert db.execute("SELECT uses_count FROM invite_codes").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM approved_users").fetchone()[0] == 1


@pytest.mark.parametrize("active,uses,expiry", [(0, 0, None), (1, 1, None), (1, 0, "2020-01-01"), (1, 0, "bad")])
def test_unusable_invite_overrides_environment(cloud, active, uses, expiry):
    with get_db() as db:
        db.execute("""INSERT INTO invite_codes(code,max_uses,created_at,active,uses_count,expires_at)
                      VALUES ('single',1,datetime('now'),?,?,?)""", (active, uses, expiry))
    assert claim(cloud, "person") == 403
    assert cloud.post(AUTH+"validate-invite", json={"code": "single"}).status_code == 403


def test_open_profile_has_no_claim_path(cloud, monkeypatch):
    monkeypatch.setattr(settings, "invite_only_signup", False)
    assert not cloud.get(AUTH+"config").json()["invite_only"]
    assert cloud.get(AUTH+"me", headers=token("person")).is_success
    assert claim(cloud, "person") == 403


def test_proxy_boundary(monkeypatch):
    def identity(peer, *values):
        headers = [(b"x-forwarded-for", v.encode()) for v in values]
        return client_identity(Request({"type": "http", "client": (peer, 1), "headers": headers}))
    assert identity("127.0.0.1", "192.0.2.2") == "127.0.0.1"
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "10.0.0.0/24,2001:db8::/64")
    assert identity("192.0.2.1", "192.0.2.2") == "192.0.2.1"
    assert identity("10.0.0.2", "192.0.2.99", "192.0.2.1, 10.0.0.1") == "192.0.2.1"
    assert identity("2001:db8::1", "2001:db8:1::2") == "2001:db8:1::2"
    assert identity("10.0.0.2", "invalid") == "10.0.0.2"
    for value in ("*", "0.0.0.0/0", "::/0"):
        with pytest.raises(RuntimeError):
            trusted_networks(value)


def test_bounded_limiter(monkeypatch):
    timer = [0]
    monkeypatch.setattr("app.core.rate_limit.time", type("Clock", (), {"monotonic": lambda: timer[0]}))
    window = Window(2, 3, 2)
    assert window.take("a") == window.take("b") == 0
    assert window.take("c") == 60
    assert window.take("b") == 0
    timer[0] = 59.1
    assert window.take("a") == 1
    assert len(window.clients) == 2 and len(window.events) == 3
    timer[0] = 60
    assert window.take("c") == 0 and list(window.clients) == ["c"]


@pytest.mark.parametrize("trusted", [False, True])
def test_demo_limiter_proxy_and_cors(monkeypatch, trusted):
    demo_attempts.clear()
    monkeypatch.setattr(app, "middleware_stack", None)
    monkeypatch.setattr(settings, "dev_auth_bypass", False)
    monkeypatch.setattr(settings, "demo_jwt_secret", secrets.token_hex(32))
    monkeypatch.setattr(settings, "demo_access_code", secrets.token_hex(16))
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "10.0.0.1/32" if trusted else "")
    with TestClient(app, client=("10.0.0.1", 123)) as client:
        headers = {"Origin": "http://localhost:3000", "X-Forwarded-For": "192.0.2.1"}
        url = AUTH+"demo-session"
        for _ in range(10):
            assert client.post(url, headers=headers, json={"passcode": "wrong"}).status_code == 403
        denied = client.post(url, headers=headers, json={})
        assert denied.status_code == 429 and int(denied.headers["retry-after"]) > 0
        assert denied.headers["access-control-allow-origin"] == headers["Origin"]
        headers["X-Forwarded-For"] = "192.0.2.2"
        assert client.post(url, headers=headers, json={}).status_code == (403 if trusted else 429)
    demo_attempts.clear()


def test_outer_cors_and_general_limit(cloud, monkeypatch):
    middleware = cloud.app.middleware_stack
    while not hasattr(middleware, "_hits"):
        middleware = middleware.app
    monkeypatch.setattr(middleware, "_hits", Window(1, 3, 3))
    origin = {"Origin": "http://localhost:3000"}
    assert cloud.options(STATUS, headers={**origin, "Access-Control-Request-Method": "GET"}).is_success
    assert cloud.get(STATUS, headers=origin).is_success
    denied = cloud.get(STATUS, headers=origin)
    assert denied.status_code == 429
    assert denied.headers["access-control-allow-origin"] == origin["Origin"]
    assert "Retry-After" in denied.headers["access-control-expose-headers"]
    assert "access-control-allow-origin" not in cloud.get(STATUS, headers={"Origin": "https://other.invalid"}).headers


def test_storage_provider_and_revision_readiness(cloud, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "build_revision", "abc1234")
    ready = cloud.get(STATUS)
    assert ready.json()["ready"] and ready.json()["revision"] == "abc1234"
    assert not ready.json()["modules"]["research_paper"]["ai_enabled"]
    assert "x-request-id" in ready.headers and "server-timing" in ready.headers
    key = secrets.token_hex(32)
    monkeypatch.setattr(settings, "gemini_api_key", key)
    ready = cloud.get(STATUS)
    assert ready.json()["modules"]["project_report"]["ai_enabled"] and key not in ready.text
    monkeypatch.setattr(settings, "data_dir", tmp_path/"missing")
    assert cloud.get("/health").is_success
    failed = cloud.get(STATUS)
    assert failed.status_code == 503 and "missing" not in failed.text
    assert not settings.db_path.exists()
