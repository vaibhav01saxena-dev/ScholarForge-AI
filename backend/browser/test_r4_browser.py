"""Offline R4 Chromium behavioral tests (UI-04, UI-05, UI-06, UI-07, UI-08, UI-11)."""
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
            app_env="production", dev_auth_bypass=False, data_dir=tmp_path_factory.mktemp("demo_r4"),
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


def test_ui04_ui05_ui06_new_project_unsaved_steps_and_outline_sync(page, site):
    page.goto(site + "/")
    login(page)
    page.goto(site + "/project-report")

    # UI-11: blank title rejected client-side
    page.get_by_role("button", name="Create & Save").click()
    expect(page.get_by_text("Project title is required.")).to_be_visible()

    # Create Alpha project + outline
    page.get_by_placeholder("Project or manuscript title").fill("Alpha Report")
    page.get_by_role("button", name="Create & Save").click()
    expect(page.get_by_text("Project details saved.")).to_be_visible()
    page.get_by_role("button", name="Generate Outline").click()
    expect(page.get_by_text("Generated editable outline")).to_be_visible()
    expect(page.get_by_role("button", name="Generate Report")).to_be_enabled()

    # UI-04: Clicking New clears draft and disables Generate Report
    page.get_by_role("button", name="New").click()
    expect(page.get_by_role("button", name="Generate Report")).to_be_disabled()
    expect(page.get_by_role("heading", name="Untitled Project Report")).to_be_visible()

    # UI-05: Unsaved title survives step switch
    page.get_by_placeholder("Project or manuscript title").fill("Unsaved Draft Title")
    page.get_by_role("button", name="Supporting Evidence").click()
    page.get_by_role("button", name="Project Details").click()
    expect(page.get_by_placeholder("Project or manuscript title")).to_have_value("Unsaved Draft Title")


def test_ui07_documents_open_links_target_specific_drafts(page, site):
    page.goto(site + "/")
    login(page)
    for name in ("Doc Alpha", "Doc Beta"):
        page.goto(site + "/project-report")
        page.get_by_role("button", name="New").click()
        page.get_by_placeholder("Project or manuscript title").fill(name)
        page.get_by_role("button", name="Create & Save").click()
        expect(page.get_by_text("Project details saved.")).to_be_visible()
        page.get_by_role("button", name="Generate Outline").click()
        expect(page.get_by_text("Generated editable outline")).to_be_visible()

    page.goto(site + "/documents")
    expect(page.get_by_text("Doc Alpha")).to_be_visible()
    expect(page.get_by_text("Doc Beta")).to_be_visible()
    hrefs = page.locator("a[href*='/studio?workspace=project_report&draftId=']").evaluate_all(
        "els => els.map(e => e.getAttribute('href'))"
    )
    assert len(hrefs) >= 2 and len(set(hrefs)) >= 2


@pytest.mark.parametrize("width", [320, 375, 390, 768])
def test_ui08_narrow_viewports_never_clip_primary_actions(page, site, width: int):
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(site + "/")
    login(page)
    for route, btn_name in (
        ("/project-report", "Generate Report"),
        ("/research-paper", "Generate Paper"),
        ("/documents", "New Report"),
    ):
        page.goto(site + route)
        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert not overflow, f"Horizontal overflow on {route} at {width}px"
        box = page.get_by_role("button", name=btn_name).bounding_box()
        assert box is not None and box["x"] >= 0 and (box["x"] + box["width"]) <= width + 1
