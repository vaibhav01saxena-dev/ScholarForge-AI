"""Offline R2 Chromium behavioral tests (OPS-06, SEC-04, UI-09, UI-10)."""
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
            app_env="production", dev_auth_bypass=False, data_dir=tmp_path_factory.mktemp("demo_r2"),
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
    page.set_default_timeout(8000)
    page.on("pageerror", lambda err: errors.append(str(err)))
    yield page
    assert not errors
    context.close()


def login(page):
    page.get_by_placeholder("Demo access passcode").fill(CODE)
    page.get_by_text("Unlock Demo Session", exact=True).click()
    expect(page.locator("main")).to_be_visible()


def test_cold_start_auto_recovery_without_manual_backend_visit(page, site):
    calls = 0

    def handle_status(route):
        nonlocal calls
        calls += 1
        if calls <= 2:
            route.fulfill(status=503, headers={"Content-Type": "application/json", "Retry-After": "1"},
                          body=json.dumps({"detail": "Starting"}))
        else:
            route.continue_()

    page.route("**/api/v1/status", handle_status)
    page.goto(site + "/")
    expect(page.get_by_text("ScholarForge is starting. This can take a minute. We’ll keep trying.")).to_be_visible()
    expect(page.get_by_placeholder("Demo access passcode")).to_be_visible(timeout=10000)
    assert calls >= 3


def test_failed_library_read_shows_retry_instead_of_empty_state(page, site):
    page.goto(site + "/")
    login(page)
    page.route("**/api/v1/documents", lambda r: r.fulfill(status=500, body="err"), times=2)
    page.goto(site + "/documents")
    expect(page.get_by_text("No saved drafts yet")).to_have_count(0)
    expect(page.get_by_role("button", name="Retry")).to_be_visible()
    page.get_by_role("button", name="Retry").click()
    expect(page.get_by_text("No saved drafts yet")).to_be_visible()


def test_failed_media_preview_shows_recoverable_error(page, site):
    page.goto(site + "/")
    login(page)
    fake_shot = [{
        "id": "scr_1", "project_id": None, "source_type": "manual_upload",
        "page_url": "", "page_path": "", "title": "Broken Figure",
        "description": "Test", "headings": [], "ui_features": [],
        "file_path": "x.png", "file_size": 10, "selected": True,
        "capture_status": "completed", "error_message": None,
        "created_at": "2026-12-14T00:00:00Z", "updated_at": "2026-12-14T00:00:00Z",
    }]
    page.route("**/api/v1/screenshots", lambda r: r.fulfill(
        status=200, headers={"Content-Type": "application/json"}, body=json.dumps(fake_shot)
    ))
    page.route("**/api/v1/screenshots/scr_1/file", lambda r: r.fulfill(status=500, body="err"), times=4)
    page.goto(site + "/screenshots")
    expect(page.get_by_text("Preview unavailable.").first).to_be_visible()
    expect(page.get_by_role("button", name="Retry").first).to_be_visible()


def test_offline_online_transition_and_429_message(page, site):
    page.goto(site + "/")
    login(page)

    # Simulate browser offline -> online recovery
    page.context.set_offline(True)
    page.evaluate("window.dispatchEvent(new Event('offline'))")
    expect(page.get_by_text("You’re offline. We’ll reconnect when your network returns.")).to_be_visible()
    page.context.set_offline(False)
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(page.get_by_text("You’re offline. We’ll reconnect when your network returns.")).to_have_count(0, timeout=10000)

    # Browser-readable 429 Retry-After message
    page.route("**/api/v1/documents", lambda r: r.fulfill(
        status=429,
        headers={
            "Content-Type": "application/json",
            "Retry-After": "30",
            "Access-Control-Allow-Origin": site,
            "Access-Control-Expose-Headers": "Retry-After",
        },
        body=json.dumps({"detail": "Too many requests"}),
    ), times=1)
    page.goto(site + "/documents")
    expect(page.get_by_text("Too many requests. Try again in 30 seconds.").first).to_be_visible()


def test_route_navigation_cancels_in_flight_reads(page, site):
    page.goto(site + "/")
    login(page)
    aborted = []
    page.on("requestfailed", lambda r: aborted.append(r.url) if "/api/v1/documents" in r.url else None)
    pending = []
    page.route("**/api/v1/documents", lambda r: pending.append(r))
    page.goto(site + "/documents")
    for _ in range(40):
        if pending:
            break
        page.wait_for_timeout(50)
    assert pending, "Expected /api/v1/documents read to start"
    page.get_by_role("button", name="Toggle navigation").click()
    page.get_by_role("link", name="Settings").click()
    expect(page.get_by_role("heading", name="Settings")).to_be_visible()
    assert aborted, "Expected in-flight /api/v1/documents read to be aborted on navigation"
