"""Offline R8 Chromium behavioral tests (UI-05 refresh recovery, automatic Render wake-up, static routes)."""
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
            app_env="production", dev_auth_bypass=False, data_dir=tmp_path_factory.mktemp("demo_r8"),
            demo_access_code=CODE, demo_jwt_secret=secrets.token_hex(32),
            supabase_url="", supabase_jwt_secret="", supabase_service_role_key="",
            enforce_invite_allowlist=False, gemini_api_key="", openai_api_key="",
            cors_origins=ui,
        ).items():
            mp.setattr(settings, key, value)
        cors = next(m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware")
        mp.setitem(cors.kwargs, "allow_origins", [ui])
        mp.setattr(app, "middleware_stack", None)
        _DEMO_ATTEMPTS.clear()
        api_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=48761, log_level="warning"))
        api_thread = threading.Thread(target=api_server.run, daemon=True)
        api_thread.start()
        for _ in range(80):
            try:
                if urlopen("http://127.0.0.1:48761/health", timeout=0.5).status == 200:
                    break
            except Exception:
                time.sleep(0.1)
        next_bin = root / "node_modules" / "next" / "dist" / "bin" / "next"
        ui_proc = subprocess.Popen(
            ["node", str(next_bin), "start", "-H", "127.0.0.1", "-p", str(port)],
            cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(80):
            try:
                if urlopen(f"{ui}/login", timeout=0.5).status == 200:
                    break
            except Exception:
                time.sleep(0.1)
        try:
            yield ui
        finally:
            ui_proc.terminate()
            api_server.should_exit = True
            api_thread.join(timeout=5)
            ui_proc.wait(timeout=5)


def login(page):
    page.get_by_placeholder("Demo access passcode").fill(CODE)
    page.get_by_text("Unlock Demo Session", exact=True).click()
    expect(page.locator("main")).to_be_visible()


def test_ui05_refresh_recovery_and_discard(site):
    """UI-05: Unsaved brief edits survive full browser reload via sessionStorage and can be discarded cleanly."""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(site + "/login")
        login(page)
        page.goto(site + "/project-report")
        title_input = page.locator("#project_report-title")
        expect(title_input).to_be_visible()
        title_input.fill("Refresh Survived Title")

        # Full browser reload -> restored from sessionStorage
        page.reload()
        expect(page.locator("#project_report-title")).to_have_value("Refresh Survived Title")

        # Explicit Discard Unsaved clears recovered draft
        page.get_by_role("button", name="Discard Unsaved").click()
        expect(page.locator("#project_report-title")).to_have_value("")

        # Independent session does NOT see the other session's unsaved draft
        ctx2 = browser.new_context()
        page2 = ctx2.new_page()
        page2.goto(site + "/login")
        login(page2)
        page2.goto(site + "/project-report")
        expect(page2.locator("#project_report-title")).to_have_value("")
        ctx2.close()
        ctx.close()
        browser.close()


def test_render_automatic_wakeup_recovery(site):
    """Automatic wake-up: Simulated 503 cold-start on /api/v1/status recovers automatically to login/workspace."""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        hits = {"n": 0}

        def _cold_start_status(route):
            hits["n"] += 1
            if hits["n"] <= 2:
                route.fulfill(status=503, content_type="application/json", body='{"detail":"Starting"}')
            else:
                route.continue_()

        page.route("**/api/v1/status", _cold_start_status)
        page.goto(site + "/login")
        # Wait for automatic retries to recover without manual page reload
        expect(page.get_by_placeholder("Demo access passcode")).to_be_visible(timeout=15000)
        assert hits["n"] >= 3
        browser.close()


def test_new04_supabase_signup_claims_invite(site):
    """NEW-04 / SEC-02: Supabase registration validates invite, sends claim-invite once session exists, and unlocks workspace."""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        claimed = []
        cors_hdr = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        }
        page.route(
            "**/api/v1/auth/config",
            lambda r: r.fulfill(status=204, headers=cors_hdr)
            if r.request.method == "OPTIONS"
            else r.fulfill(
                status=200,
                headers=cors_hdr,
                json={"mode": "supabase", "supabase_configured": True, "demo_access_enabled": False, "dev_bypass_active": False, "invite_only": True},
            ),
        )
        page.route(
            "**/api/v1/auth/validate-invite",
            lambda r: r.fulfill(status=204, headers=cors_hdr)
            if r.request.method == "OPTIONS"
            else r.fulfill(status=200, headers=cors_hdr, json={"valid": True}),
        )
        page.route(
            "**/api/v1/auth/claim-invite",
            lambda r: r.fulfill(status=204, headers=cors_hdr)
            if r.request.method == "OPTIONS"
            else (claimed.append(r.request.post_data_json), r.fulfill(status=200, headers=cors_hdr, json={"claimed": True})),
        )
        page.route(
            "http://127.0.0.1:48762/auth/v1/signup**",
            lambda r: r.fulfill(status=204, headers=cors_hdr)
            if r.request.method == "OPTIONS"
            else r.fulfill(
                status=200,
                headers=cors_hdr,
                json={
                    "access_token": "sb-tok",
                    "refresh_token": "sb-ref",
                    "expires_in": 3600,
                    "token_type": "bearer",
                    "user": {"id": "sb-u1", "email": "new@example.com"},
                },
            ),
        )
        page.route(
            "**/api/v1/auth/me",
            lambda r: r.fulfill(status=204, headers=cors_hdr)
            if r.request.method == "OPTIONS"
            else r.fulfill(
                status=200,
                headers=cors_hdr,
                json={"id": "sb-u1", "email": "new@example.com"},
            ),
        )
        page.goto(site + "/login")
        page.get_by_role("button", name="Register").click()
        page.get_by_placeholder("Email address").fill("new@example.com")
        page.get_by_placeholder("Password").fill("StrongPass123!")
        page.get_by_placeholder("Beta invite code").fill("BETA-CODE-1")
        page.locator("button[type='submit']").click()
        expect(page.locator("main")).to_be_visible(timeout=8000)
        assert len(claimed) >= 1
        assert claimed[0]["code"] == "BETA-CODE-1"
        browser.close()
