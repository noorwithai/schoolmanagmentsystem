"""Secure file uploads: size limit, MIME allow-list, magic-byte check, random names."""
from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.core.config import get_settings

_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "application/pdf": (b"%PDF-",),
}
_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "application/pdf": ".pdf"}
DEFAULT_ALLOWED = frozenset(_SIGNATURES)


def save_upload(file: UploadFile, subdir: str, allowed: set[str] | frozenset[str] = DEFAULT_ALLOWED) -> str:
    """Validate and store an upload; returns the path relative to the upload dir."""
    s = get_settings()
    data = file.file.read(s.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File too large (max {s.max_upload_mb} MB)")
    if not data:
        raise HTTPException(422, "Empty file")
    mime = next((m for m, sigs in _SIGNATURES.items()
                 if m in allowed and any(data.startswith(sig) for sig in sigs)), None)
    if mime is None:
        raise HTTPException(415, "Unsupported file type. Allowed: " + ", ".join(sorted(allowed)))
    safe_subdir = Path(*[p for p in Path(subdir).parts if p not in ("..", "/", "\\")])
    target_dir = s.upload_dir / safe_subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16) + _EXT[mime]
    (target_dir / name).write_bytes(data)
    return (safe_subdir / name).as_posix()


def detect_mime(path: Path) -> str:
    head = path.read_bytes()[:16]
    for m, sigs in _SIGNATURES.items():
        if any(head.startswith(sig) for sig in sigs):
            return m
    return "application/octet-stream"
