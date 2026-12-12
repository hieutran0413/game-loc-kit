"""Package rebuilt Switch localization archives + RSTC into an Atmosphere LayeredFS ZIP."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import shutil
from typing import Any
import zipfile

from .integrity import file_digest, write_json_atomic
from .patch_rstc import patch_rstc_table

TITLE_ID_RE = re.compile(r"^[0-9a-fA-F]{16}$")


def package_switch_mod(
    title_id: str,
    version_tag: str,
    built_archives_dir: str | Path,
    base_rstc_path: str | Path | None,
    staging_dir: str | Path,
    zip_out_path: str | Path,
    font_dir: str | Path | None = None,
    readme_text: str = "",
    rstc_prefix: str = "Message/",
    extra_manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble Atmosphere `contents/<TITLE_ID>/romfs/...` tree, verify SHA-256 sums, and zip."""
    if not TITLE_ID_RE.match(title_id):
        raise ValueError(f"title_id must be 16 hex chars, got: {title_id!r}")
    archives_dir = Path(built_archives_dir).resolve()
    if not archives_dir.is_dir():
        raise FileNotFoundError(f"Built archives directory not found: {archives_dir}")

    archive_files = sorted(
        p for p in archives_dir.iterdir() if p.is_file() and p.name.endswith((".sarc.zs", ".sarc"))
    )
    if not archive_files:
        raise ValueError(f"No .sarc/.sarc.zs archives found in {archives_dir}")

    stage = Path(staging_dir).resolve()
    if stage.exists():
        shutil.rmtree(stage)
    romfs_root = stage / "atmosphere" / "contents" / title_id.upper() / "romfs"
    msg_dir = romfs_root / "Message"
    msg_dir.mkdir(parents=True, exist_ok=True)

    for src_arc in archive_files:
        shutil.copy2(src_arc, msg_dir / src_arc.name)

    rstc_info: dict[str, Any] | None = None
    if base_rstc_path is not None:
        base_rstc = Path(base_rstc_path).resolve()
        if not base_rstc.exists():
            raise FileNotFoundError(f"Base RSTC not found: {base_rstc}")
        target_rstc = romfs_root / "System" / "Resource" / "ResourceSizeTable.srsizetable"
        target_rstc.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(base_rstc, target_rstc)
        rstc_info = patch_rstc_table(
            target_rstc, msg_dir, prefix=rstc_prefix, create_backup=False
        )

    if font_dir is not None:
        src_fonts = Path(font_dir).resolve()
        if not src_fonts.is_dir():
            raise FileNotFoundError(f"Font directory not found: {src_fonts}")
        shutil.copytree(src_fonts, romfs_root / "Font")

    if readme_text:
        (stage / "README.md").write_text(readme_text, encoding="utf-8")

    # Compute manifest + SHA256SUMS excluding SHA256SUMS.txt itself
    file_hashes: dict[str, dict[str, Any]] = {}
    for p in sorted(stage.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(stage).as_posix()
        file_hashes[rel] = {
            "bytes": p.stat().st_size,
            "sha256": file_digest(p),
        }

    manifest: dict[str, Any] = {
        "schema": 1,
        "title_id": title_id.upper(),
        "version": version_tag,
        "archives": [p.name for p in archive_files],
        "rstc": rstc_info,
        "files": file_hashes,
    }
    if extra_manifest:
        manifest["metadata"] = extra_manifest
    write_json_atomic(stage / "manifest.json", manifest)

    # Recompute checksum list including manifest.json
    checksum_lines: list[str] = []
    for p in sorted(stage.rglob("*")):
        if not p.is_file() or p.name == "SHA256SUMS.txt":
            continue
        rel = p.relative_to(stage).as_posix()
        checksum_lines.append(f"{file_digest(p)}  {rel}")
    (stage / "SHA256SUMS.txt").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")

    zip_path = Path(zip_out_path).resolve()
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=p.relative_to(stage).as_posix())

    return {
        "title_id": title_id.upper(),
        "version": version_tag,
        "staging_dir": str(stage),
        "zip_path": str(zip_path),
        "zip_bytes": zip_path.stat().st_size,
        "zip_sha256": file_digest(zip_path),
        "checksum_files": len(checksum_lines),
        "rstc": rstc_info,
    }
