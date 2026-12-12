"""Apply exact-label corrections from a JSON editorial ledger to a CSV atomically."""

from __future__ import annotations

import argparse
import fcntl
import json
from pathlib import Path
from typing import Any

from .integrity import check_tags
from .translation_csv import csv_rows, write_csv_atomic

EDITORIAL_MARKER = "Gateway v3 editorial: "


def replacement_text(record: dict[str, Any]) -> str:
    """Resolve replacement text across `new_proposal`, `proposal`, and `current` ledger schemas."""
    for key in ("new_proposal", "proposal", "current"):
        value = record.get(key)
        if isinstance(value, str) and value:
            return value
    raise ValueError("Ledger entry has no usable replacement")


def load_ledger(path: Path) -> dict[str, dict[str, Any]]:
    records = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(records, dict):
        raise ValueError("Ledger must be an object keyed by file:label")
    result: dict[str, dict[str, Any]] = {}
    for key, record in records.items():
        if not isinstance(record, dict):
            raise ValueError(f"Invalid ledger entry: {key}")
        file_rel, label = record.get("file"), record.get("label")
        if (
            not isinstance(file_rel, str)
            or not isinstance(label, str)
            or key != f"{file_rel}:{label}"
        ):
            raise ValueError(f"Ledger key does not match file/label: {key}")
        result[key] = record
    return result


def apply_overrides(csv_path: Path, ledger_path: Path, write: bool) -> list[str]:
    ledger = load_ledger(ledger_path)
    seen: set[str] = set()
    changes: list[str] = []
    rows = []
    for row in csv_rows(csv_path):
        key = f'{row["file"]}:{row["label"]}'
        record = ledger.get(key)
        if record is None:
            rows.append(row)
            continue
        seen.add(key)
        expected_source = record.get("source")
        if expected_source is not None and expected_source != row["source"]:
            raise ValueError(f"Source changed for {key}")
        proposal = replacement_text(record)
        check_tags(row["source"], proposal)
        if row["proposal"] != proposal:
            changes.append(key)
            row["proposal"] = proposal
            row["status"] = "draft"
            reason = record.get("reason", "Editorial ledger correction")
            row["notes"] = EDITORIAL_MARKER + str(reason)
        rows.append(row)

    missing = sorted(set(ledger) - seen)
    if missing:
        raise ValueError(f"Ledger labels not found in CSV: {missing[:5]}")
    if write:
        write_csv_atomic(csv_path, rows)
    return changes


def apply_locked(csv_path: Path, ledger_path: Path, write: bool) -> list[str]:
    csv_resolved, ledger_resolved = Path(csv_path).resolve(), Path(ledger_path).resolve()
    lock_path = csv_resolved.with_name(csv_resolved.name + ".lock")
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("CSV is in use by another process") from None
        return apply_overrides(csv_resolved, ledger_resolved, write)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    changes = apply_locked(args.csv, args.ledger, args.apply)
    action = "Applied" if args.apply else "Would apply"
    print(f"{action} {len(changes)} editorial corrections.")
    for key in changes:
        print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
