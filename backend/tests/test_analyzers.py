import http.server
import io
import socketserver
import threading
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.db.database import ensure_storage_dirs, init_db
from app.main import app
from app.services.security import validate_github_repo_url, validate_public_http_url


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    ensure_storage_dirs(tmp_path)
    init_db(tmp_path / "scholarforge.db")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 4000)) as test_client:
        yield test_client


def _create_project(client: TestClient, workspace_type: str = "project_report") -> str:
    res = client.post(
        "/api/v1/projects",
        json={"workspace_type": workspace_type, "title": "Analyzer Test Project"},
    )
    assert res.status_code == 201
    return res.json()["id"]


def test_ssrf_and_github_url_validation():
    with pytest.raises(ValueError):
        validate_public_http_url("http://127.0.0.1:8001/health")
    with pytest.raises(ValueError):
        validate_public_http_url("http://localhost:3000")
    with pytest.raises(ValueError):
        validate_public_http_url("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValueError):
        validate_public_http_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        validate_github_repo_url("https://evil.com/owner/repo")


def test_website_capture_playwright_and_screenshot_crud(client: TestClient, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "allow_website_capture", True)
    project_id = _create_project(client, "project_report")

    # Reject without authorization
    unauth = client.post(
        "/api/v1/screenshots/capture",
        json={
            "url": "https://example.com",
            "workspace_type": "project_report",
            "project_id": project_id,
            "authorized": False,
        },
    )
    assert unauth.status_code == 400

    # Spin up ephemeral local HTML server and allow it in test-only SSRF bypass
    html_body = (
        b"<!doctype html><html><head><title>ScholarForge Demo</title></head>"
        b"<body><nav>Menu</nav><h1>System Dashboard</h1>"
        b"<form><button>Run</button></form>"
        b"<a href='/docs'>Docs</a></body></html>"
    )

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html_body)

        def log_message(self, format, *args):
            return

    with socketserver.TCPServer(("127.0.0.1", 0), _Handler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            monkeypatch.setattr(
                "app.services.screenshot_agent.validate_public_http_url",
                lambda u: u.strip(),
            )
            res = client.post(
                "/api/v1/screenshots/capture",
                json={
                    "url": f"http://127.0.0.1:{port}",
                    "paths": ["/docs"],
                    "max_pages": 2,
                    "workspace_type": "project_report",
                    "project_id": project_id,
                    "authorized": True,
                },
            )
        finally:
            httpd.shutdown()

    assert res.status_code == 201
    shots = res.json()
    assert len(shots) >= 1
    shot_id = shots[0]["id"]
    assert shots[0]["title"] == "ScholarForge Demo"
    assert "Navigation bar" in shots[0]["ui_features"]

    # Inline image preview
    img_res = client.get(f"/api/v1/screenshots/{shot_id}/file")
    assert img_res.status_code == 200
    assert img_res.headers["content-type"] == "image/png"
    assert img_res.headers["x-content-type-options"] == "nosniff"

    # Edit title/description & selection
    patch_res = client.patch(
        f"/api/v1/screenshots/{shot_id}",
        json={"title": "Figure 1: Dashboard", "selected": False},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["title"] == "Figure 1: Dashboard"
    assert patch_res.json()["selected"] is False

    # Delete
    del_res = client.delete(f"/api/v1/screenshots/{shot_id}")
    assert del_res.status_code == 204


def test_repo_zip_analysis_exclusions_and_zip_slip_guard(client: TestClient):
    project_id = _create_project(client, "research_paper")

    # Zip Slip traversal attempt must be rejected
    evil_buf = io.BytesIO()
    with zipfile.ZipFile(evil_buf, "w") as zf:
        zf.writestr("../../evil.txt", "pwned")
    evil_res = client.post(
        "/api/v1/repositories/upload-zip",
        data={
            "workspace_type": "research_paper",
            "project_id": project_id,
            "authorized": "true",
        },
        files={"file": ("evil.zip", evil_buf.getvalue(), "application/zip")},
    )
    assert evil_res.status_code == 400

    # Valid repository ZIP with node_modules and .env that must be excluded
    ok_buf = io.BytesIO()
    with zipfile.ZipFile(ok_buf, "w") as zf:
        zf.writestr("my-repo/README.md", "# Demo App\nA FastAPI and Next.js project.")
        zf.writestr("my-repo/backend/requirements.txt", "fastapi>=0.115.0\nuvicorn\n")
        zf.writestr(
            "my-repo/backend/main.py",
            "@app.get('/items')\ndef list_items():\n    return []\n"
            "class ItemModel(BaseModel):\n    name: str\n",
        )
        zf.writestr("my-repo/frontend/package.json", '{"dependencies":{"next":"16.0.0"}}')
        zf.writestr("my-repo/node_modules/pkg/index.js", "console.log('ignored')")
        zf.writestr("my-repo/.env", "SECRET_KEY=should_never_be_scanned")

    res = client.post(
        "/api/v1/repositories/upload-zip",
        data={
            "workspace_type": "research_paper",
            "project_id": project_id,
            "authorized": "true",
        },
        files={"file": ("my-repo.zip", ok_buf.getvalue(), "application/zip")},
    )
    assert res.status_code == 201
    body = res.json()
    repo_id = body["id"]
    assert body["files_scanned"] == 4
    assert body["files_skipped"] == 2
    assert "GET /items" in body["api_endpoints"]
    assert "schema:ItemModel" in body["database_models"]
    assert "fastapi" in body["dependencies"]
    assert "next" in body["dependencies"]

    # Edit extracted analysis
    patch_res = client.patch(
        f"/api/v1/repositories/{repo_id}",
        json={"architecture_summary": "Verified Next.js + FastAPI architecture."},
    )
    assert patch_res.status_code == 200
    assert "Verified" in patch_res.json()["architecture_summary"]

    # Delete
    assert client.delete(f"/api/v1/repositories/{repo_id}").status_code == 204
