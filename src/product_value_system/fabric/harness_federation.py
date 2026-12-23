"""Multi-Harness BYO Agent Federation, Headless ``pvs exec`` & Local<->Cloud Handoff (W19-03).

Allows engineering teams to run external coding agents (``claude-code``, ``codex``,
``cursor-cli``, ``antigravity``) alongside ``pvs-native`` under the exact same
deterministic Control Plane invariants:
- Cedar Policy authorization check (blocks forbidden production/auto-merge actions)
- FinOps real-USD budget gate (``estimated_cost_usd <= budget_usd``)
- Transparent ``ContextXRayBuilder`` manifest (SHA-256 anchored)
- Post-execution ``VerificationGuardSuite`` (AST Assertion Integrity & Anti-Shortcut)
- Portable Local Git-Worktree <-> Cloud MicroVM :class:`HandoffBundle`
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.fabric.context_xray import ContextXRayBuilder
from product_value_system.fabric.verification_guards import VerificationGuardSuite

FORBIDDEN_UNATTENDED_TOKENS: tuple[str, ...] = (
    "merge --admin",
    "push --force",
    "bypass-cedar",
    "disable-rls",
    "skip-verification",
)


def now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class HarnessDescriptor:
    """Declarative metadata for a federated coding-agent harness."""

    harness_id: str
    display_name: str
    vendor: str
    command_template: str
    protocols: tuple[str, ...]
    supports_worktree: bool = True
    supports_microvm: bool = True
    avg_cost_per_task_usd: float = 0.08
    governance_invariants: tuple[str, ...] = (
        "cedar_policy_enforced",
        "finops_budget_capped",
        "context_xray_captured",
        "ast_verification_guards",
        "hmac_audit_logged",
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize descriptor to a JSON-safe dictionary."""
        return {
            "harness_id": self.harness_id,
            "display_name": self.display_name,
            "vendor": self.vendor,
            "command_template": self.command_template,
            "protocols": list(self.protocols),
            "supports_worktree": self.supports_worktree,
            "supports_microvm": self.supports_microvm,
            "avg_cost_per_task_usd": self.avg_cost_per_task_usd,
            "governance_invariants": list(self.governance_invariants),
        }


BUILTIN_HARNESSES: dict[str, HarnessDescriptor] = {
    "pvs-native": HarnessDescriptor(
        harness_id="pvs-native",
        display_name="PVS Native Blueprint Agent",
        vendor="Product Value System",
        command_template="pvs run --mode autonomous",
        protocols=("mcp", "a2a", "ag-ui"),
        avg_cost_per_task_usd=0.05,
    ),
    "claude-code": HarnessDescriptor(
        harness_id="claude-code",
        display_name="Claude Code (Anthropic)",
        vendor="Anthropic",
        command_template="claude -p '{task}' --output-format json",
        protocols=("mcp", "agents-md"),
        avg_cost_per_task_usd=0.14,
    ),
    "codex": HarnessDescriptor(
        harness_id="codex",
        display_name="OpenAI Codex CLI",
        vendor="OpenAI",
        command_template="codex exec --sandbox workspace-write '{task}'",
        protocols=("mcp", "agents-md"),
        avg_cost_per_task_usd=0.11,
    ),
    "cursor-cli": HarnessDescriptor(
        harness_id="cursor-cli",
        display_name="Cursor Background Agent CLI",
        vendor="Anysphere",
        command_template="cursor-agent --headless '{task}'",
        protocols=("mcp", "agents-md"),
        avg_cost_per_task_usd=0.09,
    ),
    "antigravity": HarnessDescriptor(
        harness_id="antigravity",
        display_name="Google Antigravity Agent",
        vendor="Google DeepMind",
        command_template="agy run --headless '{task}'",
        protocols=("mcp", "a2a", "agents-md"),
        avg_cost_per_task_usd=0.07,
    ),
}


@dataclass(frozen=True)
class FederatedExecRequest:
    """Governed execution request targeting any registered BYO agent harness."""

    harness_id: str
    task: str
    target_paths: tuple[str, ...] = ()
    tenant_id: str = "default"
    actor: str = "ci-runner"
    budget_usd: float = 1.0
    environment: str = "local_worktree"  # local_worktree | cloud_microvm
    dry_run: bool = True
    proposed_patches: dict[str, str] = field(default_factory=dict)
    live_command: tuple[str, ...] = ()
    agent_role: str = "build"
    has_human_approval: bool = False
    cost_so_far: float = 0.0


@dataclass(frozen=True)
class HandoffBundle:
    """Portable state envelope enabling Local Git-Worktree <-> Cloud MicroVM handoff."""

    handoff_id: str
    harness_id: str
    source_env: str
    target_env: str
    worktree_branch: str
    context_manifest_sha256: str
    checkpoint_stage: str
    clean_context_session_id: str
    resumable: bool = True
    created_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize handoff bundle to a JSON-safe dictionary."""
        return {
            "handoff_id": self.handoff_id,
            "harness_id": self.harness_id,
            "source_env": self.source_env,
            "target_env": self.target_env,
            "worktree_branch": self.worktree_branch,
            "context_manifest_sha256": self.context_manifest_sha256,
            "checkpoint_stage": self.checkpoint_stage,
            "clean_context_session_id": self.clean_context_session_id,
            "resumable": self.resumable,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class FederatedExecResult:
    """Complete governed execution report for ``pvs exec`` and `/api/v1/fabric/harnesses/exec`."""

    exec_id: str
    harness_id: str
    status: str  # completed | dry_run_ready | blocked_cedar | blocked_budget | blocked_guard
    exit_code: int
    cedar_allowed: bool
    budget_ok: bool
    verification_passed: bool
    estimated_cost_usd: float
    budget_usd: float
    blocking_reasons: tuple[str, ...]
    context_manifest_sha256: str
    context_tokens: int
    handoff_bundle: HandoffBundle
    live_worktree_output: dict[str, Any] | None = None
    executed_at: str = field(default_factory=now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize governed execution result to a JSON-safe dictionary."""
        return {
            "exec_id": self.exec_id,
            "harness_id": self.harness_id,
            "status": self.status,
            "exit_code": self.exit_code,
            "cedar_allowed": self.cedar_allowed,
            "budget_ok": self.budget_ok,
            "verification_passed": self.verification_passed,
            "estimated_cost_usd": round(self.estimated_cost_usd, 4),
            "budget_usd": round(self.budget_usd, 4),
            "blocking_reasons": list(self.blocking_reasons),
            "context_manifest_sha256": self.context_manifest_sha256,
            "context_tokens": self.context_tokens,
            "handoff_bundle": self.handoff_bundle.to_dict(),
            "live_worktree_output": (
                dict(self.live_worktree_output) if self.live_worktree_output is not None else None
            ),
            "executed_at": self.executed_at,
        }


RunnerFn = Callable[[FederatedExecRequest, HarnessDescriptor], dict[str, str]]


class FederatedHarnessExecutor:
    """Unified Control Plane governor for PVS Native + external BYO agent harnesses."""

    def __init__(
        self,
        *,
        harnesses: dict[str, HarnessDescriptor] | None = None,
        custom_runner: RunnerFn | None = None,
        live_runner: Any | None = None,
        policy_engine: Any | None = None,
    ) -> None:
        self._harnesses = dict(harnesses or BUILTIN_HARNESSES)
        self._custom_runner = custom_runner
        self._live_runner = live_runner
        self._policy_engine = policy_engine

    def _get_policy_engine(self) -> Any:
        if self._policy_engine is None:
            from product_value_system.policy.engine import PolicyEngine

            self._policy_engine = PolicyEngine()
        return self._policy_engine

    def list_harnesses(self) -> list[HarnessDescriptor]:
        """Return all registered BYO agent harnesses sorted by ID."""
        return [self._harnesses[k] for k in sorted(self._harnesses)]

    def get_harness(self, harness_id: str) -> HarnessDescriptor | None:
        """Look up one harness descriptor by canonical ID."""
        return self._harnesses.get(harness_id.strip().lower())

    def _check_cedar_policy(
        self,
        task_or_req: str | FederatedExecRequest,
        *,
        estimated_cost_usd: float = 0.0,
    ) -> tuple[bool, str]:
        req = (
            task_or_req
            if isinstance(task_or_req, FederatedExecRequest)
            else FederatedExecRequest(harness_id="pvs-native", task=task_or_req)
        )
        lowered = req.task.lower()
        for token in FORBIDDEN_UNATTENDED_TOKENS:
            if token in lowered:
                return False, f"Cedar policy denied unattended directive containing '{token}'"

        engine = self._get_policy_engine()
        decision = engine.authorize(
            principal={
                "type": "Agent",
                "name": req.agent_role,
                "costBudget": float(req.budget_usd),
            },
            action={"type": "execute"},
            resource={"type": "Tool", "name": "sandbox"},
            context={
                "environment": "sandbox",
                "iteration_count": 0,
                "has_human_approval": req.has_human_approval,
                "cost_so_far": float(estimated_cost_usd),
                "tenant_id": req.tenant_id,
                "harness_id": req.harness_id,
            },
        )
        if not decision.is_allowed():
            return False, f"Cedar PolicyEngine denied harness execution: {decision.reason}"
        return True, ""

    def create_handoff(
        self,
        *,
        harness_id: str,
        source_env: str,
        worktree_branch: str,
        context_manifest_sha256: str,
        checkpoint_stage: str = "build_verified",
    ) -> HandoffBundle:
        """Create a portable Local Git-Worktree <-> Cloud MicroVM handoff bundle."""
        target_env = "cloud_microvm" if source_env == "local_worktree" else "local_worktree"
        return HandoffBundle(
            handoff_id=f"hof_{uuid.uuid4().hex[:10]}",
            harness_id=harness_id,
            source_env=source_env,
            target_env=target_env,
            worktree_branch=worktree_branch,
            context_manifest_sha256=context_manifest_sha256,
            checkpoint_stage=checkpoint_stage,
            clean_context_session_id=f"ctx-{uuid.uuid4().hex[:8]}",
            resumable=True,
        )

    @staticmethod
    def _resolve_outcome(
        *, cedar_ok: bool, budget_ok: bool, verification_ok: bool, dry_run: bool
    ) -> tuple[str, int]:
        if not cedar_ok:
            return "blocked_cedar", 2
        if not budget_ok:
            return "blocked_budget", 2
        if not verification_ok:
            return "blocked_guard", 2
        return ("dry_run_ready" if dry_run else "completed"), 0

    async def _collect_execution_patches(
        self,
        req: FederatedExecRequest,
        descriptor: HarnessDescriptor,
        *,
        repo_root: Path,
        branch: str,
        blocked: bool,
    ) -> tuple[dict[str, str], dict[str, Any] | None]:
        patches = dict(req.proposed_patches)
        if patches or req.dry_run or blocked:
            return patches, None
        if self._custom_runner is not None:
            return dict(self._custom_runner(req, descriptor)), None
        if req.live_command:
            from product_value_system.fabric.live_connectors import LiveWorktreeHarnessRunner

            runner = self._live_runner or LiveWorktreeHarnessRunner()
            wt_out = await runner.execute_in_worktree(
                repo_root=repo_root,
                branch=branch,
                command=req.live_command,
                env_overrides={
                    "PVS_HARNESS_ID": descriptor.harness_id,
                    "PVS_TENANT_ID": req.tenant_id,
                },
            )
            return dict(wt_out.patches), wt_out.to_dict()
        return patches, None

    async def execute(
        self,
        req: FederatedExecRequest,
        *,
        repo_root: Path | str | None = None,
    ) -> FederatedExecResult:
        """Run a BYO harness task under Cedar, FinOps, Context X-Ray & Verification Guards."""
        descriptor = self.get_harness(req.harness_id)
        if descriptor is None:
            known = ", ".join(sorted(self._harnesses))
            raise ValueError(f"Unknown harness '{req.harness_id}'. Available: {known}")

        root = Path(repo_root).resolve() if repo_root is not None else Path.cwd()
        xray = await ContextXRayBuilder().build(
            repo_root=root,
            tenant_id=req.tenant_id,
            paths=list(req.target_paths),
            query=req.task[:80],
        )
        manifest_sha = hashlib.sha256(
            json.dumps(xray.to_dict(), sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        branch = f"pvs/{descriptor.harness_id}/{uuid.uuid4().hex[:6]}"
        handoff = self.create_handoff(
            harness_id=descriptor.harness_id,
            source_env=req.environment,
            worktree_branch=branch,
            context_manifest_sha256=manifest_sha,
        )

        blocking: list[str] = []
        est_cost = round(descriptor.avg_cost_per_task_usd + xray.cost_per_pr.total_usd, 4)
        budget_ok = est_cost <= req.budget_usd
        cedar_ok, cedar_reason = self._check_cedar_policy(
            req, estimated_cost_usd=req.cost_so_far
        )
        if not cedar_ok:
            blocking.append(cedar_reason)
        if not budget_ok:
            blocking.append(
                f"FinOps budget exceeded: estimated ${est_cost:.4f} > limit ${req.budget_usd:.4f}"
            )

        patches, live_out = await self._collect_execution_patches(
            req, descriptor, repo_root=root, branch=branch, blocked=bool(blocking)
        )

        guard_report = VerificationGuardSuite.evaluate_patches(patches) if patches else None
        verification_ok = guard_report.passed if guard_report is not None else True
        if not verification_ok and guard_report is not None:
            blocking.append(
                f"VerificationGuardSuite blocked {guard_report.blocking_count} violation(s)"
            )

        status, exit_code = self._resolve_outcome(
            cedar_ok=cedar_ok,
            budget_ok=budget_ok,
            verification_ok=verification_ok,
            dry_run=req.dry_run,
        )
        return FederatedExecResult(
            exec_id=f"fex_{uuid.uuid4().hex[:10]}",
            harness_id=descriptor.harness_id,
            status=status,
            exit_code=exit_code,
            cedar_allowed=cedar_ok,
            budget_ok=budget_ok,
            verification_passed=verification_ok,
            estimated_cost_usd=est_cost,
            budget_usd=req.budget_usd,
            blocking_reasons=tuple(blocking),
            context_manifest_sha256=manifest_sha,
            context_tokens=xray.total_context_tokens,
            handoff_bundle=handoff,
            live_worktree_output=live_out,
        )


__all__ = [
    "BUILTIN_HARNESSES",
    "FederatedExecRequest",
    "FederatedExecResult",
    "FederatedHarnessExecutor",
    "HandoffBundle",
    "HarnessDescriptor",
]
