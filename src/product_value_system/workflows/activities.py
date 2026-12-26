"""
Idempotent Durable Workflow Activities for ``ValueStreamWorkflow`` (v3.3.0).

Each activity performs side effects (LLM stage invocation, FinOps ledger
accounting, HITL gate persistence, ReAct build iteration checkpointing, and
SSE event projection via ``RunEventBus``) so Temporal workflows remain 100%
deterministic and replay-safe.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.finops.distributed_budget import (
    DistributedFinOpsBudget,
    SquadBudgetExceededError,
)
from product_value_system.persistence.run_store import (
    ApprovalRecord,
    DurableRunRecord,
    DurableRunStore,
    new_approval_id,
)
from product_value_system.workflows.worker import DurableRunWorker, RunEventBus, StageExecutor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ValueStreamActivityInput:
    """Serializable input payload passed to a durable stage or build-iteration activity."""

    run_id: str
    tenant_id: str
    stage_name: str
    iteration: int = 1


@dataclass(frozen=True)
class ValueStreamActivityOutput:
    """Serializable result returned by a durable activity for workflow checkpointing."""

    stage_name: str
    status: str  # "completed" | "budget_blocked" | "needs_repair"
    iteration: int = 1
    cost_usd: float = 0.0
    summary: str = ""
    artifact: dict[str, Any] = field(default_factory=dict)
    diffs: list[dict[str, Any]] = field(default_factory=list)
    sandbox_verified: bool = True
    sandbox_seconds: float = 0.0
    budget_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ValueStreamActivityOutput`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "stage_name": self.stage_name,
            "status": self.status,
            "iteration": self.iteration,
            "cost_usd": round(self.cost_usd, 6),
            "summary": self.summary,
            "artifact": self.artifact,
            "diffs": self.diffs,
            "sandbox_verified": self.sandbox_verified,
            "sandbox_seconds": round(self.sandbox_seconds, 4),
            "budget_error": self.budget_error,
        }


class ValueStreamActivities:
    """
    Activity bundle executed by Temporal Workers (or the local deterministic runner).

    Maintains strict separation between deterministic workflow control flow and
    side-effecting I/O (DB updates, LLM calls, FinOps ledger, SSE broadcast).
    """

    def __init__(
        self,
        *,
        run_store: DurableRunStore,
        event_bus: RunEventBus,
        stage_executor: StageExecutor | None = None,
        finops_budget: DistributedFinOpsBudget | None = None,
        github_app_client: Any | None = None,
        jira_client: Any | None = None,
    ) -> None:
        self.run_store = run_store
        self.event_bus = event_bus
        self._stage_executor: StageExecutor = (
            stage_executor or DurableRunWorker._default_stage_executor
        )
        self.finops_budget = finops_budget
        self.github_app_client = github_app_client
        self.jira_client = jira_client

    async def _require_run(self, run_id: str, tenant_id: str) -> DurableRunRecord:
        rec = await self.run_store.get_run(run_id, tenant_id=tenant_id)
        if rec is None:
            raise LookupError(f"Run '{run_id}' not found for squad '{tenant_id}'")
        return rec

    async def execute_stage_activity(
        self, inp: ValueStreamActivityInput
    ) -> ValueStreamActivityOutput:
        """Execute one governed Value Stream stage idempotently with FinOps & SSE projection."""
        rec = await self._require_run(inp.run_id, inp.tenant_id)
        if self.finops_budget is not None:
            try:
                await self.finops_budget.check_can_start(rec.tenant_id)
            except SquadBudgetExceededError as exc:
                await self.event_bus.publish(
                    run_id=rec.run_id,
                    tenant_id=rec.tenant_id,
                    event_type="finops.budget_exceeded",
                    stage_name=inp.stage_name,
                    payload={"stage": inp.stage_name, "error": str(exc)},
                )
                return ValueStreamActivityOutput(
                    stage_name=inp.stage_name,
                    status="budget_blocked",
                    iteration=inp.iteration,
                    budget_error=str(exc),
                )

        started_at = datetime.now(UTC)
        rec.status = "running"
        rec.current_stage = inp.stage_name
        rec.stages[inp.stage_name] = {
            "status": "running",
            "started_at": started_at.isoformat(),
            "iteration": inp.iteration,
        }
        await self.run_store.update_run(rec)
        await self.event_bus.publish(
            run_id=rec.run_id,
            tenant_id=rec.tenant_id,
            event_type="stage.started",
            stage_name=inp.stage_name,
            payload={"stage": inp.stage_name, "iteration": inp.iteration},
        )

        output = await self._stage_executor(rec, inp.stage_name)
        completed_at = datetime.now(UTC)
        stage_cost = float(output.get("cost_usd", 0.0))
        rec.total_cost_usd = round(rec.total_cost_usd + stage_cost, 6)
        summary = str(output.get("summary", ""))
        artifact = dict(output.get("artifact") or {})
        diffs = list(output.get("diffs") or [])
        sandbox_seconds = float(output.get("sandbox_seconds", 0.0))
        sandbox_verified = bool(artifact.get("sandbox_verified", True))

        rec.stages[inp.stage_name] = {
            "status": "completed",
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "iteration": inp.iteration,
            "cost_usd": stage_cost,
            "summary": summary,
        }
        if artifact:
            rec.artifacts[inp.stage_name] = artifact
        await self.run_store.update_run(rec)

        if self.finops_budget is not None:
            charge = await self.finops_budget.record_spend(
                squad_id=rec.tenant_id,
                cost_usd=stage_cost,
                run_id=rec.run_id,
                stage_name=inp.stage_name,
                provider=str(output.get("provider", "")),
                model=str(output.get("model", "")),
                prompt_tokens=int(output.get("prompt_tokens", 0)),
                completion_tokens=int(output.get("completion_tokens", 0)),
                cache_read_tokens=int(output.get("cache_read_tokens", 0)),
                sandbox_seconds=sandbox_seconds,
            )
            if charge.soft_alert_newly_triggered:
                await self.event_bus.publish(
                    run_id=rec.run_id,
                    tenant_id=rec.tenant_id,
                    event_type="finops.budget_soft_alert",
                    stage_name=inp.stage_name,
                    payload=charge.status.to_dict(),
                )

        if inp.stage_name == "build" and diffs:
            await self.event_bus.publish(
                run_id=rec.run_id,
                tenant_id=rec.tenant_id,
                event_type="build.diff",
                stage_name="build",
                payload={"iteration": inp.iteration, "diffs": diffs},
            )

        await self.event_bus.publish(
            run_id=rec.run_id,
            tenant_id=rec.tenant_id,
            event_type="stage.completed",
            stage_name=inp.stage_name,
            payload={
                "stage": inp.stage_name,
                "iteration": inp.iteration,
                "cost_usd": stage_cost,
                "summary": summary,
            },
        )
        return ValueStreamActivityOutput(
            stage_name=inp.stage_name,
            status="completed" if sandbox_verified else "needs_repair",
            iteration=inp.iteration,
            cost_usd=stage_cost,
            summary=summary,
            artifact=artifact,
            diffs=diffs,
            sandbox_verified=sandbox_verified,
            sandbox_seconds=sandbox_seconds,
        )

    async def build_iteration_activity(
        self, inp: ValueStreamActivityInput
    ) -> ValueStreamActivityOutput:
        """
        Execute a single ReAct build iteration with durable per-iteration checkpointing
        so Temporal retries never re-run already-paid prior stages or iterations.
        """
        rec = await self._require_run(inp.run_id, inp.tenant_id)
        checkpoints = dict(rec.artifacts.get("build_checkpoints") or {})
        iter_key = str(inp.iteration)
        if iter_key in checkpoints and checkpoints[iter_key].get("status") == "completed":
            prev = checkpoints[iter_key]
            return ValueStreamActivityOutput(
                stage_name="build",
                status="completed",
                iteration=inp.iteration,
                cost_usd=0.0,
                summary=str(prev.get("summary", "Resumed from durable checkpoint")),
                artifact=dict(prev.get("artifact") or {}),
                diffs=list(prev.get("diffs") or []),
                sandbox_verified=True,
            )

        result = await self.execute_stage_activity(
            ValueStreamActivityInput(
                run_id=inp.run_id,
                tenant_id=inp.tenant_id,
                stage_name="build",
                iteration=inp.iteration,
            )
        )
        if result.status != "budget_blocked":
            refreshed = await self._require_run(inp.run_id, inp.tenant_id)
            cp = dict(refreshed.artifacts.get("build_checkpoints") or {})
            cp[iter_key] = result.to_dict()
            refreshed.artifacts["build_checkpoints"] = cp
            await self.run_store.update_run(refreshed)
        return result

    async def open_hitl_gate_activity(
        self,
        run_id: str,
        tenant_id: str,
        *,
        required_approvals: int = 1,
        required_roles: list[str] | None = None,
    ) -> str:
        """Persist a pending HITL approval gate and publish ``hitl.approval_requested``."""
        rec = await self._require_run(run_id, tenant_id)
        existing = next((a for a in rec.approvals if a.status == "pending"), None)
        if existing is not None:
            return existing.approval_id

        now = datetime.now(UTC)
        rec.status = "waiting_approval"
        rec.current_stage = "decision_gate"
        rec.stages["decision_gate"] = {
            "status": "waiting_approval",
            "requested_at": now.isoformat(),
            "required_approvals": max(1, int(required_approvals)),
            "required_roles": list(required_roles or ["approver"]),
        }
        await self.run_store.update_run(rec)

        approval = ApprovalRecord(
            approval_id=new_approval_id(),
            run_id=run_id,
            tenant_id=tenant_id,
            stage_name="decision_gate",
            status="pending",
            requested_at=now,
        )
        await self.run_store.create_approval(approval)
        await self.event_bus.publish(
            run_id=run_id,
            tenant_id=tenant_id,
            event_type="hitl.approval_requested",
            stage_name="decision_gate",
            payload={
                "approval_id": approval.approval_id,
                "required_approvals": max(1, int(required_approvals)),
                "required_roles": list(required_roles or ["approver"]),
            },
        )
        return approval.approval_id

    async def finalize_run_activity(
        self,
        run_id: str,
        tenant_id: str,
        *,
        final_status: str,
        reason: str = "",
    ) -> dict[str, Any]:
        """Mark run terminal (``completed``, ``cancelled``, or ``failed``) and emit SSE."""
        rec = await self._require_run(run_id, tenant_id)
        now = datetime.now(UTC)
        rec.status = final_status
        rec.current_stage = "completed" if final_status == "completed" else rec.current_stage
        rec.completed_at = now
        await self.run_store.update_run(rec)

        event_type = {
            "completed": "run.completed",
            "cancelled": "run.cancelled",
            "failed": "run.failed",
        }.get(final_status, "run.completed")
        await self.event_bus.publish(
            run_id=run_id,
            tenant_id=tenant_id,
            event_type=event_type,
            stage_name=rec.current_stage,
            payload={
                "total_cost_usd": round(rec.total_cost_usd, 6),
                "artifacts": sorted(rec.artifacts.keys()),
                **({"reason": reason} if reason else {}),
            },
        )
        return rec.to_dict()

    async def publish_draft_pr_activity(
        self,
        run_id: str,
        tenant_id: str,
        *,
        files: dict[str, str],
        repo_override: str | None = None,
        base_branch_override: str | None = None,
    ) -> dict[str, Any]:
        """
        Open a least-privilege **Draft Pull Request** via ``GitHubAppClient``,
        emit ``github.draft_pr_opened`` over SSE, and comment the PR link back
        onto the originating Jira issue when configured.
        """
        if self.github_app_client is None:
            raise RuntimeError("GitHubAppClient is not configured for Draft PR publication")

        rec = await self._require_run(run_id, tenant_id)
        repo_policy = rec.problem_payload.get("repository_policy") or {}
        repo = repo_override or str(repo_policy.get("github_full_name") or "").strip()
        if not repo:
            raise ValueError("Cannot publish Draft PR without repository 'github_full_name'")
        base_branch = base_branch_override or str(repo_policy.get("default_branch") or "main")
        issue_key = str(rec.problem_payload.get("jira_issue_key") or rec.problem_id)
        title = str(rec.problem_payload.get("title") or issue_key)

        pr_body = (
            f"## Governed Draft PR — {issue_key}\n\n"
            f"- **Run ID:** `{rec.run_id}`\n"
            f"- **Squad:** `{rec.tenant_id}`\n"
            f"- **Tier:** `{repo_policy.get('tier', 'standard')}`\n"
            f"- **Total Cost (FinOps):** `${rec.total_cost_usd:.4f}`\n"
            f"- **Merge Policy:** Draft PR opened by PVS; human review and merge required.\n"
        )
        pr_result = await self.github_app_client.create_branch_commit_and_open_draft_pr(
            repo=repo,
            base_branch=base_branch,
            issue_key=issue_key,
            run_id=rec.run_id,
            title=f"[{issue_key}] {title}",
            body=pr_body,
            files=files,
        )
        pr_dict = pr_result.to_dict()
        rec.artifacts["pull_request"] = pr_dict
        await self.run_store.update_run(rec)

        await self.event_bus.publish(
            run_id=rec.run_id,
            tenant_id=rec.tenant_id,
            event_type="github.draft_pr_opened",
            stage_name="build",
            payload=pr_dict,
        )

        jira_synced = False
        if self.jira_client is not None and rec.problem_payload.get("jira_issue_key"):
            jira_key = str(rec.problem_payload["jira_issue_key"])
            await self.jira_client.add_comment(
                jira_key,
                (
                    f"PVS opened Draft PR #{pr_result.pr_number}: {pr_result.html_url} "
                    f"(branch `{pr_result.branch_name}`, run `{rec.run_id}`, "
                    f"cost `${rec.total_cost_usd:.4f}`). Human review & merge required."
                ),
            )
            jira_synced = True

        return {**pr_dict, "jira_synced": jira_synced}


def bind_temporal_activities(activities: ValueStreamActivities) -> list[Any]:
    """
    Wrap ``ValueStreamActivities`` methods with ``@temporalio.activity.defn``
    for registration inside ``temporalio.worker.Worker``.
    """
    try:
        from temporalio import activity
    except ImportError as exc:
        raise ImportError(
            "temporalio is required to bind Temporal activities. "
            "Install via `pip install 'product-value-system[temporal]'`."
        ) from exc

    @activity.defn(name="pvs.execute_stage")
    async def _exec_stage(inp: ValueStreamActivityInput) -> ValueStreamActivityOutput:
        return await activities.execute_stage_activity(inp)

    @activity.defn(name="pvs.build_iteration")
    async def _build_iter(inp: ValueStreamActivityInput) -> ValueStreamActivityOutput:
        return await activities.build_iteration_activity(inp)

    @activity.defn(name="pvs.open_hitl_gate")
    async def _open_gate(payload: dict[str, Any]) -> str:
        return await activities.open_hitl_gate_activity(
            str(payload["run_id"]),
            str(payload["tenant_id"]),
            required_approvals=int(payload.get("required_approvals", 1)),
            required_roles=list(payload.get("required_roles") or ["approver"]),
        )

    @activity.defn(name="pvs.publish_draft_pr")
    async def _publish_draft_pr(payload: dict[str, Any]) -> dict[str, Any]:
        return await activities.publish_draft_pr_activity(
            str(payload["run_id"]),
            str(payload["tenant_id"]),
            files=dict(payload.get("files") or payload.get("file_changes") or {}),
            repo_override=str(payload["repo"]) if payload.get("repo") else None,
            base_branch_override=(
                str(payload["base_branch"]) if payload.get("base_branch") else None
            ),
        )

    @activity.defn(name="pvs.finalize_run")
    async def _finalize(payload: dict[str, Any]) -> dict[str, Any]:
        return await activities.finalize_run_activity(
            str(payload["run_id"]),
            str(payload["tenant_id"]),
            final_status=str(payload.get("final_status", "completed")),
            reason=str(payload.get("reason", "")),
        )

    return [_exec_stage, _build_iter, _open_gate, _publish_draft_pr, _finalize]
