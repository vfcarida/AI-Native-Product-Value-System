"""Zero-FDE Factory Initializer (``pvs init --factory``), ``factory.yaml`` & AI Playbooks (Wave 16).

Combines Overcut's zero-FDE onboarding (``npx overcut init`` + ready-to-run AI Playbooks)
with Warp's declarative ``factory.yaml`` (Open Factory Spec) and visual Blueprint DAG graph
synthesis.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

AI_PLAYBOOKS_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "playbook_id": "keep-ci-green",
        "title": "Keep CI Green (Loop 2 Self-Healing)",
        "category": "Reliability",
        "trigger": "ci.workflow_failed",
        "description": (
            "Classifies deterministic CI regressions vs. infra flakes, applies bounded "
            "fixes (<=2 attempts), and never weakens tests or overwrites human commits."
        ),
        "workers": ["ci-classifier", "patch-builder", "inner-loop-verifier"],
        "hitl_mode": "auto_draft_pr",
        "budget_tier": "$",
    },
    {
        "playbook_id": "catch-bugs-before-merge",
        "title": "Catch Bugs Before Merge (Loop 3 Read-Only Review)",
        "category": "Quality",
        "trigger": "pr.opened_or_updated",
        "description": (
            "Runs the strict 5-tool read-only review harness scoped exclusively to "
            "changed diff lines with team rules from .pvs/review-rules.yaml."
        ),
        "workers": ["diff-reviewer", "security-guard"],
        "hitl_mode": "comment_only",
        "budget_tier": "$",
    },
    {
        "playbook_id": "review-comments-resolved",
        "title": "Review Comments, Resolved (Inline Diff Re-Prompt)",
        "category": "Velocity",
        "trigger": "pr.review_comment",
        "description": (
            "Reads inline PR comments, patches affected lines inside an isolated "
            "sandbox, re-runs Inner Loop checks, and pushes an updated commit."
        ),
        "workers": ["patch-builder", "inner-loop-verifier"],
        "hitl_mode": "human_merge",
        "budget_tier": "$$",
    },
    {
        "playbook_id": "cve-remediation",
        "title": "CVE & Dependency Security Remediation",
        "category": "Security",
        "trigger": "security.cve_detected",
        "description": (
            "Correlates Trivy/SBOM advisories with Context Graph blast radius, upgrades "
            "affected packages, runs full regression tests, and opens a Draft PR."
        ),
        "workers": ["security-analyst", "patch-builder", "inner-loop-verifier"],
        "hitl_mode": "appsec_quorum",
        "budget_tier": "$$",
    },
    {
        "playbook_id": "ticket-to-spec",
        "title": "Feature Request to Executable Spec & Board",
        "category": "Product",
        "trigger": "issue.labeled:pvs-ready",
        "description": (
            "Transforms a Jira/Linear ticket into a scored Executable Spec, runs "
            "4-Agent Review, drafts ADRs, and decomposes tasks onto the Delivery Board."
        ),
        "workers": ["product-architect", "4-agent-reviewer", "board-planner"],
        "hitl_mode": "pm_tech_lead_gate",
        "budget_tier": "$$",
    },
)


@dataclass(frozen=True)
class RepoStackProfile:
    """Auto-detected technical stack and validation profile for a repository."""

    repo_name: str
    stacks: tuple[str, ...]
    lint_command: str
    test_command: str
    typecheck_command: str
    has_agents_md: bool
    has_factory_yaml: bool
    has_validation_yaml: bool
    has_review_rules: bool
    has_ci_workflows: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize detected stack profile to a plain dictionary."""
        return {
            "repo_name": self.repo_name,
            "stacks": list(self.stacks),
            "lint_command": self.lint_command,
            "test_command": self.test_command,
            "typecheck_command": self.typecheck_command,
            "has_agents_md": self.has_agents_md,
            "has_factory_yaml": self.has_factory_yaml,
            "has_validation_yaml": self.has_validation_yaml,
            "has_review_rules": self.has_review_rules,
            "has_ci_workflows": self.has_ci_workflows,
        }


@dataclass(frozen=True)
class InitFactoryResult:
    """Outcome of a Zero-FDE ``pvs init --factory`` dry-run or write execution."""

    dry_run: bool
    profile: RepoStackProfile
    factory_yaml: str
    blueprint_graph: dict[str, Any]
    recommended_playbooks: tuple[dict[str, Any], ...] = ()
    files_planned: tuple[str, ...] = ()
    files_written: tuple[str, ...] = ()
    files_skipped: tuple[str, ...] = ()
    file_previews: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize initialization result to a JSON-safe dictionary."""
        return {
            "dry_run": self.dry_run,
            "profile": self.profile.to_dict(),
            "factory_yaml": self.factory_yaml,
            "blueprint_graph": self.blueprint_graph,
            "recommended_playbooks": [dict(p) for p in self.recommended_playbooks],
            "files_planned": list(self.files_planned),
            "files_written": list(self.files_written),
            "files_skipped": list(self.files_skipped),
            "file_previews": dict(self.file_previews),
        }


_STACK_FILE_PROBES: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("python", ("pyproject.toml", "requirements.txt"), False),
    ("typescript-node", ("package.json", "web/package.json"), False),
    ("go", ("go.mod",), False),
    ("rust", ("Cargo.toml",), False),
    ("docker", ("Dockerfile",), False),
    ("helm-k8s", ("deploy/helm",), True),
    ("terraform", ("deploy/terraform",), True),
)


def _detect_stacks(root: Path) -> tuple[str, ...]:
    """Detect repository technology stacks from canonical manifest files and directories."""
    stacks: list[str] = []
    for stack_name, candidates, is_dir in _STACK_FILE_PROBES:
        found = any(
            (root / rel).is_dir() if is_dir else (root / rel).exists() for rel in candidates
        )
        if found:
            stacks.append(stack_name)
    return tuple(stacks) if stacks else ("generic",)


def _default_stack_commands(stacks: tuple[str, ...]) -> tuple[str, str, str]:
    """Return ``(lint_command, typecheck_command, test_command)`` for detected stacks."""
    if "python" in stacks:
        return ("ruff check --line-length 100 src tests", "mypy src", "pytest -q")
    if "typescript-node" in stacks:
        return ("npm run lint", "npm run typecheck", "npm test")
    return ("echo 'configure lint'", "", "echo 'configure tests'")


def detect_repo_profile(repo_root: Path | str) -> RepoStackProfile:
    """Inspect ``repo_root`` to detect stacks, linters, test commands, and existing configs."""
    root = Path(repo_root).resolve()
    stacks = _detect_stacks(root)
    lint_cmd, type_cmd, test_cmd = _default_stack_commands(stacks)
    gh_dir = root / ".github" / "workflows"
    has_ci = (gh_dir.is_dir() and any(gh_dir.glob("*.y*ml"))) or (root / ".gitlab-ci.yml").exists()

    return RepoStackProfile(
        repo_name=root.name,
        stacks=stacks,
        lint_command=lint_cmd,
        test_command=test_cmd,
        typecheck_command=type_cmd,
        has_agents_md=(root / "AGENTS.md").exists(),
        has_factory_yaml=(root / "factory.yaml").exists(),
        has_validation_yaml=(root / ".pvs" / "validation.yaml").exists(),
        has_review_rules=(root / ".pvs" / "review-rules.yaml").exists(),
        has_ci_workflows=has_ci,
    )


def build_factory_yaml_dict(profile: RepoStackProfile) -> dict[str, Any]:
    """Synthesize a clean ``factory.yaml`` (Open Factory Spec) dictionary for ``profile``."""
    return {
        "apiVersion": "pvs.io/v1alpha1",
        "kind": "SoftwareFactory",
        "metadata": {
            "name": profile.repo_name,
            "stacks": list(profile.stacks),
            "control_plane": "pvs-agentic-idp",
        },
        "governance": {
            "budget_tier": "$$",
            "hitl_merge_policy": "human_only_draft_pr",
            "cedar_policy": "policies/agent_authorization.cedar",
            "sandbox_runtime": "gvisor",
        },
        "stages": [
            {
                "id": "intake",
                "title": "Intake & Context X-Ray",
                "worker": "context-architect",
                "type": "trigger",
                "next": ["spec-review"],
            },
            {
                "id": "spec-review",
                "title": "Spec Studio & 4-Agent Review",
                "worker": "4-agent-reviewer",
                "type": "policy",
                "next": ["build-sandbox"],
            },
            {
                "id": "build-sandbox",
                "title": "Sandboxed Build & Inner Loop",
                "worker": "pvs-blueprint-agent",
                "type": "ai",
                "commands": [profile.lint_command, profile.test_command],
                "next": ["readonly-review"],
            },
            {
                "id": "readonly-review",
                "title": "Loop 3 Read-Only Review & Green Lane",
                "worker": "diff-reviewer",
                "type": "hitl",
                "next": ["draft-pr-ship"],
            },
            {
                "id": "draft-pr-ship",
                "title": "Verified Draft PR & Causal Outcome Loop",
                "worker": "merge-queue-controller",
                "type": "action",
                "next": [],
            },
        ],
        "playbooks": [p["playbook_id"] for p in AI_PLAYBOOKS_CATALOG],
    }


def factory_yaml_to_blueprint_graph(spec: dict[str, Any]) -> dict[str, Any]:
    """Convert a parsed ``factory.yaml`` specification into ReactFlow nodes and edges."""
    stages = spec.get("stages")
    if not isinstance(stages, list):
        return {"nodes": [], "edges": []}

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for idx, st in enumerate(stages):
        if not isinstance(st, dict):
            continue
        sid = str(st.get("id") or f"stage_{idx}")
        nodes.append(
            {
                "id": sid,
                "type": str(st.get("type") or "ai"),
                "label": str(st.get("title") or sid),
                "worker": str(st.get("worker") or "agent"),
                "x": 40 + idx * 235,
                "y": 90 if idx % 2 == 0 else 170,
            }
        )
        next_targets = st.get("next") or []
        if isinstance(next_targets, list):
            for tgt in next_targets:
                edges.append(
                    {
                        "id": f"e-{sid}-{tgt}",
                        "source": sid,
                        "target": str(tgt),
                        "label": "next",
                    }
                )
    return {"nodes": nodes, "edges": edges}


def load_or_synthesize_factory_blueprint(repo_root: Path | str) -> dict[str, Any]:
    """Load existing ``factory.yaml`` or synthesize a live preview spec + Blueprint DAG graph."""
    root = Path(repo_root).resolve()
    profile = detect_repo_profile(root)
    yaml_path = root / "factory.yaml"
    if yaml_path.exists():
        raw_yaml = yaml_path.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw_yaml)
        spec_dict = parsed if isinstance(parsed, dict) else build_factory_yaml_dict(profile)
        source = "factory.yaml"
    else:
        spec_dict = build_factory_yaml_dict(profile)
        raw_yaml = yaml.safe_dump(spec_dict, sort_keys=False)
        source = "synthesized"

    return {
        "source": source,
        "profile": profile.to_dict(),
        "factory_yaml": raw_yaml,
        "spec": spec_dict,
        "blueprint_graph": factory_yaml_to_blueprint_graph(spec_dict),
        "playbooks": [dict(p) for p in AI_PLAYBOOKS_CATALOG],
    }


def _render_agents_md(profile: RepoStackProfile) -> str:
    stacks_str = ", ".join(profile.stacks)
    return (
        f"# AGENTS.md — {profile.repo_name}\n\n"
        f"## Repository Overview\n"
        f"- **Detected Stack**: `{stacks_str}`\n"
        f"- **Control Plane**: AI-Native Product Value System (`factory.yaml`)\n\n"
        f"## Deterministic Inner Loop Commands\n"
        f"- **Lint**: `{profile.lint_command}`\n"
        f"- **Typecheck**: `{profile.typecheck_command or 'N/A'}`\n"
        f"- **Test**: `{profile.test_command}`\n\n"
        f"## Agent Guardrails\n"
        f"- Never commit secrets, API keys, or `.env` files.\n"
        f"- Never weaken or delete existing tests to make CI pass.\n"
        f"- Keep cyclomatic complexity `<= 15` on all new or modified functions.\n"
        f"- Open Draft Pull Requests only; merges always require human approval.\n"
    )


def _render_validation_yaml(profile: RepoStackProfile) -> str:
    checks: list[dict[str, Any]] = [
        {"name": "lint", "command": profile.lint_command, "required": True},
        {"name": "tests", "command": profile.test_command, "required": True},
    ]
    if profile.typecheck_command:
        checks.append({"name": "typecheck", "command": profile.typecheck_command, "required": True})
    return str(
        yaml.safe_dump(
            {"budget_tier": "$$", "max_auto_fixes": 3, "checks": checks}, sort_keys=False
        )
    )


def _render_review_rules_yaml() -> str:
    payload = {
        "rules": [
            {
                "rule_id": "no-hardcoded-secrets",
                "title": "Block hardcoded credentials or API keys",
                "severity": "critical",
                "guidance": "Inject secrets via Vault/ESO or environment variables only.",
                "enabled": True,
            },
            {
                "rule_id": "no-test-weakening",
                "title": "Disallow deleting or skipping assertions to pass CI",
                "severity": "high",
                "guidance": "Fix root causes in source code rather than weakening tests.",
                "enabled": True,
            },
        ]
    }
    return str(yaml.safe_dump(payload, sort_keys=False))


class FactoryInitializer:
    """Zero-FDE repository bootstrapper generating ``factory.yaml``, ``AGENTS.md`` & ``.pvs/``."""

    def run(
        self,
        repo_root: Path | str,
        *,
        dry_run: bool = True,
        force: bool = False,
    ) -> InitFactoryResult:
        """Scan ``repo_root`` and preview or write Zero-FDE factory configuration files."""
        root = Path(repo_root).resolve()
        profile = detect_repo_profile(root)
        spec_dict = build_factory_yaml_dict(profile)
        factory_yaml = yaml.safe_dump(spec_dict, sort_keys=False)

        candidates = {
            "factory.yaml": factory_yaml,
            "AGENTS.md": _render_agents_md(profile),
            ".pvs/validation.yaml": _render_validation_yaml(profile),
            ".pvs/review-rules.yaml": _render_review_rules_yaml(),
        }

        planned: list[str] = []
        written: list[str] = []
        skipped: list[str] = []
        for rel_path, content in candidates.items():
            dest = root / rel_path
            exists = dest.exists()
            if exists and not force:
                skipped.append(rel_path)
                continue
            planned.append(rel_path)
            if not dry_run:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
                written.append(rel_path)

        return InitFactoryResult(
            dry_run=dry_run,
            profile=profile,
            factory_yaml=factory_yaml,
            blueprint_graph=factory_yaml_to_blueprint_graph(spec_dict),
            recommended_playbooks=AI_PLAYBOOKS_CATALOG,
            files_planned=tuple(planned),
            files_written=tuple(written),
            files_skipped=tuple(skipped),
            file_previews={k: v[:1200] for k, v in candidates.items()},
        )


__all__ = [
    "AI_PLAYBOOKS_CATALOG",
    "FactoryInitializer",
    "InitFactoryResult",
    "RepoStackProfile",
    "build_factory_yaml_dict",
    "detect_repo_profile",
    "factory_yaml_to_blueprint_graph",
    "load_or_synthesize_factory_blueprint",
]
