"""Workflow execution context, stage results, audit events, and summary models (W5-02)."""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _format_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_dt(raw: str | datetime | None) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class WorkflowExecutionEvent:
    """Structured immutable entry stored in :attr:`WorkflowContext.audit_trail`."""

    timestamp: str
    event_type: str
    stage_name: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``WorkflowExecutionEvent`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "timestamp": self.timestamp,
            "event_type": self.event_type,
            "stage_name": self.stage_name,
            "details": copy.deepcopy(self.details),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> WorkflowExecutionEvent:
        """Construct a ``WorkflowExecutionEvent`` instance from a serialized dictionary.

        Args:
            data: Input value for data.

        Returns:
            WorkflowExecutionEvent: Computed result of ``from_dict``.
        """
        return cls(
            timestamp=str(data.get("timestamp", _utc_now_iso())),
            event_type=str(data.get("event_type", "unknown")),
            stage_name=str(data.get("stage_name", "")),
            details=dict(data.get("details") or {}),
        )


@dataclass
class WorkflowStageResult:
    """Execution outcome for a single enhanced workflow stage (distinct from EVO state_machine)."""

    stage_name: str = ""
    output: Any = None
    succeeded: bool = True
    failed: bool = False
    skipped: bool = False
    skip_reason: str | None = None
    error: str | None = None
    exception_type: str | None = None
    retry_count: int = 0
    retry_history: list[dict[str, Any]] = field(default_factory=list)
    duration_seconds: float = 0.0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    branch_taken: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.skipped:
            self.succeeded = False
            self.failed = False
        elif self.failed:
            self.succeeded = False
        elif not self.succeeded:
            self.failed = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize stage result to a JSON-compatible dictionary."""
        return {
            "stage_name": self.stage_name,
            "output": self.output,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
            "error": self.error,
            "exception_type": self.exception_type,
            "retry_count": self.retry_count,
            "retry_history": list(self.retry_history),
            "duration_seconds": self.duration_seconds,
            "started_at": _format_dt(self.started_at),
            "completed_at": _format_dt(self.completed_at),
            "branch_taken": self.branch_taken,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> WorkflowStageResult:
        """Reconstruct a :class:`WorkflowStageResult` from serialized data."""
        return cls(
            stage_name=str(data.get("stage_name", "")),
            output=data.get("output"),
            succeeded=bool(data.get("succeeded", True)),
            failed=bool(data.get("failed", False)),
            skipped=bool(data.get("skipped", False)),
            skip_reason=str(data["skip_reason"]) if data.get("skip_reason") is not None else None,
            error=str(data["error"]) if data.get("error") is not None else None,
            exception_type=(
                str(data["exception_type"]) if data.get("exception_type") is not None else None
            ),
            retry_count=int(data.get("retry_count", 0)),
            retry_history=list(data.get("retry_history") or ()),
            duration_seconds=float(data.get("duration_seconds", 0.0)),
            started_at=_parse_dt(data.get("started_at")),
            completed_at=_parse_dt(data.get("completed_at")),
            branch_taken=(
                str(data["branch_taken"]) if data.get("branch_taken") is not None else None
            ),
            metadata=dict(data.get("metadata") or {}),
        )


# Module-local alias aligned with W5-02 prompt examples without overriding state_machine.StageResult
StageResult = WorkflowStageResult


@dataclass
class WorkflowContext:
    """Thread-safe shared execution context propagated across conditions, policies, and stages."""

    workflow_id: str = field(default_factory=lambda: str(uuid4()))
    inputs: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    stage_results: dict[str, WorkflowStageResult] = field(default_factory=dict)
    execution_history: list[str] = field(default_factory=list)
    audit_trail: list[WorkflowExecutionEvent] = field(default_factory=list)
    branches_taken: dict[str, str] = field(default_factory=dict)
    stage_manager: Any | None = field(default=None, repr=False, compare=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)

    def record_result(self, result: WorkflowStageResult) -> None:
        """Store a stage outcome and append executed stage names to ``execution_history``."""
        with self._lock:
            if result.stage_name:
                self.stage_results[result.stage_name] = result
                if not result.skipped and result.stage_name not in self.execution_history:
                    self.execution_history.append(result.stage_name)

    def record_event(self, event_type: str, stage_name: str, **details: Any) -> None:
        """Append a timestamped audit entry describing a workflow lifecycle event."""
        event = WorkflowExecutionEvent(
            timestamp=_utc_now_iso(),
            event_type=event_type,
            stage_name=stage_name,
            details=dict(details),
        )
        with self._lock:
            self.audit_trail.append(event)

    def record_branch(self, stage_name: str, branch_label: str) -> None:
        """Record which branch path was chosen by a conditional or choice stage."""
        with self._lock:
            self.branches_taken[stage_name] = branch_label
        self.record_event("branch_selected", stage_name, branch=branch_label)

    def set_metadata(self, key: str, value: Any) -> None:
        """Atomically write a metadata entry visible to downstream stages."""
        with self._lock:
            self.metadata[key] = value

    def get_metadata(self, key: str, default: Any = None) -> Any:
        """Atomically read a metadata entry with optional fallback."""
        with self._lock:
            return self.metadata.get(key, default)

    def get_result(self, stage_name: str) -> WorkflowStageResult | None:
        """Return the recorded :class:`WorkflowStageResult` for ``stage_name``, if present."""
        with self._lock:
            return self.stage_results.get(stage_name)

    def to_dict(self) -> dict[str, Any]:
        """Serialize persistent workflow state (excluding live locks and stage_manager)."""
        with self._lock:
            return {
                "workflow_id": self.workflow_id,
                "inputs": copy.deepcopy(self.inputs),
                "metadata": copy.deepcopy(self.metadata),
                "stage_results": {k: v.to_dict() for k, v in self.stage_results.items()},
                "execution_history": list(self.execution_history),
                "audit_trail": [ev.to_dict() for ev in self.audit_trail],
                "branches_taken": dict(self.branches_taken),
            }

    def to_json(self) -> str:
        """Serialize workflow context to a UTF-8 JSON string."""
        return json.dumps(self.to_dict(), default=str, sort_keys=True)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> WorkflowContext:
        """Deserialize a :class:`WorkflowContext` from a plain mapping."""
        raw_results = data.get("stage_results") or {}
        stage_results = {
            str(name): (
                val if isinstance(val, WorkflowStageResult) else WorkflowStageResult.from_dict(val)
            )
            for name, val in raw_results.items()
        }
        raw_audit = data.get("audit_trail") or ()
        audit_trail = [
            ev if isinstance(ev, WorkflowExecutionEvent) else WorkflowExecutionEvent.from_dict(ev)
            for ev in raw_audit
        ]
        return cls(
            workflow_id=str(data.get("workflow_id") or uuid4()),
            inputs=dict(data.get("inputs") or {}),
            metadata=dict(data.get("metadata") or {}),
            stage_results=stage_results,
            execution_history=[str(s) for s in (data.get("execution_history") or ())],
            audit_trail=audit_trail,
            branches_taken={str(k): str(v) for k, v in (data.get("branches_taken") or {}).items()},
        )

    @classmethod
    def from_json(cls, payload: str) -> WorkflowContext:
        """Deserialize a :class:`WorkflowContext` from a JSON string."""
        parsed = json.loads(payload)
        if not isinstance(parsed, Mapping):
            raise ValueError("Serialized WorkflowContext must decode to a JSON object")
        return cls.from_dict(parsed)


@dataclass
class WorkflowResult:
    """Aggregated outcome emitted by :class:`WorkflowEngine.execute_workflow`."""

    workflow_id: str = ""
    succeeded: bool = True
    results: list[WorkflowStageResult] = field(default_factory=list)
    stages: dict[str, WorkflowStageResult] = field(default_factory=dict)
    stage_results: dict[str, WorkflowStageResult] = field(default_factory=dict)
    executed_stages: list[str] = field(default_factory=list)
    skipped_stages: list[str] = field(default_factory=list)
    failed_stages: list[str] = field(default_factory=list)
    branches_taken: dict[str, str] = field(default_factory=dict)
    audit_trail: list[WorkflowExecutionEvent] = field(default_factory=list)
    parallel_layers: list[list[str]] = field(default_factory=list)
    peak_concurrency: int = 0
    duration: float = 0.0
    estimated_sequential_duration: float = 0.0
    speedup: float = 1.0
    used_sequential_fallback: bool = False
    dot_graph: str | None = None
    error: str | None = None

    @property
    def failed(self) -> bool:
        """Return the failed attribute for ``WorkflowResult``.

        Returns:
            bool: Computed result of ``failed``.
        """
        return not self.succeeded

    @property
    def stages_executed(self) -> int:
        """Return the stages executed attribute for ``WorkflowResult``.

        Returns:
            int: Computed result of ``stages_executed``.
        """
        return len(self.executed_stages)

    @property
    def stages_skipped(self) -> int:
        """Return the stages skipped attribute for ``WorkflowResult``.

        Returns:
            int: Computed result of ``stages_skipped``.
        """
        return len(self.skipped_stages)

    @property
    def stages_failed(self) -> int:
        """Return the stages failed attribute for ``WorkflowResult``.

        Returns:
            int: Computed result of ``stages_failed``.
        """
        return len(self.failed_stages)

    def to_dict(self) -> dict[str, Any]:
        """Serialize aggregated workflow execution summary for reporting or audit."""
        return {
            "workflow_id": self.workflow_id,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "stages_executed": self.stages_executed,
            "stages_skipped": self.stages_skipped,
            "stages_failed": self.stages_failed,
            "executed_stages": list(self.executed_stages),
            "skipped_stages": list(self.skipped_stages),
            "failed_stages": list(self.failed_stages),
            "branches_taken": dict(self.branches_taken),
            "parallel_layers": [list(layer) for layer in self.parallel_layers],
            "peak_concurrency": self.peak_concurrency,
            "duration": round(self.duration, 6),
            "estimated_sequential_duration": round(self.estimated_sequential_duration, 6),
            "speedup": round(self.speedup, 4),
            "used_sequential_fallback": self.used_sequential_fallback,
            "results": [r.to_dict() for r in self.results],
            "audit_trail": [ev.to_dict() for ev in self.audit_trail],
            "error": self.error,
        }


__all__ = [
    "StageResult",
    "WorkflowContext",
    "WorkflowExecutionEvent",
    "WorkflowResult",
    "WorkflowStageResult",
]
