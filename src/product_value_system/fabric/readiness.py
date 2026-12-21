"""Repository Agent Readiness Grader — 7 Pillars & Levels 1–4 (Wave 16 / v5.7.0).

Inspired by Factory.ai's Agent Readiness Framework, deterministically evaluates whether a
repository is structured for safe, high-autonomy AI agent execution across 7 pillars:
1. Style & Linting
2. Testing Infrastructure
3. Documentation & Context (``AGENTS.md``, README, docs, skills)
4. Development Environment Reproducibility
5. CI/CD Pipelines & Automated Quality Gates
6. Code Health & Modularity
7. Security & Secrets Management
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PillarScore:
    """Deterministic readiness score and actionable gaps for one Agent Readiness pillar."""

    pillar_id: str
    title: str
    score: int  # 0..100
    status: str  # "strong" | "moderate" | "weak"
    evidence: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()
    remediations: tuple[dict[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize pillar score to a JSON-safe dictionary."""
        return {
            "pillar_id": self.pillar_id,
            "title": self.title,
            "score": self.score,
            "status": self.status,
            "evidence": list(self.evidence),
            "gaps": list(self.gaps),
            "remediations": [dict(r) for r in self.remediations],
        }


@dataclass(frozen=True)
class ReadinessReport:
    """Complete 7-pillar Agent Readiness assessment for a repository."""

    repo_name: str
    repo_root: str
    overall_score: int
    maturity_level: str  # L1_UNSTRUCTURED | L2_ADHOC | L3_STRUCTURED | L4_AUTONOMOUS
    maturity_label: str
    evaluated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    pillars: tuple[PillarScore, ...] = ()
    remediation_actions: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize readiness report to a JSON-safe dictionary."""
        return {
            "repo_name": self.repo_name,
            "repo_root": self.repo_root,
            "overall_score": self.overall_score,
            "maturity_level": self.maturity_level,
            "maturity_label": self.maturity_label,
            "evaluated_at": self.evaluated_at,
            "pillars": [p.to_dict() for p in self.pillars],
            "remediation_actions": [dict(a) for a in self.remediation_actions],
        }


def _status_from_score(score: int) -> str:
    if score >= 80:
        return "strong"
    if score >= 50:
        return "moderate"
    return "weak"


def _maturity_from_score(score: int) -> tuple[str, str]:
    if score >= 85:
        return "L4_AUTONOMOUS", "Level 4 — Autonomous Guardrailed"
    if score >= 65:
        return "L3_STRUCTURED", "Level 3 — Structured Baseline"
    if score >= 40:
        return "L2_ADHOC", "Level 2 — Ad-Hoc Prompted"
    return "L1_UNSTRUCTURED", "Level 1 — Unstructured"


def _has_any(root: Path, candidates: tuple[str, ...]) -> list[str]:
    return [rel for rel in candidates if (root / rel).exists()]


def _score_style_linting(root: Path) -> PillarScore:
    evidence: list[str] = []
    gaps: list[str] = []
    rems: list[dict[str, str]] = []
    score = 0

    lint_files = _has_any(
        root,
        (
            "pyproject.toml",
            "ruff.toml",
            ".ruff.toml",
            ".flake8",
            ".eslintrc.json",
            "eslint.config.mjs",
            "web/eslint.config.mjs",
            ".prettierrc",
            ".editorconfig",
        ),
    )
    if lint_files:
        score += 45
        evidence.append(f"Linter/formatter configs: {', '.join(lint_files[:4])}")
    else:
        gaps.append("No automated linter/formatter configuration detected")
        rems.append(
            {
                "title": "Add automated linter configuration (Ruff / ESLint)",
                "priority": "P1",
                "pillar": "style_linting",
            }
        )

    if (root / ".pvs" / "validation.yaml").exists() or (root / "Makefile").exists():
        score += 30
        evidence.append("Deterministic local validation manifest present")
    else:
        gaps.append("Missing .pvs/validation.yaml for Inner Loop checks")
        rems.append(
            {
                "title": "Run `pvs init --factory` to generate .pvs/validation.yaml",
                "priority": "P1",
                "pillar": "style_linting",
            }
        )

    if _has_any(root, (".pre-commit-config.yaml", "scripts/pre-commit-secret-scan.py")):
        score += 25
        evidence.append("Pre-commit hooks configured")
    else:
        gaps.append("No pre-commit guardrails detected")

    return PillarScore(
        pillar_id="style_linting",
        title="Style & Linting",
        score=min(100, score),
        status=_status_from_score(min(100, score)),
        evidence=tuple(evidence),
        gaps=tuple(gaps),
        remediations=tuple(rems),
    )


def _score_testing(root: Path) -> PillarScore:
    evidence: list[str] = []
    gaps: list[str] = []
    rems: list[dict[str, str]] = []
    score = 0

    test_dirs = _has_any(root, ("tests", "test", "web/src/__tests__", "web/e2e"))
    if test_dirs:
        score += 45
        evidence.append(f"Test suites detected: {', '.join(test_dirs)}")
    else:
        gaps.append("No automated test directory found")
        rems.append(
            {
                "title": "Establish deterministic unit test suite (tests/)",
                "priority": "P0",
                "pillar": "testing_infrastructure",
            }
        )

    runners = _has_any(
        root,
        ("pytest.ini", "web/vitest.config.ts", "web/playwright.config.ts", "jest.config.js"),
    )
    if runners:
        score += 35
        evidence.append(f"Test runners configured: {', '.join(runners[:3])}")
    else:
        gaps.append("Missing explicit test runner config (pytest.ini / vitest / playwright)")

    has_e2e = (root / "web" / "playwright.config.ts").exists()
    if has_e2e or (root / "tests" / "integration").exists():
        score += 20
        evidence.append("Integration / E2E verification layer present")
    else:
        gaps.append("No integration or browser E2E suite detected")

    return PillarScore(
        pillar_id="testing_infrastructure",
        title="Testing Infrastructure",
        score=min(100, score),
        status=_status_from_score(min(100, score)),
        evidence=tuple(evidence),
        gaps=tuple(gaps),
        remediations=tuple(rems),
    )


def _score_docs_context(root: Path) -> PillarScore:
    evidence: list[str] = []
    gaps: list[str] = []
    rems: list[dict[str, str]] = []
    score = 0

    if (root / "AGENTS.md").exists():
        score += 35
        evidence.append("Root AGENTS.md agent contract present")
    else:
        gaps.append("Missing root AGENTS.md with repo rules and build commands")
        rems.append(
            {
                "title": "Generate root AGENTS.md via `pvs init --factory`",
                "priority": "P0",
                "pillar": "docs_and_context",
            }
        )

    if (root / "README.md").exists():
        score += 20
        evidence.append("README.md present")
    else:
        gaps.append("Missing README.md")

    if (root / "factory.yaml").exists() or (root / ".pvs" / "review-rules.yaml").exists():
        score += 25
        evidence.append("Factory as Code / review-rules manifest present")
    else:
        gaps.append("Missing factory.yaml Open Factory Spec")
        rems.append(
            {
                "title": "Create factory.yaml defining stages, workers, and playbooks",
                "priority": "P1",
                "pillar": "docs_and_context",
            }
        )

    skills_dir = root / ".pvs" / "skills"
    skill_count = len(list(skills_dir.glob("*/SKILL.md"))) if skills_dir.is_dir() else 0
    if skill_count > 0 or (root / "docs").is_dir():
        score += 20
        evidence.append(f"Documentation & {skill_count} procedural skill(s) discovered")
    else:
        gaps.append("No docs/ or .pvs/skills/*/SKILL.md guidance available")

    return PillarScore(
        pillar_id="docs_and_context",
        title="Documentation & Agent Context",
        score=min(100, score),
        status=_status_from_score(min(100, score)),
        evidence=tuple(evidence),
        gaps=tuple(gaps),
        remediations=tuple(rems),
    )


def _score_dev_environment(root: Path) -> PillarScore:
    evidence: list[str] = []
    gaps: list[str] = []
    rems: list[dict[str, str]] = []
    score = 0

    containers = _has_any(
        root, ("Dockerfile", "docker-compose.yml", "docker-compose.yaml", ".devcontainer")
    )
    if containers:
        score += 45
        evidence.append(f"Containerized runtime: {', '.join(containers[:3])}")
    else:
        gaps.append("No Dockerfile or devcontainer for reproducible sandbox execution")
        rems.append(
            {
                "title": "Add reproducible Dockerfile / devcontainer for sandbox runs",
                "priority": "P1",
                "pillar": "dev_environment",
            }
        )

    locks = _has_any(
        root,
        (
            "requirements.lock",
            "poetry.lock",
            "uv.lock",
            "web/package-lock.json",
            "package-lock.json",
        ),
    )
    if locks:
        score += 35
        evidence.append(f"Pinned dependency lockfiles: {', '.join(locks[:3])}")
    else:
        gaps.append("Missing pinned dependency lockfile (requirements.lock / package-lock.json)")

    if _has_any(root, ("scripts/setup_dev_env.sh", "scripts/dev-platform.ps1", "Makefile")):
        score += 20
        evidence.append("One-command local bootstrap script available")

    return PillarScore(
        pillar_id="dev_environment",
        title="Development Environment",
        score=min(100, score),
        status=_status_from_score(min(100, score)),
        evidence=tuple(evidence),
        gaps=tuple(gaps),
        remediations=tuple(rems),
    )


def _score_ci_cd(root: Path) -> PillarScore:
    evidence: list[str] = []
    gaps: list[str] = []
    rems: list[dict[str, str]] = []
    score = 0

    gh_dir = root / ".github" / "workflows"
    workflows = list(gh_dir.glob("*.yml")) + list(gh_dir.glob("*.yaml")) if gh_dir.is_dir() else []
    if workflows or (root / ".gitlab-ci.yml").exists():
        score += 60
        evidence.append(f"CI/CD pipelines detected ({len(workflows) or 1} workflow file(s))")
    else:
        gaps.append("No automated CI/CD workflow found")
        rems.append(
            {
                "title": "Configure automated CI workflow running lint and tests on PRs",
                "priority": "P0",
                "pillar": "ci_cd_pipelines",
            }
        )

    if len(workflows) >= 2:
        score += 20
        evidence.append("Multi-stage quality/security CI matrix active")
    if (root / "deploy" / "helm").is_dir() or (root / "deploy" / "terraform").is_dir():
        score += 20
        evidence.append("Infrastructure-as-Code deployment manifests present")

    return PillarScore(
        pillar_id="ci_cd_pipelines",
        title="CI/CD Pipelines",
        score=min(100, score),
        status=_status_from_score(min(100, score)),
        evidence=tuple(evidence),
        gaps=tuple(gaps),
        remediations=tuple(rems),
    )


def _score_code_health(root: Path) -> PillarScore:
    evidence: list[str] = []
    gaps: list[str] = []
    rems: list[dict[str, str]] = []
    score = 40  # neutral baseline when no metrics artifact exists

    baseline = root / "config" / "quality_baseline.json"
    if baseline.exists():
        try:
            data = json.loads(baseline.read_text(encoding="utf-8"))
            avg_cc = float(data.get("average_complexity", 10.0))
            max_cc = int(data.get("max_complexity", 50))
            mut = data.get("mutation_score")
            score = 50
            if avg_cc <= 6.0:
                score += 25
                evidence.append(f"Low average cyclomatic complexity (avg_cc={avg_cc:.2f})")
            else:
                gaps.append(f"Elevated average complexity (avg_cc={avg_cc:.2f})")
            if max_cc <= 40:
                score += 15
                evidence.append(f"Zero Grade-F complexity hotspots (max_cc={max_cc})")
            else:
                gaps.append(f"Grade-F complexity hotspot detected (max_cc={max_cc})")
            if isinstance(mut, (int, float)) and mut >= 75.0:
                score += 10
                evidence.append(f"Mutation testing gate passed ({mut:.1f}%)")
        except Exception:
            gaps.append("Malformed config/quality_baseline.json")
    else:
        if (root / "src").is_dir():
            score = 65
            evidence.append("Modular src/ package layout detected")
        gaps.append("No tracked complexity/quality baseline (config/quality_baseline.json)")
        rems.append(
            {
                "title": "Enable Radon complexity baseline & CI quality gates",
                "priority": "P2",
                "pillar": "code_health_modularity",
            }
        )

    return PillarScore(
        pillar_id="code_health_modularity",
        title="Code Health & Modularity",
        score=min(100, score),
        status=_status_from_score(min(100, score)),
        evidence=tuple(evidence),
        gaps=tuple(gaps),
        remediations=tuple(rems),
    )


def _score_security_secrets(root: Path) -> PillarScore:
    evidence: list[str] = []
    gaps: list[str] = []
    rems: list[dict[str, str]] = []
    score = 0

    if (root / ".gitignore").exists():
        score += 30
        evidence.append(".gitignore present")
    else:
        gaps.append("Missing .gitignore risking accidental secret commits")
        rems.append(
            {
                "title": "Add .gitignore blocking .env and credential files",
                "priority": "P0",
                "pillar": "security_and_secrets",
            }
        )

    if _has_any(root, ("policies", ".pvs/policy.cedar", "docs/SECURITY.md", ".github/SECURITY.md")):
        score += 35
        evidence.append("Authorization policies & security disclosure policy present")
    else:
        gaps.append("Missing Cedar/RBAC policy-as-code or SECURITY.md")

    if _has_any(
        root,
        (
            "tests/security",
            "scripts/pre-commit-secret-scan.py",
            ".github/workflows/security.yml",
        ),
    ):
        score += 35
        evidence.append("Automated secret detection & security test suite present")
    else:
        gaps.append("No automated secret scanner or security test suite detected")
        rems.append(
            {
                "title": "Enable HybridSecretDetector pre-commit & CI security scans",
                "priority": "P0",
                "pillar": "security_and_secrets",
            }
        )

    return PillarScore(
        pillar_id="security_and_secrets",
        title="Security & Secrets Management",
        score=min(100, score),
        status=_status_from_score(min(100, score)),
        evidence=tuple(evidence),
        gaps=tuple(gaps),
        remediations=tuple(rems),
    )


class RepositoryReadinessGrader:
    """Evaluates repository preparedness for autonomous AI software factory agents."""

    def grade(self, repo_root: Path | str) -> ReadinessReport:
        """Scan ``repo_root`` across all 7 Agent Readiness pillars and compute L1–L4 level."""
        root = Path(repo_root).resolve()
        pillars = (
            _score_style_linting(root),
            _score_testing(root),
            _score_docs_context(root),
            _score_dev_environment(root),
            _score_ci_cd(root),
            _score_code_health(root),
            _score_security_secrets(root),
        )
        overall = round(sum(p.score for p in pillars) / len(pillars))
        level, label = _maturity_from_score(overall)
        ordered_rems: list[dict[str, Any]] = []
        for pillar in sorted(pillars, key=lambda p: p.score):
            for rem in pillar.remediations:
                ordered_rems.append({**rem, "current_pillar_score": pillar.score})
        return ReadinessReport(
            repo_name=root.name,
            repo_root=str(root),
            overall_score=overall,
            maturity_level=level,
            maturity_label=label,
            pillars=pillars,
            remediation_actions=tuple(ordered_rems),
        )


__all__ = [
    "PillarScore",
    "ReadinessReport",
    "RepositoryReadinessGrader",
]
