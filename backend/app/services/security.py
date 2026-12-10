import ipaddress
import re
import socket
from urllib.parse import urlparse


def require_authorization(authorized: bool, target_label: str) -> None:
    if not authorized:
        raise ValueError(
            f"Explicit authorization confirmation is required before analyzing {target_label}."
        )


def _is_disallowed_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_public_http_url(raw_url: str) -> str:
    """Validate an http(s) URL and block loopback, private, and link-local targets (SSRF guard)."""
    url = raw_url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http:// and https:// URLs are permitted.")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("URL must include a valid hostname.")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing embedded credentials are not allowed.")

    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise ValueError("Localhost and internal .local hostnames are blocked.")

    try:
        addr_infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"Unable to resolve hostname '{hostname}': {exc}") from exc

    if not addr_infos:
        raise ValueError(f"Hostname '{hostname}' did not resolve to any address.")

    for info in addr_infos:
        ip_str = info[4][0]
        if _is_disallowed_ip(ip_str):
            raise ValueError(
                f"Access to private or internal network address ({ip_str}) is blocked."
            )

    return url


def validate_github_repo_url(raw_url: str) -> tuple[str, str]:
    """Validate a public GitHub repository URL and return (owner, repo)."""
    url = validate_public_http_url(raw_url)
    parsed = urlparse(url)
    if parsed.hostname not in {"github.com", "www.github.com"}:
        raise ValueError("Only public github.com repository URLs are supported.")

    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) < 2:
        raise ValueError("GitHub URL must be in the format https://github.com/<owner>/<repo>.")

    owner = parts[0]
    repo = parts[1].removesuffix(".git")
    if not re.match(r"^[A-Za-z0-9_.-]+$", owner) or not re.match(r"^[A-Za-z0-9_.-]+$", repo):
        raise ValueError("Invalid GitHub owner or repository name.")

    return owner, repo


def clean_untrusted_text(text: str, max_len: int = 500) -> str:
    normalized = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text or "")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized[:max_len]
