"""Blueprint Autonomous Build Pipeline (Stripe Minions + Uber Loop 1, W10-04).

Interleaves **deterministic** platform nodes (Context Graph fetch, Factory Config
resolution, Inner Loop validation, Draft PR opening) with bounded **agentic**
nodes (Plan & Code Edit) executed through the unified :class:`ModelGateway` and
:class:`WorkflowEngine`. Auto-merge is prohibited by design (``draft=True``).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.context_graph.engine import EngineeringContextGraph
from product_value_system.fabric.config_as_code import (
    FactoryConfigLoader,
    ResolvedFactoryContext,
)
from product_value_system.fabric.inner_loop import InnerLoopReport, InnerLoopValidator
from product_value_system.gateway.model_gateway import BudgetTier, GatewayRequest, ModelGateway
from product_value_system.orchestrator.stage import Stage
from product_value_system.orchestrator.workflow_engine import WorkflowEngine
from product_value_system.orchestrator.workflow_result import WorkflowContext

PatchExecutorFn = Callable[[str, dict[str, Any]], Awaitable[dict[str, str]]]
DeterministicLSTExecutorFn = Callable[[str, Sequence[str]], Awaitable[dict[str, str] | None]]


class BlueprintNodeKind(str, Enum):
    """Distinguishes deterministic platform steps from LLM-driven agentic steps."""

    DETERMINISTIC = "deterministic"
    AGENTIC = "agentic"


@dataclass(frozen=True)
class BlueprintStepResult:
    """Telemetry and status record for one node in an Autonomous Build Blueprint."""

    name: str
    kind: BlueprintNodeKind
    succeeded: bool
    duration_ms: float
    summary: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this step record to a JSON-safe dictionary."""
        return {
            "name": self.name,
            "kind": self.kind.value,
            "succeeded": self.succeeded,
            "duration_ms": round(self.duration_ms, 2),
            "summary": self.summary,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class BuildBlueprintResult:
    """End-to-end outcome of executing :class:`AutonomousBuildBlueprint`."""

    run_id: str
    succeeded: bool
    steps: tuple[BlueprintStepResult, ...]
    files_changed: dict[str, str]
    plan_text: str
    inner_loop_report: InnerLoopReport | None = None
    draft_pr: dict[str, Any] | None = None
    context_tokens: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize blueprint execution result to a JSON-safe dictionary."""
        return {
            "run_id": self.run_id,
            "succeeded": self.succeeded,
            "steps": [s.to_dict() for s in self.steps],
            "files_changed": sorted(self.files_changed.keys()),
            "plan_excerpt": self.plan_text[:500],
            "inner_loop_passed": (
                self.inner_loop_report.passed if self.inner_loop_report is not None else None
            ),
            "draft_pr": self.draft_pr,
            "context_tokens": self.context_tokens,
            "error": self.error,
        }


class AutonomousBuildBlueprint:
    """Deterministic-first Blueprint for Context -> Plan -> Edit -> Validate -> Draft PR."""

    def __init__(
        self,
        *,
        model_gateway: ModelGateway | None = None,
        context_graph: EngineeringContextGraph | None = None,
        config_loader: FactoryConfigLoader | None = None,
        inner_loop: InnerLoopValidator | None = None,
        patch_executor: PatchExecutorFn | None = None,
        lst_transform_executor: DeterministicLSTExecutorFn | None = None,
        github_app_client: Any | None = None,
        workflow_engine: WorkflowEngine | None = None,
        max_ci_rounds: int = 2,
    ) -> None:
        self.model_gateway = model_gateway
        self.context_graph = context_graph or EngineeringContextGraph()
        self.config_loader = config_loader or FactoryConfigLoader()
        self.inner_loop = inner_loop or InnerLoopValidator(config_loader=self.config_loader)
        self.patch_executor = patch_executor
        self.lst_transform_executor = lst_transform_executor
        self.github_app_client = github_app_client
        self.workflow_engine = workflow_engine or WorkflowEngine()
        self.max_ci_rounds = max(1, min(2, int(max_ci_rounds)))

    async def execute(
        self,
        *,
        run_id: str,
        repo_root: Path | str,
        task_description: str,
        target_paths: Sequence[str] = (),
        tenant_id: str = "default",
        repo_full_name: str = "",
        base_branch: str = "main",
        issue_key: str = "PVS",
        auto_fix: bool = True,
    ) -> BuildBlueprintResult:
        """Execute all 5 Blueprint stages in topological order on ``WorkflowEngine``."""
        root = Path(repo_root).resolve()
        step_log: list[BlueprintStepResult] = []
        state: dict[str, Any] = {
            "resolved_cfg": None,
            "context_md": "",
            "context_tokens": 0,
            "plan_text": "",
            "files_changed": {},
            "inner_loop_report": None,
            "draft_pr": None,
        }

        async def _fetch_context(_ctx: WorkflowContext) -> dict[str, Any]:
            return await self._step_fetch_context(
                root, task_description, target_paths, tenant_id, state, step_log
            )

        async def _plan_changes(_ctx: WorkflowContext) -> dict[str, Any]:
            return await self._step_plan_changes(
                run_id, task_description, tenant_id, state, step_log
            )

        async def _apply_edits(_ctx: WorkflowContext) -> dict[str, Any]:
            return await self._step_apply_edits(task_description, target_paths, state, step_log)

        async def _validate(_ctx: WorkflowContext) -> dict[str, Any]:
            return await self._step_inner_loop(root, auto_fix, state, step_log)

        async def _open_pr(_ctx: WorkflowContext) -> dict[str, Any]:
            return await self._step_open_draft_pr(
                run_id, repo_full_name, base_branch, issue_key, task_description, state, step_log
            )

        stages = [
            Stage(name="fetch_context", executor=_fetch_context),
            Stage(name="plan_changes", executor=_plan_changes, depends_on=["fetch_context"]),
            Stage(name="apply_edits", executor=_apply_edits, depends_on=["plan_changes"]),
            Stage(name="inner_loop_validate", executor=_validate, depends_on=["apply_edits"]),
            Stage(name="open_draft_pr", executor=_open_pr, depends_on=["inner_loop_validate"]),
        ]
        wf_result = await self.workflow_engine.execute_workflow(stages, workflow_id=run_id)
        return BuildBlueprintResult(
            run_id=run_id,
            succeeded=wf_result.succeeded,
            steps=tuple(step_log),
            files_changed=dict(state["files_changed"]),
            plan_text=str(state["plan_text"]),
            inner_loop_report=state["inner_loop_report"],
            draft_pr=state["draft_pr"],
            context_tokens=int(state["context_tokens"]),
            error=wf_result.error,
        )

    async def _step_fetch_context(
        self,
        root: Path,
        task_description: str,
        target_paths: Sequence[str],
        tenant_id: str,
        state: dict[str, Any],
        step_log: list[BlueprintStepResult],
    ) -> dict[str, Any]:
        """Deterministic node 1: resolve Factory Config as Code & query Context Graph."""
        t0 = time.perf_counter()
        repo_cfg = self.config_loader.load(root)
        resolved: ResolvedFactoryContext = repo_cfg.resolve_for_paths(target_paths)
        subgraph = await self.context_graph.query_context(
            task_description, tenant_id=tenant_id, paths=target_paths, max_tokens=2000
        )
        state["resolved_cfg"] = resolved
        state["context_md"] = "\n\n".join(
            part for part in (resolved.render_prompt_preamble(), subgraph.render_markdown()) if part
        )
        state["context_tokens"] = subgraph.estimated_tokens
        step_log.append(
            BlueprintStepResult(
                name="fetch_context",
                kind=BlueprintNodeKind.DETERMINISTIC,
                succeeded=True,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                summary=(
                    f"Loaded {len(subgraph.nodes)} graph nodes "
                    f"(~{subgraph.estimated_tokens} tok)"
                ),
            )
        )
        return {"nodes": len(subgraph.nodes), "tokens": subgraph.estimated_tokens}

    async def _step_plan_changes(
        self,
        run_id: str,
        task_description: str,
        tenant_id: str,
        state: dict[str, Any],
        step_log: list[BlueprintStepResult],
    ) -> dict[str, Any]:
        """Agentic node 2: generate an implementation plan through ``ModelGateway``."""
        t0 = time.perf_counter()
        resolved: ResolvedFactoryContext | None = state["resolved_cfg"]
        tier_str = resolved.budget_tier if resolved is not None else "$$"
        tier = BudgetTier(tier_str) if tier_str in {"$", "$$", "$$$"} else BudgetTier.MEDIUM

        if self.model_gateway is not None:
            gw_resp = await self.model_gateway.execute(
                GatewayRequest(
                    messages=[
                        Message(
                            role=Role.SYSTEM,
                            content=state["context_md"] or "Plan minimal, tested code changes.",
                            cache_control=True,
                        ),
                        Message(
                            role=Role.USER,
                            content=f"Implementation task:\n{task_description}",
                        ),
                    ],
                    task_type="build_plan",
                    tenant_id=tenant_id,
                    run_id=run_id,
                    stage_name="plan_changes",
                    budget_tier=tier,
                )
            )
            plan_text = str(gw_resp.response.content or "").strip()
        else:
            plan_text = f"Deterministic plan for: {task_description}"

        state["plan_text"] = plan_text
        step_log.append(
            BlueprintStepResult(
                name="plan_changes",
                kind=BlueprintNodeKind.AGENTIC,
                succeeded=True,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                summary=plan_text[:160],
            )
        )
        return {"plan_chars": len(plan_text)}

    async def _step_apply_edits(
        self,
        task_description: str,
        target_paths: Sequence[str],
        state: dict[str, Any],
        step_log: list[BlueprintStepResult],
    ) -> dict[str, Any]:
        """Hybrid node 3: try deterministic LST recipe first (OpenRewrite/GritQL), else LLM."""
        t0 = time.perf_counter()
        if self.lst_transform_executor is not None:
            lst_files = await self.lst_transform_executor(task_description, target_paths)
            if lst_files:
                state["files_changed"] = dict(lst_files)
                step_log.append(
                    BlueprintStepResult(
                        name="apply_edits",
                        kind=BlueprintNodeKind.DETERMINISTIC,
                        succeeded=True,
                        duration_ms=(time.perf_counter() - t0) * 1000.0,
                        summary=(
                            f"Applied deterministic LST recipe to {len(lst_files)} file(s) "
                            "(skipped LLM)"
                        ),
                    )
                )
                return {"files_changed": sorted(state["files_changed"].keys()), "mode": "lst"}

        if self.patch_executor is not None:
            files = await self.patch_executor(
                str(state["plan_text"]),
                {"task": task_description, "context": state["context_md"]},
            )
            state["files_changed"] = dict(files)
        step_log.append(
            BlueprintStepResult(
                name="apply_edits",
                kind=BlueprintNodeKind.AGENTIC,
                succeeded=True,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                summary=f"Produced {len(state['files_changed'])} file patch(es)",
            )
        )
        return {"files_changed": sorted(state["files_changed"].keys()), "mode": "agentic"}

    async def _step_inner_loop(
        self,
        root: Path,
        auto_fix: bool,
        state: dict[str, Any],
        step_log: list[BlueprintStepResult],
    ) -> dict[str, Any]:
        """Deterministic node 4: execute Loop 1 validation with bounded auto-fix."""
        t0 = time.perf_counter()
        changed = list(state["files_changed"].keys())
        report = await self.inner_loop.validate(root, changed_files=changed, auto_fix=auto_fix)
        state["inner_loop_report"] = report
        step_log.append(
            BlueprintStepResult(
                name="inner_loop_validate",
                kind=BlueprintNodeKind.DETERMINISTIC,
                succeeded=report.passed,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                summary=f"Inner loop passed={report.passed} checks={len(report.checks)}",
            )
        )
        if not report.passed:
            failed = ", ".join(c.name for c in report.failed_checks)
            raise RuntimeError(f"Inner loop validation failed on checks: {failed}")
        return report.to_dict()

    async def _step_open_draft_pr(
        self,
        run_id: str,
        repo_full_name: str,
        base_branch: str,
        issue_key: str,
        task_description: str,
        state: dict[str, Any],
        step_log: list[BlueprintStepResult],
    ) -> dict[str, Any]:
        """Deterministic node 5: open strictly Draft PR via ``GitHubAppClient`` when configured."""
        t0 = time.perf_counter()
        files = state["files_changed"]
        if self.github_app_client is not None and repo_full_name and files:
            pr_res = await self.github_app_client.create_branch_commit_and_open_draft_pr(
                repo=repo_full_name,
                base_branch=base_branch,
                issue_key=issue_key,
                run_id=run_id,
                title=f"draft({issue_key}): {task_description[:72]}",
                body=f"## Autonomous Build Blueprint\n\n{state['plan_text'][:1500]}",
                files=files,
            )
            state["draft_pr"] = pr_res.to_dict()
            summary = f"Opened Draft PR #{pr_res.pr_number}"
        else:
            summary = "Skipped Draft PR (no GitHubAppClient or empty patch set)"

        step_log.append(
            BlueprintStepResult(
                name="open_draft_pr",
                kind=BlueprintNodeKind.DETERMINISTIC,
                succeeded=True,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                summary=summary,
            )
        )
        return {"draft_pr": state["draft_pr"]}


__all__ = [
    "AutonomousBuildBlueprint",
    "BlueprintNodeKind",
    "BlueprintStepResult",
    "BuildBlueprintResult",
    "DeterministicLSTExecutorFn",
    "PatchExecutorFn",
]
