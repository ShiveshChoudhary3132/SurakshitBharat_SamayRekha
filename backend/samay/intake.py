"""Intake gate: hash, sniff the real file type, build a technical profile.

Nothing here interprets content; it only records what the file *is*.
"""
from __future__ import annotations

import hashlib
import mimetypes
from datetime import datetime, timezone
from pathlib import Path

MAGIC = [
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"PK\x03\x04", "application/zip"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sniff_mime(head: bytes) -> str:
    for magic, mime in MAGIC:
        if head.startswith(magic):
            return mime
    try:
        head.decode("utf-8")
        return "text/plain"
    except UnicodeDecodeError:
        return "application/octet-stream"


def tech_profile(path: Path, root: Path) -> dict:
    with path.open("rb") as fh:
        head = fh.read(4096)
    sniffed = sniff_mime(head)
    declared = mimetypes.guess_type(path.name)[0]
    st = path.stat()
    text_like = declared in (None, "text/plain", "text/csv") or path.suffix.lower() in (".log", ".csv")
    return {
        "path": str(path),
        "relative_path": str(path.relative_to(root)),
        "mime_sniffed": sniffed,
        "mime_by_extension": declared,
        "extension_matches_content": declared == sniffed or (sniffed == "text/plain" and text_like),
        "size_bytes": st.st_size,
        # mtime of the *working copy* the tool was given, not of the seized original.
        "working_copy_mtime_utc": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
        "first_bytes_hex": head[:16].hex(),
    }
