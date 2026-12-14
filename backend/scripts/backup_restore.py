"""Consistent SQLite + uploads backup and verified restore utility (OPS-05)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(data_dir: Path, out_dir: Path) -> dict:
    """Create a consistent SQLite backup + uploads snapshot with SHA-256 manifest."""
    data_dir = data_dir.resolve()
    out_dir = out_dir.resolve()
    db_src = data_dir / "scholarforge.db"
    if not db_src.is_file():
        raise FileNotFoundError(f"Database not found at {db_src}")

    out_dir.mkdir(parents=True, exist_ok=True)
    db_dst = out_dir / "scholarforge.db"

    src_conn = sqlite3.connect(str(db_src))
    dst_conn = sqlite3.connect(str(db_dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    # Verify SQLite integrity & gather row counts
    chk_conn = sqlite3.connect(str(db_dst))
    try:
        integrity = chk_conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Backup SQLite integrity check failed: {integrity}")
        counts: dict[str, int] = {}
        for tbl in ("projects", "report_drafts", "paper_drafts", "reference_documents", "screenshots"):
            try:
                counts[tbl] = int(chk_conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            except sqlite3.OperationalError:
                counts[tbl] = 0
    finally:
        chk_conn.close()

    uploads_src = data_dir / "uploads"
    uploads_dst = out_dir / "uploads"
    if uploads_dst.exists():
        shutil.rmtree(uploads_dst)
    file_hashes: dict[str, str] = {}
    if uploads_src.is_dir():
        shutil.copytree(uploads_src, uploads_dst)
        for f in sorted(uploads_dst.rglob("*")):
            if f.is_file():
                rel = f.relative_to(uploads_dst).as_posix()
                file_hashes[rel] = _sha256_file(f)

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_data_dir": str(data_dir),
        "db_sha256": _sha256_file(db_dst),
        "row_counts": counts,
        "upload_files": file_hashes,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def verify_backup(backup_dir: Path) -> dict:
    """Verify backup manifest, SQLite integrity, and uploaded file hashes."""
    backup_dir = backup_dir.resolve()
    manifest_path = backup_dir / "manifest.json"
    db_path = backup_dir / "scholarforge.db"
    if not manifest_path.is_file() or not db_path.is_file():
        raise FileNotFoundError("Backup directory must contain manifest.json and scholarforge.db")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if _sha256_file(db_path) != manifest.get("db_sha256"):
        raise RuntimeError("Backup database SHA-256 mismatch.")

    conn = sqlite3.connect(str(db_path))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Backup SQLite integrity check failed: {integrity}")
    finally:
        conn.close()

    uploads_dir = backup_dir / "uploads"
    for rel, expected_hash in (manifest.get("upload_files") or {}).items():
        fpath = (uploads_dir / rel).resolve()
        fpath.relative_to(uploads_dir.resolve())
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing backed-up upload file: {rel}")
        if _sha256_file(fpath) != expected_hash:
            raise RuntimeError(f"Hash mismatch for backed-up upload file: {rel}")
    return manifest


def restore_backup(backup_dir: Path, target_dir: Path, force: bool = False) -> dict:
    """Restore a verified backup into target_dir (never overwrites non-empty target unless --force)."""
    manifest = verify_backup(backup_dir)
    target_dir = target_dir.resolve()
    target_db = target_dir / "scholarforge.db"
    if target_db.exists() and not force:
        raise FileExistsError(
            f"Target database already exists at {target_db}. Pass --force to overwrite."
        )
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_dir / "scholarforge.db", target_db)

    src_uploads = backup_dir / "uploads"
    dst_uploads = target_dir / "uploads"
    if dst_uploads.exists():
        shutil.rmtree(dst_uploads)
    if src_uploads.is_dir():
        shutil.copytree(src_uploads, dst_uploads)
    else:
        dst_uploads.mkdir(parents=True, exist_ok=True)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ScholarForge backup and restore utility")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bak = sub.add_parser("backup", help="Create verified backup")
    p_bak.add_argument("--data-dir", required=True, type=Path)
    p_bak.add_argument("--out", required=True, type=Path)

    p_ver = sub.add_parser("verify", help="Verify backup integrity")
    p_ver.add_argument("--backup-dir", required=True, type=Path)

    p_res = sub.add_parser("restore", help="Restore verified backup")
    p_res.add_argument("--backup-dir", required=True, type=Path)
    p_res.add_argument("--target-dir", required=True, type=Path)
    p_res.add_argument("--force", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "backup":
        res = create_backup(args.data_dir, args.out)
    elif args.cmd == "verify":
        res = verify_backup(args.backup_dir)
    else:
        res = restore_backup(args.backup_dir, args.target_dir, force=args.force)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
