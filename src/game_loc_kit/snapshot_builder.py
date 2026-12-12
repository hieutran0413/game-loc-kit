"""Materialize an isolated translated/ snapshot tree from CSV checkpoint + override ledgers."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
from typing import Any

from .editorial_overrides import apply_overrides
from .integrity import check_tags, file_digest, index_entries, write_json_atomic
from .translation_csv import csv_rows


def materialize_snapshot(
    base_translated_dir: str | Path,
    csv_path: str | Path,
    out_dir: str | Path,
    ledger_paths: list[str | Path] | None = None,
    allowed_statuses: tuple[str, ...] = ("draft", "approved"),
) -> dict[str, Any]:
    """Copy `base_translated_dir` + apply immutable CSV snapshot + override ledgers cleanly."""
    base_dir = Path(base_translated_dir).resolve()
    csv_src = Path(csv_path).resolve()
    out = Path(out_dir).resolve()
    if not base_dir.is_dir():
        raise FileNotFoundError(f"Baseline translated directory not found: {base_dir}")
    if not csv_src.is_file():
        raise FileNotFoundError(f"CSV checkpoint not found: {csv_src}")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"Snapshot destination must be empty or non-existent: {out}")

    out.mkdir(parents=True, exist_ok=True)
    snap_csv = out / "checkpoint.csv"
    shutil.copy2(csv_src, snap_csv)

    applied_ledgers: list[dict[str, Any]] = []
    for raw_ledger in ledger_paths or []:
        lpath = Path(raw_ledger).resolve()
        changed = apply_overrides(snap_csv, lpath, write=True)
        applied_ledgers.append(
            {
                "ledger": str(lpath),
                "sha256": file_digest(lpath),
                "changed_rows": len(changed),
            }
        )

    snap_translated = out / "translated"
    shutil.copytree(base_dir, snap_translated)

    by_file: dict[str, list[dict[str, str]]] = {}
    counts = {
        "rows_total": 0,
        "rows_eligible": 0,
        "rows_applied": 0,
        "rows_unchanged": 0,
        "rows_skipped_status": 0,
        "rows_skipped_empty_src": 0,
        "rows_skipped_empty_proposal": 0,
    }
    errors: list[str] = []

    for row in csv_rows(snap_csv):
        counts["rows_total"] += 1
        if not row["source"].strip():
            counts["rows_skipped_empty_src"] += 1
            continue
        if row["status"] not in allowed_statuses:
            counts["rows_skipped_status"] += 1
            continue
        if not row["proposal"].strip():
            counts["rows_skipped_empty_proposal"] += 1
            continue
        counts["rows_eligible"] += 1
        by_file.setdefault(row["file"], []).append(row)

    for rel_file, rows in sorted(by_file.items()):
        target_json = (snap_translated / rel_file).resolve()
        if not target_json.is_relative_to(snap_translated) or not target_json.exists():
            errors.append(f"Missing target JSON in baseline translated/: {rel_file}")
            continue
        jdata = json.loads(target_json.read_text(encoding="utf-8"))
        entries_map = index_entries(jdata)
        dirty = False
        for row in rows:
            lbl = row["label"]
            if lbl not in entries_map:
                errors.append(f"Missing label in {rel_file}: {lbl}")
                continue
            try:
                check_tags(row["source"], row["proposal"])
            except ValueError as exc:
                errors.append(f"{rel_file}:{lbl}: {exc}")
                continue
            if entries_map[lbl].get("dst", "") != row["proposal"]:
                entries_map[lbl]["dst"] = row["proposal"]
                counts["rows_applied"] += 1
                dirty = True
            else:
                counts["rows_unchanged"] += 1
        if dirty:
            write_json_atomic(target_json, jdata)

    if errors:
        raise ValueError(
            f"Snapshot blocked with {len(errors)} validation errors: " + "; ".join(errors[:5])
        )

    report = {
        "base_translated_dir": str(base_dir),
        "source_csv": str(csv_src),
        "source_csv_sha256": file_digest(csv_src),
        "snapshot_csv": str(snap_csv),
        "snapshot_csv_sha256": file_digest(snap_csv),
        "snapshot_translated_dir": str(snap_translated),
        "ledgers": applied_ledgers,
        "counts": counts,
    }
    write_json_atomic(out / "snapshot-report.json", report)
    return report
