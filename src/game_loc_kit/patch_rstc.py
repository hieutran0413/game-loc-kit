"""Nintendo EPD ResourceSizeTable (`RSTC` Yaz0) patcher for localized archives."""

from __future__ import annotations

import binascii
from pathlib import Path
import shutil
import struct
import subprocess


def _require_oead():
    try:
        import oead
    except ImportError as exc:
        raise RuntimeError(
            "Missing optional dependency 'oead' required for Yaz0 ResourceSizeTable compression. "
            "Install with: pip install oead"
        ) from exc
    return oead


def _uncompressed_size(archive_path: Path) -> int:
    if archive_path.name.endswith(".zs"):
        return len(subprocess.check_output(["zstd", "-d", "-c", str(archive_path)]))
    return archive_path.stat().st_size


def patch_rstc_table(
    table_path: str | Path,
    mod_outputs_dir: str | Path,
    prefix: str = "Message/",
    headroom_bytes: int = 262144,
    align: int = 256,
    create_backup: bool = True,
) -> dict[str, object]:
    """Update CRC32/size entries in `ResourceSizeTable.srsizetable` for rebuilt `.sarc(.zs)` files."""
    if headroom_bytes < 0 or align < 1:
        raise ValueError("headroom_bytes must be >= 0 and align must be >= 1")
    oead = _require_oead()
    table = Path(table_path)
    out_dir = Path(mod_outputs_dir)
    if not table.exists():
        raise FileNotFoundError(f"RSTC table not found: {table}")
    if not out_dir.is_dir():
        raise FileNotFoundError(f"Mod output directory not found: {out_dir}")

    raw_data = table.read_bytes()
    decomp = bytes(oead.yaz0.decompress(raw_data))
    magic, n_hash, n_name = struct.unpack("<4sII", decomp[:12])
    if magic != b"RSTC":
        raise ValueError(f"Invalid RSTC magic: {magic!r}")

    entries: dict[int, tuple[int, int]] = {}
    for i in range(n_hash):
        crc, sz, unk = struct.unpack("<III", decomp[12 + i * 12 : 12 + (i + 1) * 12])
        entries[crc] = (sz, unk)

    name_offset = 12 + n_hash * 12
    name_table_bytes = decomp[name_offset : name_offset + n_name * 136]

    normalized_prefix = prefix.lstrip("/")
    if normalized_prefix and not normalized_prefix.endswith("/"):
        normalized_prefix += "/"

    modified_count = 0
    added_count = 0
    kept_count = 0
    checked_files: list[str] = []

    for entry_path in sorted(out_dir.iterdir()):
        if not entry_path.is_file():
            continue
        fname = entry_path.name
        if fname.endswith(".sarc.zs"):
            rel = f"{normalized_prefix}{fname[:-3]}"
        elif fname.endswith(".sarc"):
            rel = f"{normalized_prefix}{fname}"
        else:
            continue

        crc = binascii.crc32(rel.encode("utf-8"))
        actual_size = _uncompressed_size(entry_path)
        needed_size = ((actual_size + headroom_bytes + align - 1) // align) * align
        checked_files.append(rel)

        if crc in entries:
            old_sz, unk = entries[crc]
            if needed_size > old_sz:
                entries[crc] = (needed_size, unk)
                modified_count += 1
            else:
                kept_count += 1
        else:
            entries[crc] = (needed_size, 0)
            added_count += 1

    if not checked_files:
        raise ValueError(f"No .sarc or .sarc.zs archives found in {out_dir}")

    sorted_crcs = sorted(entries.keys())
    packed = bytearray()
    packed.extend(struct.pack("<4sII", b"RSTC", len(sorted_crcs), n_name))
    for crc in sorted_crcs:
        sz, unk = entries[crc]
        packed.extend(struct.pack("<III", crc, sz, unk))
    packed.extend(name_table_bytes)

    comp = bytes(oead.yaz0.compress(bytes(packed)))
    if create_backup:
        backup_path = table.with_name(table.name + ".bak")
        if not backup_path.exists():
            shutil.copy2(table, backup_path)

    table.write_bytes(comp)
    return {
        "table": str(table),
        "archives_checked": len(checked_files),
        "updated": modified_count,
        "added": added_count,
        "kept": kept_count,
        "total_hash_entries": len(sorted_crcs),
        "uncompressed_bytes": len(packed),
        "compressed_bytes": len(comp),
    }
