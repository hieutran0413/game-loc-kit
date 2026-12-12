"""Project configuration loader for reusable game localization workflows."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any

from .integrity import DEFAULT_SUSPECT_PHRASES, read_json

DEFAULT_PROJECT_CONFIG = "loc_project.json"
DEFAULT_CONTRACT = Path("docs/design/TRANSLATION_STYLE_CONTRACT.md")
DEFAULT_LEDGER = Path("docs/quality/translation_review_ledger.json")
DEFAULT_MODELS_POOL = [
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
]
DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com"


@dataclass
class PersonaRules:
    """Configurable per-project persona, content hints, and regex style constraints."""

    persona_hints: dict[str, str] = field(default_factory=dict)
    content_hints: dict[str, str] = field(default_factory=dict)
    style_checks: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def from_file(cls, path: Path) -> "PersonaRules":
        data = read_json(path)
        return cls(
            persona_hints=dict(data.get("persona_hints", {})),
            content_hints=dict(data.get("content_hints", {})),
            style_checks=list(data.get("style_checks", [])),
        )


@dataclass
class ProjectConfig:
    """Resolved workspace settings with safe generic defaults."""

    root: Path
    project_name: str = "Switch Game Localization"
    title_id: str = ""
    game_version: str = ""
    region: str = ""
    contract_path: Path = DEFAULT_CONTRACT
    ledger_path: Path = DEFAULT_LEDGER
    romfs_message_dir: str = ""
    rstc_path: str = ""
    archive_glob: str = "*.sarc.zs"
    rstc_prefix: str = "Message/"
    proxy_base: str = DEFAULT_GEMINI_BASE
    models_pool: list[str] = field(default_factory=lambda: list(DEFAULT_MODELS_POOL))
    suspect_phrases: tuple[str, ...] = DEFAULT_SUSPECT_PHRASES
    persona_rules: PersonaRules = field(default_factory=PersonaRules)
    qa_patterns_path: Path | None = None

    def resolve_path(self, rel_or_abs: str | Path) -> Path:
        p = Path(rel_or_abs)
        return p if p.is_absolute() else (self.root / p).resolve()

    def contract_file(self) -> Path:
        return self.resolve_path(self.contract_path)

    def ledger_file(self) -> Path:
        return self.resolve_path(self.ledger_path)


def _first_nonempty(*values: Any) -> str:
    for val in values:
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def load_project_config(
    root: Path | None = None,
    config_path: Path | None = None,
) -> ProjectConfig:
    """Load `loc_project.json` when present, layered with env overrides."""
    resolved_root = (root or Path.cwd()).resolve()
    cfg_file = (
        config_path.resolve()
        if config_path is not None
        else (resolved_root / DEFAULT_PROJECT_CONFIG)
    )
    raw: dict[str, Any] = read_json(cfg_file) if cfg_file.exists() else {}
    if cfg_file.exists() and root is None:
        resolved_root = cfg_file.parent.resolve()

    contract_rel = Path(raw.get("contract_path", DEFAULT_CONTRACT))
    ledger_rel = Path(raw.get("ledger_path", DEFAULT_LEDGER))

    persona_rules = PersonaRules()
    persona_path_raw = raw.get("persona_rules_path")
    if persona_path_raw:
        p_path = Path(persona_path_raw)
        if not p_path.is_absolute():
            p_path = (resolved_root / p_path).resolve()
        if p_path.exists():
            persona_rules = PersonaRules.from_file(p_path)
    elif any(k in raw for k in ("persona_hints", "content_hints", "style_checks")):
        persona_rules = PersonaRules(
            persona_hints=dict(raw.get("persona_hints", {})),
            content_hints=dict(raw.get("content_hints", {})),
            style_checks=list(raw.get("style_checks", [])),
        )

    qa_path: Path | None = None
    if raw.get("qa_patterns_path"):
        candidate = Path(raw["qa_patterns_path"])
        qa_path = candidate if candidate.is_absolute() else (resolved_root / candidate).resolve()

    proxy_base = _first_nonempty(
        os.environ.get("LOC_PROXY_BASE"),
        os.environ.get("GEMINI_PROXY_BASE"),
        raw.get("proxy_base"),
        DEFAULT_GEMINI_BASE,
    )
    models = raw.get("models_pool") or list(DEFAULT_MODELS_POOL)
    suspects = tuple(raw.get("suspect_phrases", DEFAULT_SUSPECT_PHRASES))

    return ProjectConfig(
        root=resolved_root,
        project_name=str(raw.get("project_name", "Switch Game Localization")),
        title_id=str(raw.get("title_id", "")),
        game_version=str(raw.get("game_version", "")),
        region=str(raw.get("region", "")),
        contract_path=contract_rel,
        ledger_path=ledger_rel,
        romfs_message_dir=str(raw.get("romfs_message_dir", "")),
        rstc_path=str(raw.get("rstc_path", "")),
        archive_glob=str(raw.get("archive_glob", "*.sarc.zs")),
        rstc_prefix=str(raw.get("rstc_prefix", "Message/")),
        proxy_base=proxy_base,
        models_pool=list(models),
        suspect_phrases=suspects,
        persona_rules=persona_rules,
        qa_patterns_path=qa_path,
    )
