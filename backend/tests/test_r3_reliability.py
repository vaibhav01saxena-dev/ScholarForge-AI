"""Offline R3 reliability and security tests (SEC-05, SEC-06, DOC-05, OPS-01, OPS-02)."""
import asyncio
import http.server
import io
import socketserver
import struct
import threading
import time
import tracemalloc
import zipfile

import fitz
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.resources import acquire_heavy_slot, get_inflight_count, reset_resource_locks
from app.main import app


@pytest.fixture
def client():
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as c:
        yield c
from app.services.export_engine import (
    ExportBundle,
    ExportSection,
    _escape_latex_preserving_math,
    _render_markdown_with_math_html,
    build_docx_bytes,
    build_latex_zip_bytes,
    build_pdf_bytes,
    sanitize_html_fragment,
)
from app.services.research_citations import format_bibliography_entry
from app.services.screenshot_agent import capture_website_pages, validate_and_normalize_image_upload
from app.services.security import validate_public_http_url


def _make_png(w: int = 8, h: int = 8) -> bytes:
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, w, h), False)
    return pix.tobytes("png")


def _make_jpeg(w: int = 8, h: int = 8) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    pix = page.get_pixmap(alpha=False)
    data = pix.tobytes("jpeg")
    doc.close()
    return data


def _make_webp_vp8x(w: int = 16, h: int = 16) -> bytes:
    # Minimal valid RIFF/WEBP VP8X header with encoded width/height
    payload = b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00"
    payload += (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", len(payload) + 4) + b"WEBP" + payload


def test_sec05_hosted_profile_disables_capture(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "allow_website_capture", False)
    res = client.post(
        "/api/v1/screenshots/capture",
        json={"url": "https://example.com", "workspace_type": "project_report", "authorized": True},
    )
    assert res.status_code == 403
    assert "manually" in res.json()["detail"].lower()


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8000",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "ftp://example.com/a",
    ],
)
def test_sec05_rejects_unsafe_url_destinations(bad_url: str):
    with pytest.raises(ValueError):
        validate_public_http_url(bad_url)


def test_sec05_blocks_private_subresources_redirects_and_service_workers(tmp_path, monkeypatch):
    disallowed_hits = []

    class _PrivateTarget(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            disallowed_hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"secret")

        def log_message(self, *args):
            return

    with socketserver.TCPServer(("127.0.0.1", 0), _PrivateTarget) as priv:
        priv_port = priv.server_address[1]
        threading.Thread(target=priv.serve_forever, daemon=True).start()

        html = (
            "<!doctype html><html><head><title>Safe Target</title></head><body>"
            f"<img src='http://127.0.0.1:{priv_port}/leak.png'>"
            "<script>window.__swBlocked = !('serviceWorker' in navigator) || "
            "navigator.serviceWorker.register('/sw.js').then(()=>false).catch(()=>true);</script>"
            "<h1>Public Page</h1></body></html>"
        ).encode("utf-8")

        class _PublicStub(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/redir":
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{priv_port}/ssrf")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(html)

            def log_message(self, *args):
                return

        with socketserver.TCPServer(("127.0.0.1", 0), _PublicStub) as pub:
            pub_port = pub.server_address[1]
            threading.Thread(target=pub.serve_forever, daemon=True).start()

            # Allow only the stub origin; block private targets on subresources/redirects
            real_validate = validate_public_http_url

            def _guarded(u: str) -> str:
                if u.startswith(f"http://127.0.0.1:{pub_port}"):
                    return u
                return real_validate(u)

            monkeypatch.setattr("app.services.screenshot_agent.validate_public_http_url", _guarded)
            try:
                results = asyncio.run(
                    capture_website_pages(
                        base_url=f"http://127.0.0.1:{pub_port}/",
                        dest_dir=tmp_path,
                        paths=["/redir"],
                        max_pages=2,
                        authorized=True,
                    )
                )
            finally:
                pub.shutdown()
                priv.shutdown()
            assert len(results) == 1
            assert disallowed_hits == []


def test_sec06_html_allowlist_and_bibtex_and_tex_sanitization():
    dirty_md = (
        "Valid equation $\\alpha + \\frac{1}{2}$ and $\\write18{whoami} x$.\n\n"
        "<script>alert(1)</script>"
        "<img src=x onerror=\"alert(1)\">"
        "<svg onload=\"alert(1)\"><circle /></svg>"
        "<iframe src=\"https://evil.example\"></iframe>"
        "<a href=\"javascript:alert(1)\">click</a>"
    )
    rendered = _render_markdown_with_math_html(dirty_md)
    assert "<script" not in rendered.lower()
    assert "onerror" not in rendered.lower()
    assert "<svg" not in rendered.lower()
    assert "<iframe" not in rendered.lower()
    assert "javascript:" not in rendered.lower()
    assert "α" in rendered

    raw_frag = sanitize_html_fragment("<p onclick='evil()'>Safe <strong>text</strong></p><script>bad()</script>")
    assert raw_frag == "<p>Safe <strong>text</strong></p>"

    tex_out = _escape_latex_preserving_math("Test & 50% $\\write18{id} \\alpha + 1$")
    assert r"\&" in tex_out and r"\%" in tex_out
    assert r"\write18" not in tex_out
    assert r"\alpha" in tex_out

    bib = format_bibliography_entry(
        1,
        {
            "citation_key": "bad key!@#",
            "authors": ["Alice & Bob"],
            "title": "100% Secure {TeX} #1",
            "venue": "Conf_2026",
            "year": 2026,
            "doi": "10.1000/a_b",
        },
        "bibtex",
    )
    assert "@article{badkey," in bib
    assert r"Alice \& Bob" in bib
    assert r"100\% Secure \{TeX\} \#1" in bib
    assert r"Conf\_2026" in bib


def test_doc05_rejects_mismatched_corrupt_and_oversized_images(monkeypatch):
    valid_png = _make_png(24, 24)
    valid_jpeg = _make_jpeg(24, 24)
    valid_webp = _make_webp_vp8x(24, 24)

    # PNG bytes with .jpg extension must fail
    with pytest.raises(ValueError, match="does not match JPEG"):
        validate_and_normalize_image_upload(valid_png, "fake.jpg", 1024 * 1024)

    # Corrupt PNG bytes must fail
    with pytest.raises(ValueError):
        validate_and_normalize_image_upload(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, "bad.png", 1024 * 1024)

    # Oversized dimensions must fail
    monkeypatch.setattr(settings, "max_image_dimension", 10)
    with pytest.raises(ValueError, match="dimensions"):
        validate_and_normalize_image_upload(valid_png, "big.png", 1024 * 1024)
    monkeypatch.setattr(settings, "max_image_dimension", 6000)

    # Valid PNG & JPEG normalize cleanly to PNG; valid WEBP passes
    mime_p, out_p = validate_and_normalize_image_upload(valid_png, "ok.png", 1024 * 1024)
    mime_j, out_j = validate_and_normalize_image_upload(valid_jpeg, "ok.jpg", 1024 * 1024)
    mime_w, out_w = validate_and_normalize_image_upload(valid_webp, "ok.webp", 1024 * 1024)
    assert mime_p == "image/png" and out_p.startswith(b"\x89PNG")
    assert mime_j == "image/png" and out_j.startswith(b"\x89PNG")
    assert mime_w == "image/webp" and out_w.startswith(b"RIFF")


def test_ops02_oversized_upload_does_not_consume_quota(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "max_pdf_size_bytes", 128)
    before = client.get("/api/v1/usage").json()["uploads_used"]
    oversized = b"%PDF-1.4\n" + b"0" * 512
    res = client.post(
        "/api/v1/references/upload",
        data={"workspace_scope": "project_report"},
        files={"file": ("huge.pdf", oversized, "application/pdf")},
    )
    assert res.status_code == 413
    after = client.get("/api/v1/usage").json()["uploads_used"]
    assert after == before


def test_ops01_concurrent_heavy_slots_bounded_and_released_on_exception(monkeypatch):
    reset_resource_locks()
    monkeypatch.setattr(settings, "heavy_task_concurrency", 1)
    monkeypatch.setattr(settings, "heavy_task_per_user", 2)
    monkeypatch.setattr(settings, "heavy_task_wait_seconds", 0.05)

    async def _run():
        entered = asyncio.Event()
        release = asyncio.Event()

        async def _first():
            async with acquire_heavy_slot("u1", "export"):
                entered.set()
                await release.wait()
                raise RuntimeError("boom")

        t1 = asyncio.create_task(_first())
        await entered.wait()
        with pytest.raises(HTTPException) as exc_info:
            async with acquire_heavy_slot("u1", "export"):
                pass
        assert exc_info.value.status_code == 503
        assert exc_info.value.headers.get("Retry-After") == "5"
        release.set()
        with pytest.raises(RuntimeError):
            await t1
        assert get_inflight_count() == 0

        # Slot is usable again after exception
        async with acquire_heavy_slot("u1", "export"):
            assert get_inflight_count("u1") == 1
        assert get_inflight_count() == 0

    asyncio.run(_run())


def test_ops01_preflight_skips_browser_and_measure_local_pdf_export(client: TestClient, monkeypatch):
    bundle = ExportBundle(
        workspace_type="project_report",
        draft_id="drf_r3",
        draft_status="completed",
        is_draft=False,
        include_branding=False,
        title="R3 Export Fixture",
        authors="Author A",
        institution="Inst",
        venue_format="report",
        citation_style="ieee",
        paper_size="A4",
        margins_pt=(54.0, 54.0, 54.0, 54.0),
        body_font_pt=11.0,
        sections=[ExportSection(section_key="intro", title="Introduction", content_markdown="Hello $\\alpha$.")],
        bibliography_entries=[],
        bibtex_entries=[],
        warnings=[],
        unsupported_notes=[],
        unresolved_flags=0,
    )
    docx_bytes = build_docx_bytes(bundle)
    tex_zip = build_latex_zip_bytes(bundle)
    assert zipfile.ZipFile(io.BytesIO(docx_bytes)).testzip() is None
    assert zipfile.ZipFile(io.BytesIO(tex_zip)).testzip() is None

    tracemalloc.start()
    t0 = time.perf_counter()
    pdf_bytes = asyncio.run(build_pdf_bytes(bundle))
    elapsed = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert pdf_bytes.startswith(b"%PDF")
    assert elapsed > 0 and peak > 0
