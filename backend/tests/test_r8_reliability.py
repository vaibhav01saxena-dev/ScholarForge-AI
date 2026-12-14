"""Phase R8 regression tests: OPS-04, OPS-05, OPS-07, static serving, and launcher/deployment contracts."""
from pathlib import Path
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.main import _mount_static_frontend, app
from scripts.backup_restore import create_backup, restore_backup, verify_backup


@pytest.fixture()
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.88", 50000)) as c:
        yield c


def test_ops04_persistence_mode_and_local_restart_preservation(client: TestClient, tmp_path, monkeypatch):
    """OPS-04: Local profile reports persistent_local and preserves DB + uploads across restarts; hosted_demo_mode reports ephemeral_hosted."""
    res_local = client.get("/api/v1/status").json()
    assert res_local["persistence_mode"] == "persistent_local"

    monkeypatch.setattr(settings, "hosted_demo_mode", True)
    res_hosted = client.get("/api/v1/status").json()
    assert res_hosted["persistence_mode"] == "ephemeral_hosted"
    monkeypatch.setattr(settings, "hosted_demo_mode", False)

    # Create project + supporting upload, then re-open TestClient against same data_dir
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "project_report", "title": "Persistent Project"},
    ).json()
    up = client.post(
        f"/api/v1/projects/{proj['id']}/supporting-docs",
        files={"file": ("persist.txt", b"PERSISTED_CONTENT_99", "text/plain")},
    )
    assert up.status_code == 201

    with TestClient(app, base_url="http://localhost", client=("127.0.0.88", 50000)) as c2:
        listed = c2.get("/api/v1/projects?workspace_type=project_report").json()
        assert any(p["id"] == proj["id"] and len(p["supporting_docs"]) == 1 for p in listed)


def test_ops05_backup_verify_and_isolated_restore(client: TestClient, tmp_path):
    """OPS-05: Consistent SQLite + uploads backup, SHA-256 verification, tamper detection, and safe restore."""
    proj = client.post(
        "/api/v1/projects",
        json={"workspace_type": "project_report", "title": "Backup Target"},
    ).json()
    client.post(
        f"/api/v1/projects/{proj['id']}/supporting-docs",
        files={"file": ("evidence.txt", b"BACKUP_EVIDENCE_XYZ", "text/plain")},
    )

    backup_dir = tmp_path / "backup_snap"
    manifest = create_backup(settings.data_dir, backup_dir)
    assert manifest["row_counts"]["projects"] >= 1
    assert len(manifest["upload_files"]) >= 1
    assert not (backup_dir / ".env").exists()

    verified = verify_backup(backup_dir)
    assert verified["db_sha256"] == manifest["db_sha256"]

    # Isolated restore succeeds into clean directory
    restore_dir = tmp_path / "restored_data"
    restore_backup(backup_dir, restore_dir)
    conn = sqlite3.connect(str(restore_dir / "scholarforge.db"))
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM projects WHERE id = ?", (proj["id"],)).fetchone()[0]
        assert cnt == 1
    finally:
        conn.close()

    # Refuses to overwrite existing DB without --force
    with pytest.raises(FileExistsError):
        restore_backup(backup_dir, restore_dir, force=False)

    # Detects tampered upload file
    first_rel = next(iter(manifest["upload_files"]))
    (backup_dir / "uploads" / first_rel).write_bytes(b"TAMPERED")
    with pytest.raises(RuntimeError, match="Hash mismatch"):
        verify_backup(backup_dir)


def test_ops07_static_serving_and_launcher_files(tmp_path, monkeypatch):
    """OPS-07: FastAPI static mount serves exported routes cleanly without intercepting /api; launcher & render.yaml exist."""
    static_dir = tmp_path / "out"
    (static_dir / "_next").mkdir(parents=True)
    (static_dir / "index.html").write_text("<html><body>Home</body></html>", encoding="utf-8")
    (static_dir / "login.html").write_text("<html><body>Login</body></html>", encoding="utf-8")
    (static_dir / "documents.html").write_text("<html><body>Docs</body></html>", encoding="utf-8")

    monkeypatch.setattr(settings, "serve_static_dir", str(static_dir))
    test_app = FastAPI()

    @test_app.get("/health")
    def _h():
        return {"status": "ok"}

    _mount_static_frontend(test_app)
    tc = TestClient(test_app)
    assert tc.get("/").status_code == 200
    assert "Home" in tc.get("/").text
    assert tc.get("/login").status_code == 200
    assert "Login" in tc.get("/login").text
    assert tc.get("/documents").status_code == 200
    assert tc.get("/api/v1/unknown").status_code == 404

    repo_root = Path(__file__).resolve().parents[2]
    assert (repo_root / "Start ScholarForge.bat").is_file()
    assert (repo_root / "Stop ScholarForge.bat").is_file()
    assert (repo_root / "render.yaml").is_file()
    assert (repo_root / "DEPLOYMENT.md").is_file()
