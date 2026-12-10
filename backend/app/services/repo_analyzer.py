import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.core.config import settings
from app.services.security import (
    clean_untrusted_text,
    require_authorization,
    validate_github_repo_url,
    validate_public_http_url,
)

EXCLUDED_DIRS = {
    "node_modules",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".git",
    ".next",
    "dist",
    "build",
    "out",
    "target",
    ".pytest_cache",
    "coverage",
}

BINARY_EXTS = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".obj", ".o", ".pyc", ".pyo",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".pdf",
    ".zip", ".tar", ".gz", ".7z", ".woff", ".woff2", ".ttf", ".eot",
    ".mp4", ".mp3", ".wav", ".sqlite", ".db",
}

SECRET_PATTERNS = (".env", ".pem", ".key", "id_rsa", "credentials", "secret")

FASTAPI_ROUTE_RE = re.compile(
    r"@(?:router|app)\.(get|post|put|patch|delete)\(\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
EXPRESS_ROUTE_RE = re.compile(
    r"(?:router|app)\.(get|post|put|patch|delete)\(\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
SQL_TABLE_RE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_]+)", re.IGNORECASE)
PY_ORM_RE = re.compile(r"class\s+([A-Za-z0-9_]+)\((?:Base|models\.Model|SQLModel)\)")
PY_SCHEMA_RE = re.compile(r"class\s+([A-Za-z0-9_]+)\(BaseModel\)")
PRISMA_MODEL_RE = re.compile(r"^model\s+([A-Za-z0-9_]+)\s*\{", re.MULTILINE)


@dataclass
class RepoAnalysisResult:
    source_type: str
    source_label: str
    readme_summary: str
    directory_tree: list[str]
    dependencies: list[str]
    architecture_summary: str
    api_endpoints: list[str]
    database_models: list[str]
    implemented_features: list[str]
    files_scanned: int
    files_skipped: int


def _is_excluded_rel_path(rel_parts: tuple[str, ...]) -> bool:
    for part in rel_parts[:-1]:
        if part in EXCLUDED_DIRS or part.startswith("."):
            if part not in {".github"}:
                return True
    filename = rel_parts[-1].lower()
    if any(pat in filename for pat in SECRET_PATTERNS):
        return True
    ext = Path(filename).suffix.lower()
    if ext in BINARY_EXTS:
        return True
    return False


def safe_extract_zip(zip_path: Path, extract_dir: Path) -> tuple[int, int]:
    """Safely extract a ZIP archive with Zip Slip, file count, and size-bomb guards."""
    extract_dir.mkdir(parents=True, exist_ok=True)
    root_resolved = extract_dir.resolve()
    total_size = 0
    extracted_count = 0
    skipped_count = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > settings.max_repo_files * 3:
            raise ValueError("ZIP archive contains too many entries.")

        for info in infos:
            if info.is_dir():
                continue
            # Reject symlinks (unix external_attr)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                skipped_count += 1
                continue

            raw_name = info.filename.replace("\\", "/")
            if raw_name.startswith("/") or ".." in Path(raw_name).parts or ":" in raw_name:
                raise ValueError(f"Unsafe path detected in ZIP archive: {raw_name}")

            rel_parts = tuple(p for p in Path(raw_name).parts if p)
            if not rel_parts:
                continue

            if _is_excluded_rel_path(rel_parts):
                skipped_count += 1
                continue

            if info.file_size > 2 * 1024 * 1024:
                skipped_count += 1
                continue

            total_size += info.file_size
            if total_size > settings.max_repo_extracted_bytes:
                raise ValueError("Extracted repository exceeds maximum size limit (60 MB).")

            extracted_count += 1
            if extracted_count > settings.max_repo_files:
                raise ValueError("Repository exceeds maximum scanned file limit.")

            dest = (root_resolved / Path(*rel_parts)).resolve()
            if not dest.is_relative_to(root_resolved):
                raise ValueError("ZIP path traversal attempt blocked.")

            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(dest, "wb") as out:
                out.write(src.read())

    return extracted_count, skipped_count


async def download_github_zip(
    repo_url: str, dest_zip: Path, authorized: bool
) -> tuple[str, str]:
    require_authorization(authorized, "this GitHub repository")
    owner, repo = validate_github_repo_url(repo_url)
    api_url = f"https://api.github.com/repos/{owner}/{repo}/zipball"

    async def _validate_redirect(request: httpx.Request) -> None:
        validate_public_http_url(str(request.url))

    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=25.0,
        event_hooks={"request": [_validate_redirect]},
    ) as client:
        async with client.stream(
            "GET",
            api_url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "ScholarForge-AI"},
        ) as resp:
            if resp.status_code == 404:
                raise ValueError(f"GitHub repository '{owner}/{repo}' not found or is private.")
            if resp.status_code >= 400:
                raise ValueError(f"GitHub API returned status {resp.status_code}.")

            with open(dest_zip, "wb") as out:
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    total += len(chunk)
                    if total > settings.max_repo_zip_bytes:
                        raise ValueError("Repository archive exceeds 30 MB limit.")
                    out.write(chunk)

    return owner, repo


def analyze_extracted_repo(
    extract_dir: Path,
    source_type: str,
    source_label: str,
    files_scanned: int,
    files_skipped: int,
) -> RepoAnalysisResult:
    """Extract concise technical evidence from an extracted repository directory."""
    # Unwrap single top-level GitHub zipball folder if present
    entries = list(extract_dir.iterdir())
    repo_root = entries[0] if len(entries) == 1 and entries[0].is_dir() else extract_dir

    tree_items: list[str] = []
    for path in sorted(repo_root.rglob("*")):
        rel = path.relative_to(repo_root)
        if len(rel.parts) <= 3:
            suffix = "/" if path.is_dir() else ""
            tree_items.append(f"{rel.as_posix()}{suffix}")
        if len(tree_items) >= 80:
            break

    readme_summary = ""
    for candidate in ("README.md", "readme.md", "README.rst", "README.txt"):
        rpath = repo_root / candidate
        if rpath.is_file():
            readme_summary = clean_untrusted_text(
                rpath.read_text(encoding="utf-8", errors="ignore"), max_len=1200
            )
            break

    dependencies: list[str] = []
    for pkg_file in repo_root.rglob("package.json"):
        try:
            data = json.loads(pkg_file.read_text(encoding="utf-8", errors="ignore"))
            deps = list((data.get("dependencies") or {}).keys())
            dev_deps = list((data.get("devDependencies") or {}).keys())
            dependencies.extend(deps[:20] + [f"{d} (dev)" for d in dev_deps[:10]])
        except Exception:
            pass
    for req_file in repo_root.rglob("requirements.txt"):
        for line in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            clean_line = line.strip()
            if clean_line and not clean_line.startswith("#"):
                pkg = re.split(r"[=<>!~\[ ]", clean_line)[0]
                if pkg:
                    dependencies.append(pkg)
    dependencies = list(dict.fromkeys(dependencies))[:40]

    api_endpoints: list[str] = []
    database_models: list[str] = []
    pages_detected: list[str] = []

    for code_file in repo_root.rglob("*"):
        if not code_file.is_file():
            continue
        ext = code_file.suffix.lower()
        rel_posix = code_file.relative_to(repo_root).as_posix()

        if rel_posix.endswith("page.tsx") or rel_posix.endswith("page.jsx"):
            pages_detected.append(rel_posix)
        if rel_posix.endswith("route.ts") or rel_posix.endswith("route.js"):
            api_endpoints.append(f"NEXT_API {rel_posix}")

        if ext not in {".py", ".ts", ".tsx", ".js", ".jsx", ".sql", ".prisma"}:
            continue
        text = code_file.read_text(encoding="utf-8", errors="ignore")

        if ext == ".py":
            for method, route in FASTAPI_ROUTE_RE.findall(text):
                api_endpoints.append(f"{method.upper()} {route}")
            for cls_name in PY_ORM_RE.findall(text):
                database_models.append(f"orm:{cls_name}")
            for cls_name in PY_SCHEMA_RE.findall(text):
                database_models.append(f"schema:{cls_name}")
        elif ext in {".ts", ".js"}:
            for method, route in EXPRESS_ROUTE_RE.findall(text):
                api_endpoints.append(f"{method.upper()} {route}")

        for tbl in SQL_TABLE_RE.findall(text):
            database_models.append(f"table:{tbl}")
        if ext == ".prisma":
            for model in PRISMA_MODEL_RE.findall(text):
                database_models.append(f"prisma:{model}")

    api_endpoints = list(dict.fromkeys(api_endpoints))[:40]
    database_models = list(dict.fromkeys(database_models))[:40]

    arch_parts: list[str] = []
    dep_lower = {d.lower() for d in dependencies}
    if "next" in dep_lower:
        arch_parts.append("Next.js frontend")
    elif "react" in dep_lower:
        arch_parts.append("React frontend")
    if "fastapi" in dep_lower:
        arch_parts.append("FastAPI Python backend")
    elif "express" in dep_lower:
        arch_parts.append("Express.js backend")
    elif "django" in dep_lower:
        arch_parts.append("Django backend")
    if database_models:
        arch_parts.append(f"{len(database_models)} data/schema models")
    if api_endpoints:
        arch_parts.append(f"{len(api_endpoints)} API endpoints")

    architecture_summary = (
        "; ".join(arch_parts) + "."
        if arch_parts
        else f"Scanned {files_scanned} source files across {len(tree_items)} paths."
    )

    implemented_features: list[str] = []
    if pages_detected:
        implemented_features.append(f"Frontend pages: {', '.join(pages_detected[:8])}")
    if api_endpoints:
        implemented_features.append(f"API routes: {', '.join(api_endpoints[:8])}")
    if database_models:
        implemented_features.append(f"Data models: {', '.join(database_models[:8])}")

    return RepoAnalysisResult(
        source_type=source_type,
        source_label=source_label,
        readme_summary=readme_summary,
        directory_tree=tree_items,
        dependencies=dependencies,
        architecture_summary=architecture_summary,
        api_endpoints=api_endpoints,
        database_models=database_models,
        implemented_features=implemented_features,
        files_scanned=files_scanned,
        files_skipped=files_skipped,
    )
