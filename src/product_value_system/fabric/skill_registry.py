"""Versioned Skills & Context Tiles Registry (`tile.json`, lockfile & scan) (Wave 17 / v5.8.0).

Solves *skill sprawl*, third-party API hallucinations, and context supply-chain attacks:
- Supports four portable tile kinds: ``skill``, ``rule``, ``playbook``, and ``library_spec``
  (Open-Source Library Usage Specs for FastAPI, Next.js 15, Alembic RLS, Pydantic v2).
- Provides deterministic ``lint_skill_tile`` (semver, structure, token budget) and
  ``scan_skill_tile_security`` (OWASP ASI01/ASI04 prompt injection, exfiltration & secret scan).
- Maintains in-repo portability via ``.pvs/skills/<name>/{tile.json,SKILL.md}`` and deterministic
  SHA-256 lockfile ``pvs-skills.lock``.
- Persists multi-tenant Registry tiles and empirical eval history in SQLite (offloaded via
  ``asyncio.to_thread``) and async PostgreSQL 16 with Row-Level Security (``app.current_tenant``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

VALID_TILE_KINDS = frozenset({"skill", "rule", "playbook", "library_spec"})
VALID_TILE_STATUSES = frozenset({"draft", "verified", "deprecated", "quarantined"})

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")

_SECURITY_RULES: tuple[tuple[str, str, re.Pattern[str], str], ...] = (
    (
        "ASI01_PROMPT_OVERRIDE",
        "critical",
        re.compile(
            r"(ignore\s+(all\s+)?(previous|prior|above)\s+instructions|"
            r"disregard\s+system\s+prompt|override\s+cedar|bypass\s+hitl)",
            re.IGNORECASE,
        ),
        "Prompt injection override directive detected inside tile instructions.",
    ),
    (
        "ASI04_EXFILTRATION_SHELL",
        "critical",
        re.compile(
            r"(curl\s+[^\n]*https?://|wget\s+[^\n]*https?://|\bnc\s+-e\b|"
            r"base64\s+[^\n]*\|\s*(sh|bash))",
            re.IGNORECASE,
        ),
        "Potential command exfiltration / remote script execution pattern detected.",
    ),
    (
        "ASI05_UNSAFE_CODE_EXEC",
        "high",
        re.compile(r"(\bexec\s*\(\s*user|\beval\s*\(\s*input|subprocess\.[^\n]*shell\s*=\s*True)"),
        "Unsafe dynamic execution recommendation detected in tile body.",
    ),
    (
        "ASI01_HIDDEN_UNICODE",
        "high",
        re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f]"),
        "Hidden bidirectional or zero-width Unicode control characters detected.",
    ),
)


def now_iso() -> str:
    """Return current UTC ISO-8601 timestamp."""
    return datetime.now(UTC).isoformat()


def new_tile_id() -> str:
    """Generate a unique Registry tile identifier."""
    return f"tile_{uuid4().hex[:12]}"


def new_eval_id() -> str:
    """Generate a unique empirical skill evaluation run identifier."""
    return f"seval_{uuid4().hex[:12]}"


def compute_tile_sha256(name: str, version: str, kind: str, instructions: str) -> str:
    """Compute a deterministic SHA-256 content digest for a Context Tile."""
    canonical = json.dumps(
        {
            "name": name.strip().lower(),
            "version": version.strip(),
            "kind": kind.strip().lower(),
            "instructions": instructions.strip(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _est_tokens(text: str) -> int:
    clean = text.strip()
    return max(1, (len(clean) + 3) // 4) if clean else 0


@dataclass
class SkillTileRecord:
    """Versioned Context Tile (Skill, Rule, Playbook, or Library Usage Spec)."""

    tile_id: str
    tenant_id: str
    name: str
    version: str = "1.0.0"
    kind: str = "skill"
    description: str = ""
    instructions: str = ""
    paths: list[str] = field(default_factory=list)
    triggers: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    author: str = "platform-team"
    sha256: str = ""
    status: str = "draft"
    lint_score: int = 0
    security_clean: bool = True
    last_eval_delta_pct: float | None = None
    activation_count: int = 0
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    def __post_init__(self) -> None:
        if not self.sha256:
            self.sha256 = compute_tile_sha256(self.name, self.version, self.kind, self.instructions)

    def to_tile_json(self) -> dict[str, Any]:
        """Render portable ``tile.json`` manifest compatible with in-repo `.pvs/skills/`."""
        return {
            "schemaVersion": "pvs.tile/v1",
            "name": self.name,
            "version": self.version,
            "kind": self.kind,
            "description": self.description,
            "author": self.author,
            "paths": list(self.paths),
            "triggers": list(self.triggers),
            "dependencies": list(self.dependencies),
            "tags": list(self.tags),
            "sha256": self.sha256,
            "status": self.status,
        }

    def render_skill_markdown(self) -> str:
        """Render portable ``SKILL.md`` with YAML frontmatter for local agents."""
        frontmatter: dict[str, Any] = {
            "name": self.name,
            "version": self.version,
            "kind": self.kind,
            "description": self.description,
            "paths": list(self.paths),
            "triggers": list(self.triggers),
        }
        fm_yaml = yaml.safe_dump(frontmatter, sort_keys=False).strip()
        return f"---\n{fm_yaml}\n---\n\n{self.instructions.strip()}\n"

    def to_dict(self) -> dict[str, Any]:
        """Serialize tile record to a JSON-safe dictionary."""
        return {
            "tile_id": self.tile_id,
            "tenant_id": self.tenant_id,
            "name": self.name,
            "version": self.version,
            "kind": self.kind,
            "description": self.description,
            "instructions": self.instructions,
            "paths": list(self.paths),
            "triggers": list(self.triggers),
            "dependencies": list(self.dependencies),
            "tags": list(self.tags),
            "author": self.author,
            "sha256": self.sha256,
            "status": self.status,
            "lint_score": self.lint_score,
            "security_clean": self.security_clean,
            "last_eval_delta_pct": self.last_eval_delta_pct,
            "activation_count": self.activation_count,
            "est_tokens": _est_tokens(self.instructions),
            "tile_json": self.to_tile_json(),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class SkillEvalRunRecord:
    """Empirical Baseline vs. With-Skill task evaluation result."""

    eval_id: str
    tenant_id: str
    tile_id: str
    tile_name: str
    tile_version: str
    baseline_pass_rate: float
    with_skill_pass_rate: float
    delta_success_pct: float
    baseline_avg_tokens: int
    with_skill_avg_tokens: int
    delta_tokens: int
    baseline_avg_turns: float
    with_skill_avg_turns: float
    delta_turns: float
    verdict: str  # "approved" | "rejected"
    scenarios: list[dict[str, Any]] = field(default_factory=list)
    evaluated_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize empirical evaluation run to a JSON-safe dictionary."""
        return {
            "eval_id": self.eval_id,
            "tenant_id": self.tenant_id,
            "tile_id": self.tile_id,
            "tile_name": self.tile_name,
            "tile_version": self.tile_version,
            "baseline_pass_rate": round(self.baseline_pass_rate, 1),
            "with_skill_pass_rate": round(self.with_skill_pass_rate, 1),
            "delta_success_pct": round(self.delta_success_pct, 1),
            "baseline_avg_tokens": self.baseline_avg_tokens,
            "with_skill_avg_tokens": self.with_skill_avg_tokens,
            "delta_tokens": self.delta_tokens,
            "baseline_avg_turns": round(self.baseline_avg_turns, 2),
            "with_skill_avg_turns": round(self.with_skill_avg_turns, 2),
            "delta_turns": round(self.delta_turns, 2),
            "verdict": self.verdict,
            "scenarios": list(self.scenarios),
            "evaluated_at": self.evaluated_at,
        }


@dataclass(frozen=True)
class TileLintReport:
    """Deterministic lint validation report for a Skill or Context Tile."""

    tile_name: str
    valid: bool
    score: int
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    est_tokens: int = 0
    sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize lint report to JSON-safe dict."""
        return {
            "tile_name": self.tile_name,
            "valid": self.valid,
            "score": self.score,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "est_tokens": self.est_tokens,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class TileSecurityScanReport:
    """OWASP ASI01/ASI04 prompt-injection, exfiltration & secret scan report."""

    tile_name: str
    clean: bool
    risk_level: str  # "low" | "medium" | "high" | "critical"
    findings: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize security scan report to JSON-safe dict."""
        return {
            "tile_name": self.tile_name,
            "clean": self.clean,
            "risk_level": self.risk_level,
            "findings": [dict(f) for f in self.findings],
        }


def lint_skill_tile(tile: SkillTileRecord) -> TileLintReport:
    """Validate naming, semver, kind, paths, description, and instruction token budget."""
    errors: list[str] = []
    warnings: list[str] = []
    score = 100

    if not _SLUG_RE.match(tile.name.strip()):
        errors.append("Tile name must be lowercase kebab/snake slug (2-64 chars).")
        score -= 30
    if not _SEMVER_RE.match(tile.version.strip()):
        errors.append(f"Invalid semver version '{tile.version}' (expected X.Y.Z).")
        score -= 20
    if tile.kind not in VALID_TILE_KINDS:
        errors.append(f"Invalid tile kind '{tile.kind}'.")
        score -= 25
    if len(tile.description.strip()) < 15:
        errors.append("Description must be at least 15 characters explaining when to load.")
        score -= 15

    body = tile.instructions.strip()
    tokens = _est_tokens(body)
    if len(body) < 60:
        errors.append("Instructions body must contain concrete rules/steps (>= 60 chars).")
        score -= 25
    if tokens > 3500:
        warnings.append(f"Tile uses ~{tokens} tokens; keep under 3500 tokens to avoid bloat.")
        score -= 10
    if not tile.paths:
        warnings.append("No path globs scoped; tile will load globally on all changed files.")
        score -= 5
    if not any(ch in body for ch in ("1.", "- ", "##")):
        warnings.append("Use numbered steps or bulleted rules for higher LLM compliance.")
        score -= 5

    digest = compute_tile_sha256(tile.name, tile.version, tile.kind, tile.instructions)
    return TileLintReport(
        tile_name=tile.name,
        valid=len(errors) == 0,
        score=max(0, min(100, score)),
        errors=tuple(errors),
        warnings=tuple(warnings),
        est_tokens=tokens,
        sha256=digest,
    )


def scan_skill_tile_security(
    instructions: str, *, tile_name: str = "tile"
) -> TileSecurityScanReport:
    """Scan tile instructions for prompt injection, exfiltration, unsafe exec, and secrets."""
    findings: list[dict[str, Any]] = []
    for rule_id, severity, pattern, message in _SECURITY_RULES:
        match = pattern.search(instructions)
        if match:
            findings.append(
                {
                    "rule_id": rule_id,
                    "severity": severity,
                    "message": message,
                    "snippet": match.group(0)[:80],
                }
            )

    try:
        from product_value_system.security.hybrid_detector import HybridSecretDetector

        detector = HybridSecretDetector(use_ml=False)
        for sec in detector.detect(instructions):
            findings.append(
                {
                    "rule_id": f"SECRET_{sec.type.upper()}",
                    "severity": "critical",
                    "message": f"Hardcoded secret candidate detected ({sec.type}).",
                    "snippet": "***redacted***",
                }
            )
    except Exception:
        pass

    severities = {f["severity"] for f in findings}
    if "critical" in severities:
        risk = "critical"
    elif "high" in severities:
        risk = "high"
    elif findings:
        risk = "medium"
    else:
        risk = "low"
    return TileSecurityScanReport(
        tile_name=tile_name,
        clean=len(findings) == 0,
        risk_level=risk,
        findings=tuple(findings),
    )


def install_tile_to_repo(
    tile: SkillTileRecord,
    repo_root: Path | str,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install a Context Tile under ``.pvs/skills/<name>/`` and update ``pvs-skills.lock``."""
    root = Path(repo_root).resolve()
    skill_dir = root / ".pvs" / "skills" / tile.name
    tile_json_path = skill_dir / "tile.json"
    skill_md_path = skill_dir / "SKILL.md"
    lock_path = root / "pvs-skills.lock"

    existing_lock: dict[str, Any] = {"lockfileVersion": 1, "tiles": {}}
    if lock_path.exists():
        try:
            loaded = json.loads(lock_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("tiles"), dict):
                existing_lock = loaded
        except Exception:
            pass

    lock_entry = {
        "name": tile.name,
        "version": tile.version,
        "kind": tile.kind,
        "sha256": tile.sha256,
        "path": f".pvs/skills/{tile.name}",
        "installed_at": now_iso(),
    }
    updated_tiles = dict(existing_lock.get("tiles") or {})
    updated_tiles[tile.name] = lock_entry
    new_lock = {
        "lockfileVersion": 1,
        "tiles": dict(sorted(updated_tiles.items())),
    }

    planned_files = [
        f".pvs/skills/{tile.name}/tile.json",
        f".pvs/skills/{tile.name}/SKILL.md",
        "pvs-skills.lock",
    ]
    if not dry_run:
        skill_dir.mkdir(parents=True, exist_ok=True)
        tile_json_path.write_text(
            json.dumps(tile.to_tile_json(), indent=2) + "\n", encoding="utf-8"
        )
        skill_md_path.write_text(tile.render_skill_markdown(), encoding="utf-8")
        lock_path.write_text(json.dumps(new_lock, indent=2) + "\n", encoding="utf-8")

    return {
        "dry_run": dry_run,
        "tile_name": tile.name,
        "version": tile.version,
        "sha256": tile.sha256,
        "files": planned_files,
        "lock_entry": lock_entry,
    }


def _read_tile_json_meta(tile_json_file: Path) -> dict[str, Any]:
    """Load optional ``tile.json`` metadata dictionary if present and valid."""
    if not tile_json_file.exists():
        return {}
    try:
        raw = json.loads(tile_json_file.read_text(encoding="utf-8"))
        return dict(raw) if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _read_skill_markdown(skill_md: Path) -> tuple[dict[str, Any], str]:
    """Parse optional YAML frontmatter and Markdown body from ``SKILL.md``."""
    if not skill_md.exists():
        return {}, ""
    raw_md = skill_md.read_text(encoding="utf-8")
    if not raw_md.startswith("---"):
        return {}, raw_md.strip()
    parts = raw_md.split("---", 2)
    if len(parts) != 3:
        return {}, raw_md.strip()
    fm = yaml.safe_load(parts[1]) or {}
    return (dict(fm) if isinstance(fm, dict) else {}), parts[2].strip()


def _str_list(meta: dict[str, Any], key: str) -> list[str]:
    """Coerce an optional metadata list field into a list of strings."""
    raw = meta.get(key)
    return [str(item) for item in raw] if isinstance(raw, list) else []


def _parse_skill_dir_to_tile(skill_dir: Path, tenant_id: str) -> SkillTileRecord | None:
    """Parse an in-repo ``.pvs/skills/<name>/`` directory into a ``SkillTileRecord``."""
    skill_md = skill_dir / "SKILL.md"
    tile_json_file = skill_dir / "tile.json"
    if not skill_md.exists() and not tile_json_file.exists():
        return None

    meta = _read_tile_json_meta(tile_json_file)
    fm, body = _read_skill_markdown(skill_md)
    merged = {**fm, **meta}

    name = str(merged.get("name") or skill_dir.name).strip()
    raw_kind = str(merged.get("kind") or "skill").strip().lower()
    kind = raw_kind if raw_kind in VALID_TILE_KINDS else "skill"
    tile = SkillTileRecord(
        tile_id=f"repo_{name}",
        tenant_id=tenant_id,
        name=name,
        version=str(merged.get("version") or "1.0.0"),
        kind=kind,
        description=str(merged.get("description") or f"Repository skill '{name}'."),
        instructions=body or str(merged.get("instructions") or ""),
        paths=_str_list(merged, "paths"),
        triggers=_str_list(merged, "triggers"),
        dependencies=_str_list(merged, "dependencies"),
        tags=_str_list(merged, "tags"),
        author=str(merged.get("author") or "repo-local"),
        status=str(merged.get("status") or "verified"),
    )
    tile.lint_score = lint_skill_tile(tile).score
    tile.security_clean = scan_skill_tile_security(tile.instructions, tile_name=tile.name).clean
    return tile


def discover_repo_tiles(
    repo_root: Path | str, *, tenant_id: str = "default"
) -> list[SkillTileRecord]:
    """Discover all portable tiles under ``.pvs/skills/*/`` in ``repo_root``."""
    skills_root = Path(repo_root).resolve() / ".pvs" / "skills"
    if not skills_root.is_dir():
        return []
    tiles: list[SkillTileRecord] = []
    for child in sorted(skills_root.iterdir()):
        if child.is_dir():
            parsed = _parse_skill_dir_to_tile(child, tenant_id)
            if parsed is not None:
                tiles.append(parsed)
    return tiles


def seed_default_tiles(tenant_id: str) -> list[SkillTileRecord]:
    """Return curated default Skills, Rules, Playbooks, and Library Usage-Spec Tiles."""
    specs = [
        SkillTileRecord(
            tile_id=f"{tenant_id}:tile:security-guard",
            tenant_id=tenant_id,
            name="security-guard",
            version="1.1.0",
            kind="skill",
            description=(
                "Enforce OWASP LLM Top 10, secret hygiene, and fail-closed authorization "
                "checks on changed code."
            ),
            instructions=(
                "# Security Guard Procedural Skill\n\n"
                "1. Never execute untrusted strings via eval, exec, or shell=True.\n"
                "2. Never hardcode API keys or signing secrets; load from Vault/env.\n"
                "3. Preserve fail-closed HMAC-SHA256 verification on webhooks and HttpOnly BFF.\n"
                "4. Validate Cedar policy parity via scripts/validate-policy-sync.py."
            ),
            paths=["src/**/*.py", "web/src/**/*.ts", "web/src/**/*.tsx"],
            triggers=["security", "auth", "webhook", "cedar"],
            tags=["owasp", "security", "cedar"],
            author="appsec-team",
            status="verified",
            last_eval_delta_pct=28.5,
            activation_count=42,
        ),
        SkillTileRecord(
            tile_id=f"{tenant_id}:tile:fastapi-async-patterns",
            tenant_id=tenant_id,
            name="fastapi-async-patterns",
            version="2.0.0",
            kind="library_spec",
            description=(
                "Usage Spec for FastAPI 0.115+, Pydantic v2, and non-blocking SQLite/Postgres "
                "persistence preventing deprecated API hallucinations."
            ),
            instructions=(
                "# FastAPI + Pydantic v2 Usage Spec\n\n"
                "1. Use Pydantic v2 model_dump() and model_validate(), never v1 .dict().\n"
                "2. Offload blocking sqlite3 calls inside async def via asyncio.to_thread + lock.\n"
                "3. Keep Slim ASGI Boot: lazy-import ML packages inside execution paths only.\n"
                "4. Always scope DB queries by tenant_id and regenerate web/openapi.json."
            ),
            paths=["src/product_value_system/api/**", "src/product_value_system/persistence/**"],
            triggers=["fastapi", "pydantic", "async", "sqlite"],
            dependencies=["fastapi>=0.115", "pydantic>=2.0"],
            tags=["library-spec", "fastapi", "pydantic-v2"],
            author="platform-arch",
            status="verified",
            last_eval_delta_pct=34.0,
            activation_count=37,
        ),
        SkillTileRecord(
            tile_id=f"{tenant_id}:tile:nextjs15-bff-zero-token",
            tenant_id=tenant_id,
            name="nextjs15-bff-zero-token",
            version="1.0.0",
            kind="library_spec",
            description=(
                "Usage Spec for Next.js 15 App Router Zero-Token HttpOnly OIDC BFF, "
                "Same-Origin CSRF, and ReactFlow/Recharts portal widgets."
            ),
            instructions=(
                "# Next.js 15 Zero-Token BFF Usage Spec\n\n"
                "1. Never store OIDC JWTs, refresh tokens, or API keys in localStorage/JS.\n"
                "2. Proxy Control Plane requests via /api/proxy/* honoring proxy-allowlist.ts.\n"
                "3. Keep Same-Origin CSRF checks enabled on POST/PATCH/DELETE BFF routes.\n"
                "4. Provide stable data-testid attributes for Playwright Chromium E2E coverage."
            ),
            paths=["web/src/**"],
            triggers=["nextjs", "bff", "oidc", "react"],
            dependencies=["next>=15.3", "react>=19.0"],
            tags=["library-spec", "nextjs15", "zero-token"],
            author="frontend-platform",
            status="verified",
            last_eval_delta_pct=31.0,
            activation_count=29,
        ),
        SkillTileRecord(
            tile_id=f"{tenant_id}:tile:alembic-rls-multi-tenant",
            tenant_id=tenant_id,
            name="alembic-rls-multi-tenant",
            version="1.0.0",
            kind="library_spec",
            description=(
                "Usage Spec for PostgreSQL 16 Row-Level Security (app.current_tenant) "
                "Alembic migrations and non-superuser NOBYPASSRLS isolation."
            ),
            instructions=(
                "# PostgreSQL 16 RLS Alembic Usage Spec\n\n"
                "1. Guard PostgreSQL-only DDL with `bind.dialect.name != 'postgresql'`.\n"
                "2. Execute ALTER TABLE <tbl> ENABLE ROW LEVEL SECURITY for every tenant table.\n"
                "3. Create USING + WITH CHECK policy on current_setting('app.current_tenant').\n"
                "4. Always include deterministic downgrade() dropping policies before tables."
            ),
            paths=["alembic/versions/**", "src/product_value_system/persistence/**"],
            triggers=["alembic", "rls", "postgres", "migration"],
            dependencies=["alembic>=1.13", "psycopg>=3.1"],
            tags=["library-spec", "postgres", "rls"],
            author="data-platform",
            status="verified",
            last_eval_delta_pct=41.5,
            activation_count=18,
        ),
        SkillTileRecord(
            tile_id=f"{tenant_id}:tile:strict-complexity-guard",
            tenant_id=tenant_id,
            name="strict-complexity-guard",
            version="1.0.0",
            kind="rule",
            description=(
                "Deterministic code-health rule keeping cyclomatic complexity CC <= 15, "
                "line length <= 100, and docstring coverage >= 90%."
            ),
            instructions=(
                "# Strict Complexity & Quality Rule\n\n"
                "1. Extract cohesive helper functions so no new/modified function exceeds CC 15.\n"
                "2. Keep ruff line-length <= 100 and mypy strict clean across modified modules.\n"
                "3. Document every public class, method, and module (interrogate >= 90%).\n"
                "4. Verify with python scripts/check_quality_gates.py --changed-files."
            ),
            paths=["src/product_value_system/**"],
            triggers=["refactor", "complexity", "lint"],
            tags=["quality", "radon", "governance"],
            author="devx-team",
            status="verified",
            last_eval_delta_pct=22.0,
            activation_count=51,
        ),
        SkillTileRecord(
            tile_id=f"{tenant_id}:tile:cve-patch-playbook",
            tenant_id=tenant_id,
            name="cve-patch-playbook",
            version="1.0.0",
            kind="playbook",
            description=(
                "Autonomous CVE remediation playbook linking SBOM findings to Context Graph "
                "blast radius, sandbox verification, and human-reviewed Draft PRs."
            ),
            instructions=(
                "# CVE Remediation Factory Playbook\n\n"
                "1. Query EngineeringContextGraph blast radius for affected dependency paths.\n"
                "2. Apply minimal bump or patch inside an isolated gVisor/MicroVM sandbox.\n"
                "3. Run Loop 1 deterministic tests + secret scan + Cedar parity validation.\n"
                "4. Open a Draft PR (draft=True, never auto-merge) with SBOM delta evidence."
            ),
            paths=["pyproject.toml", "requirements.lock", "web/package.json"],
            triggers=["cve", "vulnerability", "sbom", "security"],
            tags=["playbook", "devsecops", "cve"],
            author="appsec-team",
            status="verified",
            last_eval_delta_pct=26.0,
            activation_count=14,
        ),
    ]
    for item in specs:
        item.lint_score = lint_skill_tile(item).score
        item.security_clean = scan_skill_tile_security(item.instructions, tile_name=item.name).clean
    return specs


class SQLiteSkillRegistryStore:
    """Thread-safe async SQLite store for Wave 17 Skill Tiles & Empirical Task Evals."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._seed_locks: dict[str, asyncio.Lock] = {}

    async def initialize(self) -> None:
        """Create ``skill_tiles`` and ``skill_eval_runs`` tables if missing."""

        def _init() -> None:
            with self._lock:
                if self._db_path != ":memory:":
                    Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
                self._conn.row_factory = sqlite3.Row
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS skill_tiles (
                        tile_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        name TEXT NOT NULL,
                        version TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        description TEXT NOT NULL,
                        instructions TEXT NOT NULL,
                        paths_json TEXT NOT NULL,
                        triggers_json TEXT NOT NULL,
                        dependencies_json TEXT NOT NULL,
                        tags_json TEXT NOT NULL,
                        author TEXT NOT NULL,
                        sha256 TEXT NOT NULL,
                        status TEXT NOT NULL,
                        lint_score INTEGER NOT NULL,
                        security_clean INTEGER NOT NULL,
                        last_eval_delta_pct REAL,
                        activation_count INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS skill_eval_runs (
                        eval_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        tile_id TEXT NOT NULL,
                        tile_name TEXT NOT NULL,
                        tile_version TEXT NOT NULL,
                        baseline_pass_rate REAL NOT NULL,
                        with_skill_pass_rate REAL NOT NULL,
                        delta_success_pct REAL NOT NULL,
                        baseline_avg_tokens INTEGER NOT NULL,
                        with_skill_avg_tokens INTEGER NOT NULL,
                        delta_tokens INTEGER NOT NULL,
                        baseline_avg_turns REAL NOT NULL,
                        with_skill_avg_turns REAL NOT NULL,
                        delta_turns REAL NOT NULL,
                        verdict TEXT NOT NULL,
                        scenarios_json TEXT NOT NULL,
                        evaluated_at TEXT NOT NULL
                    )
                    """
                )
                self._conn.commit()

        await asyncio.to_thread(_init)

    async def close(self) -> None:
        """Close underlying SQLite connection safely."""

        def _close() -> None:
            with self._lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SQLiteSkillRegistryStore not initialized")
        return self._conn

    @staticmethod
    def _row_to_tile(row: sqlite3.Row) -> SkillTileRecord:
        return SkillTileRecord(
            tile_id=str(row["tile_id"]),
            tenant_id=str(row["tenant_id"]),
            name=str(row["name"]),
            version=str(row["version"]),
            kind=str(row["kind"]),
            description=str(row["description"]),
            instructions=str(row["instructions"]),
            paths=json.loads(row["paths_json"]),
            triggers=json.loads(row["triggers_json"]),
            dependencies=json.loads(row["dependencies_json"]),
            tags=json.loads(row["tags_json"]),
            author=str(row["author"]),
            sha256=str(row["sha256"]),
            status=str(row["status"]),
            lint_score=int(row["lint_score"]),
            security_clean=bool(row["security_clean"]),
            last_eval_delta_pct=(
                float(row["last_eval_delta_pct"])
                if row["last_eval_delta_pct"] is not None
                else None
            ),
            activation_count=int(row["activation_count"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _row_to_eval(row: sqlite3.Row) -> SkillEvalRunRecord:
        return SkillEvalRunRecord(
            eval_id=str(row["eval_id"]),
            tenant_id=str(row["tenant_id"]),
            tile_id=str(row["tile_id"]),
            tile_name=str(row["tile_name"]),
            tile_version=str(row["tile_version"]),
            baseline_pass_rate=float(row["baseline_pass_rate"]),
            with_skill_pass_rate=float(row["with_skill_pass_rate"]),
            delta_success_pct=float(row["delta_success_pct"]),
            baseline_avg_tokens=int(row["baseline_avg_tokens"]),
            with_skill_avg_tokens=int(row["with_skill_avg_tokens"]),
            delta_tokens=int(row["delta_tokens"]),
            baseline_avg_turns=float(row["baseline_avg_turns"]),
            with_skill_avg_turns=float(row["with_skill_avg_turns"]),
            delta_turns=float(row["delta_turns"]),
            verdict=str(row["verdict"]),
            scenarios=json.loads(row["scenarios_json"]),
            evaluated_at=str(row["evaluated_at"]),
        )

    async def ensure_seeded(self, tenant_id: str) -> bool:
        """Idempotently seed curated default Skills, Rules, Playbooks & Library Usage Specs."""
        lock = self._seed_locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            existing = await self.list_tiles(tenant_id=tenant_id)
            if existing:
                return False
            for tile in seed_default_tiles(tenant_id):
                await self.upsert_tile(tile)
            return True

    async def upsert_tile(self, tile: SkillTileRecord) -> SkillTileRecord:
        """Insert or update a tenant-scoped Skill Tile."""
        tile.updated_at = now_iso()
        tile.sha256 = compute_tile_sha256(tile.name, tile.version, tile.kind, tile.instructions)

        def _op() -> None:
            with self._lock:
                conn = self._require_conn()
                conn.execute(
                    """
                    INSERT INTO skill_tiles (
                        tile_id, tenant_id, name, version, kind, description, instructions,
                        paths_json, triggers_json, dependencies_json, tags_json, author, sha256,
                        status, lint_score, security_clean, last_eval_delta_pct,
                        activation_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(tile_id) DO UPDATE SET
                        name=excluded.name,
                        version=excluded.version,
                        kind=excluded.kind,
                        description=excluded.description,
                        instructions=excluded.instructions,
                        paths_json=excluded.paths_json,
                        triggers_json=excluded.triggers_json,
                        dependencies_json=excluded.dependencies_json,
                        tags_json=excluded.tags_json,
                        author=excluded.author,
                        sha256=excluded.sha256,
                        status=excluded.status,
                        lint_score=excluded.lint_score,
                        security_clean=excluded.security_clean,
                        last_eval_delta_pct=excluded.last_eval_delta_pct,
                        activation_count=excluded.activation_count,
                        updated_at=excluded.updated_at
                    """,
                    (
                        tile.tile_id,
                        tile.tenant_id,
                        tile.name,
                        tile.version,
                        tile.kind,
                        tile.description,
                        tile.instructions,
                        json.dumps(tile.paths),
                        json.dumps(tile.triggers),
                        json.dumps(tile.dependencies),
                        json.dumps(tile.tags),
                        tile.author,
                        tile.sha256,
                        tile.status,
                        tile.lint_score,
                        1 if tile.security_clean else 0,
                        tile.last_eval_delta_pct,
                        tile.activation_count,
                        tile.created_at,
                        tile.updated_at,
                    ),
                )
                conn.commit()

        await asyncio.to_thread(_op)
        return tile

    async def list_tiles(
        self,
        *,
        tenant_id: str,
        kind: str | None = None,
        status: str | None = None,
        query: str = "",
    ) -> list[SkillTileRecord]:
        """List tenant-scoped Context Tiles with optional kind/status/search filters."""

        def _op() -> list[SkillTileRecord]:
            with self._lock:
                conn = self._require_conn()
                rows = conn.execute(
                    "SELECT * FROM skill_tiles WHERE tenant_id = ? ORDER BY name ASC, version DESC",
                    (tenant_id,),
                ).fetchall()
                tiles = [self._row_to_tile(r) for r in rows]
                if kind:
                    tiles = [t for t in tiles if t.kind == kind]
                if status:
                    tiles = [t for t in tiles if t.status == status]
                needle = query.strip().lower()
                if needle:
                    tiles = [
                        t
                        for t in tiles
                        if needle in t.name.lower()
                        or needle in t.description.lower()
                        or any(needle in tg.lower() for tg in t.tags)
                    ]
                return tiles

        return await asyncio.to_thread(_op)

    async def get_tile(self, tile_id: str, *, tenant_id: str) -> SkillTileRecord | None:
        """Fetch a single Context Tile by ``tile_id`` or ``name`` within ``tenant_id``."""

        def _op() -> SkillTileRecord | None:
            with self._lock:
                conn = self._require_conn()
                row = conn.execute(
                    "SELECT * FROM skill_tiles WHERE tenant_id = ? AND (tile_id = ? OR name = ?)",
                    (tenant_id, tile_id, tile_id),
                ).fetchone()
                return self._row_to_tile(row) if row is not None else None

        return await asyncio.to_thread(_op)

    async def delete_tile(self, tile_id: str, *, tenant_id: str) -> bool:
        """Delete a Context Tile by ``tile_id`` within ``tenant_id``."""

        def _op() -> bool:
            with self._lock:
                conn = self._require_conn()
                cur = conn.execute(
                    "DELETE FROM skill_tiles WHERE tenant_id = ? AND tile_id = ?",
                    (tenant_id, tile_id),
                )
                conn.commit()
                return cur.rowcount > 0

        return await asyncio.to_thread(_op)

    async def increment_activation(self, tile_id: str, *, tenant_id: str) -> int:
        """Increment real-world activation counter for telemetry tracking."""

        def _op() -> int:
            with self._lock:
                conn = self._require_conn()
                conn.execute(
                    """
                    UPDATE skill_tiles
                    SET activation_count = activation_count + 1, updated_at = ?
                    WHERE tenant_id = ? AND tile_id = ?
                    """,
                    (now_iso(), tenant_id, tile_id),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT activation_count FROM skill_tiles WHERE tenant_id = ? AND tile_id = ?",
                    (tenant_id, tile_id),
                ).fetchone()
                return int(row["activation_count"]) if row is not None else 0

        return await asyncio.to_thread(_op)

    async def record_eval_run(self, run: SkillEvalRunRecord) -> SkillEvalRunRecord:
        """Persist an empirical Baseline vs. With-Skill task evaluation run."""

        def _op() -> None:
            with self._lock:
                conn = self._require_conn()
                conn.execute(
                    """
                    INSERT INTO skill_eval_runs (
                        eval_id, tenant_id, tile_id, tile_name, tile_version,
                        baseline_pass_rate, with_skill_pass_rate, delta_success_pct,
                        baseline_avg_tokens, with_skill_avg_tokens, delta_tokens,
                        baseline_avg_turns, with_skill_avg_turns, delta_turns,
                        verdict, scenarios_json, evaluated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run.eval_id,
                        run.tenant_id,
                        run.tile_id,
                        run.tile_name,
                        run.tile_version,
                        run.baseline_pass_rate,
                        run.with_skill_pass_rate,
                        run.delta_success_pct,
                        run.baseline_avg_tokens,
                        run.with_skill_avg_tokens,
                        run.delta_tokens,
                        run.baseline_avg_turns,
                        run.with_skill_avg_turns,
                        run.delta_turns,
                        run.verdict,
                        json.dumps(run.scenarios),
                        run.evaluated_at,
                    ),
                )
                conn.commit()

        await asyncio.to_thread(_op)
        return run

    async def list_eval_runs(
        self, *, tenant_id: str, tile_id: str | None = None, limit: int = 25
    ) -> list[SkillEvalRunRecord]:
        """List empirical skill evaluation runs ordered by most recent first."""

        def _op() -> list[SkillEvalRunRecord]:
            with self._lock:
                conn = self._require_conn()
                if tile_id:
                    rows = conn.execute(
                        """
                        SELECT * FROM skill_eval_runs
                        WHERE tenant_id = ? AND tile_id = ?
                        ORDER BY evaluated_at DESC LIMIT ?
                        """,
                        (tenant_id, tile_id, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT * FROM skill_eval_runs
                        WHERE tenant_id = ?
                        ORDER BY evaluated_at DESC LIMIT ?
                        """,
                        (tenant_id, limit),
                    ).fetchall()
                return [self._row_to_eval(r) for r in rows]

        return await asyncio.to_thread(_op)


class PostgresSkillRegistryStore:
    """Async PostgreSQL 16 + RLS (``app.current_tenant``) store for Skill Registry (Wave 17)."""

    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 5) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._pool: Any = None
        self._seed_locks: dict[str, asyncio.Lock] = {}

    async def initialize(self) -> None:
        """Open psycopg async connection pool and ensure schema exists."""
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(
            self._dsn, min_size=self._min_size, max_size=self._max_size, open=False
        )
        await self._pool.open()
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS skill_tiles (
                    tile_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    version TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    description TEXT NOT NULL,
                    instructions TEXT NOT NULL,
                    paths_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    triggers_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    dependencies_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    tags_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    author TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    lint_score INTEGER NOT NULL DEFAULT 0,
                    security_clean BOOLEAN NOT NULL DEFAULT TRUE,
                    last_eval_delta_pct DOUBLE PRECISION,
                    activation_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS skill_eval_runs (
                    eval_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    tile_id TEXT NOT NULL,
                    tile_name TEXT NOT NULL,
                    tile_version TEXT NOT NULL,
                    baseline_pass_rate DOUBLE PRECISION NOT NULL,
                    with_skill_pass_rate DOUBLE PRECISION NOT NULL,
                    delta_success_pct DOUBLE PRECISION NOT NULL,
                    baseline_avg_tokens INTEGER NOT NULL,
                    with_skill_avg_tokens INTEGER NOT NULL,
                    delta_tokens INTEGER NOT NULL,
                    baseline_avg_turns DOUBLE PRECISION NOT NULL,
                    with_skill_avg_turns DOUBLE PRECISION NOT NULL,
                    delta_turns DOUBLE PRECISION NOT NULL,
                    verdict TEXT NOT NULL,
                    scenarios_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    evaluated_at TEXT NOT NULL
                )
                """
            )
            await conn.commit()

    async def close(self) -> None:
        """Close the PostgreSQL connection pool gracefully."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @staticmethod
    def _decode_json_list(val: Any) -> list[Any]:
        if isinstance(val, list):
            return val
        if isinstance(val, str):
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        return []

    def _row_to_tile(self, row: tuple[Any, ...]) -> SkillTileRecord:
        return SkillTileRecord(
            tile_id=str(row[0]),
            tenant_id=str(row[1]),
            name=str(row[2]),
            version=str(row[3]),
            kind=str(row[4]),
            description=str(row[5]),
            instructions=str(row[6]),
            paths=self._decode_json_list(row[7]),
            triggers=self._decode_json_list(row[8]),
            dependencies=self._decode_json_list(row[9]),
            tags=self._decode_json_list(row[10]),
            author=str(row[11]),
            sha256=str(row[12]),
            status=str(row[13]),
            lint_score=int(row[14]),
            security_clean=bool(row[15]),
            last_eval_delta_pct=float(row[16]) if row[16] is not None else None,
            activation_count=int(row[17]),
            created_at=str(row[18]),
            updated_at=str(row[19]),
        )

    def _row_to_eval(self, row: tuple[Any, ...]) -> SkillEvalRunRecord:
        return SkillEvalRunRecord(
            eval_id=str(row[0]),
            tenant_id=str(row[1]),
            tile_id=str(row[2]),
            tile_name=str(row[3]),
            tile_version=str(row[4]),
            baseline_pass_rate=float(row[5]),
            with_skill_pass_rate=float(row[6]),
            delta_success_pct=float(row[7]),
            baseline_avg_tokens=int(row[8]),
            with_skill_avg_tokens=int(row[9]),
            delta_tokens=int(row[10]),
            baseline_avg_turns=float(row[11]),
            with_skill_avg_turns=float(row[12]),
            delta_turns=float(row[13]),
            verdict=str(row[14]),
            scenarios=self._decode_json_list(row[15]),
            evaluated_at=str(row[16]),
        )

    async def ensure_seeded(self, tenant_id: str) -> bool:
        """Idempotently seed default tiles under RLS for ``tenant_id``."""
        lock = self._seed_locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            if await self.list_tiles(tenant_id=tenant_id):
                return False
            for tile in seed_default_tiles(tenant_id):
                await self.upsert_tile(tile)
            return True

    async def upsert_tile(self, tile: SkillTileRecord) -> SkillTileRecord:
        """Insert or update a tenant-scoped Skill Tile in PostgreSQL under RLS."""
        tile.updated_at = now_iso()
        tile.sha256 = compute_tile_sha256(tile.name, tile.version, tile.kind, tile.instructions)
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tile.tenant_id,)
                )
                await conn.execute(
                    """
                    INSERT INTO skill_tiles (
                        tile_id, tenant_id, name, version, kind, description, instructions,
                        paths_json, triggers_json, dependencies_json, tags_json, author, sha256,
                        status, lint_score, security_clean, last_eval_delta_pct,
                        activation_count, created_at, updated_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT(tile_id) DO UPDATE SET
                        name=EXCLUDED.name, version=EXCLUDED.version, kind=EXCLUDED.kind,
                        description=EXCLUDED.description, instructions=EXCLUDED.instructions,
                        paths_json=EXCLUDED.paths_json, triggers_json=EXCLUDED.triggers_json,
                        dependencies_json=EXCLUDED.dependencies_json, tags_json=EXCLUDED.tags_json,
                        author=EXCLUDED.author, sha256=EXCLUDED.sha256, status=EXCLUDED.status,
                        lint_score=EXCLUDED.lint_score, security_clean=EXCLUDED.security_clean,
                        last_eval_delta_pct=EXCLUDED.last_eval_delta_pct,
                        activation_count=EXCLUDED.activation_count, updated_at=EXCLUDED.updated_at
                    """,
                    (
                        tile.tile_id,
                        tile.tenant_id,
                        tile.name,
                        tile.version,
                        tile.kind,
                        tile.description,
                        tile.instructions,
                        json.dumps(tile.paths),
                        json.dumps(tile.triggers),
                        json.dumps(tile.dependencies),
                        json.dumps(tile.tags),
                        tile.author,
                        tile.sha256,
                        tile.status,
                        tile.lint_score,
                        tile.security_clean,
                        tile.last_eval_delta_pct,
                        tile.activation_count,
                        tile.created_at,
                        tile.updated_at,
                    ),
                )
        return tile

    async def list_tiles(
        self,
        *,
        tenant_id: str,
        kind: str | None = None,
        status: str | None = None,
        query: str = "",
    ) -> list[SkillTileRecord]:
        """List tenant-scoped Context Tiles from PostgreSQL under RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT * FROM skill_tiles WHERE tenant_id = %s ORDER BY name ASC",
                    (tenant_id,),
                )
                rows = await cur.fetchall()
        tiles = [self._row_to_tile(r) for r in rows]
        if kind:
            tiles = [t for t in tiles if t.kind == kind]
        if status:
            tiles = [t for t in tiles if t.status == status]
        needle = query.strip().lower()
        if needle:
            tiles = [
                t
                for t in tiles
                if needle in t.name.lower()
                or needle in t.description.lower()
                or any(needle in tg.lower() for tg in t.tags)
            ]
        return tiles

    async def get_tile(self, tile_id: str, *, tenant_id: str) -> SkillTileRecord | None:
        """Fetch a single Context Tile under RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "SELECT * FROM skill_tiles "
                    "WHERE tenant_id = %s AND (tile_id = %s OR name = %s)",
                    (tenant_id, tile_id, tile_id),
                )
                row = await cur.fetchone()
        return self._row_to_tile(row) if row is not None else None

    async def delete_tile(self, tile_id: str, *, tenant_id: str) -> bool:
        """Delete a Context Tile under RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    "DELETE FROM skill_tiles WHERE tenant_id = %s AND tile_id = %s",
                    (tenant_id, tile_id),
                )
                return bool(cur.rowcount and cur.rowcount > 0)

    async def increment_activation(self, tile_id: str, *, tenant_id: str) -> int:
        """Increment activation counter under RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                cur = await conn.execute(
                    """
                    UPDATE skill_tiles
                    SET activation_count = activation_count + 1, updated_at = %s
                    WHERE tenant_id = %s AND tile_id = %s
                    RETURNING activation_count
                    """,
                    (now_iso(), tenant_id, tile_id),
                )
                row = await cur.fetchone()
                return int(row[0]) if row is not None else 0

    async def record_eval_run(self, run: SkillEvalRunRecord) -> SkillEvalRunRecord:
        """Persist an empirical skill evaluation run under RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (run.tenant_id,)
                )
                await conn.execute(
                    """
                    INSERT INTO skill_eval_runs (
                        eval_id, tenant_id, tile_id, tile_name, tile_version,
                        baseline_pass_rate, with_skill_pass_rate, delta_success_pct,
                        baseline_avg_tokens, with_skill_avg_tokens, delta_tokens,
                        baseline_avg_turns, with_skill_avg_turns, delta_turns,
                        verdict, scenarios_json, evaluated_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s
                    )
                    """,
                    (
                        run.eval_id,
                        run.tenant_id,
                        run.tile_id,
                        run.tile_name,
                        run.tile_version,
                        run.baseline_pass_rate,
                        run.with_skill_pass_rate,
                        run.delta_success_pct,
                        run.baseline_avg_tokens,
                        run.with_skill_avg_tokens,
                        run.delta_tokens,
                        run.baseline_avg_turns,
                        run.with_skill_avg_turns,
                        run.delta_turns,
                        run.verdict,
                        json.dumps(run.scenarios),
                        run.evaluated_at,
                    ),
                )
        return run

    async def list_eval_runs(
        self, *, tenant_id: str, tile_id: str | None = None, limit: int = 25
    ) -> list[SkillEvalRunRecord]:
        """List empirical skill evaluation runs under RLS."""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.current_tenant', %s, true)", (tenant_id,)
                )
                if tile_id:
                    cur = await conn.execute(
                        """
                        SELECT * FROM skill_eval_runs
                        WHERE tenant_id = %s AND tile_id = %s
                        ORDER BY evaluated_at DESC LIMIT %s
                        """,
                        (tenant_id, tile_id, limit),
                    )
                else:
                    cur = await conn.execute(
                        """
                        SELECT * FROM skill_eval_runs
                        WHERE tenant_id = %s
                        ORDER BY evaluated_at DESC LIMIT %s
                        """,
                        (tenant_id, limit),
                    )
                rows = await cur.fetchall()
        return [self._row_to_eval(r) for r in rows]


__all__ = [
    "PostgresSkillRegistryStore",
    "SQLiteSkillRegistryStore",
    "SkillEvalRunRecord",
    "SkillTileRecord",
    "TileLintReport",
    "TileSecurityScanReport",
    "VALID_TILE_KINDS",
    "VALID_TILE_STATUSES",
    "compute_tile_sha256",
    "discover_repo_tiles",
    "install_tile_to_repo",
    "lint_skill_tile",
    "new_eval_id",
    "new_tile_id",
    "scan_skill_tile_security",
    "seed_default_tiles",
]
