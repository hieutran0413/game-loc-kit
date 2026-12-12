"""Offline review queue. No translation generation or automatic persona assignment."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from .config import DEFAULT_LEDGER, load_project_config
from . import translation_review as review

LEDGER = DEFAULT_LEDGER


def current_approval(
    record: dict[str, Any], src: str, dst: str, contract_hash: str
) -> bool:
    return (
        record.get("status") == "context_reviewed"
        and record.get("src_sha256") == review.digest(src)
        and record.get("dst_sha256") == review.digest(dst)
        and record.get("contract_sha256") == contract_hash
    )


def context_snapshot(root: Path, relative: str) -> str:
    """Bind context to full ordered source/destination content, not JSON whitespace."""
    _, _, sources, translations = review.pair(root, relative)
    rows = [
        (label, row["src"], translations[label].get("dst", ""))
        for label, row in sources.items()
    ]
    return review.digest(json.dumps(rows, ensure_ascii=False))


def inventory(
    root: Path,
    scope: str = "",
    suspects: tuple[str, ...] | None = None,
) -> tuple[str, dict[str, int], list[dict[str, Any]]]:
    cfg = load_project_config(root) if (root / "loc_project.json").exists() else None
    ledger_path = cfg.ledger_file() if cfg else (root / LEDGER)
    contract_path = cfg.contract_file() if cfg else (root / review.CONTRACT)
    suspect_list = suspects if suspects is not None else (cfg.suspect_phrases if cfg else review.SUSPECTS)

    ledger = review.read(ledger_path) if ledger_path.exists() else {}
    contract_hash = review.digest(contract_path.read_text(encoding="utf-8"))
    files = []
    counts = dict(strings=0, context_reviewed=0, pending=0, tag_errors=0)
    dependency_cache: dict[str, Any] = {}
    selected_files = 0

    for path in sorted((root / "translated").rglob("*.msbt.json")):
        relative = path.relative_to(root / "translated").as_posix()
        if scope and relative != scope and not relative.startswith(scope.rstrip("/") + "/"):
            continue
        _, _, sources, translations = review.pair(root, relative)
        selected_files += 1
        pending = []
        for label, entry in sources.items():
            src, dst = entry["src"], translations[label].get("dst", "")
            counts["strings"] += 1
            reasons = []
            try:
                review.check_tags(src, dst)
            except ValueError:
                reasons.append("tag_error")
                counts["tag_errors"] += 1
            record = ledger.get(relative + ":" + label, {})
            valid = current_approval(
                record, src, dst, contract_hash
            ) and review.context_dependencies_current(root, record, dependency_cache)
            if valid and not reasons:
                counts["context_reviewed"] += 1
                continue
            counts["pending"] += 1
            if src and not dst:
                reasons.append("empty_translation")
            elif src and src == dst:
                reasons.append("unchanged_from_source")
            if any(phrase.casefold() in dst.casefold() for phrase in suspect_list):
                reasons.append("suspect_phrase")
            if "\x00" in dst:
                reasons.append("nul_character")
            pending.append({"label": label, "reasons": reasons})
        if pending:
            weights = dict(
                tag_error=10000,
                nul_character=10000,
                suspect_phrase=100,
                empty_translation=100,
                unchanged_from_source=1,
            )
            score = sum(weights[reason] for x in pending for reason in x["reasons"])
            files.append({"file": relative, "pending": pending, "risk_score": score})
    if not selected_files:
        raise ValueError("No files found in requested scope")
    return contract_hash, counts, files


def make_plan(root: Path, workers: int, batch_size: int, scope: str = "") -> dict[str, Any]:
    contract_hash, counts, files = inventory(root, scope)
    loads = [0] * workers
    assignments = []
    for item in sorted(files, key=lambda x: (-x["risk_score"], -len(x["pending"]), x["file"])):
        worker = min(range(workers), key=lambda n: (loads[n], n))
        loads[worker] += len(item["pending"])
        assignments.append(dict(item, worker=worker + 1))
    batches = []
    for item in assignments:
        for start in range(0, len(item["pending"]), batch_size):
            rows = item["pending"][start : start + batch_size]
            batches.append(
                {
                    "id": f"b{len(batches) + 1:06d}",
                    "worker": item["worker"],
                    "file": item["file"],
                    "items": rows,
                }
            )
    return {
        "schema": 1,
        "kind": "translation_batch_plan",
        "contract_sha256": contract_hash,
        "scope": scope,
        "counts_at_creation": counts,
        "worker_loads": loads,
        "batches": batches,
        "rules": (
            "One worker owns each file. Work sequentially within a file. Export each batch "
            "only when ready to review it. Reasons are candidates, not confirmed errors. "
            "Identify speaker and listener from evidence; never infer solely from directory. "
            "Storage adjacency and label prefix similarity are not verified dialogue links."
        ),
    }


def load_plan(path: Path) -> dict[str, Any]:
    plan = review.read(path)
    if plan.get("schema") != 1 or plan.get("kind") != "translation_batch_plan":
        raise ValueError("Unsupported batch plan")
    return plan


def export_batch(
    root: Path,
    plan: dict[str, Any],
    batch_id: str,
    window: int,
    links: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    contract_text = review.resolve_contract_path(root).read_text(encoding="utf-8")
    if plan["contract_sha256"] != review.digest(contract_text):
        raise ValueError("Contract changed; regenerate the plan")
    batch = next((b for b in plan["batches"] if b["id"] == batch_id), None)
    if not batch:
        raise ValueError("Unknown batch ID")
    _contract_hash, _, files = inventory(root, batch["file"])
    pending = {x["label"] for f in files for x in f["pending"]}
    labels = [x["label"] for x in batch["items"] if x["label"] in pending]
    if not labels:
        raise ValueError("Batch already reviewed; select another batch")
    _, _, sources, _ = review.pair(root, batch["file"])
    labels = [label for label in labels if sources[label]["src"]]
    if not labels:
        raise ValueError("Batch contains only empty-source records; classify manually")
    pkt = review.packet(root, batch["file"], labels, window)
    pkt["batch"] = {
        "id": batch_id,
        "worker": batch["worker"],
        "reasons": {x["label"]: x["reasons"] for x in batch["items"] if x["label"] in labels},
    }
    pkt["context_files"] = {batch["file"]: context_snapshot(root, batch["file"])}
    pkt["linked_context"] = []
    if links:
        for link in links:
            if not isinstance(link.get("evidence"), str) or not link["evidence"].strip():
                raise ValueError("Context link requires evidence")
            _, _, linked_src, linked_dst = review.pair(root, link["file"])
            linked_labels = link["labels"]
            if not linked_labels or len(set(linked_labels)) != len(linked_labels):
                raise ValueError("Context link requires unique nonempty labels")
            pkt["linked_context"].append(
                {
                    "file": link["file"],
                    "evidence": link["evidence"],
                    "entries": [
                        {
                            "label": k,
                            "src": linked_src[k]["src"],
                            "dst": linked_dst[k].get("dst", ""),
                        }
                        for k in linked_labels
                    ],
                }
            )
            pkt["context_files"][link["file"]] = context_snapshot(root, link["file"])
    return pkt


def validate_packet(root: Path, pkt: dict[str, Any], approval: bool = True) -> dict[str, Any]:
    if not pkt.get("context_files") or pkt["file"] not in pkt["context_files"]:
        raise ValueError("Missing context snapshots; export again")
    for relative, expected in pkt["context_files"].items():
        if context_snapshot(root, relative) != expected:
            raise ValueError(f"Context changed; export and review again: {relative}")
    return review.validate(root, pkt, require_approval=approval)


def status(root: Path, plan: dict[str, Any]) -> dict[str, Any]:
    _, counts, files = inventory(root, plan.get("scope", ""))
    pending = {(f["file"], x["label"]) for f in files for x in f["pending"]}
    batches = []
    next_by_worker = {}
    for b in plan["batches"]:
        n = sum((b["file"], x["label"]) in pending for x in b["items"])
        batches.append(
            {"id": b["id"], "worker": b["worker"], "pending": n, "total": len(b["items"])}
        )
        if n and b["worker"] not in next_by_worker:
            next_by_worker[b["worker"]] = dict(id=b["id"], file=b["file"], pending=n)
    planned = {(b["file"], x["label"]) for b in plan["batches"] for x in b["items"]}
    contract_text = review.resolve_contract_path(root).read_text(encoding="utf-8")
    return {
        "counts": counts,
        "contract_changed": plan["contract_sha256"] != review.digest(contract_text),
        "pending_outside_plan": len(pending - planned),
        "batches": batches,
        "next_by_worker": next_by_worker,
        "note": "Ledger coverage is recorded review evidence, not independent semantic acceptance.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=review.ROOT)
    commands = parser.add_subparsers(dest="command", required=True)

    plan_cmd = commands.add_parser("plan")
    plan_cmd.add_argument("--workers", type=int, default=4)
    plan_cmd.add_argument("--batch-size", type=int, default=20)
    plan_cmd.add_argument("--scope", default="")
    plan_cmd.add_argument("--out", type=Path, required=True)

    export_cmd = commands.add_parser("export")
    export_cmd.add_argument("--plan", type=Path, required=True)
    export_cmd.add_argument("--batch", required=True)
    export_cmd.add_argument("--window", type=int, choices=range(1, 11), default=3)
    export_cmd.add_argument("--links", type=Path, help="JSON list of {file, labels, evidence}")
    export_cmd.add_argument("--out", type=Path, required=True)

    report_cmd = commands.add_parser("status")
    report_cmd.add_argument("--plan", type=Path, required=True)
    report_cmd.add_argument("--out", type=Path, required=True)

    for name in ("validate", "apply"):
        cmd = commands.add_parser(name)
        cmd.add_argument("packet", type=Path)

    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.command == "plan":
        if args.workers < 1 or args.batch_size < 1:
            raise ValueError("workers and batch-size must be positive")
        result = make_plan(root, args.workers, args.batch_size, args.scope)
    elif args.command == "export":
        result = export_batch(
            root,
            load_plan(args.plan),
            args.batch,
            args.window,
            review.read(args.links) if args.links else None,
        )
    elif args.command == "status":
        result = status(root, load_plan(args.plan))
    else:
        pkt = review.read(args.packet)
        validate_packet(root, pkt)
        if args.command == "apply":
            review.apply_draft(root, pkt)
        print(f'{args.command}: {len(pkt["entries"])} context-bound labels passed')
        return 0

    if args.out.exists():
        raise ValueError("Output exists; choose a new path to preserve prior run evidence")
    review.write(args.out, result)
    print(
        json.dumps(
            {
                "output": str(args.out),
                "counts": result.get("counts", result.get("counts_at_creation")),
                "batches": len(result.get("batches", [])),
                "next_by_worker": result.get("next_by_worker"),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, OSError, TypeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
