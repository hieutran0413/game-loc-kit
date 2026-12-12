"""Scaffold a reusable game localization workspace from `game-loc-kit` templates."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any

from .integrity import write_json_atomic

KIT_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = KIT_ROOT / "templates"


def _copy_or_render(src: Path, dst: Path, replacements: dict[str, str], overwrite: bool) -> None:
    if dst.exists() and not overwrite:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.exists():
        text = src.read_text(encoding="utf-8")
        for key, value in replacements.items():
            text = text.replace(key, value)
        dst.write_text(text, encoding="utf-8")
    else:
        raise FileNotFoundError(f"Template not found: {src}")


def init_project(
    target_dir: str | Path,
    project_name: str,
    title_id: str = "",
    game_version: str = "",
    region: str = "USen",
    force: bool = False,
) -> dict[str, Any]:
    """Create standard folder layout, `loc_project.json`, templates, and docs."""
    root = Path(target_dir).resolve()
    for rel_dir in (
        "raw",
        "translated",
        "output",
        "docs/design",
        "docs/quality",
        "docs/templates",
        "workbench",
    ):
        (root / rel_dir).mkdir(parents=True, exist_ok=True)

    replacements = {
        "{{PROJECT_NAME}}": project_name,
        "{{TITLE_ID}}": title_id or "0100000000000000",
        "{{GAME_VERSION}}": game_version or "1.0.0",
        "{{REGION}}": region,
    }

    _copy_or_render(
        TEMPLATES_DIR / "AGENTS.template.md",
        root / "AGENTS.md",
        replacements,
        overwrite=force,
    )
    _copy_or_render(
        TEMPLATES_DIR / "STYLE_CONTRACT.template.md",
        root / "docs/design/TRANSLATION_STYLE_CONTRACT.md",
        replacements,
        overwrite=force,
    )

    persona_dst = root / "docs/design/persona_rules.json"
    if not persona_dst.exists() or force:
        shutil.copy2(TEMPLATES_DIR / "persona_rules.example.json", persona_dst)

    qa_dst = root / "docs/quality/qa_patterns.json"
    if not qa_dst.exists() or force:
        shutil.copy2(TEMPLATES_DIR / "qa_patterns.vi.json", qa_dst)

    for tpl_doc in ("AI_TASK_REPORT.md", "FEATURE_PACKET.md", "DECISION_RECORD.md", "HANDOFF.md"):
        src_doc = TEMPLATES_DIR / "docs" / tpl_doc
        dst_doc = root / "docs/templates" / tpl_doc
        if src_doc.exists() and (not dst_doc.exists() or force):
            shutil.copy2(src_doc, dst_doc)

    cfg_path = root / "loc_project.json"
    if not cfg_path.exists() or force:
        cfg_data = {
            "project_name": project_name,
            "title_id": title_id,
            "game_version": game_version,
            "region": region,
            "contract_path": "docs/design/TRANSLATION_STYLE_CONTRACT.md",
            "ledger_path": "docs/quality/translation_review_ledger.json",
            "persona_rules_path": "docs/design/persona_rules.json",
            "qa_patterns_path": "docs/quality/qa_patterns.json",
            "romfs_message_dir": "",
            "rstc_path": "",
            "archive_glob": f"*_{region}.sarc.zs" if region else "*.sarc.zs",
            "rstc_prefix": "Message/",
            "proxy_base": "",
            "models_pool": ["gemini-2.5-flash-lite", "gemini-2.5-flash"],
        }
        write_json_atomic(cfg_path, cfg_data)

    gitignore = root / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(
            "__pycache__/\n*.pyc\n.DS_Store\n*.lock\ndist/\nworkbench/\n.env\n",
            encoding="utf-8",
        )

    return {
        "root": str(root),
        "config": str(cfg_path),
        "contract": str(root / "docs/design/TRANSLATION_STYLE_CONTRACT.md"),
        "persona_rules": str(persona_dst),
        "qa_patterns": str(qa_dst),
    }
