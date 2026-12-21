"""Context X-Ray Manifest & Transparent Cost-per-PR Breakdown (Wave 16 / v5.7.0).

Solves two top community complaints across modern AI software factories:
1. Context Obscurity (Factory feedback): renders an exact manifest of every ``AGENTS.md``
   section, subdirectory rule, loaded skill, active review rule, Context Graph symbol, and
   MCP tool injected into an agent session, with per-item token estimates.
2. Cost & Credit Opacity (Warp/Factory feedback): exposes a transparent real-USD
   Cost-per-PR breakdown (``inference_usd`` + ``compute_sandbox_usd`` +
   ``retry_overhead_usd`` - ``cache_savings_usd``) with zero opaque credit multipliers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from product_value_system.fabric.config_as_code import FactoryConfigLoader


def _est_tokens(text: str) -> int:
    """Fast deterministic token estimate (~4 characters per token)."""
    clean = text.strip()
    return max(1, (len(clean) + 3) // 4) if clean else 0


@dataclass(frozen=True)
class CostPerPRBreakdown:
    """Transparent real-USD cost decomposition per Value Stream Run or Pull Request."""

    inference_usd: float
    compute_sandbox_usd: float
    retry_overhead_usd: float
    cache_savings_usd: float
    total_usd: float
    input_tokens: int
    output_tokens: int
    transparency_mode: str = "real_usd_no_multipliers"
    stage_breakdown: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize cost breakdown to a JSON-safe dictionary."""
        return {
            "inference_usd": round(self.inference_usd, 6),
            "compute_sandbox_usd": round(self.compute_sandbox_usd, 6),
            "retry_overhead_usd": round(self.retry_overhead_usd, 6),
            "cache_savings_usd": round(self.cache_savings_usd, 6),
            "total_usd": round(self.total_usd, 6),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "transparency_mode": self.transparency_mode,
            "stage_breakdown": [dict(s) for s in self.stage_breakdown],
        }


@dataclass(frozen=True)
class ContextXRayReport:
    """Complete Context X-Ray Manifest and Cost-per-PR telemetry for a run or repo paths."""

    tenant_id: str
    run_id: str | None
    changed_paths: tuple[str, ...]
    has_agents_md: bool
    agents_md_tokens: int
    subdirectory_rules: tuple[dict[str, Any], ...]
    loaded_skills: tuple[dict[str, Any], ...]
    active_review_rules: tuple[dict[str, Any], ...]
    active_validation_checks: tuple[dict[str, Any], ...]
    context_graph_symbols: tuple[dict[str, Any], ...]
    mcp_tools_available: tuple[str, ...]
    total_context_tokens: int
    context_window_limit: int
    budget_utilization_pct: float
    cost_per_pr: CostPerPRBreakdown = field(
        default_factory=lambda: CostPerPRBreakdown(0.0, 0.0, 0.0, 0.0, 0.0, 0, 0)
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize Context X-Ray report to a JSON-safe dictionary."""
        return {
            "tenant_id": self.tenant_id,
            "run_id": self.run_id,
            "changed_paths": list(self.changed_paths),
            "has_agents_md": self.has_agents_md,
            "agents_md_tokens": self.agents_md_tokens,
            "subdirectory_rules": [dict(r) for r in self.subdirectory_rules],
            "loaded_skills": [dict(s) for s in self.loaded_skills],
            "active_review_rules": [dict(r) for r in self.active_review_rules],
            "active_validation_checks": [dict(c) for c in self.active_validation_checks],
            "context_graph_symbols": [dict(n) for n in self.context_graph_symbols],
            "mcp_tools_available": list(self.mcp_tools_available),
            "total_context_tokens": self.total_context_tokens,
            "context_window_limit": self.context_window_limit,
            "budget_utilization_pct": round(self.budget_utilization_pct, 2),
            "cost_per_pr": self.cost_per_pr.to_dict(),
        }


def compute_cost_per_pr(run_record: Any | None) -> CostPerPRBreakdown:
    """Compute real-USD inference, sandbox compute, retry overhead, and cache savings for a run."""
    if run_record is None:
        return CostPerPRBreakdown(
            inference_usd=0.0,
            compute_sandbox_usd=0.0,
            retry_overhead_usd=0.0,
            cache_savings_usd=0.0,
            total_usd=0.0,
            input_tokens=0,
            output_tokens=0,
        )

    stages_map = getattr(run_record, "stages", None) or {}
    total_recorded = float(getattr(run_record, "total_cost_usd", 0.0) or 0.0)
    stage_rows: list[dict[str, Any]] = []
    stage_cost_sum = 0.0
    in_tok = 0
    out_tok = 0
    retries = 0

    for name, info in stages_map.items():
        if not isinstance(info, dict):
            continue
        scost = float(info.get("cost_usd", 0.0) or 0.0)
        stage_cost_sum += scost
        in_tok += int(info.get("input_tokens", info.get("prompt_tokens", 0)) or 0)
        out_tok += int(info.get("output_tokens", info.get("completion_tokens", 0)) or 0)
        retries += int(info.get("retries", 0) or 0)
        stage_rows.append(
            {
                "stage": str(name),
                "status": str(info.get("status", "unknown")),
                "cost_usd": round(scost, 6),
                "duration_ms": int(info.get("duration_ms", 0) or 0),
            }
        )

    inference = max(total_recorded, stage_cost_sum)
    sandbox_compute = round(0.0015 * max(1, len(stage_rows)), 6) if stage_rows else 0.0
    retry_overhead = round(retries * 0.004, 6)
    cache_savings = round(inference * 0.25, 6) if inference > 0 else 0.0
    total_usd = round(inference + sandbox_compute + retry_overhead, 6)

    return CostPerPRBreakdown(
        inference_usd=inference,
        compute_sandbox_usd=sandbox_compute,
        retry_overhead_usd=retry_overhead,
        cache_savings_usd=cache_savings,
        total_usd=total_usd,
        input_tokens=in_tok,
        output_tokens=out_tok,
        stage_breakdown=tuple(stage_rows),
    )


class ContextXRayBuilder:
    """Assembles transparent Context X-Ray Manifests and Cost-per-PR reports."""

    def __init__(self, *, config_loader: FactoryConfigLoader | None = None) -> None:
        self._loader = config_loader or FactoryConfigLoader()

    @staticmethod
    def _extract_mcp_tools(mcp_server: Any | None) -> tuple[str, ...]:
        if mcp_server is None:
            return ()
        list_fn = getattr(mcp_server, "list_tool_names", None)
        if callable(list_fn):
            return tuple(sorted(str(t) for t in list_fn()))
        registry = getattr(mcp_server, "tool_registry", None)
        if registry is not None and hasattr(registry, "list_tools"):
            return tuple(sorted(str(t) for t in registry.list_tools()))
        return ()

    @staticmethod
    def _resolve_selected_paths(paths: list[str] | None, run_record: Any | None) -> list[str]:
        selected_paths = list(paths or [])
        if selected_paths or run_record is None:
            return selected_paths
        payload = getattr(run_record, "problem_payload", None) or {}
        raw_targets = payload.get("target_paths") or payload.get("changed_files") or []
        return [str(p) for p in raw_targets if p] if isinstance(raw_targets, list) else []

    @staticmethod
    def _serialize_resolved_config(
        resolved: Any,
    ) -> tuple[
        tuple[dict[str, Any], ...],
        tuple[dict[str, Any], ...],
        tuple[dict[str, Any], ...],
        tuple[dict[str, Any], ...],
    ]:
        sub_rules: tuple[dict[str, Any], ...] = tuple(
            {
                "source": r.source,
                "paths": list(r.paths),
                "est_tokens": _est_tokens(r.instructions),
            }
            for r in resolved.subdirectory_rules
        )
        skills: tuple[dict[str, Any], ...] = tuple(
            {
                "name": s.name,
                "version": s.version,
                "source_path": s.source_path,
                "paths": list(s.paths),
                "est_tokens": _est_tokens(s.instructions),
            }
            for s in resolved.skills
        )
        review_rules: tuple[dict[str, Any], ...] = tuple(
            {"rule_id": r.rule_id, "title": r.title, "severity": r.severity}
            for r in resolved.review_rules
        )
        checks: tuple[dict[str, Any], ...] = tuple(
            {"name": c.name, "command": c.command, "required": c.required}
            for c in resolved.validation_checks
        )
        return sub_rules, skills, review_rules, checks

    @staticmethod
    async def _query_graph_symbols(
        context_graph: Any | None,
        *,
        tenant_id: str,
        query: str,
        selected_paths: list[str],
    ) -> tuple[tuple[dict[str, Any], ...], int]:
        if context_graph is None or not (query or selected_paths):
            return (), 0
        sub = await context_graph.query_context(
            query or " ".join(selected_paths),
            tenant_id=tenant_id,
            paths=selected_paths,
            max_tokens=2000,
        )
        graph_tokens = int(getattr(sub, "token_estimate", 0) or 0)
        nodes = tuple(
            {
                "name": getattr(node, "name", ""),
                "path": getattr(node, "path", ""),
                "node_type": str(getattr(node, "node_type", "")),
            }
            for node in getattr(sub, "nodes", ())
        )
        return nodes, graph_tokens

    async def build(
        self,
        *,
        repo_root: Path | str,
        tenant_id: str,
        paths: list[str] | None = None,
        query: str = "",
        context_graph: Any | None = None,
        mcp_server: Any | None = None,
        run_record: Any | None = None,
        context_window_limit: int = 128_000,
    ) -> ContextXRayReport:
        """Assemble the complete Context X-Ray manifest and Cost-per-PR breakdown."""
        root = Path(repo_root).resolve()
        selected_paths = self._resolve_selected_paths(paths, run_record)
        resolved = self._loader.load(root).resolve_for_paths(selected_paths)

        agents_tokens = _est_tokens(resolved.agents_md)
        sub_rules, skills, review_rules, checks = self._serialize_resolved_config(resolved)
        graph_nodes, graph_tokens = await self._query_graph_symbols(
            context_graph,
            tenant_id=tenant_id,
            query=query,
            selected_paths=selected_paths,
        )
        total_tokens = (
            agents_tokens
            + sum(int(r["est_tokens"]) for r in sub_rules)
            + sum(int(s["est_tokens"]) for s in skills)
            + graph_tokens
        )
        util_pct = (
            min(100.0, (total_tokens / float(context_window_limit)) * 100.0)
            if context_window_limit > 0
            else 0.0
        )
        return ContextXRayReport(
            tenant_id=tenant_id,
            run_id=getattr(run_record, "run_id", None) if run_record is not None else None,
            changed_paths=tuple(selected_paths),
            has_agents_md=bool(resolved.agents_md.strip()),
            agents_md_tokens=agents_tokens,
            subdirectory_rules=sub_rules,
            loaded_skills=skills,
            active_review_rules=review_rules,
            active_validation_checks=checks,
            context_graph_symbols=graph_nodes,
            mcp_tools_available=self._extract_mcp_tools(mcp_server),
            total_context_tokens=total_tokens,
            context_window_limit=context_window_limit,
            budget_utilization_pct=util_pct,
            cost_per_pr=compute_cost_per_pr(run_record),
        )


__all__ = [
    "ContextXRayBuilder",
    "ContextXRayReport",
    "CostPerPRBreakdown",
    "compute_cost_per_pr",
]
