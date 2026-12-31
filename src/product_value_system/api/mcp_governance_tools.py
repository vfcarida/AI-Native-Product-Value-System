"""Curated Read-Only MCP Governance Tools for External Coding Agents (Wave 27C).

Exposes four Cedar-authorized, secret-redacted read-only tools via
:class:`~product_value_system.protocols.mcp_gateway.MCPGateway` Progressive Discovery
so external coding agents (Claude Code, Cursor, Codex, Warp, Copilot) can verify
cross-repo impact, PR Readiness, Trust Ladder mode, and EverydayBench Open-Outcome
criteria *before* opening a Pull Request:

1. ``pvs.context.cross_repo_blast_radius``
2. ``pvs.pr_governance.evaluate_readiness``
3. ``pvs.pr_governance.trust_mode``
4. ``pvs.eval.open_outcome_verify``
"""

from __future__ import annotations

from typing import Any

from product_value_system.fabric.pov_and_readiness import (
    DEFAULT_EXPECTED_CHECKS_BY_TIER,
    CheckRunSignal,
    CheckStatus,
    PRReadinessGate,
)
from product_value_system.fabric.risk_tier_engine import (
    AsymmetricRiskClassifier,
    DeterministicPRFacts,
    ProbabilisticAISignals,
)
from product_value_system.fabric.trust_ladder import TrustMaturityMode
from product_value_system.fabric.verification_guards import VerificationGuardSuite


class CrossRepoBlastRadiusTool:
    """Read-only MCP tool computing proven vs. inferred cross-repo blast radius."""

    name = "pvs.context.cross_repo_blast_radius"
    description = (
        "Compute cross-repo blast radius, shared-library fanout, and required CODEOWNERS "
        "for a candidate file list before opening a PR."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "Repository slug (e.g. bank/pix-core)"},
            "changed_files": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Candidate modified file paths",
            },
            "tenant_id": {"type": "string", "default": "default"},
        },
        "required": ["repo", "changed_files"],
    }

    def __init__(self, context_graph: Any | None) -> None:
        self._graph = context_graph

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Query the cross-repo Engineering Context Graph for blast radius."""
        repo = str(kwargs.get("repo") or "").strip()
        raw_files = kwargs.get("changed_files") or []
        changed_files = [str(f) for f in raw_files if str(f).strip()]
        tenant_id = str(kwargs.get("tenant_id") or "default")
        if self._graph is None or not hasattr(self._graph, "compute_cross_repo_blast_radius"):
            return {
                "repo": repo,
                "changed_files": changed_files,
                "affected_repos": [],
                "shared_lib_fanout": 0,
                "is_high_fanout_shared_lib": False,
                "required_codeowners": [],
                "graph_available": False,
            }
        report = await self._graph.compute_cross_repo_blast_radius(
            repo=repo,
            tenant_id=tenant_id,
        )
        return {
            **dict(report.to_dict()),
            "repo": repo,
            "changed_files": changed_files,
            "graph_available": True,
        }


def _parse_mcp_check_signals(
    raw_checks: Any, commit_sha: str
) -> list[CheckRunSignal]:
    """Parse raw JSON check dicts into validated ``CheckRunSignal`` objects."""
    valid_st = {"passed", "failed", "skipped", "pending", "missing"}
    signals: list[CheckRunSignal] = []
    for item in raw_checks or ():
        if not isinstance(item, dict) or not item.get("name"):
            continue
        raw_st = str(item.get("status") or "missing").lower()
        status: CheckStatus = raw_st if raw_st in valid_st else "missing"  # type: ignore[assignment]
        collected = item.get("tests_collected")
        signals.append(
            CheckRunSignal(
                name=str(item["name"]),
                status=status,
                commit_sha=str(item.get("commit_sha") or commit_sha),
                tests_collected=int(collected) if collected is not None else None,
                command=str(item.get("command") or ""),
            )
        )
    return signals


class PRReadinessPreviewTool:
    """Read-only MCP tool previewing PR Readiness, Read-Only Test Lock & Asymmetric Tier."""

    name = "pvs.pr_governance.evaluate_readiness"
    description = (
        "Preview fail-closed PR Readiness, multi-language Read-Only Test Lock, and "
        "Asymmetric Risk Tier (0-3) before pushing or opening a PR."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "repo": {"type": "string"},
            "commit_sha": {"type": "string"},
            "changed_files": {"type": "array", "items": {"type": "string"}},
            "changed_lines": {"type": "integer", "default": 10},
            "cwe_ids": {"type": "array", "items": {"type": "string"}},
            "file_patches": {"type": "object"},
            "reported_checks": {"type": "array", "items": {"type": "object"}},
            "is_security_pr": {"type": "boolean", "default": True},
        },
        "required": ["repo", "commit_sha", "changed_files"],
    }

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Run deterministic pre-PR readiness, test-lock, and risk-tier evaluation."""
        repo = str(kwargs.get("repo") or "unknown/repo")
        commit_sha = str(kwargs.get("commit_sha") or "0" * 40)
        changed_files = tuple(str(f) for f in (kwargs.get("changed_files") or []))
        changed_lines = max(0, int(kwargs.get("changed_lines") or 0))
        cwe_ids = tuple(str(c) for c in (kwargs.get("cwe_ids") or []))
        raw_patches = kwargs.get("file_patches") or {}
        patches = (
            {str(k): str(v) for k, v in raw_patches.items()}
            if isinstance(raw_patches, dict)
            else {}
        )
        guards = VerificationGuardSuite.evaluate_security_pr(patches)
        classifier = AsymmetricRiskClassifier()
        facts = DeterministicPRFacts(
            repo=repo,
            pr_number=1,
            commit_sha=commit_sha,
            changed_files=changed_files,
            changed_lines=changed_lines,
            cwe_ids=cwe_ids,
            pov_verified=bool(kwargs.get("pov_verified", False)),
            readiness_passed=True,
            test_lock_intact=guards.passed,
            is_security_pr=bool(kwargs.get("is_security_pr", True)),
        )
        prelim = classifier.classify(facts, ai_signals=ProbabilisticAISignals())
        expected = DEFAULT_EXPECTED_CHECKS_BY_TIER.get(
            int(prelim.final_tier), DEFAULT_EXPECTED_CHECKS_BY_TIER[2]
        )
        signals = _parse_mcp_check_signals(kwargs.get("reported_checks"), commit_sha)
        readiness = PRReadinessGate.evaluate(
            commit_sha=commit_sha,
            changed_lines=changed_lines,
            expected_checks=expected,
            reported_checks=signals,
        )
        final_facts = DeterministicPRFacts(
            **{**facts.__dict__, "readiness_passed": readiness.ready}
        )
        classification = classifier.classify(final_facts, ai_signals=ProbabilisticAISignals())
        return {
            "classification": classification.to_dict(),
            "readiness": readiness.to_dict(),
            "guards": guards.to_dict(),
            "expected_checks": list(expected),
        }


class RepoTrustModeTool:
    """Read-only MCP tool inspecting a repository's Trust Ladder mode & SoD requirements."""

    name = "pvs.pr_governance.trust_mode"
    description = (
        "Inspect a repository's incremental Trust Ladder mode (Mode 0..3), "
        "circuit breaker posture, and SoD quorum rules."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "repo": {"type": "string"},
            "tenant_id": {"type": "string", "default": "default"},
        },
        "required": ["repo"],
    }

    def __init__(self, pr_governance_store: Any | None) -> None:
        self._store = pr_governance_store

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Fetch current repository Trust Ladder state (defaults safely to Mode 0)."""
        repo = str(kwargs.get("repo") or "").strip()
        tenant_id = str(kwargs.get("tenant_id") or "default")
        rec = (
            await self._store.get_repo_trust(tenant_id, repo)
            if self._store is not None
            else None
        )
        mode = TrustMaturityMode(int((rec or {}).get("trust_mode", 0)))
        return {
            "repo": repo,
            "tenant_id": tenant_id,
            "trust_mode": int(mode),
            "trust_mode_label": mode.name,
            "tier1_automerge_enabled": mode >= TrustMaturityMode.MODE_2_GUARDED_TIER1_AUTOMERGE,
            "tier3_four_eyes_mandatory": True,
            "metrics": dict((rec or {}).get("metrics") or {}),
            "last_action": (rec or {}).get("last_action", "default_observe_only"),
        }


class OpenOutcomeVerifyTool:
    """Read-only MCP tool running Wave 25 EverydayBench 3-route open-outcome verification."""

    name = "pvs.eval.open_outcome_verify"
    description = (
        "Verify an agent deliverable against EverydayBench explicit/implicit/trap criteria, "
        "anti-overclaim source grounding, and strict completion gate (>=85% & min>=3)."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "task_id": {"type": "string", "description": "Regulated PDLC benchmark task ID"},
            "deliverable": {"type": "object", "description": "Structured JSON deliverable"},
            "citations": {"type": "array", "items": {"type": "object"}},
            "sources": {"type": "array", "items": {"type": "object"}},
        },
        "required": ["task_id", "deliverable"],
    }

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        """Evaluate a candidate deliverable against the curated regulated PDLC pack."""
        from product_value_system.evaluation.open_outcome_evaluator import (
            OpenOutcomeEvaluator,
            build_regulated_pdlc_benchmark_pack,
        )
        from product_value_system.security.misinformation.fact_checker import SourceDocument

        pack = {spec.task_id: spec for spec in build_regulated_pdlc_benchmark_pack()}
        task_id = str(kwargs.get("task_id") or "")
        spec = pack.get(task_id) or next(iter(pack.values()))
        deliverable = kwargs.get("deliverable")
        if not isinstance(deliverable, dict):
            deliverable = {"summary": str(deliverable or "")}

        sources_by_url: dict[str, SourceDocument] = {}
        for idx, s in enumerate(kwargs.get("sources") or ()):
            if not isinstance(s, dict):
                continue
            url = str(s.get("url") or f"https://internal.policy/ref-{idx}")
            sources_by_url[url] = SourceDocument(
                url=url,
                content=str(s.get("content") or ""),
                title=str(s.get("title") or ""),
                accessible=not bool(s.get("access_blocked", False)),
            )
        result = await OpenOutcomeEvaluator().evaluate(
            spec,
            deliverable,
            sources_by_url=sources_by_url or None,
        )
        return dict(result.to_dict())


def register_governance_mcp_tools(
    gateway: Any,
    *,
    context_graph: Any | None = None,
    pr_governance_store: Any | None = None,
) -> tuple[str, ...]:
    """Register all 4 curated read-only governance tools on ``gateway``."""
    tools = (
        (CrossRepoBlastRadiusTool(context_graph), ("context-graph", "cross-repo", "governance")),
        (PRReadinessPreviewTool(), ("pr-governance", "readiness", "security")),
        (RepoTrustModeTool(pr_governance_store), ("pr-governance", "trust-ladder", "sod")),
        (OpenOutcomeVerifyTool(), ("evaluation", "everydaybench", "grounding")),
    )
    registered: list[str] = []
    for tool_obj, tags in tools:
        if hasattr(gateway, "register_platform_tool"):
            gateway.register_platform_tool(tool_obj, tags=tags)
            registered.append(tool_obj.name)
    return tuple(registered)


__all__ = [
    "CrossRepoBlastRadiusTool",
    "OpenOutcomeVerifyTool",
    "PRReadinessPreviewTool",
    "RepoTrustModeTool",
    "register_governance_mcp_tools",
]
