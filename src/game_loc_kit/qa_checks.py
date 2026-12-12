"""Automated quality gate & two-round (n+1 / n+2) determinism checker."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from .config import PersonaRules, load_project_config
from .integrity import (
    TAG_PATTERN,
    check_tags,
    read_json,
    validate_control_free_unicode,
    write_json_atomic,
)

DEFAULT_COMMON_ENGLISH: frozenset[str] = frozenset(
    {
        "the", "be", "to", "of", "and", "a", "in", "that", "have", "it", "for",
        "not", "on", "with", "he", "as", "you", "do", "at", "this", "but", "his",
        "by", "from", "they", "we", "say", "her", "she", "or", "an", "will", "my",
        "one", "all", "would", "there", "their", "what", "so", "up", "out", "if",
        "about", "who", "get", "which", "go", "when", "make", "can", "like",
        "time", "just", "him", "know", "take", "people", "into", "year", "your",
        "good", "some", "could", "them", "see", "other", "than", "then", "now", "look",
        "only", "come", "its", "over", "think", "also", "back", "after", "use", "two",
        "how", "our", "work", "first", "well", "way", "even", "new", "want", "because",
        "any", "these", "give", "day", "most", "us",
    }
)

BRACKET_ARTIFACT_RE = re.compile(r"\[[0-9]+\]")


def load_qa_patterns(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {"idiom_calques": {}, "english_slang": [], "common_english": []}
    return read_json(path)


def run_qa_audit(
    translated_dir: str | Path,
    raw_dir: str | Path | None = None,
    qa_patterns: dict[str, Any] | None = None,
    persona_rules: PersonaRules | None = None,
    english_word_min: int = 4,
    english_ratio_min: float = 0.35,
    check_same_as_source: bool = False,
) -> dict[str, Any]:
    """Run technical, bilingual-leak, calque, and persona-rule checks across `translated/`."""
    trans_root = Path(translated_dir).resolve()
    raw_root = Path(raw_dir).resolve() if raw_dir else None
    if not trans_root.is_dir():
        raise FileNotFoundError(f"Translated directory not found: {trans_root}")

    patterns = qa_patterns or {}
    idiom_regexes = {
        name: re.compile(expr, re.IGNORECASE)
        for name, expr in patterns.get("idiom_calques", {}).items()
    }
    slang_words = patterns.get("english_slang", [])
    slang_regex = re.compile("|".join(slang_words), re.IGNORECASE) if slang_words else None
    common_english = frozenset(patterns.get("common_english", [])) or DEFAULT_COMMON_ENGLISH
    style_checks = persona_rules.style_checks if persona_rules else []

    files = sorted(trans_root.rglob("*.msbt.json"))
    findings: dict[str, list[dict[str, Any]]] = {
        "technical_errors": [],
        "placeholder_leaks": [],
        "bracket_artifacts": [],
        "untranslated_english": [],
        "slang_leaks": [],
        "idiom_calques": [],
        "persona_violations": [],
        "unchanged_from_source": [],
    }
    total_entries = 0

    for fpath in files:
        rel = fpath.relative_to(trans_root).as_posix()
        data = read_json(fpath)
        raw_sources: dict[str, str] = {}
        if raw_root is not None:
            raw_file = raw_root / rel
            if raw_file.exists():
                raw_data = read_json(raw_file)
                raw_sources = {
                    e["label"]: e.get("src", "") for e in raw_data.get("entries", [])
                }

        for entry in data.get("entries", []):
            total_entries += 1
            label = entry.get("label", "")
            dst = entry.get("dst", "")
            src = raw_sources.get(label, entry.get("src", ""))

            if not isinstance(dst, str):
                findings["technical_errors"].append(
                    {"file": rel, "label": label, "error": "Non-string dst"}
                )
                continue

            if "[[KEEP_" in dst:
                findings["placeholder_leaks"].append({"file": rel, "label": label, "dst": dst})

            if not dst:
                continue

            try:
                validate_control_free_unicode(dst)
                if src:
                    check_tags(src, dst)
            except ValueError as exc:
                findings["technical_errors"].append(
                    {"file": rel, "label": label, "error": str(exc)}
                )

            visible = TAG_PATTERN.sub(" ", dst)

            if BRACKET_ARTIFACT_RE.search(visible):
                findings["bracket_artifacts"].append(
                    {"file": rel, "label": label, "dst": dst}
                )

            if check_same_as_source and src and dst == src and re.search(r"[a-zA-Z]{2,}", TAG_PATTERN.sub("", src)):
                findings["unchanged_from_source"].append(
                    {"file": rel, "label": label, "src": src}
                )

            alpha_words = re.sub(r"[^a-zA-Z\s]", " ", visible.lower()).split()
            if alpha_words:
                eng_hits = sum(1 for w in alpha_words if w in common_english)
                if (
                    len(alpha_words) >= english_word_min
                    and eng_hits >= 3
                    and (eng_hits / len(alpha_words)) > english_ratio_min
                ):
                    findings["untranslated_english"].append(
                        {
                            "file": rel,
                            "label": label,
                            "eng_words": eng_hits,
                            "total_words": len(alpha_words),
                            "dst": dst[:160],
                        }
                    )

            if slang_regex is not None:
                hits = slang_regex.findall(visible)
                if hits:
                    findings["slang_leaks"].append(
                        {"file": rel, "label": label, "hits": hits, "dst": dst[:160]}
                    )

            for calque_name, c_regex in idiom_regexes.items():
                if c_regex.search(visible):
                    findings["idiom_calques"].append(
                        {
                            "file": rel,
                            "label": label,
                            "pattern": calque_name,
                            "dst": dst[:160],
                        }
                    )

            for rule in style_checks:
                prefix = rule.get("prefix", "")
                if prefix and not rel.startswith(prefix):
                    continue
                pattern = rule.get("forbidden_regex", "")
                if pattern and re.search(pattern, visible, re.IGNORECASE):
                    findings["persona_violations"].append(
                        {
                            "file": rel,
                            "label": label,
                            "rule": rule.get("message", prefix),
                            "dst": dst[:160],
                        }
                    )

    blocking_keys = ("technical_errors", "placeholder_leaks")
    blocking_total = sum(len(findings[k]) for k in blocking_keys)
    summary = {k: len(v) for k, v in findings.items()}
    return {
        "files_scanned": len(files),
        "entries_scanned": total_entries,
        "blocking_errors": blocking_total,
        "summary": summary,
        "findings": findings,
    }


def run_two_round_qa(
    translated_dir: str | Path,
    raw_dir: str | Path | None = None,
    qa_patterns: dict[str, Any] | None = None,
    persona_rules: PersonaRules | None = None,
    out_dir: str | Path | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Run two consecutive QA audits (`n+1`, `n+2`) and verify `delta_zero == True`."""
    round1 = run_qa_audit(
        translated_dir, raw_dir=raw_dir, qa_patterns=qa_patterns, persona_rules=persona_rules, **kwargs
    )
    round2 = run_qa_audit(
        translated_dir, raw_dir=raw_dir, qa_patterns=qa_patterns, persona_rules=persona_rules, **kwargs
    )
    delta_zero = round1["summary"] == round2["summary"] and round1["findings"] == round2["findings"]
    result = {
        "delta_zero": delta_zero,
        "blocking_errors": round2["blocking_errors"],
        "summary": round2["summary"],
        "round_n1": round1,
        "round_n2": round2,
    }
    if out_dir is not None:
        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        write_json_atomic(out_path / "qa-round-n1.json", round1)
        write_json_atomic(out_path / "qa-round-n2.json", round2)
    return result


def run_qa_from_project(root: Path, out_dir: Path | None = None, two_round: bool = True) -> dict[str, Any]:
    cfg = load_project_config(root)
    translated_dir = root / "translated"
    raw_dir = (root / "raw") if (root / "raw").exists() else None
    patterns = load_qa_patterns(cfg.qa_patterns_path)
    if two_round:
        return run_two_round_qa(
            translated_dir,
            raw_dir=raw_dir,
            qa_patterns=patterns,
            persona_rules=cfg.persona_rules,
            out_dir=out_dir,
        )
    return run_qa_audit(
        translated_dir,
        raw_dir=raw_dir,
        qa_patterns=patterns,
        persona_rules=cfg.persona_rules,
    )
