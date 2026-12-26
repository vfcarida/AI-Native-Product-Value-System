"""
Pluggable ``WorkflowEngine`` protocol supporting:
- ``TemporalWorkflowEngine`` (production AWS EKS / Temporal Cloud PrivateLink)
- ``LocalWorkflowEngine`` (zero-infra SQLite/PostgreSQL ``RunJobQueue`` for dev & CI)
"""

from __future__ import annotations

import logging
from typing import Any, Protocol, runtime_checkable

from product_value_system.persistence.run_store import DurableRunRecord
from product_value_system.workflows.value_stream_workflow import ValueStreamWorkflowInput
from product_value_system.workflows.worker import DurableRunWorker, RunJobQueue

logger = logging.getLogger(__name__)


def workflow_id_for_run(tenant_id: str, run_id: str) -> str:
    """Deterministic Temporal workflow ID scoped by squad/tenant and run."""
    return f"pvs-run-{tenant_id}-{run_id}"


@runtime_checkable
class WorkflowEngine(Protocol):
    """Unified control-plane interface for starting and signaling durable Value Stream runs."""

    backend_name: str

    async def start_run(
        self,
        run: DurableRunRecord,
        *,
        require_human_approval: bool = True,
        max_build_iterations: int = 3,
    ) -> str:
        """Execute start run for ``WorkflowEngine``.

        Args:
            run: Input value for run.
            require_human_approval: Input value for require human approval.
            max_build_iterations: Input value for max build iterations.

        Returns:
            str: Computed result of ``start_run``.
        """
        ...

    async def signal_approval(
        self,
        run_id: str,
        *,
        tenant_id: str,
        actor_user_id: str,
        actor_role: str,
        comment: str = "",
        quorum_satisfied: bool = True,
    ) -> None:
        """Deliver a approval workflow signal for ``WorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            actor_role: Input value for actor role.
            comment: Input value for comment.
            quorum_satisfied: Input value for quorum satisfied.
        """
        ...

    async def signal_rejection(
        self,
        run_id: str,
        *,
        tenant_id: str,
        actor_user_id: str,
        comment: str = "",
    ) -> None:
        """Deliver a rejection workflow signal for ``WorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            comment: Input value for comment.
        """
        ...

    async def signal_cancel(
        self,
        run_id: str,
        *,
        tenant_id: str,
        reason: str = "",
    ) -> None:
        """Deliver a cancel workflow signal for ``WorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            reason: Input value for reason.
        """
        ...

    async def signal_budget_override(
        self,
        run_id: str,
        *,
        tenant_id: str,
        override_id: str,
        additional_usd: float,
        granted_by: str,
    ) -> None:
        """Deliver a budget override workflow signal for ``WorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            override_id: Input value for override id.
            additional_usd: Input value for additional usd.
            granted_by: Input value for granted by.
        """
        ...

    async def describe_run(self, run_id: str, *, tenant_id: str) -> dict[str, Any]:
        """Execute describe run for ``WorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.

        Returns:
            dict[str, Any]: Computed result of ``describe_run``.
        """
        ...


class LocalWorkflowEngine:
    """Zero-infrastructure workflow engine delegating to ``RunJobQueue`` + ``DurableRunWorker``."""

    backend_name = "local"

    def __init__(
        self,
        *,
        job_queue: RunJobQueue,
        worker: DurableRunWorker | None = None,
    ) -> None:
        self.job_queue = job_queue
        self.worker = worker

    async def start_run(
        self,
        run: DurableRunRecord,
        *,
        require_human_approval: bool = True,
        max_build_iterations: int = 3,
    ) -> str:
        """Execute start run for ``LocalWorkflowEngine``.

        Args:
            run: Input value for run.
            require_human_approval: Input value for require human approval.
            max_build_iterations: Input value for max build iterations.

        Returns:
            str: Computed result of ``start_run``.
        """
        job = await self.job_queue.enqueue(
            run_id=run.run_id,
            tenant_id=run.tenant_id,
            job_type="start",
            payload={
                "require_human_approval": require_human_approval,
                "max_build_iterations": max_build_iterations,
            },
        )
        if self.worker is not None:
            self.worker.notify()
        return job.job_id

    async def signal_approval(
        self,
        run_id: str,
        *,
        tenant_id: str,
        actor_user_id: str,
        actor_role: str,
        comment: str = "",
        quorum_satisfied: bool = True,
    ) -> None:
        """Deliver a approval workflow signal for ``LocalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            actor_role: Input value for actor role.
            comment: Input value for comment.
            quorum_satisfied: Input value for quorum satisfied.
        """
        if not quorum_satisfied:
            return
        await self.job_queue.enqueue(
            run_id=run_id,
            tenant_id=tenant_id,
            job_type="resume",
            payload={
                "approved_by": actor_user_id,
                "actor_role": actor_role,
                "comment": comment,
            },
        )
        if self.worker is not None:
            self.worker.notify()

    async def signal_rejection(
        self,
        run_id: str,
        *,
        tenant_id: str,
        actor_user_id: str,
        comment: str = "",
    ) -> None:
        """Deliver a rejection workflow signal for ``LocalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            comment: Input value for comment.
        """
        _ = (run_id, tenant_id, actor_user_id, comment)
        return None

    async def signal_cancel(
        self,
        run_id: str,
        *,
        tenant_id: str,
        reason: str = "",
    ) -> None:
        """Deliver a cancel workflow signal for ``LocalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            reason: Input value for reason.
        """
        _ = (run_id, tenant_id, reason)
        return None

    async def signal_budget_override(
        self,
        run_id: str,
        *,
        tenant_id: str,
        override_id: str,
        additional_usd: float,
        granted_by: str,
    ) -> None:
        """Deliver a budget override workflow signal for ``LocalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            override_id: Input value for override id.
            additional_usd: Input value for additional usd.
            granted_by: Input value for granted by.
        """
        await self.job_queue.enqueue(
            run_id=run_id,
            tenant_id=tenant_id,
            job_type="resume",
            payload={
                "resume_reason": "budget_override",
                "override_id": override_id,
                "additional_usd": additional_usd,
                "granted_by": granted_by,
            },
        )
        if self.worker is not None:
            self.worker.notify()

    async def describe_run(self, run_id: str, *, tenant_id: str) -> dict[str, Any]:
        """Execute describe run for ``LocalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.

        Returns:
            dict[str, Any]: Computed result of ``describe_run``.
        """
        return {
            "backend": self.backend_name,
            "workflow_id": workflow_id_for_run(tenant_id, run_id),
            "stats": await self.job_queue.queue_stats(),
        }


class TemporalWorkflowEngine:
    """
    Production Temporal.io ``WorkflowEngine`` for AWS EKS (supports both Temporal
    Cloud via PrivateLink/API key and Self-Hosted Temporal Server in EKS).

    Lazy-imports ``temporalio`` on first connection so slim API containers without
    Temporal dependencies still boot cleanly.
    """

    backend_name = "temporal"

    def __init__(
        self,
        *,
        target_host: str = "localhost:7233",
        namespace: str = "default",
        task_queue: str = "pvs-value-stream",
        api_key: str | None = None,
        tls: bool = False,
        client: Any | None = None,
    ) -> None:
        self.target_host = target_host.strip() or "localhost:7233"
        self.namespace = namespace.strip() or "default"
        self.task_queue = task_queue.strip() or "pvs-value-stream"
        self.api_key = api_key or None
        self.tls = bool(tls or self.api_key)
        self._client: Any | None = client

    async def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            from temporalio.client import Client
        except ImportError as exc:
            raise ImportError(
                "temporalio is required when PVS_WORKFLOW_ENGINE=temporal. "
                "Install via `pip install 'product-value-system[temporal]'`."
            ) from exc

        connect_kwargs: dict[str, Any] = {
            "namespace": self.namespace,
            "tls": self.tls,
        }
        if self.api_key:
            connect_kwargs["api_key"] = self.api_key
        self._client = await Client.connect(self.target_host, **connect_kwargs)
        logger.info(
            "Connected TemporalWorkflowEngine to %s (namespace=%s, task_queue=%s)",
            self.target_host,
            self.namespace,
            self.task_queue,
        )
        return self._client

    async def start_run(
        self,
        run: DurableRunRecord,
        *,
        require_human_approval: bool = True,
        max_build_iterations: int = 3,
    ) -> str:
        """Execute start run for ``TemporalWorkflowEngine``.

        Args:
            run: Input value for run.
            require_human_approval: Input value for require human approval.
            max_build_iterations: Input value for max build iterations.

        Returns:
            str: Computed result of ``start_run``.
        """
        client = await self._get_client()
        wf_id = workflow_id_for_run(run.tenant_id, run.run_id)
        repo_policy = run.problem_payload.get("repository_policy") or {}
        req_approvals = max(1, int(repo_policy.get("required_approvals", 1)))
        req_roles = tuple(str(r) for r in (repo_policy.get("required_roles") or ["approver"]))
        block_self = bool(repo_policy.get("block_self_approval", False))

        wf_input = ValueStreamWorkflowInput(
            run_id=run.run_id,
            tenant_id=run.tenant_id,
            created_by=run.created_by,
            require_human_approval=require_human_approval,
            required_approvals=req_approvals,
            required_roles=req_roles,
            block_self_approval=block_self,
            max_build_iterations=max(1, int(max_build_iterations)),
        )
        await client.start_workflow(
            "ValueStreamWorkflow",
            wf_input,
            id=wf_id,
            task_queue=self.task_queue,
        )
        return wf_id

    async def signal_approval(
        self,
        run_id: str,
        *,
        tenant_id: str,
        actor_user_id: str,
        actor_role: str,
        comment: str = "",
        quorum_satisfied: bool = True,
    ) -> None:
        """Deliver a approval workflow signal for ``TemporalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            actor_role: Input value for actor role.
            comment: Input value for comment.
            quorum_satisfied: Input value for quorum satisfied.
        """
        _ = quorum_satisfied
        client = await self._get_client()
        handle = client.get_workflow_handle(workflow_id_for_run(tenant_id, run_id))
        await handle.signal(
            "submit_approval",
            {
                "actor_user_id": actor_user_id,
                "actor_role": actor_role,
                "comment": comment,
            },
        )

    async def signal_rejection(
        self,
        run_id: str,
        *,
        tenant_id: str,
        actor_user_id: str,
        comment: str = "",
    ) -> None:
        """Deliver a rejection workflow signal for ``TemporalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            actor_user_id: Input value for actor user id.
            comment: Input value for comment.
        """
        client = await self._get_client()
        handle = client.get_workflow_handle(workflow_id_for_run(tenant_id, run_id))
        await handle.signal(
            "reject_run",
            {"actor_user_id": actor_user_id, "comment": comment},
        )

    async def signal_cancel(
        self,
        run_id: str,
        *,
        tenant_id: str,
        reason: str = "",
    ) -> None:
        """Deliver a cancel workflow signal for ``TemporalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            reason: Input value for reason.
        """
        client = await self._get_client()
        handle = client.get_workflow_handle(workflow_id_for_run(tenant_id, run_id))
        await handle.signal("cancel_run", {"reason": reason})

    async def signal_budget_override(
        self,
        run_id: str,
        *,
        tenant_id: str,
        override_id: str,
        additional_usd: float,
        granted_by: str,
    ) -> None:
        """Deliver a budget override workflow signal for ``TemporalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.
            override_id: Input value for override id.
            additional_usd: Input value for additional usd.
            granted_by: Input value for granted by.
        """
        client = await self._get_client()
        handle = client.get_workflow_handle(workflow_id_for_run(tenant_id, run_id))
        await handle.signal(
            "grant_budget_override",
            {
                "override_id": override_id,
                "additional_usd": float(additional_usd),
                "granted_by": granted_by,
            },
        )

    async def describe_run(self, run_id: str, *, tenant_id: str) -> dict[str, Any]:
        """Execute describe run for ``TemporalWorkflowEngine``.

        Args:
            run_id: Input value for run id.
            tenant_id: Input value for tenant id.

        Returns:
            dict[str, Any]: Computed result of ``describe_run``.
        """
        client = await self._get_client()
        wf_id = workflow_id_for_run(tenant_id, run_id)
        handle = client.get_workflow_handle(wf_id)
        state = await handle.query("get_state")
        return {
            "backend": self.backend_name,
            "workflow_id": wf_id,
            "task_queue": self.task_queue,
            "state": state,
        }


# Unambiguous alias distinguishing Control-Plane durable orchestration from
# ``product_value_system.orchestrator.WorkflowEngine`` (DAG stage scheduler).
DurableWorkflowEngine = WorkflowEngine
