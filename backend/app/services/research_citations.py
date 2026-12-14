import asyncio
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx

from app.db.database import get_db
from app.schemas.models import DiscoveredPaper
from app.services.security import clean_untrusted_text

API_TIMEOUT_SECONDS = 12.0
SEARCH_CACHE_TTL_SECONDS = 900
MAX_SEARCH_CACHE_ENTRIES = 100
USER_AGENT = "ScholarForge-AI/0.3 (academic-research-tool)"


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = await client.get(url, params=params, headers=headers)
            if resp.status_code in {429, 502, 503, 504} and attempt == 0:
                await asyncio.sleep(0.2)
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(0.2)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def _reconstruct_openalex_abstract(inverted_index: dict | None) -> str:
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    words: dict[int, str] = {}
    for token, positions in inverted_index.items():
        if isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int):
                    words[pos] = token
    if not words:
        return ""
    ordered = [words[idx] for idx in sorted(words.keys())]
    return clean_untrusted_text(" ".join(ordered), max_len=1500)


def _strip_jats_tags(raw: str) -> str:
    no_tags = re.sub(r"<[^>]+>", " ", raw or "")
    return clean_untrusted_text(no_tags, max_len=1500)


async def _search_openalex(
    client: httpx.AsyncClient,
    query: str,
    year_from: int | None,
    year_to: int | None,
    limit: int,
) -> list[DiscoveredPaper]:
    params: dict[str, str | int] = {
        "search": query,
        "per-page": limit,
        "select": "title,authorships,publication_year,doi,primary_location,abstract_inverted_index",
    }
    filters: list[str] = []
    if year_from is not None and year_to is not None:
        filters.append(f"publication_year:{year_from}-{year_to}")
    elif year_from is not None:
        filters.append(f"publication_year:>{year_from - 1}")
    elif year_to is not None:
        filters.append(f"publication_year:<{year_to + 1}")
    if filters:
        params["filter"] = ",".join(filters)

    resp = await _get_with_retry(
        client,
        "https://api.openalex.org/works",
        params=params,
        headers={"User-Agent": USER_AGENT},
    )
    if resp.status_code >= 400:
        raise ValueError(f"OpenAlex API returned HTTP {resp.status_code}")

    items = resp.json().get("results") or []
    results: list[DiscoveredPaper] = []
    for item in items:
        title = clean_untrusted_text(str(item.get("title") or ""), max_len=300)
        if not title:
            continue
        authors = [
            clean_untrusted_text(
                str((a.get("author") or {}).get("display_name") or ""), max_len=80
            )
            for a in (item.get("authorships") or [])[:8]
            if (a.get("author") or {}).get("display_name")
        ]
        doi_raw = str(item.get("doi") or "")
        doi = doi_raw.replace("https://doi.org/", "").strip()
        loc = item.get("primary_location") or {}
        source_obj = loc.get("source") or {}
        venue = clean_untrusted_text(str(source_obj.get("display_name") or ""), max_len=200)
        abstract = _reconstruct_openalex_abstract(item.get("abstract_inverted_index"))
        results.append(
            DiscoveredPaper(
                source="openalex",
                title=title,
                authors=authors,
                year=item.get("publication_year"),
                doi=doi,
                venue=venue,
                abstract=abstract,
                has_full_text=False,
            )
        )
    return results


async def _search_crossref(
    client: httpx.AsyncClient,
    query: str,
    year_from: int | None,
    year_to: int | None,
    limit: int,
) -> list[DiscoveredPaper]:
    params: dict[str, str | int] = {"query": query, "rows": limit}
    filters: list[str] = []
    if year_from is not None:
        filters.append(f"from-pub-date:{year_from}-01-01")
    if year_to is not None:
        filters.append(f"until-pub-date:{year_to}-12-31")
    if filters:
        params["filter"] = ",".join(filters)

    resp = await _get_with_retry(
        client,
        "https://api.crossref.org/works",
        params=params,
        headers={"User-Agent": USER_AGENT},
    )
    if resp.status_code >= 400:
        raise ValueError(f"Crossref API returned HTTP {resp.status_code}")

    items = (resp.json().get("message") or {}).get("items") or []
    results: list[DiscoveredPaper] = []
    for item in items:
        titles = item.get("title") or []
        title = clean_untrusted_text(str(titles[0]) if titles else "", max_len=300)
        if not title:
            continue
        authors = []
        for a in (item.get("author") or [])[:8]:
            name = " ".join(
                part for part in [a.get("given", ""), a.get("family", "")] if part
            ).strip()
            if name:
                authors.append(clean_untrusted_text(name, max_len=80))
        year = None
        for date_key in ("published-print", "published-online", "created"):
            parts = (item.get(date_key) or {}).get("date-parts") or []
            if parts and parts[0]:
                year = int(parts[0][0])
                break
        containers = item.get("container-title") or []
        venue = clean_untrusted_text(str(containers[0]) if containers else "", max_len=200)
        abstract = _strip_jats_tags(str(item.get("abstract") or ""))
        results.append(
            DiscoveredPaper(
                source="crossref",
                title=title,
                authors=authors,
                year=year,
                doi=str(item.get("DOI") or "").strip(),
                venue=venue,
                abstract=abstract,
                has_full_text=False,
            )
        )
    return results


async def search_academic_papers_detailed(
    query: str,
    year_from: int | None = None,
    year_to: int | None = None,
    source: str = "all",
    limit: int = 8,
    refresh: bool = False,
) -> tuple[list[DiscoveredPaper], list[str]]:
    """Search Crossref and/or OpenAlex with TTL-bounded SQLite cache and partial-outage awareness (AI-09)."""
    clean_q = clean_untrusted_text(query, max_len=200)
    if not clean_q:
        raise ValueError("Search query cannot be empty.")

    bounded_limit = max(1, min(limit, 15))
    cache_raw = f"{clean_q.lower()}|{year_from}|{year_to}|{source}|{bounded_limit}"
    cache_key = hashlib.sha256(cache_raw.encode("utf-8")).hexdigest()
    now_dt = datetime.now(timezone.utc)

    if not refresh:
        with get_db() as conn:
            cached = conn.execute(
                "SELECT results_json, created_at FROM research_search_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if cached:
                try:
                    created_dt = datetime.fromisoformat(cached["created_at"])
                    if created_dt.tzinfo is None:
                        created_dt = created_dt.replace(tzinfo=timezone.utc)
                    if (now_dt - created_dt) <= timedelta(seconds=SEARCH_CACHE_TTL_SECONDS):
                        return [
                            DiscoveredPaper.model_validate(item)
                            for item in json.loads(cached["results_json"])
                        ], []
                except Exception:
                    pass

    collected: list[DiscoveredPaper] = []
    errors: list[str] = []
    async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
        if source in {"all", "openalex"}:
            try:
                collected.extend(
                    await _search_openalex(client, clean_q, year_from, year_to, bounded_limit)
                )
            except Exception as exc:
                errors.append(f"OpenAlex: {exc}")
        if source in {"all", "crossref"}:
            try:
                collected.extend(
                    await _search_crossref(client, clean_q, year_from, year_to, bounded_limit)
                )
            except Exception as exc:
                errors.append(f"Crossref: {exc}")

    if not collected and errors:
        raise ValueError("; ".join(errors))

    # Deduplicate by DOI or normalized title
    deduped: list[DiscoveredPaper] = []
    seen_keys: set[str] = set()
    for p in collected:
        key = p.doi.lower() if p.doi else p.title.lower()
        if key not in seen_keys:
            seen_keys.add(key)
            deduped.append(p)

    # Do NOT cache partial-outage results so future searches recover full provider coverage (AI-09)
    if not errors:
        with get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO research_search_cache (cache_key, results_json, created_at) VALUES (?, ?, ?)",
                (
                    cache_key,
                    json.dumps([d.model_dump() for d in deduped]),
                    now_dt.isoformat(),
                ),
            )
            conn.execute(
                """
                DELETE FROM research_search_cache
                WHERE cache_key NOT IN (
                    SELECT cache_key FROM research_search_cache
                    ORDER BY created_at DESC LIMIT ?
                )
                """,
                (MAX_SEARCH_CACHE_ENTRIES,),
            )

    return deduped, errors


async def search_academic_papers(
    query: str,
    year_from: int | None = None,
    year_to: int | None = None,
    source: str = "all",
    limit: int = 8,
    refresh: bool = False,
) -> list[DiscoveredPaper]:
    results, _ = await search_academic_papers_detailed(
        query=query,
        year_from=year_from,
        year_to=year_to,
        source=source,
        limit=limit,
        refresh=refresh,
    )
    return results


def normalize_doi(doi: str) -> str:
    clean_doi = (doi or "").strip()
    for prefix in (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
        "DOI:",
    ):
        if clean_doi.startswith(prefix):
            clean_doi = clean_doi[len(prefix) :].strip()
    return clean_doi


async def verify_doi_crossref(doi: str) -> DiscoveredPaper:
    clean_doi = normalize_doi(doi)
    if not re.match(r"^10\.\d{4,9}/\S+$", clean_doi):
        raise ValueError("Invalid DOI format. Expected e.g. 10.1109/ACCESS.2023.123456.")

    try:
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            resp = await _get_with_retry(
                client,
                f"https://api.crossref.org/works/{quote(clean_doi, safe='')}",
                headers={"User-Agent": USER_AGENT},
            )
    except httpx.TimeoutException as exc:
        raise ValueError("Crossref DOI lookup timed out.") from exc
    except httpx.TransportError as exc:
        raise ValueError(f"Crossref DOI network error: {exc}") from exc

    if resp.status_code == 404:
        raise ValueError(f"DOI '{clean_doi}' was not found in Crossref.")
    if resp.status_code >= 500:
        raise ValueError(f"Crossref service unavailable (HTTP {resp.status_code}).")
    if resp.status_code >= 400:
        raise ValueError(f"Crossref DOI lookup failed (HTTP {resp.status_code}).")

    item = resp.json().get("message") or {}
    titles = item.get("title") or []
    title = clean_untrusted_text(str(titles[0]) if titles else clean_doi, max_len=300)
    authors = [
        " ".join(part for part in [a.get("given", ""), a.get("family", "")] if part).strip()
        for a in (item.get("author") or [])[:8]
    ]
    authors = [clean_untrusted_text(a, max_len=80) for a in authors if a]
    year = None
    for date_key in ("published-print", "published-online", "created"):
        parts = (item.get(date_key) or {}).get("date-parts") or []
        if parts and parts[0]:
            year = int(parts[0][0])
            break
    containers = item.get("container-title") or []
    venue = clean_untrusted_text(str(containers[0]) if containers else "", max_len=200)
    abstract = _strip_jats_tags(str(item.get("abstract") or ""))
    return DiscoveredPaper(
        source="crossref",
        title=title,
        authors=authors,
        year=year,
        doi=clean_doi,
        venue=venue,
        abstract=abstract,
        has_full_text=False,
    )


def make_citation_key(authors: list[str], year: int | None, title: str) -> str:
    first = authors[0].split()[-1] if authors else (title.split()[0] if title else "ref")
    clean_first = re.sub(r"[^A-Za-z0-9]", "", first).lower() or "ref"
    yr = str(year) if year else "nd"
    return f"{clean_first}{yr}"


def format_in_text_citation(idx: int, citation: dict, style: str) -> str:
    authors = json.loads(citation["authors_json"]) if isinstance(citation.get("authors_json"), str) else citation.get("authors", [])
    year = citation.get("year") or "n.d."
    if style == "apa":
        if not authors:
            return f"({citation['title'][:25]}, {year})"
        last = authors[0].split()[-1]
        if len(authors) == 1:
            return f"({last}, {year})"
        if len(authors) == 2:
            return f"({last} & {authors[1].split()[-1]}, {year})"
        return f"({last} et al., {year})"
    if style == "bibtex":
        return f"[@{citation.get('citation_key') or f'ref{idx}'}]"
    return f"[{idx}]"


def escape_bibtex(value: object) -> str:
    """Escape special TeX/BibTeX characters in untrusted bibliography metadata."""
    text = str(value or "")
    replacements = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "$": r"\$",
        "%": r"\%",
        "&": r"\&",
        "#": r"\#",
        "_": r"\_",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in text)


def format_bibliography_entry(idx: int, citation: dict, style: str) -> str:
    authors = json.loads(citation["authors_json"]) if isinstance(citation.get("authors_json"), str) else citation.get("authors", [])
    author_str = ", ".join(str(a) for a in authors) if authors else "Unknown Author"
    year = citation.get("year") or "n.d."
    title = citation["title"]
    venue = citation.get("venue") or ""
    doi = citation.get("doi") or ""
    doi_part = f" doi: {doi}." if doi else ""

    if style == "apa":
        venue_part = f" *{venue}*." if venue else ""
        return f"{author_str} ({year}). {title}.{venue_part}{doi_part}"
    if style == "bibtex":
        raw_key = str(citation.get("citation_key") or f"ref{idx}")
        key = re.sub(r"[^A-Za-z0-9_:-]", "", raw_key) or f"ref{idx}"
        return (
            f"@article{{{key},\n"
            f"  author = {{{escape_bibtex(author_str)}}},\n"
            f"  title = {{{escape_bibtex(title)}}},\n"
            f"  journal = {{{escape_bibtex(venue)}}},\n"
            f"  year = {{{escape_bibtex(year)}}},\n"
            f"  doi = {{{escape_bibtex(doi)}}}\n"
            f"}}"
        )
    if style == "lncs":
        venue_part = f" {venue}." if venue else ""
        return f"{idx}. {author_str}: {title}.{venue_part} ({year}).{doi_part}"
    # IEEE / ACM numeric
    venue_part = f" *{venue}*," if venue else ""
    return f"[{idx}] {author_str}, \"{title},\"{venue_part} {year}.{doi_part}"
