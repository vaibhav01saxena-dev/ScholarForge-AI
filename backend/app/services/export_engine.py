import base64
import hashlib
import html
from html.parser import HTMLParser
import io
import json
import re
import textwrap
import zipfile
from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

import fitz
import markdown as md_lib
from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt
from playwright.async_api import async_playwright

from app.db.database import get_db
from app.schemas.models import ExportPreflightResponse, WorkspaceType
from app.services.object_storage import ensure_local_file as obj_ensure
from app.services.research_citations import format_bibliography_entry

SCRIPT_TAG_RE = re.compile(
    r"<\s*(script|iframe|object|embed)[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
EVENT_ATTR_RE = re.compile(r"\s+on[a-z]+\s*=\s*(['\"]).*?\1", re.IGNORECASE | re.DOTALL)
EXT_SRC_RE = re.compile(r"""(src|href)\s*=\s*(['"])https?://[^'"]*\2""", re.IGNORECASE)
MERMAID_BLOCK_RE = re.compile(r"```mermaid\s*[\s\S]*?```", re.IGNORECASE)
DUP_FIG_BLOCK_RE = re.compile(
    r"\n*###\s*Figures\s*\n(?:\s*-\s*\*\*Figure\s+[\d.]+\*\*:.*\n?)+",
    re.IGNORECASE,
)
FENCED_CODE_RE = re.compile(r"```([A-Za-z0-9_-]*)\n([\s\S]*?)```")
ASCII_BOX_RE = re.compile(r"(?:[┌┐└┘│─├┤┬┴┼]|\+[=-]{3,}\+)")
BLOCK_MATH_RE = re.compile(r"(?:\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\])")
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)|\\\((.+?)\\\)")

LATEX_SYMBOLS: dict[str, str] = {
    r"\sum": "∑",
    r"\Sigma": "Σ",
    r"\Delta": "Δ",
    r"\Omega": "Ω",
    r"\Theta": "Θ",
    r"\Lambda": "Λ",
    r"\Phi": "Φ",
    r"\Psi": "Ψ",
    r"\prod": "∏",
    r"\int": "∫",
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\delta": "δ",
    r"\epsilon": "ε",
    r"\theta": "θ",
    r"\lambda": "λ",
    r"\mu": "μ",
    r"\sigma": "σ",
    r"\rho": "ρ",
    r"\phi": "φ",
    r"\omega": "ω",
    r"\times": "×",
    r"\cdot": "·",
    r"\leq": "≤",
    r"\geq": "≥",
    r"\neq": "≠",
    r"\approx": "≈",
    r"\equiv": "≡",
    r"\in": "∈",
    r"\notin": "∉",
    r"\subset": "⊂",
    r"\rightarrow": "→",
    r"\to": "→",
    r"\leftarrow": "←",
    r"\infty": "∞",
    r"\pm": "±",
    r"\top": "ᵀ",
    r"\bar": "",
}


def _to_roman(n: int) -> str:
    vals = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out: list[str] = []
    for v, sym in vals:
        while n >= v:
            out.append(sym)
            n -= v
    return "".join(out)


def _extract_braced(s: str, pos: int) -> tuple[str, int] | None:
    if pos >= len(s) or s[pos] != "{":
        return None
    depth = 0
    start = pos + 1
    for i in range(pos, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return s[start:i], i + 1
    return None


def _replace_latex_frac(s: str, fmt_fn) -> str:
    while True:
        idx = s.find(r"\frac{")
        if idx == -1:
            break
        num = _extract_braced(s, idx + 5)
        if not num:
            break
        num_str, next_pos = num
        den = _extract_braced(s, next_pos)
        if not den:
            break
        den_str, end_pos = den
        s = s[:idx] + fmt_fn(num_str, den_str) + s[end_pos:]
    return s


def _math_expr_to_unicode(expr: str) -> str:
    s = expr.strip()
    s = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\{([^}]*)\}", r"\1", s)
    s = _replace_latex_frac(s, lambda a, b: f"({a})/({b})")
    s = re.sub(r"\\sqrt\{([^}]*)\}", r"√(\1)", s)
    for cmd, sym in LATEX_SYMBOLS.items():
        s = s.replace(cmd, sym)
    s = re.sub(r"\\([a-zA-Z]+)", r"\1", s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def _math_expr_to_html(expr: str) -> str:
    s = html.escape(expr.strip())
    s = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\{([^}]*)\}", r"<span style='font-style:normal;'>\1</span>", s)
    s = _replace_latex_frac(
        s,
        lambda a, b: (
            "<span style='display:inline-flex;flex-direction:column;vertical-align:middle;"
            "text-align:center;font-size:0.85em;margin:0 2pt;'>"
            f"<span style='border-bottom:1px solid #18181b;padding:0 2pt;'>{a}</span>"
            f"<span style='padding:0 2pt;'>{b}</span></span>"
        ),
    )
    s = re.sub(r"\\sqrt\{([^}]*)\}", r"√(\1)", s)
    for cmd, sym in LATEX_SYMBOLS.items():
        s = s.replace(cmd, sym)
    s = re.sub(r"\^\{([^}]*)\}", r"<sup>\1</sup>", s)
    s = re.sub(r"\^([A-Za-z0-9ᵀ])", r"<sup>\1</sup>", s)
    s = re.sub(r"_\{([^}]*)\}", r"<sub>\1</sub>", s)
    s = re.sub(r"_([A-Za-z0-9])", r"<sub>\1</sub>", s)
    s = re.sub(r"\\([a-zA-Z]+)", r"\1", s)
    return s.replace("{", "").replace("}", "")


def _render_markdown_with_math_html(md_text: str) -> str:
    """Convert Markdown + LaTeX math into clean, sanitized HTML with zero raw delimiters."""
    placeholders: dict[str, str] = {}

    def _sub_block(m: re.Match) -> str:
        expr = m.group(1) or m.group(2) or ""
        key = f"MATHBLK{len(placeholders)}END"
        placeholders[key] = (
            '<div style="margin:8pt 0;text-align:center;font-family:Georgia,serif;'
            'font-style:italic;break-inside:avoid;page-break-inside:avoid;">'
            f"{_math_expr_to_html(expr)}</div>"
        )
        return f"\n\n{key}\n\n"

    def _sub_inline(m: re.Match) -> str:
        expr = m.group(1) or m.group(2) or ""
        key = f"MATHINL{len(placeholders)}END"
        placeholders[key] = (
            f'<span style="font-family:Georgia,serif;font-style:italic;">'
            f"{_math_expr_to_html(expr)}</span>"
        )
        return key

    staged = BLOCK_MATH_RE.sub(_sub_block, md_text)
    staged = INLINE_MATH_RE.sub(_sub_inline, staged)
    raw_html = md_lib.markdown(staged, extensions=["tables", "fenced_code"])
    safe_html = sanitize_html_fragment(raw_html)
    for k, v in placeholders.items():
        safe_html = safe_html.replace(f"<p>{k}</p>", v).replace(k, v)
    return safe_html


_DANGEROUS_TEX_PRIMITIVES = re.compile(
    r"\\(?:write18|immediate|openout|openin|closeout|closein|input|include|catcode|read|newwrite)\b",
    re.IGNORECASE,
)


def _escape_latex_preserving_math(text: str) -> str:
    """Escape LaTeX prose while preserving safe $...$, $$...$$, \\(...\\), and \\[...\\]."""
    combined_re = re.compile(
        r"(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|(?<!\$)\$(?!\$)[^$\n]+?\$(?!\$)|\\\(.+?\\\))"
    )
    parts = combined_re.split(text)
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(_DANGEROUS_TEX_PRIMITIVES.sub("", part))
        else:
            out.append(escape_latex(part))
    return "".join(out)


@dataclass
class ExportImageAsset:
    filename: str
    caption: str
    figure_label: str
    png_bytes: bytes


@dataclass
class ExportSection:
    section_key: str
    title: str
    content_markdown: str
    data_table_markdown: str = ""
    mermaid_code: str = ""
    images: list[ExportImageAsset] = field(default_factory=list)


@dataclass
class ExportBundle:
    workspace_type: WorkspaceType
    draft_id: str
    draft_status: str
    is_draft: bool
    include_branding: bool
    title: str
    authors: str
    institution: str
    venue_format: str
    citation_style: str
    paper_size: str
    margins_pt: tuple[float, float, float, float]
    body_font_pt: float
    sections: list[ExportSection]
    bibliography_entries: list[str]
    bibtex_entries: list[str]
    warnings: list[str]
    unsupported_notes: list[str]
    unresolved_flags: int
    validation_stale: bool = False
    structural_validation_passed: bool = True
    evidence_requires_review: bool = False
    withdrawn_citations: list[str] = field(default_factory=list)
    structurally_complete: bool = False
    completed_sections: int = 0
    total_included_sections: int = 0
    citation_keys: list[str] = field(default_factory=list)


_ALLOWED_HTML_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "b", "i",
    "code", "pre", "blockquote", "ul", "ol", "li", "table", "thead",
    "tbody", "tr", "th", "td", "br", "hr", "sup", "sub", "span", "div",
}
_VOID_HTML_TAGS = {"br", "hr"}
_DROP_CONTENT_TAGS = {"script", "style", "iframe", "object", "embed", "svg", "noscript", "template"}


class _AllowlistHTMLSanitizer(HTMLParser):
    """DOM-token HTML allowlist sanitizer: drops active tags, event handlers, and external links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._out: list[str] = []
        self._drop_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth or t not in _ALLOWED_HTML_TAGS:
            return
        safe_attrs = ""
        if t in {"td", "th"}:
            for k, v in attrs:
                if k.lower() in {"colspan", "rowspan"} and v and v.isdigit() and 1 <= int(v) <= 20:
                    safe_attrs += f' {k.lower()}="{v}"'
        self._out.append(f"<{t}{safe_attrs}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if self._drop_depth or t not in _VOID_HTML_TAGS:
            return
        self._out.append(f"<{t}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth or t not in _ALLOWED_HTML_TAGS or t in _VOID_HTML_TAGS:
            return
        self._out.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if not self._drop_depth:
            self._out.append(html.escape(data, quote=False))

    def handle_entityref(self, name: str) -> None:
        if not self._drop_depth:
            self._out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self._drop_depth:
            self._out.append(f"&#{name};")


def sanitize_html_fragment(raw_html: str) -> str:
    parser = _AllowlistHTMLSanitizer()
    parser.feed(raw_html)
    parser.close()
    return "".join(parser._out)


def escape_latex(text: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in text)


def _clean_markdown_for_export(
    md_text: str, strip_mermaid: bool, section_title: str = ""
) -> str:
    text = DUP_FIG_BLOCK_RE.sub("", md_text)
    if strip_mermaid:
        text = MERMAID_BLOCK_RE.sub("", text)

    # Strip leading duplicate heading matching section_title
    if section_title:
        lines = text.lstrip().splitlines()
        if lines:
            first_clean = re.sub(r"^#{1,4}\s+", "", lines[0].strip())
            first_clean = re.sub(r"^(?:[IVXLCDM]+\.|[0-9]+(?:\.[0-9]+)*\.?)\s+", "", first_clean)
            if first_clean.strip().lower() == section_title.strip().lower():
                text = "\n".join(lines[1:]).lstrip()

    def _filter_code(match: re.Match) -> str:
        body = match.group(2)
        if ASCII_BOX_RE.search(body):
            return ""
        return match.group(0)

    text = FENCED_CODE_RE.sub(_filter_code, text)
    # Strip internal evidence prefixes (e.g. schema:User, orm:Project) from prose
    text = re.sub(r"\b(?:schema|orm|model|endpoint):([A-Za-z_][A-Za-z0-9_]*)\b", r"\1", text)
    return text.strip()


def _mermaid_to_inline_svg(mermaid_code: str) -> str:
    """Render grounded Mermaid flowchart (TD/LR with branches & edges) or xychart-beta to offline SVG."""
    code = mermaid_code.strip()
    if code.startswith("xychart-beta"):
        x_match = re.search(r"x-axis\s*\[([^\]]+)\]", code)
        b_match = re.search(r"bar\s*\[([^\]]+)\]", code)
        labels = [
            lbl.strip().strip('"').strip("'")
            for lbl in (x_match.group(1).split(",") if x_match else [])
        ]
        vals = []
        if b_match:
            for v in b_match.group(1).split(","):
                try:
                    vals.append(float(v.strip()))
                except ValueError:
                    pass
        if not vals:
            vals = [1.0]
        max_v = max(max(vals), 1.0)
        bar_w, gap = 56, 28
        svg_w = max(380, len(vals) * (bar_w + gap) + 80)
        svg_h = 220
        bars = []
        for idx, val in enumerate(vals[:8]):
            h = int((val / max_v) * 130)
            x = 50 + idx * (bar_w + gap)
            y = 165 - h
            lbl = html.escape(labels[idx][:12] if idx < len(labels) else f"M{idx+1}")
            bars.append(
                f'<rect x="{x}" y="{y}" width="{bar_w}" height="{h}" fill="#243B35" rx="2"/>'
                f'<text x="{x + bar_w/2}" y="{y - 6}" font-size="11" text-anchor="middle" fill="#18181b">{val:g}</text>'
                f'<text x="{x + bar_w/2}" y="185" font-size="10" text-anchor="middle" fill="#52525b">{lbl}</text>'
            )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" style="background:#ffffff;font-family:sans-serif">'
            f'<line x1="40" y1="165" x2="{svg_w - 20}" y2="165" stroke="#d4d4d8" stroke-width="1.5"/>'
            + "".join(bars)
            + "</svg>"
        )

    # Parse direction
    dir_match = re.search(r"^(?:flowchart|graph)\s+(TD|TB|LR|RL)", code, re.IGNORECASE | re.MULTILINE)
    is_lr = bool(dir_match and dir_match.group(1).upper() in {"LR", "RL"})

    # Parse node labels across shapes: A["..."], A("..."), A[("...")], A{"..."}
    node_labels: dict[str, str] = {}
    node_order: list[str] = []

    def _register_node(nid: str, label: str | None = None) -> None:
        if nid not in node_order:
            node_order.append(nid)
        if label is not None and label.strip():
            node_labels[nid] = label.strip().replace("\\n", " ")
        elif nid not in node_labels:
            node_labels[nid] = nid

    for m in re.finditer(
        r'([A-Za-z0-9_]+)\s*(?:\[\("([^"]+)"\)\]|\["([^"]+)"\]|\("([^"]+)"\)|\{"([^"]+)"\}|\[([^\]]+)\])',
        code,
    ):
        nid = m.group(1)
        lbl = next((g for g in m.groups()[1:] if g is not None), nid)
        _register_node(nid, lbl)

    # Parse directed edges: A --> B, A -->|lbl| B, A -.-> B, A ==> B
    edges: list[tuple[str, str, str]] = []
    edge_re = re.compile(
        r'([A-Za-z0-9_]+)(?:\s*(?:\[\("[^"]*"\)\]|\["[^"]*"\]|\("[^"]*"\)|\{"[^"]*"\}|\[[^\]]*\]))?'
        r'\s*(?:-->|-.->|==>)(?:\|([^|]+)\|)?\s*'
        r'([A-Za-z0-9_]+)(?:\s*(?:\[\("[^"]*"\)\]|\["[^"]*"\]|\("[^"]*"\)|\{"[^"]*"\}|\[[^\]]*\]))?'
    )
    for line in code.splitlines():
        for em in edge_re.finditer(line):
            src, elbl, dst = em.group(1), (em.group(2) or "").strip(), em.group(3)
            _register_node(src)
            _register_node(dst)
            edges.append((src, dst, elbl))

    if not node_order:
        _register_node("N1", "System Architecture")

    # Longest-path topological layering (cycle-safe)
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {n: 0 for n in node_order}
    for src, dst, _ in edges:
        if src != dst and dst not in adj[src]:
            adj[src].append(dst)
            indeg[dst] = indeg.get(dst, 0) + 1

    layer_of: dict[str, int] = {n: 0 for n in node_order}
    q = deque([n for n in node_order if indeg[n] == 0])
    visited_order: list[str] = []
    while q:
        u = q.popleft()
        visited_order.append(u)
        for v in adj[u]:
            layer_of[v] = max(layer_of[v], layer_of[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)

    for n in node_order:
        if n not in visited_order:
            visited_order.append(n)

    layers: dict[int, list[str]] = defaultdict(list)
    for n in node_order:
        layers[layer_of[n]].append(n)

    box_w = 215
    wrapped_nodes: dict[str, list[str]] = {}
    max_lines = 1
    for nid in node_order:
        lines = textwrap.wrap(node_labels[nid], width=25)[:3] or [nid]
        wrapped_nodes[nid] = lines
        max_lines = max(max_lines, len(lines))

    box_h = 32 + max_lines * 15
    gap_x, gap_y = 42, 48
    pad = 28
    max_per_layer = max(len(v) for v in layers.values())
    num_layers = len(layers)

    if is_lr:
        svg_w = pad * 2 + num_layers * box_w + max(0, num_layers - 1) * gap_x
        svg_h = pad * 2 + max_per_layer * box_h + max(0, max_per_layer - 1) * gap_y
    else:
        svg_w = pad * 2 + max_per_layer * box_w + max(0, max_per_layer - 1) * gap_x
        svg_h = pad * 2 + num_layers * box_h + max(0, num_layers - 1) * gap_y

    coords: dict[str, tuple[float, float]] = {}
    for l_idx in sorted(layers.keys()):
        items = layers[l_idx]
        if is_lr:
            col_x = pad + l_idx * (box_w + gap_x)
            total_h = len(items) * box_h + max(0, len(items) - 1) * gap_y
            start_y = (svg_h - total_h) / 2.0
            for i, nid in enumerate(items):
                coords[nid] = (col_x, start_y + i * (box_h + gap_y))
        else:
            row_y = pad + l_idx * (box_h + gap_y)
            total_w = len(items) * box_w + max(0, len(items) - 1) * gap_x
            start_x = (svg_w - total_w) / 2.0
            for i, nid in enumerate(items):
                coords[nid] = (start_x + i * (box_w + gap_x), row_y)

    edge_elems: list[str] = []
    for src, dst, elbl in edges:
        if src not in coords or dst not in coords:
            continue
        sx, sy = coords[src]
        dx, dy = coords[dst]
        if is_lr:
            x1, y1 = sx + box_w, sy + box_h / 2
            x2, y2 = dx, dy + box_h / 2
        else:
            x1, y1 = sx + box_w / 2, sy + box_h
            x2, y2 = dx + box_w / 2, dy
        edge_elems.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="#64748b" stroke-width="1.4" marker-end="url(#arrow)"/>'
        )
        if elbl:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2 - 4
            edge_elems.append(
                f'<text x="{mx:.1f}" y="{my:.1f}" font-size="9.5" text-anchor="middle" fill="#475569">{html.escape(elbl[:18])}</text>'
            )

    node_elems: list[str] = []
    for nid in node_order:
        x, y = coords[nid]
        lines = wrapped_nodes[nid]
        line_h = 15
        start_ty = y + (box_h - (len(lines) - 1) * line_h) / 2 + 4
        tspans = "".join(
            f'<tspan x="{x + box_w / 2:.1f}" dy="{0 if i == 0 else line_h}">{html.escape(ln)}</tspan>'
            for i, ln in enumerate(lines)
        )
        node_elems.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{box_w}" height="{box_h}" rx="5" '
            f'fill="#f8fafc" stroke="#243B35" stroke-width="1.5"/>'
            f'<text x="{x + box_w / 2:.1f}" y="{start_ty:.1f}" font-size="12" '
            f'font-weight="500" text-anchor="middle" fill="#18181b">{tspans}</text>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" style="background:#ffffff;font-family:sans-serif">'
        '<defs><marker id="arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
        '<polygon points="0 0, 8 3, 0 6" fill="#64748b"/></marker></defs>'
        + "".join(edge_elems)
        + "".join(node_elems)
        + "</svg>"
    )


_DIAGRAM_CACHE: OrderedDict[str, bytes] = OrderedDict()
_DIAGRAM_CACHE_MAX = 32


async def _rasterize_svg_to_png(svg_markup: str) -> bytes:
    """Rasterize inline SVG to PNG via headless Chromium with JS, workers, and network disabled."""
    digest = hashlib.sha256(svg_markup.encode("utf-8")).hexdigest()
    cached = _DIAGRAM_CACHE.get(digest)
    if cached is not None:
        _DIAGRAM_CACHE.move_to_end(digest)
        return cached

    html_doc = f"<!doctype html><html><body style='margin:0;padding:8px;background:#fff'>{svg_markup}</body></html>"
    async with async_playwright() as pw:
        browser = None
        context = None
        try:
            browser = await pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            context = await browser.new_context(
                viewport={"width": 1400, "height": 900},
                device_scale_factor=2,
                java_script_enabled=False,
                service_workers="block",
                accept_downloads=False,
            )
            page = await context.new_page()
            await page.route(
                "**/*",
                lambda route: route.abort()
                if route.request.url.startswith(("http://", "https://"))
                else route.continue_(),
            )
            await page.set_content(html_doc, wait_until="load")
            el = await page.query_selector("svg")
            png = await el.screenshot(type="png") if el else await page.screenshot(type="png")
        finally:
            if context is not None:
                await context.close()
            if browser is not None:
                await browser.close()

    _DIAGRAM_CACHE[digest] = png
    if len(_DIAGRAM_CACHE) > _DIAGRAM_CACHE_MAX:
        _DIAGRAM_CACHE.popitem(last=False)
    return png


def _parse_markdown_tables(md_text: str) -> list[list[list[str]]]:
    """Extract genuine Markdown pipe tables while ignoring fenced code blocks and ASCII diagrams."""
    no_fences = FENCED_CODE_RE.sub("", md_text)
    tables: list[list[list[str]]] = []
    cur: list[list[str]] = []
    for line in no_fences.splitlines():
        s = line.strip()
        if (
            s.startswith("|")
            and s.endswith("|")
            and s.count("|") >= 3
            and not any(ch in s for ch in ("┌", "┐", "└", "┘", "─", "-->", "+--"))
        ):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                continue
            cur.append(cells)
        else:
            if cur:
                tables.append(cur)
                cur = []
    if cur:
        tables.append(cur)
    return tables


INLINE_MD_RE = re.compile(
    r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|(?<!\$)\$(?!\$)[^$\n]+?\$(?!\$)|\\\(.+?\\\))"
)


def _append_inline_markdown(paragraph, text: str) -> None:
    """Render **bold**, *italic*, `code`, and inline LaTeX math into native Word runs."""
    pos = 0
    for m in INLINE_MD_RE.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos : m.start()])
        token = m.group(0)
        if token.startswith("**") and token.endswith("**"):
            run = paragraph.add_run(token[2:-2])
            run.bold = True
        elif token.startswith("*") and token.endswith("*"):
            run = paragraph.add_run(token[1:-1])
            run.italic = True
        elif token.startswith("`") and token.endswith("`"):
            run = paragraph.add_run(token[1:-1])
            run.font.name = "Courier New"
            run.font.size = Pt(9.5)
        elif (token.startswith("$") and token.endswith("$")) or (
            token.startswith(r"\(") and token.endswith(r"\)")
        ):
            expr = token[1:-1] if token.startswith("$") else token[2:-2]
            uni = _math_expr_to_unicode(expr)
            # Render superscripts/subscripts cleanly in Word
            sub_sup_re = re.compile(r"(\^[A-Za-z0-9ᵀ]+|_[A-Za-z0-9]+)")
            m_pos = 0
            for sm in sub_sup_re.finditer(uni):
                if sm.start() > m_pos:
                    r = paragraph.add_run(uni[m_pos : sm.start()])
                    r.italic = True
                tok = sm.group(0)
                sr = paragraph.add_run(tok[1:])
                sr.italic = True
                if tok.startswith("^"):
                    sr.font.superscript = True
                else:
                    sr.font.subscript = True
                m_pos = sm.end()
            if m_pos < len(uni):
                r = paragraph.add_run(uni[m_pos:])
                r.italic = True
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


def _create_restart_num_id(doc: Document, base_num_id: int) -> int | None:
    """Create a fresh Word w:num instance with startOverride=1 so ordered lists restart per section."""
    try:
        numbering = doc.part.numbering_part.numbering_definitions._numbering
        abstract_id = None
        existing_ids: list[int] = []
        for el in numbering:
            if el.tag.endswith("}num"):
                nid = el.get(qn("w:numId"))
                if nid and nid.isdigit():
                    existing_ids.append(int(nid))
                if nid == str(base_num_id):
                    abs_el = el.find(qn("w:abstractNumId"))
                    if abs_el is not None:
                        abstract_id = abs_el.get(qn("w:val"))
        if abstract_id is None:
            return None
        new_id = (max(existing_ids) if existing_ids else 1) + 1
        num_el = parse_xml(
            f'<w:num {nsdecls("w")} w:numId="{new_id}">'
            f'<w:abstractNumId w:val="{abstract_id}"/>'
            '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
            "</w:num>"
        )
        numbering.append(num_el)
        return new_id
    except Exception:
        return None


def _set_paragraph_num_id(paragraph, num_id: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    num_pr = p_pr.find(qn("w:numPr"))
    if num_pr is None:
        num_pr = OxmlElement("w:numPr")
        p_pr.append(num_pr)
    ilvl = num_pr.find(qn("w:ilvl"))
    if ilvl is None:
        ilvl = OxmlElement("w:ilvl")
        num_pr.append(ilvl)
    ilvl.set(qn("w:val"), "0")
    nid_el = num_pr.find(qn("w:numId"))
    if nid_el is None:
        nid_el = OxmlElement("w:numId")
        num_pr.append(nid_el)
    nid_el.set(qn("w:val"), str(num_id))


def _add_markdown_to_docx(doc: Document, md_text: str) -> None:
    """Convert Markdown headings, lists, block math, code blocks, tables, and inline styling to Word."""
    # Render block math $$...$$ and \[...\] cleanly
    def _docx_block_math(m: re.Match) -> str:
        expr = m.group(1) or m.group(2) or ""
        return f"\n\n[EQUATION] {_math_expr_to_unicode(expr)}\n\n"

    md_prepped = BLOCK_MATH_RE.sub(_docx_block_math, md_text)
    segments = FENCED_CODE_RE.split(md_prepped)
    # segments alternates: [text, lang, code, text, lang, code, ...]
    idx = 0
    while idx < len(segments):
        text_part = segments[idx]
        if text_part.strip():
            lines = text_part.splitlines()
            li = 0
            active_num_id: int | None = None
            in_ordered_list = False
            while li < len(lines):
                raw_line = lines[li]
                stripped = raw_line.strip()
                if not stripped:
                    in_ordered_list = False
                    active_num_id = None
                    li += 1
                    continue

                # Markdown table block
                if (
                    stripped.startswith("|")
                    and stripped.endswith("|")
                    and stripped.count("|") >= 3
                    and not ASCII_BOX_RE.search(stripped)
                ):
                    in_ordered_list = False
                    active_num_id = None
                    tbl_rows: list[list[str]] = []
                    while li < len(lines):
                        ts = lines[li].strip()
                        if ts.startswith("|") and ts.endswith("|") and ts.count("|") >= 3:
                            cells = [c.strip() for c in ts.strip("|").split("|")]
                            if not all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                                tbl_rows.append(cells)
                            li += 1
                        else:
                            break
                    if tbl_rows:
                        w_tbl = doc.add_table(rows=len(tbl_rows), cols=len(tbl_rows[0]))
                        w_tbl.style = "Table Grid"
                        for r_i, row in enumerate(tbl_rows):
                            tr_pr = w_tbl.rows[r_i]._tr.get_or_add_trPr()
                            tr_pr.append(OxmlElement("w:cantSplit"))
                            for c_i, val in enumerate(row):
                                if c_i < len(w_tbl.rows[r_i].cells):
                                    p = w_tbl.rows[r_i].cells[c_i].paragraphs[0]
                                    _append_inline_markdown(p, val)
                    continue

                # Headings
                hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
                if hm:
                    in_ordered_list = False
                    active_num_id = None
                    lvl = min(4, len(hm.group(1)) + 1)
                    h = doc.add_heading(level=lvl)
                    h.paragraph_format.keep_with_next = True
                    _append_inline_markdown(h, hm.group(2))
                    li += 1
                    continue

                # Bullet list
                bm = re.match(r"^[-*]\s+(.+)$", stripped)
                if bm:
                    in_ordered_list = False
                    active_num_id = None
                    p = doc.add_paragraph(style="List Bullet")
                    _append_inline_markdown(p, bm.group(1))
                    li += 1
                    continue

                # Numbered list (restart numbering per list block)
                nm = re.match(r"^\d+\.\s+(.+)$", stripped)
                if nm:
                    p = doc.add_paragraph(style="List Number")
                    if not in_ordered_list:
                        in_ordered_list = True
                        base_num_pr = p._p.xpath("./w:pPr/w:numPr/w:numId/@w:val")
                        base_id = int(base_num_pr[0]) if base_num_pr and str(base_num_pr[0]).isdigit() else 1
                        active_num_id = _create_restart_num_id(doc, base_id)
                    if active_num_id is not None:
                        _set_paragraph_num_id(p, active_num_id)
                    _append_inline_markdown(p, nm.group(1))
                    li += 1
                    continue

                in_ordered_list = False
                active_num_id = None

                # Regular paragraph or centered block equation
                if stripped.startswith("[EQUATION] "):
                    ep = doc.add_paragraph()
                    ep.alignment = 1  # WD_ALIGN_PARAGRAPH.CENTER
                    ep.paragraph_format.keep_with_next = False
                    er = ep.add_run(stripped[len("[EQUATION] ") :])
                    er.italic = True
                    li += 1
                    continue

                p = doc.add_paragraph()
                _append_inline_markdown(p, stripped)
                li += 1

        if idx + 2 < len(segments):
            code_body = segments[idx + 2].strip("\n")
            if code_body.strip():
                cp = doc.add_paragraph()
                cp.paragraph_format.left_indent = Inches(0.25)
                crun = cp.add_run(code_body)
                crun.font.name = "Courier New"
                crun.font.size = Pt(9)
        idx += 3


async def _webp_to_png(raw_webp: bytes) -> bytes:
    """Convert validated WebP bytes to canonical PNG via headless Chromium (NEW-03 / DOC-05)."""
    b64 = base64.b64encode(raw_webp).decode("ascii")
    html_str = (
        '<!doctype html><html><body style="margin:0;padding:0;background:transparent;">'
        f'<img id="w" src="data:image/webp;base64,{b64}" style="display:block;" />'
        "</body></html>"
    )
    async with async_playwright() as pw:
        browser = None
        context = None
        try:
            browser = await pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            context = await browser.new_context(
                java_script_enabled=False,
                service_workers="block",
                accept_downloads=False,
            )
            page = await context.new_page()
            await page.route(
                "**/*",
                lambda route: route.abort()
                if route.request.url.startswith(("http://", "https://"))
                else route.continue_(),
            )
            await page.set_content(html_str, wait_until="load")
            loc = page.locator("#w")
            return await loc.screenshot(type="png")
        finally:
            if context is not None:
                await context.close()
            if browser is not None:
                await browser.close()


async def _normalize_image_for_export(raw_img: bytes, ext: str) -> bytes | None:
    """Normalize PNG/JPEG/WebP bytes to canonical PNG compatible with PDF, DOCX, and LaTeX."""
    if ext in {".jpg", ".jpeg"} and raw_img.startswith(b"\xff\xd8\xff"):
        try:
            jdoc = fitz.open(stream=raw_img, filetype="jpeg")
            try:
                return jdoc[0].get_pixmap(alpha=False).tobytes("png")
            finally:
                jdoc.close()
        except Exception:
            return None
    if ext == ".webp" or (len(raw_img) >= 12 and raw_img.startswith(b"RIFF") and raw_img[8:12] == b"WEBP"):
        try:
            return await _webp_to_png(raw_img)
        except Exception:
            return None
    return raw_img


async def build_export_bundle(
    workspace_type: WorkspaceType,
    draft_id: str,
    user_id: str | None = None,
    include_branding: bool = False,
    rasterize_diagrams: bool = True,
) -> ExportBundle:
    with get_db() as conn:
        if workspace_type == "project_report":
            if user_id is not None:
                draft = conn.execute(
                    "SELECT * FROM report_drafts WHERE id = ? AND user_id = ?",
                    (draft_id, user_id),
                ).fetchone()
            else:
                draft = conn.execute(
                    "SELECT * FROM report_drafts WHERE id = ?", (draft_id,)
                ).fetchone()
            if not draft:
                raise ValueError("Project report draft not found.")
            raw_sections = conn.execute(
                "SELECT * FROM report_chapters WHERE draft_id = ? AND include_in_report = 1 ORDER BY order_index ASC",
                (draft_id,),
            ).fetchall()
        else:
            if user_id is not None:
                draft = conn.execute(
                    "SELECT * FROM paper_drafts WHERE id = ? AND user_id = ?",
                    (draft_id, user_id),
                ).fetchone()
            else:
                draft = conn.execute(
                    "SELECT * FROM paper_drafts WHERE id = ?", (draft_id,)
                ).fetchone()
            if not draft:
                raise ValueError("Research paper draft not found.")
            raw_sections = conn.execute(
                "SELECT * FROM paper_sections WHERE draft_id = ? AND include_in_paper = 1 ORDER BY order_index ASC",
                (draft_id,),
            ).fetchall()

        project = conn.execute(
            "SELECT * FROM projects WHERE id = ?", (draft["project_id"],)
        ).fetchone()
        if not project:
            raise ValueError("Associated project not found.")

        ref_row = conn.execute(
            """
            SELECT rd.template_profile_json FROM reference_documents rd
            INNER JOIN project_references pr ON pr.reference_id = rd.id
            WHERE pr.project_id = ? ORDER BY pr.created_at ASC LIMIT 1
            """,
            (project["id"],),
        ).fetchone()

        shot_rows = conn.execute(
            "SELECT * FROM screenshots WHERE project_id = ? AND selected = 1",
            (project["id"],),
        ).fetchall()
        shots_by_id = {s["id"]: dict(s) for s in shot_rows}

        cit_rows = conn.execute(
            "SELECT * FROM paper_citations WHERE project_id = ? AND approved = 1 ORDER BY created_at ASC",
            (project["id"],),
        ).fetchall()

    paper_size = "A4"
    margins_pt = (54.0, 54.0, 54.0, 54.0)
    body_font_pt = 11.0
    unsupported_notes = [
        "Proprietary or custom embedded PDF fonts fall back to standard serif/sans-serif system fonts.",
    ]

    if ref_row:
        prof = json.loads(ref_row["template_profile_json"])
        dims = prof.get("page_dimensions") or {}
        if dims.get("paper_size") in {"A4", "US Letter"}:
            paper_size = dims["paper_size"]
        m = prof.get("margins_pt") or {}
        if all(
            isinstance(m.get(k), (int, float)) and m.get(k) >= 24
            for k in ("top", "right", "bottom", "left")
        ):
            margins_pt = (
                min(90.0, float(m["top"])),
                min(90.0, float(m["right"])),
                min(90.0, float(m["bottom"])),
                min(90.0, float(m["left"])),
            )
        typo = prof.get("typography") or {}
        if (
            isinstance(typo.get("body_font_size_pt"), (int, float))
            and 9 <= typo["body_font_size_pt"] <= 14
        ):
            body_font_pt = float(typo["body_font_size_pt"])
        if prof.get("is_scanned"):
            unsupported_notes.append(
                "Linked reference PDF was scanned; layout defaults were applied where measurements were unavailable."
            )

    venue_format = (
        draft["venue_format"] if workspace_type == "research_paper" else "report"
    )
    citation_style = (
        draft["citation_style"] if workspace_type == "research_paper" else "ieee"
    )
    if venue_format == "ieee":
        unsupported_notes.append(
            "IEEE two-column layout is approximated in PDF/DOCX and uses IEEEtran class structure in LaTeX."
        )
    elif venue_format in {"acm", "apa", "lncs"}:
        unsupported_notes.append(
            f"Venue preset '{venue_format.upper()}' uses single-column draft layout in PDF/DOCX and standard article/bibliography approximations in LaTeX; verify against official publisher class files before submission."
        )

    draft_status = draft["status"]
    is_draft = draft_status != "completed"
    warnings: list[str] = list(json.loads(draft["missing_info_json"]))
    if is_draft:
        warnings.insert(
            0,
            f"Document status is '{draft_status}'. Exported file will be labeled as an incomplete draft.",
        )

    unresolved_flags = 0
    completed_sections = 0
    sections: list[ExportSection] = []
    diagram_idx = 0
    global_fig_num = 0

    # DOC-04: Renderer owns cover header and TOC for project reports; skip duplicate title_page/table_of_contents sections
    effective_rows = [
        s
        for s in raw_sections
        if not (
            workspace_type == "project_report"
            and dict(s).get("section_key") in {"title_page", "table_of_contents"}
        )
    ]

    # DOC-02: Determine target section in research papers to attach selected project screenshots
    paper_shot_target_key = ""
    if workspace_type == "research_paper" and shots_by_id:
        eff_keys = [dict(s).get("section_key") for s in effective_rows]
        for cand in ("results", "methodology", "implementation"):
            if cand in eff_keys:
                paper_shot_target_key = cand
                break
        if not paper_shot_target_key:
            for k in eff_keys:
                if k not in {"title_keywords", "abstract", "references", "ai_disclosure"}:
                    paper_shot_target_key = k
                    break

    for sec_idx, s in enumerate(effective_rows, start=1):
        s_dict = dict(s)
        mermaid_code = s_dict.get("mermaid_diagram") or s_dict.get("mermaid_chart") or ""
        raw_content = s_dict.get("content_markdown") or ""
        content = _clean_markdown_for_export(
            raw_content,
            strip_mermaid=bool(mermaid_code.strip()),
            section_title=s_dict["title"],
        )
        unresolved_flags += content.count("[REVIEW REQUIRED")

        if s_dict.get("status") in {"pending", "failed", "cancelled"} or not content.strip():
            warnings.append(
                f"Section '{s_dict['title']}' is {s_dict.get('status', 'incomplete')} and requires review."
            )
        elif s_dict.get("status") == "completed" and content.strip():
            completed_sections += 1

        images: list[ExportImageAsset] = []
        if workspace_type == "project_report":
            placed = json.loads(s_dict.get("placed_screenshots_json") or "[]")
            for fig in placed:
                shot = shots_by_id.get(fig["id"])
                if shot and obj_ensure(Path(shot["file_path"])):
                    raw_img = Path(shot["file_path"]).read_bytes()
                    ext = Path(shot["file_path"]).suffix.lower() or ".png"
                    norm_img = await _normalize_image_for_export(raw_img, ext)
                    if not norm_img:
                        continue
                    global_fig_num += 1
                    images.append(
                        ExportImageAsset(
                            filename=f"{fig['id']}.png",
                            caption=fig["caption"],
                            figure_label=f"Figure {global_fig_num}",
                            png_bytes=norm_img,
                        )
                    )
        elif workspace_type == "research_paper" and s_dict.get("section_key") == paper_shot_target_key:
            for sid_key, shot in list(shots_by_id.items())[:5]:
                if obj_ensure(Path(shot["file_path"])):
                    raw_img = Path(shot["file_path"]).read_bytes()
                    ext = Path(shot["file_path"]).suffix.lower() or ".png"
                    norm_img = await _normalize_image_for_export(raw_img, ext)
                    if not norm_img:
                        continue
                    global_fig_num += 1
                    images.append(
                        ExportImageAsset(
                            filename=f"{sid_key}.png",
                            caption=shot.get("description") or shot.get("title") or "Figure",
                            figure_label=f"Figure {global_fig_num}",
                            png_bytes=norm_img,
                        )
                    )

        if mermaid_code.strip():
            diagram_idx += 1
            global_fig_num += 1
            png_bytes = (
                await _rasterize_svg_to_png(_mermaid_to_inline_svg(mermaid_code))
                if rasterize_diagrams
                else b""
            )
            images.append(
                ExportImageAsset(
                    filename=f"diagram_{diagram_idx}.png",
                    caption=f"System diagram for {s_dict['title']}",
                    figure_label=f"Figure {global_fig_num}",
                    png_bytes=png_bytes,
                )
            )

        sections.append(
            ExportSection(
                section_key=s_dict["section_key"],
                title=s_dict["title"],
                content_markdown=content,
                data_table_markdown=s_dict.get("data_table_markdown") or "",
                mermaid_code=mermaid_code,
                images=images,
            )
        )

    # Normalize legacy chapter-scoped figure references (e.g. Figure 4.1 -> Figure 1)
    all_fig_labels = [img.figure_label for sec in sections for img in sec.images]
    if all_fig_labels:
        legacy_fig_map: dict[str, str] = {}
        next_global_idx = 0
        for sec in sections:
            sec_labels = [img.figure_label for img in sec.images]
            sec_local_idx = 0

            def _map_legacy_fig(m: re.Match) -> str:
                nonlocal next_global_idx, sec_local_idx
                raw_key = m.group(1)
                if raw_key in legacy_fig_map:
                    return legacy_fig_map[raw_key]
                if sec_labels:
                    chosen = sec_labels[min(sec_local_idx, len(sec_labels) - 1)]
                    sec_local_idx += 1
                else:
                    chosen = all_fig_labels[min(next_global_idx, len(all_fig_labels) - 1)]
                    next_global_idx += 1
                legacy_fig_map[raw_key] = chosen
                return chosen

            sec.content_markdown = re.sub(
                r"\b(?:Figure|Fig\.)\s+(\d+\.\d+)\b",
                _map_legacy_fig,
                sec.content_markdown,
            )

    if unresolved_flags > 0:
        warnings.append(
            f"{unresolved_flags} [REVIEW REQUIRED] marker(s) remain unresolved in section text."
        )

    cit_dicts = [dict(c) for c in cit_rows]
    withdrawn_citations: list[str] = []
    validation_stale = False
    if workspace_type == "research_paper":
        from app.services.paper_generator import resolve_draft_citation_slots

        slot_to_entry, _ = resolve_draft_citation_slots(draft_id, cit_dicts)
        approved_entries = [
            entry
            for _, entry in sorted(slot_to_entry.items())
            if entry.get("resolution_status") == "approved"
        ]
        id_to_cit = {str(c["id"]): c for c in approved_entries if c.get("id")}
        idx_to_id = {
            slot: str(entry["id"])
            for slot, entry in slot_to_entry.items()
            if entry.get("resolution_status") == "approved" and entry.get("id")
        }
        withdrawn_by_slot = {
            slot: entry
            for slot, entry in slot_to_entry.items()
            if entry.get("resolution_status") == "withdrawn"
        }
    else:
        approved_entries = list(cit_dicts)
        id_to_cit = {str(c["id"]): c for c in cit_dicts if c.get("id")}
        idx_to_id = {idx: str(c["id"]) for idx, c in enumerate(cit_dicts, start=1) if c.get("id")}
        withdrawn_by_slot = {}

    reordered_cits = list(approved_entries)
    bib_entries = [
        format_bibliography_entry(idx, c, citation_style)
        for idx, c in enumerate(reordered_cits, start=1)
    ]
    bibtex_entries = [
        format_bibliography_entry(idx, c, "bibtex")
        for idx, c in enumerate(reordered_cits, start=1)
    ]

    # Normalize IEEE citation numbering by first appearance while preserving stable source IDs
    if citation_style == "ieee" and (cit_dicts or withdrawn_by_slot):
        cit_token_re = re.compile(
            r"\[(?:SRC:)?(cit_[A-Za-z0-9_]+)\]|\[(\d+(?:\s*,\s*\d+)*)\]"
        )

        seen_source_ids: list[str] = []
        for sec in sections:
            if sec.section_key in {"references", "title_keywords", "ai_disclosure"}:
                continue
            for m in cit_token_re.finditer(sec.content_markdown):
                if m.group(1):
                    sid = m.group(1)
                    if sid in id_to_cit and sid not in seen_source_ids:
                        seen_source_ids.append(sid)
                    elif sid not in id_to_cit:
                        msg = f"Citation [{sid}] refers to a removed or unapproved source."
                        if msg not in withdrawn_citations:
                            withdrawn_citations.append(msg)
                elif m.group(2):
                    for part in m.group(2).split(","):
                        num = int(part.strip())
                        if num in withdrawn_by_slot:
                            title = withdrawn_by_slot[num].get("title", "Removed source")
                            msg = f"Citation [{num}] refers to removed/unapproved source '{title}'."
                            if msg not in withdrawn_citations:
                                withdrawn_citations.append(msg)
                        else:
                            sid = idx_to_id.get(num)
                            if sid and sid not in seen_source_ids:
                                seen_source_ids.append(sid)

        for c in cit_dicts:
            sid = str(c.get("id") or "")
            if sid and sid not in seen_source_ids:
                seen_source_ids.append(sid)

        sid_to_new = {sid: new for new, sid in enumerate(seen_source_ids, start=1)}

        def _replace_cit_token(m: re.Match) -> str:
            if m.group(1):
                sid = m.group(1)
                return f"[{sid_to_new[sid]}]" if sid in sid_to_new else f"[UNRESOLVED: {sid}]"
            nums_raw = [int(p.strip()) for p in m.group(2).split(",")]
            mapped: list[str] = []
            for num in nums_raw:
                if num in withdrawn_by_slot:
                    title = withdrawn_by_slot[num].get("title", "Removed source")
                    mapped.append(f"UNRESOLVED:{title[:32]}")
                else:
                    sid = idx_to_id.get(num)
                    if sid and sid in sid_to_new:
                        mapped.append(str(sid_to_new[sid]))
                    else:
                        mapped.append(str(num))
            return f"[{', '.join(mapped)}]"

        for sec in sections:
            if sec.section_key in {"references", "title_keywords", "ai_disclosure"}:
                continue
            sec.content_markdown = cit_token_re.sub(_replace_cit_token, sec.content_markdown)

        reordered_cits = [id_to_cit[sid] for sid in seen_source_ids if sid in id_to_cit]
        bib_entries = [
            format_bibliography_entry(idx, cit, citation_style)
            for idx, cit in enumerate(reordered_cits, start=1)
        ]
        bibtex_entries = [
            format_bibliography_entry(idx, cit, "bibtex")
            for idx, cit in enumerate(reordered_cits, start=1)
        ]
        for sec in sections:
            if sec.section_key == "references":
                sec.content_markdown = "\n\n".join(bib_entries)

    if withdrawn_citations:
        warnings.extend(withdrawn_citations)

    if workspace_type == "research_paper":
        last_digest = draft["last_validated_digest"] if "last_validated_digest" in draft.keys() else ""
        if last_digest:
            from app.services.paper_validator import compute_paper_content_digest
            from app.schemas.models import PaperDraftResponse, PaperSectionResponse

            # Lightweight digest check using persisted rows
            cur_payload = json.dumps(
                {
                    "draft_status": draft["status"],
                    "citation_style": citation_style,
                    "research_questions": draft["research_questions"],
                    "datasets": draft["datasets"],
                    "experimental_methodology": draft["experimental_methodology"],
                    "user_results": draft["user_results"],
                    "student_name": project["student_name"],
                    "university": project["university"],
                    "sections": [
                        {
                            "key": r["section_key"],
                            "include": bool(r["include_in_paper"]),
                            "status": r["status"],
                            "md": r["content_markdown"] or "",
                        }
                        for r in raw_sections
                    ],
                    "citations": [
                        {
                            "id": c.get("id", ""),
                            "has_full_text": bool(c.get("has_full_text")),
                            "title": c.get("title", ""),
                        }
                        for c in cit_dicts
                    ],
                },
                sort_keys=True,
                ensure_ascii=True,
            )
            cur_digest = hashlib.sha256(cur_payload.encode("utf-8")).hexdigest()[:24]
            if cur_digest != last_digest:
                validation_stale = True
                warnings.append("Manuscript content or sources changed since last validation; re-run validation.")

    inst = ", ".join(
        part for part in [project["department"], project["university"]] if part
    )
    total_included = len(sections)
    structurally_complete = (
        (not is_draft)
        and (total_included > 0)
        and (completed_sections == total_included)
        and (not withdrawn_citations)
    )
    citation_keys = [
        re.sub(r"[^A-Za-z0-9_:-]", "", str(c.get("citation_key") or f"ref{idx}")) or f"ref{idx}"
        for idx, c in enumerate(reordered_cits, start=1)
    ]
    return ExportBundle(
        workspace_type=workspace_type,
        draft_id=draft_id,
        draft_status=draft_status,
        is_draft=is_draft,
        include_branding=include_branding,
        title=((draft["title"] if "title" in draft.keys() and draft["title"] else None) or project["title"] or "Untitled Document"),
        authors=project["student_name"] or "Author",
        institution=inst,
        venue_format=venue_format,
        citation_style=citation_style,
        paper_size=paper_size,
        margins_pt=margins_pt,
        body_font_pt=body_font_pt,
        sections=sections,
        bibliography_entries=bib_entries,
        bibtex_entries=bibtex_entries,
        warnings=warnings,
        unsupported_notes=unsupported_notes,
        unresolved_flags=unresolved_flags,
        validation_stale=validation_stale,
        structural_validation_passed=structurally_complete,
        structurally_complete=structurally_complete,
        completed_sections=completed_sections,
        total_included_sections=total_included,
        evidence_requires_review=unresolved_flags > 0 or bool(withdrawn_citations) or not structurally_complete,
        withdrawn_citations=withdrawn_citations,
        citation_keys=citation_keys,
    )


def get_export_preflight(bundle: ExportBundle) -> ExportPreflightResponse:
    return ExportPreflightResponse(
        ready=len(bundle.sections) > 0,
        warnings=bundle.warnings,
        unsupported_formatting_notes=bundle.unsupported_notes,
        unresolved_review_flags=bundle.unresolved_flags,
        validation_stale=bundle.validation_stale,
        structural_validation_passed=bundle.structural_validation_passed,
        structurally_complete=bundle.structurally_complete,
        completed_sections=bundle.completed_sections,
        total_included_sections=bundle.total_included_sections,
        draft_status=bundle.draft_status,
        evidence_requires_review=bundle.evidence_requires_review,
        author_review_required=True,
        withdrawn_citations=bundle.withdrawn_citations,
    )


def _format_section_heading(idx: int, sec: ExportSection, venue_format: str, body_num: int) -> str:
    if venue_format == "ieee":
        if sec.section_key in {"abstract", "references", "ai_disclosure"}:
            return sec.title
        return f"{_to_roman(body_num)}. {sec.title}"
    return f"{idx}. {sec.title}"


def _render_pdf_html(
    bundle: ExportBundle, toc_pages: dict[int, int] | None = None
) -> str:
    is_two_col = bundle.venue_format == "ieee"
    show_toc = bundle.venue_format != "ieee"
    sec_html_parts: list[str] = []

    body_num = 0
    for idx, sec in enumerate(bundle.sections, start=1):
        if sec.section_key not in {"abstract", "references", "ai_disclosure"}:
            body_num += 1
        heading_text = _format_section_heading(idx, sec, bundle.venue_format, body_num)

        md_body = sec.content_markdown
        if sec.data_table_markdown:
            md_body = f"{md_body}\n\n{sec.data_table_markdown}"
        safe_html = _render_markdown_with_math_html(md_body)

        fig_html = ""
        for img in sec.images:
            b64 = base64.b64encode(img.png_bytes).decode("ascii")
            fig_html += (
                '<figure style="margin:12pt 0;text-align:center;break-inside:avoid;page-break-inside:avoid;">'
                f'<img src="data:image/png;base64,{b64}" style="max-width:100%;max-height:230pt;object-fit:contain;border:1px solid #d4d4d8;" />'
                '<figcaption style="font-size:9pt;color:#52525b;margin-top:4pt;">'
                f"<strong>{html.escape(img.figure_label)}:</strong> {html.escape(img.caption)}"
                "</figcaption></figure>"
            )

        sec_html_parts.append(
            '<section style="margin-bottom:14pt;">'
            '<h2 style="font-size:12.5pt;border-bottom:1px solid #e4e4e7;padding-bottom:3pt;margin:12pt 0 7pt 0;break-after:avoid;page-break-after:avoid;">'
            f"{html.escape(heading_text)}</h2>"
            f"{safe_html}{fig_html}</section>"
        )

    toc_html = ""
    if show_toc:
        toc_rows = []
        for idx, sec in enumerate(bundle.sections, start=1):
            pg = str(toc_pages[idx]) if toc_pages and idx in toc_pages else "—"
            toc_rows.append(
                f'<li style="display:flex;justify-content:space-between;padding:2pt 0;">'
                f"<span>{idx}. {html.escape(sec.title)}</span>"
                f'<span style="color:#52525b;">{pg}</span></li>'
            )
        toc_html = (
            '<nav style="margin-bottom:16pt;padding:10pt 12pt;background:#fafaf9;border:1px solid #e4e4e7;break-inside:avoid;">'
            '<strong style="font-size:10pt;">Table of Contents</strong>'
            f'<ul style="margin:6pt 0 0 0;padding:0;font-size:9.5pt;list-style:none;">{"".join(toc_rows)}</ul>'
            "</nav>"
        )

    draft_banner = (
        '<div style="margin-bottom:12pt;padding:6pt 10pt;border:1px solid #d97706;background:#fffbeb;font-size:9pt;color:#92400e;">'
        f"<strong>DRAFT ({html.escape(bundle.draft_status.upper())}):</strong> One or more sections are incomplete or require review."
        "</div>"
        if bundle.is_draft
        else ""
    )

    body_col_style = "column-count:2;column-gap:18pt;" if is_two_col else ""
    p_align = "left" if is_two_col else "justify"
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8"/>
<style>
  body {{
    font-family: Georgia, "Times New Roman", serif;
    font-size: {bundle.body_font_pt}pt;
    line-height: 1.48;
    color: #18181b;
    margin: 0;
  }}
  p {{ margin: 0 0 7.5pt 0; text-align: {p_align}; hyphens: auto; }}
  h1, h2, h3, h4 {{ break-after: avoid; page-break-after: avoid; }}
  figure, pre, blockquote, table {{ break-inside: avoid; page-break-inside: avoid; }}
  table {{ width: 100%; border-collapse: collapse; margin: 10pt 0; font-size: 9pt; }}
  th, td {{ border: 1px solid #d4d4d8; padding: 5pt 7pt; text-align: left; }}
  th {{ background: #f4f4f5; }}
  pre, code {{ font-family: monospace; font-size: 8.5pt; background: #f4f4f5; padding: 2pt 4pt; }}
</style>
</head>
<body>
  {draft_banner}
  <header style="border-bottom:1.5pt solid #18181b;padding-bottom:10pt;margin-bottom:14pt;text-align:{'center' if is_two_col else 'left'};">
    <h1 style="font-size:17pt;margin:0 0 5pt 0;">{html.escape(bundle.title)}</h1>
    <p style="font-size:10pt;margin:0;color:#3f3f46;text-align:{'center' if is_two_col else 'left'};">{html.escape(bundle.authors)}{f" · {html.escape(bundle.institution)}" if bundle.institution else ""}</p>
  </header>
  {toc_html}
  <main style="{body_col_style}">
    {"".join(sec_html_parts)}
  </main>
</body>
</html>"""


async def build_pdf_bytes(bundle: ExportBundle) -> bytes:
    """Two-pass Chromium PDF render for exact TOC page numbers, with external network blocked."""
    top, right, bottom, left = bundle.margins_pt
    pdf_format = "Letter" if bundle.paper_size == "US Letter" else "A4"
    header_text = "ScholarForge AI" if bundle.include_branding else bundle.title[:60]
    header_tpl = f'<div style="font-size:8px;color:#71717a;width:100%;text-align:right;padding-right:24px;">{html.escape(header_text)}</div>'
    footer_tpl = '<div style="font-size:8px;color:#71717a;width:100%;text-align:center;">Page <span class="pageNumber"></span> of <span class="totalPages"></span></div>'

    async def _render_pass(html_str: str) -> bytes:
        async with async_playwright() as pw:
            browser = None
            context = None
            try:
                browser = await pw.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
                )
                context = await browser.new_context(
                    java_script_enabled=False,
                    service_workers="block",
                    accept_downloads=False,
                )
                page = await context.new_page()
                await page.route(
                    "**/*",
                    lambda route: route.abort()
                    if route.request.url.startswith(("http://", "https://"))
                    else route.continue_(),
                )
                await page.set_content(html_str, wait_until="load")
                return await page.pdf(
                    format=pdf_format,
                    margin={
                        "top": f"{top / 72.0:.2f}in",
                        "right": f"{right / 72.0:.2f}in",
                        "bottom": f"{bottom / 72.0:.2f}in",
                        "left": f"{left / 72.0:.2f}in",
                    },
                    display_header_footer=True,
                    header_template=header_tpl,
                    footer_template=footer_tpl,
                    print_background=True,
                )
            finally:
                if context is not None:
                    await context.close()
                if browser is not None:
                    await browser.close()

    if bundle.venue_format == "ieee":
        return await _render_pass(_render_pdf_html(bundle, toc_pages=None))

    # Pass 1: discover exact body heading page numbers (skipping the first occurrence in TOC)
    pass1_bytes = await _render_pass(_render_pdf_html(bundle, toc_pages=None))
    toc_pages: dict[int, int] = {}
    pdf_doc = fitz.open(stream=pass1_bytes, filetype="pdf")
    try:
        for idx, sec in enumerate(bundle.sections, start=1):
            needle = re.sub(r"\s+", " ", f"{idx}. {sec.title}").strip()
            seen_count = 0
            for p_idx, page in enumerate(pdf_doc, start=1):
                page_txt = re.sub(r"\s+", " ", page.get_text("text") or "")
                hits = page_txt.count(needle)
                if hits > 0:
                    seen_count += hits
                    if seen_count >= 2:
                        toc_pages[idx] = p_idx
                        break
    finally:
        pdf_doc.close()

    # Pass 2: final PDF with accurate TOC page numbers
    return await _render_pass(_render_pdf_html(bundle, toc_pages=toc_pages))


def _add_word_field(run, field_name: str) -> None:
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = field_name
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def build_docx_bytes(bundle: ExportBundle) -> bytes:
    """Build editable DOCX with updateable TOC, aspect-safe images, keep-together, and optional branding."""
    doc = Document()

    # Enable automatic field update prompt in Word for TOC
    settings_el = doc.settings.element
    if settings_el.find(qn("w:updateFields")) is None:
        uf = OxmlElement("w:updateFields")
        uf.set(qn("w:val"), "true")
        settings_el.append(uf)

    section = doc.sections[0]
    if bundle.paper_size == "US Letter":
        section.page_width = Inches(8.5)
        section.page_height = Inches(11.0)
    else:
        section.page_width = Inches(8.27)
        section.page_height = Inches(11.69)

    top, right, bottom, left = bundle.margins_pt
    section.top_margin = Pt(top)
    section.right_margin = Pt(right)
    section.bottom_margin = Pt(bottom)
    section.left_margin = Pt(left)

    printable_w_in = max(3.5, (section.page_width.inches - (left + right) / 72.0))

    if bundle.include_branding:
        section.header.paragraphs[0].text = "ScholarForge AI"

    footer_para = section.footer.paragraphs[0]
    footer_para.add_run("Page ")
    _add_word_field(footer_para.add_run(), "PAGE")

    normal_style = doc.styles["Normal"]
    normal_style.font.size = Pt(bundle.body_font_pt)

    if bundle.is_draft:
        draft_p = doc.add_paragraph(
            f"[DRAFT — {bundle.draft_status.upper()}: Some sections are incomplete or require review.]"
        )
        draft_p.runs[0].bold = True

    doc.add_heading(bundle.title, level=0)
    meta_p = doc.add_paragraph(
        f"{bundle.authors}" + (f" · {bundle.institution}" if bundle.institution else "")
    )
    meta_p.runs[0].italic = True

    if bundle.venue_format != "ieee":
        toc_h = doc.add_heading("Table of Contents", level=1)
        toc_h.paragraph_format.keep_with_next = True
        toc_p = doc.add_paragraph()
        _add_word_field(toc_p.add_run(), r'TOC \o "1-3" \h \z \u')

    if bundle.venue_format == "ieee":
        cols_sec = doc.add_section(WD_SECTION.CONTINUOUS)
        sect_pr = cols_sec._sectPr
        cols = sect_pr.xpath("./w:cols")
        if cols:
            cols[0].set(qn("w:num"), "2")
        else:
            sect_pr.append(parse_xml(f'<w:cols {nsdecls("w")} w:num="2"/>'))

    body_num = 0
    for idx, sec in enumerate(bundle.sections, start=1):
        if sec.section_key not in {"abstract", "references", "ai_disclosure"}:
            body_num += 1
        heading_text = _format_section_heading(idx, sec, bundle.venue_format, body_num)
        h = doc.add_heading(heading_text, level=1)
        h.paragraph_format.keep_with_next = True
        combined = sec.content_markdown
        if sec.data_table_markdown:
            combined = f"{combined}\n\n{sec.data_table_markdown}"

        _add_markdown_to_docx(doc, combined)

        for img in sec.images:
            target_w = min(
                printable_w_in * 0.9,
                2.8 if bundle.venue_format == "ieee" else 5.0,
            )
            pic_p = doc.add_paragraph()
            pic_p.paragraph_format.keep_with_next = True
            pic_p.add_run().add_picture(
                io.BytesIO(img.png_bytes), width=Inches(target_w)
            )
            cap = doc.add_paragraph(f"{img.figure_label}: {img.caption}")
            cap.runs[0].italic = True

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _latex_convert_citations(text: str, citation_keys: list[str]) -> str:
    """Replace [1], [1, 2] with \\cite{key1,key2} and preserve [UNRESOLVED:...] tokens (DOC-01)."""
    if not citation_keys:
        return text

    def _repl(m: re.Match) -> str:
        raw = m.group(1)
        keys: list[str] = []
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit():
                idx = int(part)
                if 1 <= idx <= len(citation_keys):
                    keys.append(citation_keys[idx - 1])
        if not keys:
            return m.group(0)
        return "@@CITE:" + ",".join(keys) + ":CITE@@"

    return re.sub(r"\[(\d+(?:\s*,\s*\d+)*)\]", _repl, text)


def build_latex_zip_bytes(bundle: ExportBundle) -> bytes:
    """Generate LaTeX source ZIP with main.tex, references.bib, and assets/*.png."""
    doc_class = (
        r"\documentclass[conference]{IEEEtran}"
        if bundle.venue_format == "ieee"
        else r"\documentclass[11pt]{article}"
    )

    is_ieee = bundle.venue_format == "ieee"
    tex_lines = [
        doc_class,
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{graphicx}",
        r"\usepackage{hyperref}",
        r"\usepackage{booktabs}",
    ]
    if bundle.citation_style == "apa":
        tex_lines.append(r"\usepackage{natbib}")
    tex_lines.extend([
        f"\\title{{{escape_latex(bundle.title)}}}",
        f"\\author{{{escape_latex(bundle.authors)}}}",
        r"\begin{document}",
        r"\maketitle",
    ])
    if bundle.is_draft:
        tex_lines.append(
            f"\\noindent\\fbox{{\\parbox{{0.96\\linewidth}}{{\\textbf{{DRAFT ({escape_latex(bundle.draft_status.upper())}):}} "
            "One or more sections are incomplete or require author review.}}"
        )
    if not is_ieee:
        tex_lines.extend([r"\tableofcontents", r"\newpage"])

    assets: dict[str, bytes] = {}
    has_structured_bib = bool(bundle.bibtex_entries)
    for sec in bundle.sections:
        if sec.section_key == "references" and has_structured_bib:
            continue
        tex_lines.append(f"\\section{{{escape_latex(sec.title)}}}")
        combined = sec.content_markdown
        if sec.data_table_markdown:
            combined = f"{combined}\n\n{sec.data_table_markdown}"

        tables = _parse_markdown_tables(combined)
        plain_lines = [
            ln
            for ln in combined.splitlines()
            if not (
                ln.strip().startswith("|")
                and ln.strip().endswith("|")
                and ln.strip().count("|") >= 3
            )
        ]
        prose_src = _latex_convert_citations("\n".join(plain_lines), bundle.citation_keys)
        escaped_prose = _escape_latex_preserving_math(prose_src)
        escaped_prose = re.sub(
            r"@@CITE:([A-Za-z0-9_:,-]+):CITE@@",
            lambda m: f"\\cite{{{m.group(1)}}}",
            escaped_prose,
        )
        tex_lines.append(escaped_prose)

        for tbl in tables:
            if not tbl:
                continue
            col_spec = "l" * len(tbl[0])
            tex_lines.append(r"\begin{table}[htbp]\centering")
            tex_lines.append(f"\\begin{{tabular}}{{{col_spec}}}")
            tex_lines.append(r"\toprule")
            for r_i, row in enumerate(tbl):
                tex_lines.append(" & ".join(escape_latex(c) for c in row) + r" \\")
                if r_i == 0:
                    tex_lines.append(r"\midrule")
            tex_lines.append(r"\bottomrule")
            tex_lines.append(r"\end{tabular}")
            tex_lines.append(r"\end{table}")

        for img in sec.images:
            if not img.png_bytes:
                tex_lines.append(
                    f"\\textit{{[{escape_latex(img.figure_label)}: asset unavailable — {escape_latex(img.caption)}]}}"
                )
                continue
            asset_path = f"assets/{img.filename}"
            assets[asset_path] = img.png_bytes
            tex_lines.append(r"\begin{figure}[htbp]\centering")
            tex_lines.append(f"\\includegraphics[width=0.85\\linewidth]{{{asset_path}}}")
            tex_lines.append(
                f"\\caption{{{escape_latex(img.figure_label + ': ' + img.caption)}}}"
            )
            tex_lines.append(r"\end{figure}")

    if bundle.bibtex_entries:
        bib_style_map = {
            "ieee": "IEEEtran",
            "acm": "ACM-Reference-Format",
            "apa": "apalike",
            "lncs": "splncs04",
        }
        bib_style = bib_style_map.get(bundle.citation_style, "IEEEtran")
        if bundle.citation_style == "apa":
            tex_lines.append(r"\nocite{*}")
        tex_lines.append(f"\\bibliographystyle{{{bib_style}}}")
        tex_lines.append(r"\bibliography{references}")

    tex_lines.append(r"\end{document}")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("main.tex", "\n\n".join(tex_lines))
        zf.writestr("references.bib", "\n\n".join(bundle.bibtex_entries))
        for path, data in assets.items():
            zf.writestr(path, data)

    return zip_buf.getvalue()
