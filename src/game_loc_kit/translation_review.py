"""Context packets, reviewed exact-label edits, and content-bound coverage. No network."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from .config import DEFAULT_CONTRACT, DEFAULT_LEDGER, load_project_config
from .integrity import (
    DEFAULT_SUSPECT_PHRASES,
    TAG_PATTERN,
    check_tags,
    digest,
    extract_pua_glyphs,
    index_entries,
    read_json,
    write_json_atomic,
)

ROOT = Path.cwd()
CONTRACT = DEFAULT_CONTRACT
LEDGER = DEFAULT_LEDGER
TAG = TAG_PATTERN
SUSPECTS = DEFAULT_SUSPECT_PHRASES

read = read_json
write = write_json_atomic
index = index_entries
glyphs = extract_pua_glyphs


def resolve_contract_path(root: Path, contract_rel: Path | None = None) -> Path:
    if contract_rel is not None:
        return contract_rel if contract_rel.is_absolute() else (root / contract_rel)
    cfg_file = root / "loc_project.json"
    if cfg_file.exists():
        return load_project_config(root).contract_file()
    return root / CONTRACT


def resolve_ledger_path(root: Path, ledger_rel: Path | None = None) -> Path:
    if ledger_rel is not None:
        return ledger_rel if ledger_rel.is_absolute() else (root / ledger_rel)
    cfg_file = root / "loc_project.json"
    if cfg_file.exists():
        return load_project_config(root).ledger_file()
    return root / LEDGER


def translated_path(root: Path, relative: str) -> Path:
    base = (root / "translated").resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base) or not path.name.endswith(".msbt.json"):
        raise ValueError(f"Invalid translation path: {relative}")
    return path


def pair(
    root: Path, relative: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    target = translated_path(root, relative)
    raw = root / "raw" / relative
    source, current = read(raw), read(target)
    sources, translations = index(source), index(current)
    if set(sources) != set(translations):
        raise ValueError(f"Source/translation labels differ: {relative}")
    return source, current, sources, translations


def context_dependencies_current(
    root: Path, record: dict[str, Any], cache: dict[str, Any] | None = None
) -> bool:
    """Expire batch reviews if any recorded neighbor/linked dependency changes."""
    cache = {} if cache is None else cache
    for dependency in record.get("context_dependencies", []):
        relative = dependency["file"]
        if relative not in cache:
            _, _, sources, translations = pair(root, relative)
            cache[relative] = (sources, translations)
        sources, translations = cache[relative]
        label = dependency["label"]
        if label not in sources or label not in translations:
            return False
        if (
            dependency["src_sha256"] != digest(sources[label]["src"])
            or dependency["dst_sha256"] != digest(translations[label].get("dst", ""))
        ):
            return False
    return True


def packet(
    root: Path,
    relative: str,
    labels: list[str],
    window: int,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    source, _current, sources, translations = pair(root, relative)
    ordered = list(sources)
    unknown = set(labels) - sources.keys()
    if unknown:
        raise ValueError(f"Unknown labels: {sorted(unknown)}")
    items = []
    for label in labels:
        position = ordered.index(label)
        src = sources[label]["src"]
        if not src:
            raise ValueError(f"Missing source: {label}")
        items.append(
            {
                "label": label,
                "src": src,
                "before": translations[label].get("dst", ""),
                "proposal": "",
                "reviewer": "",
                "speaker": "",
                "listener": "",
                "situation": "",
                "context_evidence": "",
                "notes": "",
                "approved": False,
                "neighbors": [
                    {
                        "label": other,
                        "src": sources[other]["src"],
                        "dst": translations[other].get("dst", ""),
                    }
                    for other in ordered[max(0, position - window) : position + window + 1]
                    if other != label
                ],
            }
        )
    contract = resolve_contract_path(root, contract_path).read_text(encoding="utf-8")
    return {
        "schema": 1,
        "file": relative,
        "source_archive_metadata": source.get("archive"),
        "contract_sha256": digest(contract),
        "contract": contract,
        "instructions": (
            "Translate by meaning and persona. Preserve exact ordered tags. "
            "Neighbors are storage adjacency, NOT proven dialogue flow. Identify speaker/listener "
            "and cite context evidence before approval. Idiom examples are not fixed replacements. "
            "Source metadata may differ from target region: verify against target binary before release."
        ),
        "entries": items,
    }


def validate(
    root: Path,
    draft: dict[str, Any],
    require_approval: bool = False,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    if draft.get("schema") != 1:
        raise ValueError("Unsupported packet schema")
    contract_text = resolve_contract_path(root, contract_path).read_text(encoding="utf-8")
    if draft["contract_sha256"] != digest(contract_text):
        raise ValueError("Style contract changed; prepare/review again")
    _, current, sources, translations = pair(root, draft["file"])
    for relative, expected in draft.get("context_files", {}).items():
        _, _, context_src, context_dst = pair(root, relative)
        rows = [
            (label, row["src"], context_dst[label].get("dst", ""))
            for label, row in context_src.items()
        ]
        if digest(json.dumps(rows, ensure_ascii=False)) != expected:
            raise ValueError(f"Context changed; export and review again: {relative}")
    seen: set[str] = set()
    if not draft["entries"]:
        raise ValueError("Empty draft")
    for item in draft["entries"]:
        label = item["label"]
        if label in seen or label not in sources:
            raise ValueError(f"Duplicate/unknown draft label: {label}")
        seen.add(label)
        if (
            item["src"] != sources[label]["src"]
            or item["before"] != translations[label].get("dst", "")
        ):
            raise ValueError(f"Stale source or translation: {label}")
        if not isinstance(item["proposal"], str) or not item["proposal"].strip():
            raise ValueError(f"Empty proposal: {label}")
        try:
            check_tags(item["src"], item["proposal"])
        except ValueError as error:
            raise ValueError(f"{label}: {error}") from error
        if require_approval:
            required = ("reviewer", "speaker", "listener", "situation", "context_evidence")
            if item.get("approved") is not True or any(
                not isinstance(item.get(key), str) or not item[key].strip()
                for key in required
            ):
                raise ValueError(f"Missing approval/context evidence: {label}")
    return current


def apply_draft(
    root: Path,
    draft: dict[str, Any],
    ledger_path: Path | None = None,
    contract_path: Path | None = None,
) -> int:
    current = validate(root, draft, require_approval=True, contract_path=contract_path)
    target_ledger = resolve_ledger_path(root, ledger_path)
    ledger = read(target_ledger) if target_ledger.exists() else {}
    _, _, sources, _ = pair(root, draft["file"])
    translations = index(current)
    for item in draft["entries"]:
        translations[item["label"]]["dst"] = item["proposal"]
    for item in draft["entries"]:
        key = draft["file"] + ":" + item["label"]
        ledger[key] = {
            field: item[field]
            for field in ("reviewer", "speaker", "listener", "situation", "context_evidence", "notes")
        }
        ledger[key].update(
            src_sha256=digest(item["src"]),
            dst_sha256=digest(item["proposal"]),
            contract_sha256=draft["contract_sha256"],
            status="context_reviewed",
        )
        if draft.get("context_files"):
            dependencies = {(draft["file"], n["label"]) for n in item["neighbors"]}
            for link in draft.get("linked_context", []):
                dependencies.update((link["file"], n["label"]) for n in link["entries"])
            records = []
            for relative, label in sorted(dependencies):
                if relative == draft["file"]:
                    dep_src, dep_dst = (
                        sources[label]["src"],
                        translations[label].get("dst", ""),
                    )
                else:
                    _, _, dep_sources, dep_translations = pair(root, relative)
                    dep_src, dep_dst = (
                        dep_sources[label]["src"],
                        dep_translations[label].get("dst", ""),
                    )
                records.append(
                    {
                        "file": relative,
                        "label": label,
                        "src_sha256": digest(dep_src),
                        "dst_sha256": digest(dep_dst),
                    }
                )
            ledger[key]["context_dependencies"] = records

    # Translation first: a failed ledger write cannot create false coverage.
    write(translated_path(root, draft["file"]), current)
    write(target_ledger, ledger)
    return len(draft["entries"])


def coverage_or_scan(
    root: Path,
    scan_mode: bool = False,
    ledger_path: Path | None = None,
    contract_path: Path | None = None,
    suspects: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    target_ledger = resolve_ledger_path(root, ledger_path)
    ledger = read(target_ledger) if target_ledger.exists() else {}
    contract_hash = digest(
        resolve_contract_path(root, contract_path).read_text(encoding="utf-8")
    )
    suspect_list = suspects if suspects is not None else SUSPECTS
    counts = {"files": 0, "strings": 0, "context_reviewed": 0, "not_currently_reviewed": 0}
    candidates = []
    dependency_cache: dict[str, Any] = {}

    for path in sorted((root / "translated").rglob("*.msbt.json")):
        relative = path.relative_to(root / "translated").as_posix()
        _, _, sources, translations = pair(root, relative)
        counts["files"] += 1
        for label, entry in translations.items():
            counts["strings"] += 1
            src, dst = sources[label]["src"], entry.get("dst", "")
            record = ledger.get(relative + ":" + label, {})
            valid = (
                record.get("status") == "context_reviewed"
                and record.get("src_sha256") == digest(src)
                and record.get("dst_sha256") == digest(dst)
                and record.get("contract_sha256") == contract_hash
                and context_dependencies_current(root, record, dependency_cache)
            )
            counts["context_reviewed" if valid else "not_currently_reviewed"] += 1
            if scan_mode:
                hits = [phrase for phrase in suspect_list if phrase.casefold() in dst.casefold()]
                if hits:
                    candidates.append(
                        {
                            "file": relative,
                            "label": label,
                            "src": src,
                            "dst": dst,
                            "suspects": hits,
                            "status": "needs_context_review",
                        }
                    )
    return {"counts": counts, "candidates": candidates} if scan_mode else counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    sub = parser.add_subparsers(dest="command", required=True)

    prepare_cmd = sub.add_parser("prepare", help="Export source, neighbors, contract and review fields")
    prepare_cmd.add_argument("--file", required=True, help="Path relative to translated/")
    prepare_cmd.add_argument("--label", action="append", required=True)
    prepare_cmd.add_argument("--window", type=int, default=2, choices=range(0, 11))
    prepare_cmd.add_argument("--out", type=Path, required=True)

    for name in ("validate", "apply"):
        cmd = sub.add_parser(name)
        cmd.add_argument("draft", type=Path)

    coverage_cmd = sub.add_parser("coverage", help="Count current content-bound context approvals")
    coverage_cmd.add_argument("--out", type=Path, required=True)

    scan_cmd = sub.add_parser("scan", help="Mine suspects only; never classify as confirmed errors")
    scan_cmd.add_argument("--out", type=Path, required=True)

    args = parser.parse_args(argv)
    root = args.root.resolve()
    cfg = load_project_config(root)

    if args.command == "prepare":
        if args.out.exists():
            raise ValueError("Output exists; choose a new packet path")
        write(
            args.out,
            packet(root, args.file, args.label, args.window, contract_path=cfg.contract_file()),
        )
    elif args.command in ("validate", "apply"):
        draft = read(args.draft)
        if args.command == "validate":
            validate(root, draft, require_approval=False, contract_path=cfg.contract_file())
        else:
            apply_draft(
                root,
                draft,
                ledger_path=cfg.ledger_file(),
                contract_path=cfg.contract_file(),
            )
        print(f"{args.command}: {len(draft['entries'])} exact labels passed")
    else:
        payload = coverage_or_scan(
            root,
            scan_mode=(args.command == "scan"),
            ledger_path=cfg.ledger_file(),
            contract_path=cfg.contract_file(),
            suspects=cfg.suspect_phrases,
        )
        write(args.out, payload)
        summary = payload["counts"] if args.command == "scan" else payload
        print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, OSError, TypeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
