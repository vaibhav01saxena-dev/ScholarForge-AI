"""Offline R1 Chromium tests. See SCHOLARFORGE_R1_REPORT.md for the test build profile."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
from urllib.request import urlopen

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from app.api.auth_usage import _DEMO_ATTEMPTS
from app.core.config import settings
from app.main import app

API = "http://127.0.0.1:48761"
CLOUD = "http://127.0.0.1:48762"
CODE = secrets.token_hex(12)
pytestmark = pytest.mark.skipif(not os.getenv("SF_BROWSER_BUILD"), reason="Needs the offline Chromium build profile")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    root = Path(os.environ["SF_BROWSER_BUILD"]).resolve()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    ui = f"http://127.0.0.1:{port}"
    with pytest.MonkeyPatch.context() as mp:
        for key, value in dict(
            app_env="production", dev_auth_bypass=False, data_dir=tmp_path_factory.mktemp("demo"),
            demo_access_code=CODE, demo_jwt_secret=secrets.token_hex(32),
            supabase_url="", supabase_jwt_secret="", supabase_service_role_key="",
            enforce_invite_allowlist=False, gemini_api_key="", openai_api_key="",
        ).items():
            mp.setattr(settings, key, value)
        cors = next(m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware")
        mp.setitem(cors.kwargs, "allow_origins", [ui])
        mp.setattr(app, "middleware_stack", None)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=48761, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        proc = subprocess.Popen(["node", "node_modules/next/dist/bin/next", "start",
                                 "-H", "127.0.0.1", "-p", str(port)], cwd=root)
        try:
            for _ in range(100):
                if server.started and proc.poll() is None:
                    try:
                        urlopen(ui + "/login", timeout=1).close()
                        break
                    except OSError:
                        pass
                time.sleep(.1)
            else:
                pytest.fail("Test ports unavailable")
            yield ui
        finally:
            server.should_exit = True
            thread.join(5)
            proc.terminate()
            proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser(site):
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser, site):
    _DEMO_ATTEMPTS.clear()
    # Each independent scenario starts a fresh limiter window on the same test server.
    from app.core.rate_limit import RateLimitMiddleware
    layer = app.middleware_stack
    while layer is not None:
        if isinstance(layer, RateLimitMiddleware):
            layer._hits.clear()
            break
        layer = getattr(layer, "app", None)
    context = browser.new_context()
    errors = []
    page = context.new_page()
    page.set_default_timeout(5500)
    page.on("pageerror", lambda error: errors.append(type(error).__name__))
    page.on("console", lambda m: errors.append("React") if "Minified React" in m.text or
            "hydration failed" in m.text.lower() else None)
    yield page
    context.close()
    assert not errors


def respond(route, obj, status=200):
    route.fulfill(status=status, json=obj, headers={"Access-Control-Allow-Origin": "*"})


def cloud_config(page):
    page.route("**/api/v1/auth/config", lambda r: respond(r, {
        "mode": "supabase", "supabase_configured": True, "demo_access_enabled": False,
        "dev_bypass_active": False, "invite_only": False,
    }))


def test_delayed_supabase_restore(page, site):
    """Use the real SDK's refresh operation with a held local provider response."""
    cloud_config(page)
    session = {"expires_at": 1, "refresh_token": "fixture", "access_token": "stale",
               "token_type": "bearer", "user": {"id": "person-a", "email": "a@example.invalid"}}
    page.add_init_script("localStorage.setItem('sb-127-auth-token', JSON.stringify(" + json.dumps(session) + "))")
    waiting, docs = [], []
    page.route(CLOUD + "/auth/v1/token**", lambda r: waiting.append(r))
    page.route("**/api/v1/auth/me", lambda r: respond(r, {"id": "person-a", "email": "a@example.invalid"}))
    def documents(route):
        docs.append(route.request.headers.get("authorization") == "Bearer refreshed")
        respond(route, [])
    page.route("**/api/v1/documents*", documents)
    page.goto(site + "/documents")
    for _ in range(40):
        page.wait_for_timeout(50)
        if waiting:
            break
    assert waiting, "Supabase refresh did not start"
    page.wait_for_timeout(200)
    before = list(docs)
    respond(waiting[0], {**session, "access_token": "refreshed", "expires_in": 3600,
                         "expires_at": int(time.time()) + 3600})
    page.wait_for_timeout(800)
    assert before == []
    assert docs == [True]


def test_config_failure_retry_and_protected_link(page, site):
    reads = []
    page.on("request", lambda r: reads.append(r.method) if "/api/v1/documents" in r.url else None)
    page.route("**/api/v1/auth/config", lambda r: r.abort(), times=1)
    page.goto(site + "/documents")
    expect(page.get_by_text("Try again", exact=True)).to_be_visible()
    assert not reads
    page.get_by_text("Try again", exact=True).click()
    expect(page.get_by_placeholder("Demo access passcode")).to_be_visible()
    assert not reads
    login(page)
    expect(page.locator("main h1")).to_have_text("My Documents")
    assert page.url == site + "/documents"
    assert reads == ["GET"]


def login(page):
    page.get_by_placeholder("Demo access passcode").fill(CODE)
    page.get_by_text("Unlock Demo Session", exact=True).click()
    expect(page.locator("main")).to_be_visible()


def test_stale_demo_value(page, site):
    page.add_init_script("sessionStorage.setItem('sf-demo-token','bad-token')")
    page.goto(site + "/login")
    expect(page.get_by_placeholder("Demo access passcode")).to_be_visible()
    expect(page.get_by_text("Local development", exact=False)).to_have_count(0)


def save_project(page, name):
    page.locator("#project_report-title").fill(name)
    page.get_by_text("Create & Save", exact=True).click()
    expect(page.get_by_text("Project details saved.", exact=True)).to_be_visible()


def test_two_contexts_tabs_logout_and_reload(page, browser, site):
    page.goto(site + "/project-report")
    page.get_by_placeholder("Demo access passcode").fill("wrong")
    page.get_by_text("Unlock Demo Session").click()
    expect(page.get_by_text("Incorrect demo passcode.")).to_be_visible()
    login(page)
    save_project(page, "First visitor")
    page.reload()
    expect(page.locator("#project_report-title")).to_have_value("First visitor")
    other = browser.new_context()
    try:
        second = other.new_page()
        second.goto(site + "/project-report")
        login(second)
        expect(second.locator("#project_report-title")).to_have_value("")
        save_project(second, "Second visitor")
        page.reload()
        expect(page.locator("#project_report-title")).to_have_value("First visitor")
    finally:
        other.close()
    tab = page.context.new_page()
    tab.goto(site + "/documents")
    expect(tab.get_by_placeholder("Demo access passcode")).to_be_visible()
    tab.close()
    with page.expect_popup() as popup:
        page.evaluate("window.open('/documents', '_blank')")
    expect(popup.value.get_by_placeholder("Demo access passcode")).to_be_visible()
    popup.value.close()
    page.goto(site + "/settings")
    page.get_by_text("Account & Quotas", exact=True).click()
    page.get_by_text("Sign Out", exact=True).click()
    expect(page.get_by_placeholder("Demo access passcode")).to_be_visible()
    page.goto(site + "/project-report")
    login(page)
    expect(page.locator("#project_report-title")).to_have_value("")


def test_expired_write_preserves_buffer_without_replay(page, site):
    page.goto(site + "/project-report")
    login(page)
    save_project(page, "Existing work")
    page.locator("#project_report-title").fill("Unsaved revision")
    attempted = []
    def reject_write(route):
        if route.request.method == "PATCH":
            attempted.append("PATCH")
            respond(route, {"detail": "raw jwt diagnostic"}, 401)
        else:
            route.continue_()
    page.route("**/api/v1/projects/*", reject_write)
    page.get_by_text("Save Brief", exact=True).click()
    expect(page.get_by_placeholder("Demo access passcode")).to_be_visible()
    expect(page.locator("main")).to_be_hidden()
    login(page)
    expect(page.locator("#project_report-title")).to_have_value("Unsaved revision")
    expect(page.get_by_text("raw jwt diagnostic")).to_have_count(0)
    assert attempted == ["PATCH"]
    page.reload()
    expect(page.locator("#project_report-title")).to_have_value("Existing work")


def test_storage_denied(page, site):
    page.add_init_script("""Object.defineProperty(window, 'sessionStorage', {
      get: () => { throw new DOMException('blocked','SecurityError') }
    })""")
    page.goto(site + "/documents")
    login(page)
    expect(page.get_by_text("Browser storage is blocked", exact=False)).to_be_visible()
    expect(page.locator("main h1")).to_have_text("My Documents")
    page.reload()
    expect(page.get_by_placeholder("Demo access passcode")).to_be_visible()


def test_out_of_order_unauthorized(page, site):
    held = []
    page.route("**/api/v1/references*", lambda r: r.continue_() if held else held.append(r))
    page.route("**/api/v1/documents*", lambda r: respond(r, {}, 401), times=1)
    page.goto(site + "/")
    page.get_by_placeholder("Demo access passcode").fill(CODE)
    page.get_by_text("Unlock Demo Session").click()
    expect(page.get_by_text("Your session ended.", exact=False)).to_be_visible()
    assert len(held) == 1
    login(page)
    respond(held[0], {"detail": "older rejection"}, 401)
    page.wait_for_timeout(250)
    expect(page.locator("main")).to_be_visible()
    expect(page.get_by_placeholder("Demo access passcode")).to_have_count(0)


def test_missing_session_after_backend_reset(page, site):
    page.goto(site + "/documents")
    login(page)
    page.route("**/api/v1/auth/me", lambda r: respond(r, {}, 401), times=1)
    page.reload()
    page.route("**/api/v1/auth/demo-session", lambda r: respond(r, {}, 401), times=1)
    page.get_by_placeholder("Demo access passcode").fill(CODE)
    page.get_by_text("Unlock Demo Session").click()
    expect(page.get_by_text("This temporary workspace has expired", exact=False)).to_be_visible()
    login(page)


def test_browser_route_smoke(page, site):
    page.goto(site + "/login")
    login(page)
    for path in ("", "documents", "papers", "reports", "research-paper", "project-report",
                 "references", "screenshots", "studio", "export", "settings"):
        page.goto(f"{site}/{path}")
        expect(page.locator("main")).to_be_visible()


def test_delayed_config_and_owner_then_keyboard_login(page, site):
    pending, reads = [], []
    page.route("**/api/v1/auth/config", lambda r: pending.append(r))
    page.route("**/api/v1/auth/me", lambda r: pending.append(r))
    page.on("request", lambda r: reads.append(r.method) if "/api/v1/documents" in r.url else None)
    page.goto(site + "/documents")
    expect(page.get_by_text("Connecting to ScholarForge", exact=False)).to_be_visible()
    expect(page.get_by_placeholder("Demo access passcode")).to_have_count(0)
    assert not reads
    for _ in range(50):
        if pending:
            break
        page.wait_for_timeout(40)
    pending.pop().continue_()
    field = page.get_by_placeholder("Demo access passcode")
    field.fill(CODE)
    field.press("Enter")
    for _ in range(50):
        if pending:
            break
        page.wait_for_timeout(40)
    assert not reads
    pending.pop().continue_()
    expect(page.locator("main h1")).to_have_text("My Documents")
    assert reads == ["GET"]


def test_rejected_upload_no_automatic_replay(page, site):
    page.goto(site + "/references")
    login(page)
    attempts = []
    def reject(route):
        attempts.append(route.request.method)
        respond(route, {"detail": "raw token error"}, 401)
    page.route("**/api/v1/references/upload*", reject)
    page.locator("input[type=file]").first.set_input_files({
        "name": "fixture.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4"
    })
    expect(page.get_by_text("Your session ended.", exact=False)).to_be_visible()
    login(page)
    expect(page.get_by_text("raw token error")).to_have_count(0)
    assert attempts == ["POST"]


def test_malformed_saved_jwt_and_clock_expiry(page, site):
    page.goto(site + "/project-report")
    login(page)
    save_project(page, "Same visitor")
    page.evaluate("""() => {
        const entry = JSON.parse(sessionStorage.getItem('sf-demo-session'))
        entry.access_token = 'malformed'
        sessionStorage.setItem('sf-demo-session', JSON.stringify(entry))
    }""")
    page.reload()
    expect(page.get_by_text("Your session ended.", exact=False)).to_be_visible()
    page.clock.install()
    login(page)
    expect(page.locator("#project_report-title")).to_have_value("Same visitor")
    page.locator("#project_report-title").fill("Unsaved")
    page.clock.fast_forward(14401000)
    expect(page.get_by_text("Your session ended.", exact=False)).to_be_visible()
    # Only the browser clock advanced. The server's signed expiry is tested separately.
    expect(page.locator("#project_report-title")).to_be_hidden()


def test_rejected_delete_is_not_replayed(page, site):
    page.goto(site + "/project-report")
    login(page)
    save_project(page, "Retained")
    attempts = []
    def reject(route):
        if route.request.method == "DELETE":
            attempts.append("DELETE")
            respond(route, {}, 401)
        else:
            route.continue_()
    page.route("**/api/v1/projects/*", reject)
    page.get_by_role("button", name="Delete", exact=True).first.click()
    expect(page.get_by_text("Your session ended.", exact=False)).to_be_visible()
    login(page)
    page.reload()
    expect(page.locator("#project_report-title")).to_have_value("Retained")
    assert attempts == ["DELETE"]


def test_cloud_owner_change_during_verification(page, site):
    cloud_config(page)
    session = {"expires_at": int(time.time()) + 3600, "expires_in": 3600, "refresh_token": "fixture",
               "access_token": "first", "token_type": "bearer", "user": {"id": "first"}}
    page.add_init_script("localStorage.setItem('sb-127-auth-token', JSON.stringify(" + json.dumps(session) + "))")
    held, reads = [], []
    def verify(route):
        if route.request.headers.get("authorization") == "Bearer first":
            held.append(route)
        else:
            respond(route, {"id": "second", "email": "second@example.invalid"})
    def documents(route):
        reads.append(route.request.headers.get("authorization") == "Bearer second")
        respond(route, [])
    page.route("**/api/v1/auth/me", verify)
    page.route("**/api/v1/documents*", documents)
    page.goto(site + "/documents")
    for _ in range(50):
        if held:
            break
        page.wait_for_timeout(40)
    assert held and not reads
    page.evaluate("""session => {
        localStorage.setItem('sb-127-auth-token', JSON.stringify(session))
        const channel = new BroadcastChannel('sb-127-auth-token')
        channel.postMessage({event: 'SIGNED_IN', session})
        channel.close()
    }""", {**session, "access_token": "second", "user": {"id": "second"}})
    expect(page.locator("main h1")).to_have_text("My Documents")
    respond(held[0], {"id": "first", "email": "first@example.invalid"})
    page.wait_for_timeout(300)
    assert reads == [True]
    expect(page.locator("main")).to_be_visible()


def test_rejected_cloud_restore_and_forbidden_action(page, site):
    cloud_config(page)
    session = {"expires_at": int(time.time()) + 3600, "refresh_token": "fixture", "access_token": "old",
               "token_type": "bearer", "user": {"id": "person-a"}}
    page.add_init_script("localStorage.setItem('sb-127-auth-token', JSON.stringify(" + json.dumps(session) + "))")
    page.route("**/api/v1/auth/me", lambda r: respond(r, {"detail": "private diagnostic"}, 401))
    page.goto(site + "/documents")
    expect(page.get_by_placeholder("Email address")).to_be_visible()
    expect(page.get_by_text("private diagnostic")).to_have_count(0)
    expect(page.locator("main")).to_have_count(0)
    page.unroute("**/api/v1/auth/me")
    page.unroute("**/api/v1/auth/config")
    page.goto(site + "/documents")
    page.route("**/api/v1/documents*", lambda r: respond(r, {}, 403))
    login(page)
    expect(page.locator("main h1")).to_have_text("My Documents")
    expect(page.get_by_placeholder("Demo access passcode")).to_have_count(0)
