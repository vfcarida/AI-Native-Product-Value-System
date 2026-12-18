"""Factory Config as Code & Conditional Subdirectory Rules loader (W10-01).

Loads repository-colocated team governance and execution instructions following
Uber PortCon 2026 (Slides 8-9) and Stripe Minions conditional subdirectory rules:
- ``AGENTS.md`` (root instructions + optional ``<!-- paths: glob1, glob2 -->`` sections)
- ``.pvs/validation.yaml`` (Inner Loop lint/typecheck/test/coverage checks + auto-fixers)
- ``.pvs/review-rules.yaml`` (team-specific declarative review rules)
- ``.pvs/skills/*/SKILL.md`` (YAML frontmatter + procedural skill guidance)
- ``.pvs/policy.cedar`` (optional repository-scoped Cedar authorization policies)
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_PATH_DIRECTIVE_RE = re.compile(r"<!--\s*paths\s*:\s*([^>]+?)\s*-->", re.IGNORECASE)
_FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", re.DOTALL)


def _normalize_rel_path(path: str) -> str:
    """Normalize a repository-relative path to forward-slash POSIX notation."""
    clean = path.replace("\\", "/").strip()
    while clean.startswith("./"):
        clean = clean[2:]
    return clean.lstrip("/")


def _matches_any_glob(rel_path: str, globs: Sequence[str]) -> bool:
    """Return True when ``rel_path`` matches at least one glob pattern."""
    if not globs:
        return True
    normalized = _normalize_rel_path(rel_path)
    for raw_pattern in globs:
        pattern = _normalize_rel_path(raw_pattern)
        if not pattern:
            continue
        if fnmatch.fnmatch(normalized, pattern):
            return True
        # Handle leading/trailing wildcard conventions like "src/**"
        if pattern.endswith("/**") and normalized.startswith(pattern[:-2]):
            return True
        if pattern.startswith("**/") and fnmatch.fnmatch(normalized, pattern[3:]):
            return True
    return False


@dataclass(frozen=True)
class ValidationCheckConfig:
    """Single deterministic check configured in ``.pvs/validation.yaml``."""

    name: str
    command: str
    fix_command: str | None = None
    paths: tuple[str, ...] = ()
    timeout_seconds: int = 120
    required: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize this check configuration to a plain JSON-safe dictionary."""
        return {
            "name": self.name,
            "command": self.command,
            "fix_command": self.fix_command,
            "paths": list(self.paths),
            "timeout_seconds": self.timeout_seconds,
            "required": self.required,
        }


@dataclass(frozen=True)
class ReviewRuleConfig:
    """Declarative team review rule loaded from ``.pvs/review-rules.yaml``."""

    rule_id: str
    title: str
    severity: str = "medium"
    guidance: str = ""
    paths: tuple[str, ...] = ()
    pattern: str | None = None
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize this review rule to a plain JSON-safe dictionary."""
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "severity": self.severity,
            "guidance": self.guidance,
            "paths": list(self.paths),
            "pattern": self.pattern,
            "enabled": self.enabled,
        }


@dataclass(frozen=True)
class SkillDefinition:
    """Versioned team or global procedural skill parsed from ``SKILL.md``."""

    name: str
    description: str
    instructions: str
    source_path: str
    paths: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    read_only: bool = True
    version: str = "1.0.0"

    def to_dict(self) -> dict[str, Any]:
        """Serialize skill metadata and summary to a plain JSON-safe dictionary."""
        return {
            "name": self.name,
            "description": self.description,
            "source_path": self.source_path,
            "paths": list(self.paths),
            "triggers": list(self.triggers),
            "read_only": self.read_only,
            "version": self.version,
        }


@dataclass(frozen=True)
class SubdirectoryRule:
    """Conditional instruction block activated when an agent edits matching paths."""

    source: str
    paths: tuple[str, ...]
    instructions: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this conditional rule to a plain dictionary."""
        return {
            "source": self.source,
            "paths": list(self.paths),
            "instructions": self.instructions,
        }


def _applies_to_paths(item_paths: Sequence[str], changed_paths: Sequence[str]) -> bool:
    """Return True when an item with ``item_paths`` applies to any of ``changed_paths``."""
    if not changed_paths:
        return True
    return any(_matches_any_glob(p, item_paths) for p in changed_paths)


@dataclass(frozen=True)
class FactoryRepoConfig:
    """Complete repository-colocated AI Fabric configuration snapshot."""

    repo_root: str
    agents_md: str = ""
    budget_tier: str = "$$"
    max_auto_fixes: int = 3
    validation_checks: tuple[ValidationCheckConfig, ...] = ()
    review_rules: tuple[ReviewRuleConfig, ...] = ()
    skills: tuple[SkillDefinition, ...] = ()
    subdirectory_rules: tuple[SubdirectoryRule, ...] = ()
    cedar_policy: str = ""
    sources_loaded: tuple[str, ...] = ()

    def resolve_for_paths(self, changed_paths: Sequence[str]) -> ResolvedFactoryContext:
        """Select only rules, skills, and checks relevant to ``changed_paths``."""
        norm_paths = [_normalize_rel_path(p) for p in changed_paths if p and p.strip()]
        matched_sub = tuple(
            r for r in self.subdirectory_rules if _applies_to_paths(r.paths, norm_paths)
        )
        matched_reviews = tuple(
            r
            for r in self.review_rules
            if r.enabled and _applies_to_paths(r.paths, norm_paths)
        )
        matched_skills = tuple(
            s for s in self.skills if _applies_to_paths(s.paths, norm_paths)
        )
        matched_checks = tuple(
            c for c in self.validation_checks if _applies_to_paths(c.paths, norm_paths)
        )
        return ResolvedFactoryContext(
            changed_paths=tuple(norm_paths),
            agents_md=self.agents_md,
            budget_tier=self.budget_tier,
            max_auto_fixes=self.max_auto_fixes,
            subdirectory_rules=matched_sub,
            review_rules=matched_reviews,
            skills=matched_skills,
            validation_checks=matched_checks,
            has_custom_cedar_policy=bool(self.cedar_policy.strip()),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the loaded repository configuration to a JSON-safe dictionary."""
        return {
            "repo_root": self.repo_root,
            "has_agents_md": bool(self.agents_md.strip()),
            "budget_tier": self.budget_tier,
            "max_auto_fixes": self.max_auto_fixes,
            "validation_checks": [c.to_dict() for c in self.validation_checks],
            "review_rules": [r.to_dict() for r in self.review_rules],
            "skills": [s.to_dict() for s in self.skills],
            "subdirectory_rules": [r.to_dict() for r in self.subdirectory_rules],
            "has_cedar_policy": bool(self.cedar_policy.strip()),
            "sources_loaded": list(self.sources_loaded),
        }


@dataclass(frozen=True)
class ResolvedFactoryContext:
    """Path-scoped Factory context ready for injection into an agent prompt or loop."""

    changed_paths: tuple[str, ...]
    agents_md: str
    budget_tier: str
    max_auto_fixes: int
    subdirectory_rules: tuple[SubdirectoryRule, ...]
    review_rules: tuple[ReviewRuleConfig, ...]
    skills: tuple[SkillDefinition, ...]
    validation_checks: tuple[ValidationCheckConfig, ...]
    has_custom_cedar_policy: bool

    def render_prompt_preamble(self) -> str:
        """Render a compact deterministic instruction block for LLM prompts."""
        sections: list[str] = []
        if self.agents_md.strip():
            sections.append(f"## Repository AGENTS.md\n{self.agents_md.strip()}")
        if self.subdirectory_rules:
            blocks = [
                f"### Conditional Rule ({', '.join(r.paths)})\n{r.instructions.strip()}"
                for r in self.subdirectory_rules
            ]
            sections.append("## Subdirectory Rules\n" + "\n\n".join(blocks))
        if self.review_rules:
            items = [
                f"- [{r.severity.upper()}] {r.rule_id}: {r.title} — {r.guidance}"
                for r in self.review_rules
            ]
            sections.append("## Active Review Rules\n" + "\n".join(items))
        if self.skills:
            items = [f"- {s.name} (v{s.version}): {s.description}" for s in self.skills]
            sections.append("## Active Skills\n" + "\n".join(items))
        return "\n\n".join(sections)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the resolved context for API responses and telemetry."""
        return {
            "changed_paths": list(self.changed_paths),
            "budget_tier": self.budget_tier,
            "max_auto_fixes": self.max_auto_fixes,
            "subdirectory_rules": [r.to_dict() for r in self.subdirectory_rules],
            "review_rules": [r.to_dict() for r in self.review_rules],
            "skills": [s.to_dict() for s in self.skills],
            "validation_checks": [c.to_dict() for c in self.validation_checks],
            "has_custom_cedar_policy": self.has_custom_cedar_policy,
        }


def _split_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    """Parse optional YAML frontmatter from a Markdown file, returning ``(meta, body)``."""
    match = _FRONTMATTER_RE.match(raw_text)
    if not match:
        return {}, raw_text.strip()
    loaded = yaml.safe_load(match.group(1))
    meta = loaded if isinstance(loaded, dict) else {}
    return meta, raw_text[match.end() :].strip()


def _as_str_tuple(raw: Any) -> tuple[str, ...]:
    """Coerce a scalar string or sequence of strings into a normalized tuple."""
    if raw is None:
        return ()
    if isinstance(raw, str):
        return tuple(part.strip() for part in raw.split(",") if part.strip())
    if isinstance(raw, Sequence):
        return tuple(str(item).strip() for item in raw if str(item).strip())
    return ()


def _parse_agents_md_subdirectory_rules(
    agents_md_text: str, source_label: str
) -> list[SubdirectoryRule]:
    """Extract ``<!-- paths: ... -->`` conditional sections from ``AGENTS.md``."""
    rules: list[SubdirectoryRule] = []
    matches = list(_PATH_DIRECTIVE_RE.finditer(agents_md_text))
    for idx, match in enumerate(matches):
        paths = _as_str_tuple(match.group(1))
        if not paths:
            continue
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(agents_md_text)
        body = agents_md_text[start:end].strip()
        if body:
            rules.append(SubdirectoryRule(source=source_label, paths=paths, instructions=body))
    return rules


def _parse_validation_yaml(path: Path) -> tuple[list[ValidationCheckConfig], str, int]:
    """Parse ``.pvs/validation.yaml`` into checks, budget tier, and max auto-fixes."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        return [], "$$", 3
    budget_tier = str(raw.get("budget_tier", "$$")).strip() or "$$"
    if budget_tier not in {"$", "$$", "$$$"}:
        budget_tier = "$$"
    max_fixes = max(0, min(3, int(raw.get("max_auto_fixes", 3))))
    checks: list[ValidationCheckConfig] = []
    for entry in raw.get("checks") or ():
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "")).strip()
        cmd = str(entry.get("command", "")).strip()
        if not name or not cmd:
            continue
        fix_cmd = entry.get("fix_command")
        checks.append(
            ValidationCheckConfig(
                name=name,
                command=cmd,
                fix_command=str(fix_cmd).strip() if fix_cmd else None,
                paths=_as_str_tuple(entry.get("paths")),
                timeout_seconds=max(5, int(entry.get("timeout_seconds", 120))),
                required=bool(entry.get("required", True)),
            )
        )
    return checks, budget_tier, max_fixes


def _parse_review_rules_yaml(path: Path) -> list[ReviewRuleConfig]:
    """Parse ``.pvs/review-rules.yaml`` into typed ``ReviewRuleConfig`` items."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_rules = raw.get("rules", []) if isinstance(raw, dict) else []
    rules: list[ReviewRuleConfig] = []
    for entry in raw_rules or ():
        if not isinstance(entry, dict):
            continue
        rule_id = str(entry.get("id") or entry.get("rule_id") or "").strip()
        title = str(entry.get("title") or rule_id).strip()
        if not rule_id:
            continue
        severity = str(entry.get("severity", "medium")).strip().lower()
        if severity not in {"critical", "high", "medium", "low"}:
            severity = "medium"
        pattern = entry.get("pattern")
        rules.append(
            ReviewRuleConfig(
                rule_id=rule_id,
                title=title,
                severity=severity,
                guidance=str(entry.get("guidance") or entry.get("description") or "").strip(),
                paths=_as_str_tuple(entry.get("paths")),
                pattern=str(pattern) if pattern else None,
                enabled=bool(entry.get("enabled", True)),
            )
        )
    return rules


def _parse_skill_file(skill_path: Path, repo_root: Path) -> SkillDefinition | None:
    """Load a single ``.pvs/skills/<name>/SKILL.md`` file into a ``SkillDefinition``."""
    raw_text = skill_path.read_text(encoding="utf-8")
    meta, body = _split_frontmatter(raw_text)
    name = str(meta.get("name") or skill_path.parent.name).strip()
    if not name:
        return None
    description = str(meta.get("description") or f"Team skill '{name}'").strip()
    rel_src = _normalize_rel_path(str(skill_path.relative_to(repo_root)))
    return SkillDefinition(
        name=name,
        description=description,
        instructions=body,
        source_path=rel_src,
        paths=_as_str_tuple(meta.get("paths")),
        triggers=_as_str_tuple(meta.get("triggers")),
        read_only=bool(meta.get("read_only", True)),
        version=str(meta.get("version", "1.0.0")).strip(),
    )


def _discover_nested_agents_rules(root: Path) -> list[SubdirectoryRule]:
    """Discover nested ``**/AGENTS.md`` files as conditional subdirectory rules."""
    rules: list[SubdirectoryRule] = []
    skip_dirs = {".git", "node_modules", ".venv", "__pycache__", ".next", "dist"}
    for candidate in sorted(root.rglob("AGENTS.md")):
        if candidate == root / "AGENTS.md":
            continue
        rel = candidate.relative_to(root)
        if any(part in skip_dirs for part in rel.parts):
            continue
        parent_posix = _normalize_rel_path(str(rel.parent))
        body = candidate.read_text(encoding="utf-8").strip()
        if body:
            rules.append(
                SubdirectoryRule(
                    source=_normalize_rel_path(str(rel)),
                    paths=(f"{parent_posix}/**",),
                    instructions=body,
                )
            )
    return rules


class FactoryConfigLoader:
    """Loads repository-colocated Factory Config as Code from a target codebase."""

    def __init__(self, pvs_dir_name: str = ".pvs") -> None:
        self.pvs_dir_name = pvs_dir_name

    def load(self, repo_root: Path | str) -> FactoryRepoConfig:
        """Load ``AGENTS.md``, ``.pvs/*.yaml``, skills, nested rules, and Cedar policy."""
        root = Path(repo_root).resolve()
        pvs_dir = root / self.pvs_dir_name
        sources: list[str] = []

        agents_md = ""
        sub_rules: list[SubdirectoryRule] = []
        root_agents = root / "AGENTS.md"
        if root_agents.is_file():
            agents_md = root_agents.read_text(encoding="utf-8")
            sources.append("AGENTS.md")
            sub_rules.extend(_parse_agents_md_subdirectory_rules(agents_md, "AGENTS.md"))
        sub_rules.extend(_discover_nested_agents_rules(root))

        checks: list[ValidationCheckConfig] = []
        budget_tier = "$$"
        max_fixes = 3
        val_file = pvs_dir / "validation.yaml"
        if val_file.is_file():
            checks, budget_tier, max_fixes = _parse_validation_yaml(val_file)
            sources.append(f"{self.pvs_dir_name}/validation.yaml")

        review_rules: list[ReviewRuleConfig] = []
        rules_file = pvs_dir / "review-rules.yaml"
        if rules_file.is_file():
            review_rules = _parse_review_rules_yaml(rules_file)
            sources.append(f"{self.pvs_dir_name}/review-rules.yaml")

        skills = self._load_skills(pvs_dir, root, sources)
        cedar_policy = ""
        cedar_file = pvs_dir / "policy.cedar"
        if cedar_file.is_file():
            cedar_policy = cedar_file.read_text(encoding="utf-8")
            sources.append(f"{self.pvs_dir_name}/policy.cedar")

        return FactoryRepoConfig(
            repo_root=str(root),
            agents_md=agents_md,
            budget_tier=budget_tier,
            max_auto_fixes=max_fixes,
            validation_checks=tuple(checks),
            review_rules=tuple(review_rules),
            skills=tuple(skills),
            subdirectory_rules=tuple(sub_rules),
            cedar_policy=cedar_policy,
            sources_loaded=tuple(sources),
        )

    @staticmethod
    def _load_skills(
        pvs_dir: Path, repo_root: Path, sources: list[str]
    ) -> list[SkillDefinition]:
        """Scan ``.pvs/skills/*/SKILL.md`` files in deterministic lexical order."""
        skills_dir = pvs_dir / "skills"
        if not skills_dir.is_dir():
            return []
        loaded: list[SkillDefinition] = []
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            parsed = _parse_skill_file(skill_md, repo_root)
            if parsed is not None:
                loaded.append(parsed)
                sources.append(parsed.source_path)
        return loaded


__all__ = [
    "FactoryConfigLoader",
    "FactoryRepoConfig",
    "ResolvedFactoryContext",
    "ReviewRuleConfig",
    "SkillDefinition",
    "SubdirectoryRule",
    "ValidationCheckConfig",
]
