"""CSV exchange for AI editing; merge stages validated review packets by default."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Iterator

from .integrity import extract_pua_glyphs
from . import translation_batches as batches
from . import translation_review as review

FIELDS = [
    "file",
    "label",
    "source_archive",
    "source",
    "current",
    "neighbors",
    "proposal",
    "status",
    "reviewer",
    "speaker",
    "listener",
    "situation",
    "context_evidence",
    "notes",
]
EDITABLE = [
    "proposal",
    "reviewer",
    "speaker",
    "listener",
    "situation",
    "context_evidence",
    "notes",
]

glyphs = extract_pua_glyphs


def csv_rows(path: Path) -> Iterator[dict[str, str]]:
    csv.field_size_limit(16 * 1024 * 1024)
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != FIELDS:
            raise ValueError(f"CSV headers must match exactly: {path}")
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"Malformed CSV row at {path}:{reader.line_num}")
            yield row


def write_csv_atomic(path: Path, rows: list[dict[str, str]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8-sig",
        newline="",
        dir=path.parent,
        delete=False,
    ) as handle:
        temp_path = Path(handle.name)
        try:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)


def open_writer(path: Path):
    handle = Path(path).open("x", encoding="utf-8-sig", newline="")
    writer = csv.DictWriter(handle, fieldnames=FIELDS)
    writer.writeheader()
    return handle, writer


def neighbors(
    sources: dict[str, dict[str, Any]],
    translations: dict[str, dict[str, Any]],
    ordered: list[str],
    position: int,
    window: int,
) -> list[dict[str, str]]:
    return [
        {
            "label": key,
            "src": sources[key]["src"],
            "dst": translations[key].get("dst", ""),
        }
        for key in ordered[max(0, position - window) : position + window + 1]
        if key != ordered[position]
    ]


def export(
    root: Path, out: Path, scope: str = "", window: int = 1
) -> dict[str, object]:
    if out.exists():
        raise ValueError("Output directory exists; choose a new snapshot directory")
    paths = sorted((root / "translated").rglob("*.msbt.json"))
    paths = [
        p
        for p in paths
        if not scope
        or p.relative_to(root / "translated").as_posix() == scope
        or p.relative_to(root / "translated").as_posix().startswith(scope.rstrip("/") + "/")
    ]
    if not paths:
        raise ValueError("No files in scope")
    out.mkdir(parents=True)
    contract = review.resolve_contract_path(root).read_text(encoding="utf-8")
    manifest: dict[str, Any] = {
        "schema": 1,
        "kind": "translation_csv",
        "window": window,
        "contract_sha256": review.digest(contract),
        "files": {},
        "rows": 0,
    }
    handle, writer = open_writer(out / "all.csv")
    try:
        for path in paths:
            relative = path.relative_to(root / "translated").as_posix()
            source, _, sources, translations = review.pair(root, relative)
            manifest["files"][relative] = batches.context_snapshot(root, relative)
            ordered = list(sources)
            for position, label in enumerate(ordered):
                writer.writerow(
                    {
                        "file": relative,
                        "label": label,
                        "source_archive": str(source.get("archive") or ""),
                        "source": sources[label]["src"],
                        "current": translations[label].get("dst", ""),
                        "neighbors": json.dumps(
                            neighbors(sources, translations, ordered, position, window),
                            ensure_ascii=False,
                        ),
                        "proposal": "",
                        "status": "draft",
                        "reviewer": "",
                        "speaker": "",
                        "listener": "",
                        "situation": "",
                        "context_evidence": "",
                        "notes": "",
                    }
                )
                manifest["rows"] += 1
    finally:
        handle.close()
    review.write(out / "manifest.json", manifest)
    (out / "STYLE_CONTRACT.md").write_text(contract, encoding="utf-8")
    return {"output": str(out), "rows": manifest["rows"], "files": len(paths)}


def split(path: Path, out: Path, size: int) -> dict[str, int]:
    if out.exists():
        raise ValueError("Split output already exists")
    out.mkdir(parents=True)
    count = 0
    handle = None
    try:
        for row in csv_rows(path):
            if count % size == 0:
                if handle:
                    handle.close()
                handle, writer = open_writer(out / f"part-{count // size + 1:05d}.csv")
            writer.writerow(row)
            count += 1
    finally:
        if handle:
            handle.close()
    return {"rows": count, "parts": (count + size - 1) // size}


def merge(
    root: Path,
    manifest_path: Path,
    csv_paths: list[Path],
    out: Path,
    apply: bool = False,
) -> dict[str, object]:
    manifest = review.read(manifest_path)
    if manifest.get("schema") != 1 or manifest.get("kind") != "translation_csv":
        raise ValueError("Unsupported CSV manifest")
    contract_text = review.resolve_contract_path(root).read_text(encoding="utf-8")
    if manifest["contract_sha256"] != review.digest(contract_text):
        raise ValueError("Style contract changed; export and review again")
    if out.exists():
        raise ValueError("Packet output exists; choose a new directory")

    selected: dict[str, list[dict[str, str]]] = {}
    seen: set[tuple[str, str]] = set()
    skipped = 0
    for path in csv_paths:
        for row in csv_rows(path):
            key = (row["file"], row["label"])
            if key in seen:
                raise ValueError(f"Duplicate file/label: {key}")
            seen.add(key)
            if row["file"] not in manifest["files"]:
                raise ValueError(f'Unknown file: {row["file"]}')
            if row["status"] not in ("draft", "pending", "approved"):
                raise ValueError(f'Unknown status for {key}: {row["status"]}')
            if row["status"] == "approved":
                selected.setdefault(row["file"], []).append(row)
            else:
                skipped += 1
    if not selected:
        raise ValueError("No approved rows; fill proposal and review fields first")

    drafts = []
    for relative, rows in sorted(selected.items()):
        if batches.context_snapshot(root, relative) != manifest["files"][relative]:
            raise ValueError(f"Stale source/translation/context: {relative}; export again")
        pkt = review.packet(root, relative, [r["label"] for r in rows], manifest["window"])
        pkt["context_files"] = {relative: manifest["files"][relative]}
        for item, row in zip(pkt["entries"], rows):
            if (
                row["source"] != item["src"]
                or row["current"] != item["before"]
                or row["source_archive"] != str(pkt.get("source_archive_metadata") or "")
                or json.loads(row["neighbors"]) != item["neighbors"]
            ):
                raise ValueError(f'Immutable CSV columns changed: {relative}:{item["label"]}')
            if "\x00" in row["proposal"]:
                raise ValueError(f'NUL in proposal: {relative}:{item["label"]}')
            if glyphs(row["source"]) != glyphs(row["proposal"]):
                raise ValueError(f'Ordered PUA glyphs differ: {relative}:{item["label"]}')
            item.update({k: row[k] for k in EDITABLE}, approved=True)
        review.validate(root, pkt, require_approval=True)
        drafts.append(pkt)

    out.mkdir(parents=True)
    for pkt in drafts:
        review.write(out / pkt["file"], pkt)
    result: dict[str, object] = {
        "approved_rows": sum(len(d["entries"]) for d in drafts),
        "changed_rows": sum(e["before"] != e["proposal"] for d in drafts for e in d["entries"]),
        "skipped_rows": skipped,
        "packets": len(drafts),
        "applied": False,
    }
    review.write(out / "result.json", result)

    if apply:
        for pkt in drafts:
            review.apply_draft(root, pkt)
        result["applied"] = True
        review.write(out / "result.json", result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=review.ROOT)
    sub = parser.add_subparsers(dest="command", required=True)

    exp = sub.add_parser("export")
    exp.add_argument("--out", type=Path, required=True)
    exp.add_argument("--scope", default="")
    exp.add_argument("--window", type=int, choices=range(0, 11), default=1)

    spl = sub.add_parser("split")
    spl.add_argument("csv", type=Path)
    spl.add_argument("--out", type=Path, required=True)
    spl.add_argument("--size", type=int, default=100)

    imp = sub.add_parser("merge")
    imp.add_argument("--manifest", type=Path, required=True)
    imp.add_argument("--csv", type=Path, action="append", required=True)
    imp.add_argument("--out", type=Path, required=True)
    imp.add_argument("--apply", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "export":
        result = export(args.root.resolve(), args.out, args.scope, args.window)
    elif args.command == "split":
        if args.size < 1:
            raise ValueError("Split size must be positive")
        result = split(args.csv, args.out, args.size)
    else:
        result = merge(args.root.resolve(), args.manifest, args.csv, args.out, args.apply)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, OSError, TypeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
