from dataclasses import dataclass
from pathlib import Path
import struct
from urllib.parse import urljoin, urlparse
from uuid import uuid4

import fitz
from playwright.async_api import async_playwright

from app.core.config import settings
from app.services.pdf_analyzer import sanitize_filename
from app.services.security import (
    clean_untrusted_text,
    require_authorization,
    validate_public_http_url,
)

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass
class CapturedPageResult:
    url: str
    path: str
    title: str
    description: str
    headings: list[str]
    ui_features: list[str]
    content_excerpt: str
    stored_filename: str
    file_path: Path
    file_size: int


def _webp_dimensions(data: bytes) -> tuple[int, int]:
    """Parse width/height from a RIFF WEBP container (VP8X, VP8L, or VP8)."""
    if len(data) < 30 or not (data.startswith(b"RIFF") and data[8:12] == b"WEBP"):
        raise ValueError("Corrupt WEBP header.")
    chunk_type = data[12:16]
    if chunk_type == b"VP8X" and len(data) >= 30:
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return w, h
    if chunk_type == b"VP8L" and len(data) >= 25:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk_type == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    raise ValueError("Unsupported or corrupt WEBP bitstream.")


def _check_dimensions(width: int, height: int) -> None:
    if width <= 0 or height <= 0:
        raise ValueError("Image dimensions must be positive.")
    if width > settings.max_image_dimension or height > settings.max_image_dimension:
        raise ValueError(
            f"Image dimensions ({width}x{height}) exceed maximum {settings.max_image_dimension}px."
        )
    if width * height > settings.max_image_pixels:
        raise ValueError(
            f"Image pixel count ({width * height}) exceeds maximum {settings.max_image_pixels} pixels."
        )


def validate_and_normalize_image_upload(
    data: bytes, filename: str, max_bytes: int
) -> tuple[str, bytes]:
    """Validate signature-to-extension match, decode bounds, and normalize to canonical PNG when supported."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError(
            f"Unsupported image format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTS))}"
        )
    if not data:
        raise ValueError("Uploaded image file is empty.")
    if len(data) > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        raise ValueError(f"Image exceeds maximum size of {max_mb} MB.")

    is_png = data.startswith(b"\x89PNG\r\n\x1a\n")
    is_jpeg = data.startswith(b"\xff\xd8\xff")
    is_webp = len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"

    if ext == ".png" and not is_png:
        raise ValueError("File extension .png does not match PNG image contents.")
    if ext in {".jpg", ".jpeg"} and not is_jpeg:
        raise ValueError("File extension does not match JPEG image contents.")
    if ext == ".webp" and not is_webp:
        raise ValueError("File extension .webp does not match WEBP image contents.")

    if is_webp:
        w, h = _webp_dimensions(data)
        _check_dimensions(w, h)
        return "image/webp", data

    fmt = "png" if is_png else "jpeg"
    try:
        doc = fitz.open(stream=data, filetype=fmt)
        try:
            if len(doc) < 1:
                raise ValueError("Image contains no frames.")
            pix = doc[0].get_pixmap(alpha=False)
            _check_dimensions(pix.width, pix.height)
            png_bytes = pix.tobytes("png")
        finally:
            doc.close()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Corrupt or unreadable image file: {exc}") from exc

    return "image/png", png_bytes


def validate_image_upload(data: bytes, filename: str, max_bytes: int) -> str:
    mime_type, _ = validate_and_normalize_image_upload(data, filename, max_bytes)
    return mime_type


async def capture_website_pages(
    base_url: str,
    dest_dir: Path,
    paths: list[str],
    max_pages: int,
    authorized: bool,
    *,
    skip_ssrf_check: bool = False,
) -> list[CapturedPageResult]:
    """Safely capture same-origin pages using headless Chromium (read-only navigation)."""
    require_authorization(authorized, "this website")
    normalized_base = (
        base_url.strip()
        if skip_ssrf_check
        else validate_public_http_url(base_url)
    )
    origin = f"{urlparse(normalized_base).scheme}://{urlparse(normalized_base).netloc}"
    bounded_max = max(1, min(max_pages, settings.max_capture_pages))

    queue: list[str] = []
    seen: set[str] = set()

    def _enqueue(candidate: str) -> None:
        parsed = urlparse(candidate)
        if parsed.scheme not in {"http", "https"}:
            return
        if f"{parsed.scheme}://{parsed.netloc}" != origin:
            return
        clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"
        if parsed.query:
            clean = f"{clean}?{parsed.query}"
        if clean not in seen:
            seen.add(clean)
            queue.append(clean)

    _enqueue(normalized_base)
    for raw_path in paths:
        p = raw_path.strip()
        if p:
            _enqueue(urljoin(origin + "/", p.lstrip("/")))

    dest_dir.mkdir(parents=True, exist_ok=True)
    results: list[CapturedPageResult] = []

    async with async_playwright() as pw:
        browser = None
        context = None
        try:
            browser = await pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                ignore_https_errors=False,
                service_workers="block",
                accept_downloads=False,
            )

            # Block cross-origin navigations, unsafe redirects, workers, and private-network subresources
            async def _route_handler(route):
                req = route.request
                req_parsed = urlparse(req.url)
                if req_parsed.scheme not in {"http", "https", "data", "blob"}:
                    await route.abort()
                    return
                if req.resource_type in {"websocket", "eventsource", "manifest"}:
                    await route.abort()
                    return
                if req.is_navigation_request():
                    if f"{req_parsed.scheme}://{req_parsed.netloc}" != origin:
                        await route.abort()
                        return
                    if req_parsed.scheme in {"http", "https"} and not skip_ssrf_check:
                        try:
                            validate_public_http_url(req.url)
                        except ValueError:
                            await route.abort()
                            return
                    try:
                        resp = await route.fetch(max_redirects=0)
                        if 300 <= resp.status < 400:
                            loc = resp.headers.get("location", "")
                            target = urljoin(req.url, loc) if loc else ""
                            t_parsed = urlparse(target)
                            if f"{t_parsed.scheme}://{t_parsed.netloc}" != origin:
                                await route.abort()
                                return
                            if t_parsed.scheme in {"http", "https"} and not skip_ssrf_check:
                                validate_public_http_url(target)
                        await route.fulfill(response=resp)
                    except Exception:
                        await route.abort()
                    return
                if req_parsed.scheme in {"http", "https"} and not skip_ssrf_check:
                    try:
                        validate_public_http_url(req.url)
                    except ValueError:
                        await route.abort()
                        return
                await route.continue_()

            await context.route("**/*", _route_handler)

            idx = 0
            attempts = 0
            max_attempts = bounded_max * 2
            while idx < len(queue) and len(results) < bounded_max and attempts < max_attempts:
                target_url = queue[idx]
                idx += 1
                attempts += 1

                page = await context.new_page()
                try:
                    response = await page.goto(
                        target_url,
                        wait_until="domcontentloaded",
                        timeout=15000,
                    )
                    await page.wait_for_timeout(400)

                    final_parsed = urlparse(page.url)
                    if f"{final_parsed.scheme}://{final_parsed.netloc}" != origin:
                        continue
                    if response and response.status >= 400:
                        continue

                    extracted = await page.evaluate(
                        """() => {
                            const title = document.title || "";
                            const headings = Array.from(document.querySelectorAll("h1, h2, h3"))
                                .slice(0, 12)
                                .map(el => (el.textContent || "").trim())
                                .filter(Boolean);
                            const features = [];
                            if (document.querySelector("nav")) features.push("Navigation bar");
                            if (document.querySelector("aside, [role='complementary']")) features.push("Sidebar");
                            if (document.querySelector("table")) features.push("Data table");
                            if (document.querySelector("form")) features.push("Input form");
                            if (document.querySelector("input[type='search'], [role='search']")) features.push("Search control");
                            const btnCount = document.querySelectorAll("button").length;
                            if (btnCount > 0) features.push(`${btnCount} action button(s)`);
                            const text = (document.body?.innerText || "").trim();
                            const links = Array.from(document.querySelectorAll("a[href]"))
                                .slice(0, 30)
                                .map(a => a.href)
                                .filter(Boolean);
                            return { title, headings, features, text, links };
                        }"""
                    )

                    for link in extracted.get("links", []):
                        if len(queue) < bounded_max * 3:
                            _enqueue(link)

                    page_path = final_parsed.path or "/"
                    raw_title = clean_untrusted_text(
                        extracted.get("title", "") or (extracted.get("headings") or [""])[0] or page_path,
                        max_len=140,
                    )
                    headings = [
                        clean_untrusted_text(h, max_len=100)
                        for h in extracted.get("headings", [])
                    ]
                    ui_features = [
                        clean_untrusted_text(f, max_len=80)
                        for f in extracted.get("features", [])
                    ]
                    excerpt = clean_untrusted_text(extracted.get("text", ""), max_len=400)

                    desc_parts = []
                    if headings:
                        desc_parts.append(f"Primary sections: {', '.join(headings[:3])}.")
                    if ui_features:
                        desc_parts.append(f"UI elements: {', '.join(ui_features[:4])}.")
                    description = clean_untrusted_text(" ".join(desc_parts) or excerpt, max_len=300)

                    shot_id = uuid4().hex[:10]
                    safe_slug = sanitize_filename(
                        f"{page_path.strip('/') or 'home'}_{shot_id}.png",
                        f"page_{shot_id}.png",
                    )
                    if not safe_slug.endswith(".png"):
                        safe_slug = f"{safe_slug}.png"
                    file_path = dest_dir / safe_slug
                    await page.screenshot(path=str(file_path), full_page=False)
                    shot_size = file_path.stat().st_size
                    if shot_size > settings.max_screenshot_size_bytes:
                        file_path.unlink(missing_ok=True)
                        continue

                    results.append(
                        CapturedPageResult(
                            url=page.url,
                            path=page_path,
                            title=raw_title,
                            description=description,
                            headings=headings,
                            ui_features=ui_features,
                            content_excerpt=excerpt,
                            stored_filename=safe_slug,
                            file_path=file_path,
                            file_size=shot_size,
                        )
                    )
                except Exception:
                    continue
                finally:
                    await page.close()
        finally:
            if context is not None:
                await context.close()
            if browser is not None:
                await browser.close()

    if not results:
        raise ValueError(
            "No accessible same-origin pages could be captured. "
            "Check that the URL is reachable and does not require authentication."
        )

    return results
