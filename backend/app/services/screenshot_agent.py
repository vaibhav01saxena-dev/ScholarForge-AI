from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse
from uuid import uuid4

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


def validate_image_upload(data: bytes, filename: str, max_bytes: int) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError(
            f"Unsupported image format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTS))}"
        )
    if not data:
        raise ValueError("Uploaded image file is empty.")
    if len(data) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ValueError(f"Image exceeds maximum size of {max_mb} MB.")

    is_png = data.startswith(b"\x89PNG\r\n\x1a\n")
    is_jpeg = data.startswith(b"\xff\xd8\xff")
    is_webp = data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    if not (is_png or is_jpeg or is_webp):
        raise ValueError("File does not match a valid PNG, JPEG, or WEBP signature.")

    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }[ext]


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
        browser = await pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            ignore_https_errors=False,
        )

        # Block cross-origin navigations, unsafe redirects, and private-network subresources
        async def _route_handler(route):
            req = route.request
            req_parsed = urlparse(req.url)
            if req_parsed.scheme not in {"http", "https", "data", "blob"}:
                await route.abort()
                return
            if req.is_navigation_request():
                if f"{req_parsed.scheme}://{req_parsed.netloc}" != origin:
                    await route.abort()
                    return
            elif req_parsed.scheme in {"http", "https"} and not skip_ssrf_check:
                try:
                    validate_public_http_url(req.url)
                except ValueError:
                    await route.abort()
                    return
            await route.continue_()

        await context.route("**/*", _route_handler)

        try:
            idx = 0
            while idx < len(queue) and len(results) < bounded_max:
                target_url = queue[idx]
                idx += 1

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
                            file_size=file_path.stat().st_size,
                        )
                    )
                except Exception:
                    continue
                finally:
                    await page.close()
        finally:
            await context.close()
            await browser.close()

    if not results:
        raise ValueError(
            "No accessible same-origin pages could be captured. "
            "Check that the URL is reachable and does not require authentication."
        )

    return results
