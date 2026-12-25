"""S3-compatible private object storage helper (Neon Object Storage).

No-op when OBJECT_STORAGE_* env vars are unset so local SQLite/disk mode works unchanged.
"""

from __future__ import annotations

import logging
import mimetypes
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)

_CLIENT = None


def _get_client():
    global _CLIENT
    if not settings.use_object_storage:
        return None
    if _CLIENT is None:
        import boto3
        from botocore.config import Config

        _CLIENT = boto3.client(
            "s3",
            endpoint_url=settings.object_storage_endpoint_url.strip(),
            region_name=settings.object_storage_region.strip() or "us-east-1",
            aws_access_key_id=settings.object_storage_access_key_id.strip(),
            aws_secret_access_key=settings.object_storage_secret_access_key.strip(),
            config=Config(
                signature_version="s3v4",
                connect_timeout=10,
                read_timeout=30,
                retries={"max_attempts": 2, "mode": "standard"},
                s3={"addressing_style": "path"},
            ),
        )
    return _CLIENT


def _object_key(local_path: Path) -> str | None:
    try:
        rel = local_path.resolve().relative_to(settings.uploads_dir.resolve())
        return "uploads/" + rel.as_posix()
    except ValueError:
        return None


def put_file(local_path: Path, content_type: str | None = None) -> bool:
    """Mirror a saved upload file to private object storage."""
    client = _get_client()
    if client is None or not local_path.exists():
        return False
    key = _object_key(local_path)
    if not key:
        return False
    ct = content_type or mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
    client.upload_file(
        Filename=str(local_path),
        Bucket=settings.object_storage_bucket.strip(),
        Key=key,
        ExtraArgs={"ContentType": ct},
    )
    return True


def ensure_local_file(local_path: Path) -> bool:
    """Ensure an upload exists on local cache disk; restore from object storage if missing."""
    if local_path.exists():
        return True
    client = _get_client()
    if client is None:
        return False
    key = _object_key(local_path)
    if not key:
        return False
    try:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = local_path.with_suffix(local_path.suffix + ".downloading")
        client.download_file(
            Bucket=settings.object_storage_bucket.strip(),
            Key=key,
            Filename=str(tmp),
        )
        tmp.replace(local_path)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Object storage download failed for %s: %s", key, type(exc).__name__)
        return False


def delete_file(local_path: Path) -> None:
    """Delete an object from private storage when its database record is removed."""
    client = _get_client()
    if client is None:
        return
    key = _object_key(local_path)
    if not key:
        return
    try:
        client.delete_object(Bucket=settings.object_storage_bucket.strip(), Key=key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Object storage delete failed for %s: %s", key, type(exc).__name__)


def health_check() -> bool:
    """Lightweight connectivity check against the configured private bucket."""
    client = _get_client()
    if client is None:
        return False
    client.head_bucket(Bucket=settings.object_storage_bucket.strip())
    return True
