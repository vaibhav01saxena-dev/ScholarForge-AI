import hashlib
import re
from collections import Counter
from pathlib import Path
from uuid import uuid4

import fitz  # PyMuPDF

from app.schemas.models import (
    CitationProfile,
    DetectedSection,
    MarginsPt,
    PageDimensions,
    PagePreview,
    TemplateProfile,
    TypographyProfile,
)

HEADING_NUMBER_RE = re.compile(
    r"^(?:(Chapter\s+\d+|CHAPTER\s+\d+)|(\d+(?:\.\d+){0,3})|([IVXLCDM]+\.))\s+(.+)$"
)
STANDARD_HEADINGS = {
    "abstract",
    "introduction",
    "literature review",
    "related work",
    "methodology",
    "system design",
    "system architecture",
    "implementation",
    "results",
    "experiments",
    "discussion",
    "conclusion",
    "conclusions",
    "future scope",
    "references",
    "bibliography",
    "appendix",
}
IEEE_CITE_RE = re.compile(r"\[\d+(?:\s*,\s*\d+|\s*-\s*\d+)*\]")
APA_CITE_RE = re.compile(r"\([A-Z][A-Za-z-]+(?:\s+et\s+al\.)?(?:\s*&\s*[A-Z][A-Za-z-]+)?,\s*(?:19|20)\d{2}[a-z]?\)")
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")


def sanitize_filename(filename: str, fallback: str = "document.pdf") -> str:
    """Return a safe, single-segment filename without path traversal characters."""
    name = Path(filename or fallback).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("._")
    if not cleaned:
        return fallback
    return cleaned[:120]


def validate_pdf_bytes(data: bytes, filename: str, max_bytes: int) -> None:
    """Validate PDF size, extension, magic bytes, and structural readability."""
    if not filename.lower().endswith(".pdf"):
        raise ValueError("Only .pdf files are accepted for reference documents.")
    if not data:
        raise ValueError("Uploaded PDF file is empty.")
    if len(data) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ValueError(f"PDF exceeds maximum allowed size of {max_mb} MB.")
    if not data.lstrip().startswith(b"%PDF-"):
        raise ValueError("File does not have a valid %PDF- header.")


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _guess_paper_size(width_pt: float, height_pt: float) -> str:
    # Tolerance of 8 pt around standard dimensions
    if abs(width_pt - 595.28) < 8 and abs(height_pt - 841.89) < 8:
        return "A4"
    if abs(width_pt - 612.0) < 8 and abs(height_pt - 792.0) < 8:
        return "US Letter"
    if abs(width_pt - 841.89) < 8 and abs(height_pt - 595.28) < 8:
        return "A4 Landscape"
    return "Custom"


def _clean_untrusted_text(text: str, max_len: int = 500) -> str:
    """Normalize whitespace and strip control chars; treat all PDF text as untrusted data."""
    normalized = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized[:max_len]


def analyze_pdf(file_path: Path) -> tuple[TemplateProfile, list[PagePreview]]:
    """Extract structural, typographic, and layout metadata from a PDF file."""
    try:
        doc = fitz.open(file_path)
    except Exception as exc:
        raise ValueError(f"Unable to parse PDF file: {exc}") from exc

    try:
        page_count = len(doc)
        if page_count == 0:
            raise ValueError("PDF contains zero pages.")

        first_rect = doc[0].rect
        width_pt = round(float(first_rect.width), 2)
        height_pt = round(float(first_rect.height), 2)
        page_dims = PageDimensions(
            width_pt=width_pt,
            height_pt=height_pt,
            width_mm=round(width_pt * 25.4 / 72.0, 1),
            height_mm=round(height_pt * 25.4 / 72.0, 1),
            paper_size=_guess_paper_size(width_pt, height_pt),
        )

        font_size_counter: Counter[float] = Counter()
        font_families: set[str] = set()
        left_margins: list[float] = []
        right_margins: list[float] = []
        top_margins: list[float] = []
        bottom_margins: list[float] = []

        total_chars = 0
        image_pages = 0
        table_count = 0
        page_previews: list[PagePreview] = []
        raw_lines: list[tuple[int, float, str]] = []
        full_text_sample: list[str] = []

        for idx, page in enumerate(doc):
            page_num = idx + 1
            text = page.get_text("text") or ""
            char_len = len(text.strip())
            total_chars += char_len

            if page.get_images(full=False):
                image_pages += 1

            if idx < 3:
                page_previews.append(
                    PagePreview(
                        page=page_num,
                        char_count=char_len,
                        excerpt=_clean_untrusted_text(text, max_len=450),
                    )
                )

            if idx < 15:
                full_text_sample.append(text)

            # Table detection (lightweight, best-effort)
            if hasattr(page, "find_tables"):
                try:
                    found = page.find_tables()
                    if found and getattr(found, "tables", None):
                        table_count += len(found.tables)
                except Exception:
                    pass

            # Block/span inspection for typography & margins
            page_dict = page.get_text("dict")
            p_rect = page.rect
            for block in page_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue
                bbox = block.get("bbox")
                if bbox and len(bbox) == 4:
                    x0, y0, x1, y1 = bbox
                    if x0 >= 0 and y0 >= 0:
                        left_margins.append(float(x0))
                        top_margins.append(float(y0))
                        right_margins.append(max(0.0, float(p_rect.width - x1)))
                        bottom_margins.append(max(0.0, float(p_rect.height - y1)))

                for line in block.get("lines", []):
                    spans = line.get("spans", [])
                    if not spans:
                        continue
                    line_text = "".join(s.get("text", "") for s in spans).strip()
                    if not line_text:
                        continue
                    max_size = 0.0
                    for s in spans:
                        sz = round(float(s.get("size", 0.0)), 1)
                        if sz > 0:
                            font_size_counter[sz] += len(s.get("text", "").strip())
                            max_size = max(max_size, sz)
                        fname = str(s.get("font", "")).split("+")[-1].strip()
                        if fname:
                            font_families.add(fname)
                    raw_lines.append((page_num, max_size, line_text))

        avg_chars = total_chars / max(1, page_count)
        is_scanned = avg_chars < 50 and image_pages > 0

        limitations: list[str] = []
        if is_scanned:
            limitations.append(
                "Scanned or image-only PDF detected (minimal embedded text). "
                "OCR is not enabled in this phase; headings, margins, and citations could not be reliably extracted."
            )
        elif avg_chars < 50:
            limitations.append(
                "Very little embedded text found in this PDF; structural extraction is limited."
            )

        body_font_size = font_size_counter.most_common(1)[0][0] if font_size_counter else None
        heading_sizes = sorted(
            [
                sz
                for sz, _ in font_size_counter.items()
                if body_font_size and sz >= round(body_font_size * 1.1, 1)
            ],
            reverse=True,
        )[:5]

        margins = MarginsPt(
            top=round(min(top_margins), 1) if top_margins else None,
            bottom=round(min(bottom_margins), 1) if bottom_margins else None,
            left=round(min(left_margins), 1) if left_margins else None,
            right=round(min(right_margins), 1) if right_margins else None,
        )

        # Heading & chapter hierarchy detection
        detected_sections: list[DetectedSection] = []
        seen_titles: set[str] = set()
        for page_num, sz, line_text in raw_lines:
            clean_line = _clean_untrusted_text(line_text, max_len=160)
            if len(clean_line) < 3 or len(clean_line) > 120:
                continue

            match = HEADING_NUMBER_RE.match(clean_line)
            is_larger = body_font_size is not None and sz >= round(body_font_size * 1.12, 1)
            is_standard = clean_line.lower().rstrip(":") in STANDARD_HEADINGS

            if match or (is_larger and len(clean_line.split()) <= 12) or is_standard:
                norm_key = clean_line.lower()
                if norm_key in seen_titles:
                    continue
                seen_titles.add(norm_key)

                number = ""
                title = clean_line
                level = 1
                if match:
                    chapter_part, num_part, roman_part, rest = match.groups()
                    if chapter_part:
                        number = chapter_part
                        title = rest.strip()
                        level = 1
                    elif num_part:
                        number = num_part
                        title = rest.strip()
                        level = min(4, num_part.count(".") + 1)
                    elif roman_part:
                        number = roman_part
                        title = rest.strip()
                        level = 1
                elif is_larger and heading_sizes:
                    level = 1 if sz >= heading_sizes[0] else 2

                detected_sections.append(
                    DetectedSection(
                        id=f"sec-{uuid4().hex[:8]}",
                        level=level,
                        number=number,
                        title=title,
                        page=page_num,
                    )
                )
                if len(detected_sections) >= 60:
                    break

        if not is_scanned and not detected_sections:
            limitations.append(
                "No clear numbered headings or typographic section hierarchy detected."
            )

        # Citation pattern detection
        sample_blob = "\n".join(full_text_sample)
        ieee_hits = len(IEEE_CITE_RE.findall(sample_blob))
        apa_hits = len(APA_CITE_RE.findall(sample_blob))
        doi_hits = len(DOI_RE.findall(sample_blob))

        patterns_found: list[str] = []
        if ieee_hits > 0:
            patterns_found.append(f"IEEE numeric ({ieee_hits} matches)")
        if apa_hits > 0:
            patterns_found.append(f"Author-year / APA ({apa_hits} matches)")
        if doi_hits > 0:
            patterns_found.append(f"DOI links ({doi_hits} matches)")

        if ieee_hits >= apa_hits and ieee_hits > 0:
            detected_style = "ieee"
        elif apa_hits > ieee_hits and apa_hits > 0:
            detected_style = "apa"
        else:
            detected_style = "unknown"

        doc_class = (
            "project_report"
            if any("chapter" in s.number.lower() or "chapter" in s.title.lower() for s in detected_sections)
            else "research_paper"
            if any("abstract" in s.title.lower() for s in detected_sections)
            else "academic_document"
        )

        profile = TemplateProfile(
            document_class=doc_class,
            page_count=page_count,
            page_dimensions=page_dims,
            margins_pt=margins,
            typography=TypographyProfile(
                body_font_size_pt=body_font_size,
                heading_font_sizes_pt=heading_sizes,
                font_families=sorted(font_families)[:10],
            ),
            citation_profile=CitationProfile(
                detected_style=detected_style,
                patterns_found=patterns_found,
                sample_count=ieee_hits + apa_hits,
            ),
            table_count=table_count,
            detected_sections=detected_sections,
            is_scanned=is_scanned,
            extraction_limitations=limitations,
        )
        return profile, page_previews
    finally:
        doc.close()
