"""Generic Nintendo Switch SARC/Zstd <-> MSBT JSON extractor and round-trip compiler."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from .integrity import check_tags, index_entries, write_json_atomic
from .msbt_sarc import (
    build_msbt,
    compress_zstd,
    decompress_zstd,
    pack_sarc,
    parse_msbt,
    unpack_sarc,
)


def _archive_stem(path: Path) -> str:
    name = path.name
    for suffix in (".sarc.zs", ".sarc"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def _read_sarc_bytes(archive_path: Path) -> bytes:
    if archive_path.name.endswith(".zs"):
        return decompress_zstd(archive_path)
    return archive_path.read_bytes()


def dump_archive_to_json(
    archive_path: str | Path,
    dest_dir: str | Path,
    is_translated: bool = False,
) -> tuple[int, int]:
    """Extract every `.msbt` inside a `.sarc.zs` (or `.sarc`) into `.msbt.json` files."""
    arc_path = Path(archive_path)
    arc_name = _archive_stem(arc_path)
    target_base = Path(dest_dir) / arc_name
    target_base.mkdir(parents=True, exist_ok=True)

    data = _read_sarc_bytes(arc_path)
    files = unpack_sarc(data)

    count = 0
    total_entries = 0
    for file_path, content in files.items():
        if not file_path.endswith(".msbt"):
            continue
        sec_order, _sections, entries = parse_msbt(content)
        json_path = (target_base / f"{file_path}.json").resolve()
        if not json_path.is_relative_to(target_base.resolve()):
            raise ValueError(f"Unsafe SARC path rejected: {file_path}")

        entries_data = [
            {
                "label": lbl,
                "src": text if not is_translated else "",
                "dst": text if is_translated else "",
            }
            for lbl, text in entries
        ]
        payload = {
            "archive": arc_name,
            "file": file_path,
            "sec_order": [s.decode("latin1") for s in sec_order],
            "entries": entries_data,
        }
        write_json_atomic(json_path, payload)
        count += 1
        total_entries += len(entries_data)

    return count, total_entries


def dump_directory(
    romfs_msg_dir: Path,
    dest_dir: Path,
    pattern: str = "*.sarc.zs",
    is_translated: bool = False,
) -> dict[str, tuple[int, int]]:
    """Dump all matching archives from `romfs_msg_dir` into `dest_dir`."""
    archives = sorted(Path(romfs_msg_dir).glob(pattern))
    if not archives:
        raise ValueError(f"No archives matching {pattern!r} in {romfs_msg_dir}")
    summary: dict[str, tuple[int, int]] = {}
    for archive_path in archives:
        summary[_archive_stem(archive_path)] = dump_archive_to_json(
            archive_path, dest_dir, is_translated=is_translated
        )
    return summary


def build_single_archive(
    arc_name: str,
    romfs_msg_dir: str | Path,
    translated_dir: str | Path,
    output_dir: str | Path,
    compressed: bool = True,
) -> dict[str, object]:
    """Rebuild one archive from vanilla baseline + translated `.msbt.json` with round-trip checks."""
    romfs_dir = Path(romfs_msg_dir)
    ext = ".sarc.zs" if compressed else ".sarc"
    vanilla_path = romfs_dir / f"{arc_name}{ext}"
    if not vanilla_path.exists():
        alt_ext = ".sarc" if compressed else ".sarc.zs"
        alt_path = romfs_dir / f"{arc_name}{alt_ext}"
        if alt_path.exists():
            vanilla_path = alt_path
        else:
            raise FileNotFoundError(f"Archive baseline not found: {vanilla_path}")

    raw_sarc_data = _read_sarc_bytes(vanilla_path)
    sarc_files = unpack_sarc(raw_sarc_data)
    trans_arc_dir = Path(translated_dir) / arc_name

    translated_count = 0
    total_strings = 0
    out_files: dict[str, bytes] = {}

    for file_name, raw_bytes in sarc_files.items():
        if not file_name.endswith(".msbt"):
            out_files[file_name] = raw_bytes
            continue

        sec_order, sections, orig_entries = parse_msbt(raw_bytes)
        json_path = trans_arc_dir / f"{file_name}.json"
        trans_map: dict[str, str] = {}
        if json_path.exists():
            jdata = json.loads(json_path.read_text(encoding="utf-8"))
            items = index_entries(jdata)
            original = dict(orig_entries)
            unknown = set(items) - set(original)
            if unknown:
                raise ValueError(f"Unknown labels in {json_path}: {sorted(unknown)}")
            tag_errors: list[str] = []
            for lbl, item in items.items():
                dst = item.get("dst", item.get("text", ""))
                if not isinstance(dst, str):
                    raise ValueError(f"Non-string translation: {json_path}:{lbl}")
                if dst:
                    try:
                        check_tags(original[lbl], dst)
                        trans_map[lbl] = dst
                    except ValueError as exc:
                        tag_errors.append(f"{json_path}:{lbl}: {exc}")
            if tag_errors:
                raise ValueError(
                    "Build blocked due to invalid tag translations:\n" + "\n".join(tag_errors)
                )

        new_entries: list[tuple[str, str]] = []
        for lbl, orig_text in orig_entries:
            total_strings += 1
            dst_text = trans_map.get(lbl)
            if dst_text:
                new_entries.append((lbl, dst_text))
                if dst_text != orig_text:
                    translated_count += 1
            else:
                new_entries.append((lbl, orig_text))

        rebuilt = build_msbt(sec_order, sections, new_entries)
        _, _, decoded = parse_msbt(rebuilt)
        if decoded != new_entries:
            raise ValueError(f"MSBT round-trip mismatch: {file_name}")
        out_files[file_name] = rebuilt

    out_dir_path = Path(output_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    out_path = out_dir_path / f"{arc_name}{ext}"

    new_sarc = pack_sarc(out_files)
    if unpack_sarc(new_sarc) != out_files:
        raise ValueError(f"SARC round-trip mismatch: {arc_name}")

    with tempfile.TemporaryDirectory(dir=out_dir_path) as temp_dir:
        staged_path = Path(temp_dir) / f"{arc_name}{ext}"
        if compressed:
            compress_zstd(new_sarc, staged_path)
            if decompress_zstd(staged_path) != new_sarc:
                raise ValueError(f"Zstd round-trip mismatch: {arc_name}")
        else:
            staged_path.write_bytes(new_sarc)
            if staged_path.read_bytes() != new_sarc:
                raise ValueError(f"SARC write verification failed: {arc_name}")
        staged_path.replace(out_path)

    return {
        "archive": arc_name,
        "files": len(out_files),
        "translated_strings": translated_count,
        "total_strings": total_strings,
        "output": str(out_path),
    }


def build_all_archives(
    romfs_msg_dir: str | Path,
    translated_dir: str | Path,
    output_dir: str | Path,
    pattern: str = "*.sarc.zs",
    archives: list[str] | None = None,
) -> list[dict[str, object]]:
    """Build specified archives or all matching archives from `romfs_msg_dir`."""
    romfs_dir = Path(romfs_msg_dir)
    if archives:
        targets = [name.removesuffix(".sarc.zs").removesuffix(".sarc") for name in archives]
    else:
        found = sorted(romfs_dir.glob(pattern))
        if not found:
            raise ValueError(f"No source archives matching {pattern!r} in {romfs_dir}")
        targets = [_archive_stem(p) for p in found]

    results = []
    for arc_name in targets:
        compressed = (romfs_dir / f"{arc_name}.sarc.zs").exists() or not (
            romfs_dir / f"{arc_name}.sarc"
        ).exists()
        results.append(
            build_single_archive(
                arc_name,
                romfs_dir,
                translated_dir,
                output_dir,
                compressed=compressed,
            )
        )
    return results
