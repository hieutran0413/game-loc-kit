"""Shared cryptographic digest, atomic JSON I/O, and binary tag/glyph integrity checks."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

TAG_PATTERN = re.compile(r"\{TAG:[^}]*\}")
HEX_TAG_PATTERN = re.compile(r"\{TAG:[0-9a-fA-F]+\}")

DEFAULT_SUSPECT_PHRASES: tuple[str, ...] = (
    "giải nén",
    "bắt kịp",
    "trả phòng",
    "dưới thời tiết",
    "một miếng bánh",
    "trên hàng rào",
    "cắn viên đạn",
    "đổ hạt đậu",
    "đổ trà",
    "người bạn của tôi",
)


def digest(value: str) -> str:
    """Return canonical UTF-8 SHA-256 hex digest."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def file_digest(path: Path) -> str:
    """Return SHA-256 hex digest of a file on disk."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read_json(path: Path) -> Any:
    """Load UTF-8 JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json_atomic(path: Path, data: Any) -> None:
    """Atomically write JSON with fsync and os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        temp = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def index_entries(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index MSBT JSON entries by unique string label."""
    result: dict[str, dict[str, Any]] = {}
    for entry in data["entries"]:
        label = entry["label"]
        if not isinstance(label, str) or label in result:
            raise ValueError(f"Duplicate/invalid label: {label!r}")
        result[label] = entry
    return result


def extract_pua_glyphs(text: str) -> list[str]:
    """Extract Private Use Area glyphs across BMP and astral planes in order."""
    return [
        ch
        for ch in text
        if 0xE000 <= ord(ch) <= 0xF8FF
        or 0xF0000 <= ord(ch) <= 0xFFFFD
        or 0x100000 <= ord(ch) <= 0x10FFFD
    ]


def validate_control_free_unicode(text: str) -> None:
    """Reject raw binary control codes and unpaired UTF-16 surrogates."""
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("Empty/non-string translation or NUL character")
    for ch in text:
        code = ord(ch)
        if (code < 32 and ch not in "\n\r\t") or (0xD800 <= code <= 0xDFFF):
            raise ValueError("Raw control character or unpaired Unicode surrogate in text")


def check_tags(src: str, dst: str) -> None:
    """Ensure ordered {TAG:hex} control codes and PUA glyphs match source exactly."""
    if not isinstance(src, str) or not isinstance(dst, str):
        raise ValueError("Text must be a string")
    if "\x00" in dst:
        raise ValueError("NUL character in text")
    for text in (src, dst):
        tags = TAG_PATTERN.findall(text)
        if text.count("{TAG:") != len(tags):
            raise ValueError("Unclosed tag")
        for tag in tags:
            payload = tag[5:-1]
            if (
                not payload
                or len(payload) % 2
                or any(c not in "0123456789abcdefABCDEF" for c in payload)
            ):
                raise ValueError(f"Invalid hex tag: {tag}")
    if TAG_PATTERN.findall(src) != TAG_PATTERN.findall(dst):
        raise ValueError("Ordered tags differ from source")
    if extract_pua_glyphs(src) != extract_pua_glyphs(dst):
        raise ValueError("Ordered PUA glyphs differ from source")
