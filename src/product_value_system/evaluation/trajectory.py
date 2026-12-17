"""
ReAct trajectory data models, JSON/JSONL serialization, and EVO-012 bridge (W4-01).

Provides compact (<10KB typical) structured representations of agent
observation -> thought -> action -> result cycles with summary statistics and
lossless interoperability with ``AgentTrajectory`` from ``trajectory_capture.py``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from product_value_system.evaluation.trajectory_capture import (
        AgentTrajectory,
    )
    from product_value_system.evaluation.trajectory_capture import (
        TrajectoryStep as LegacyTrajectoryStep,
    )

NON_TOOL_ACTIONS: frozenset[str] = frozenset(
    {"", "final", "final_answer", "finish", "respond", "complete", "none", "answer"}
)


def _parse_iso(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _format_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass
class TrajectoryStep:
    """Single observation -> thought -> action -> result cycle in an agent trajectory."""

    timestamp: datetime
    step_number: int
    observation: str
    thought: str
    action: str
    action_input: dict[str, Any] = field(default_factory=dict)
    result: Any = None
    duration_ms: float = 0.0
    error: str | None = None
    is_tool_call: bool | None = None

    def __post_init__(self) -> None:
        if isinstance(self.timestamp, str):
            self.timestamp = _parse_iso(self.timestamp) or datetime.now(UTC)
        elif self.timestamp.tzinfo is None:
            self.timestamp = self.timestamp.replace(tzinfo=UTC)
        if self.step_number < 1:
            raise ValueError(f"step_number must be >= 1, got {self.step_number}")
        if self.duration_ms < 0:
            raise ValueError(f"duration_ms must be >= 0, got {self.duration_ms}")
        if self.is_tool_call is None:
            self.is_tool_call = self.action.strip().lower() not in NON_TOOL_ACTIONS

    @property
    def uses_tool(self) -> bool:
        """Return ``True`` when this step represents an external tool invocation."""
        return bool(self.is_tool_call)

    def action_signature(self) -> str:
        """Canonical string uniquely identifying ``(action, action_input)``."""
        normalized_action = self.action.strip().lower()
        serialized_input = json.dumps(self.action_input, sort_keys=True, default=str)
        return f"{normalized_action}:{serialized_input}"

    def to_dict(self) -> dict[str, Any]:
        """Serialize step into a compact JSON-compatible dictionary."""
        payload: dict[str, Any] = {
            "t": _format_iso(self.timestamp),
            "timestamp": _format_iso(self.timestamp),
            "step_number": self.step_number,
            "observation": self.observation,
            "thought": self.thought,
            "action": self.action,
            "action_input": self.action_input,
            "result": self.result,
            "duration_ms": round(float(self.duration_ms), 3),
        }
        payload.pop("t")
        if self.error is not None:
            payload["error"] = self.error
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TrajectoryStep:
        """Deserialize a ``TrajectoryStep`` from a dictionary."""
        raw_input = data.get("action_input")
        action_input = dict(raw_input) if isinstance(raw_input, Mapping) else {}
        raw_err = data.get("error")
        return cls(
            timestamp=_parse_iso(data.get("timestamp")) or datetime.now(UTC),
            step_number=int(data.get("step_number", data.get("step_index", 1))),
            observation=str(data.get("observation") or ""),
            thought=str(data.get("thought") or ""),
            action=str(data.get("action") or ""),
            action_input=action_input,
            result=data.get("result"),
            duration_ms=max(0.0, float(data.get("duration_ms", data.get("latency_ms", 0.0)))),
            error=str(raw_err) if raw_err is not None else None,
            is_tool_call=(
                bool(data["is_tool_call"]) if data.get("is_tool_call") is not None else None
            ),
        )

    @classmethod
    def from_evo012_step(
        cls,
        legacy: LegacyTrajectoryStep,
        *,
        prior_observation: str = "",
    ) -> TrajectoryStep:
        """Convert an EVO-012 ``trajectory_capture.TrajectoryStep`` into W4-01 format."""
        action_name = "final_answer"
        action_input: dict[str, Any] = {}
        if isinstance(legacy.action, Mapping):
            action_name = str(legacy.action.get("tool") or legacy.action.get("name") or "tool_call")
            params = legacy.action.get("parameters") or legacy.action.get("arguments")
            if isinstance(params, Mapping):
                action_input = dict(params)
            else:
                action_input = {k: v for k, v in legacy.action.items() if k not in {"tool", "name"}}
        result_text = legacy.observation if legacy.observation is not None else None
        error_text: str | None = None
        if legacy.policy_checked and legacy.policy_decision == "DENY":
            error_text = "Policy decision: DENY"
        return cls(
            timestamp=legacy.timestamp,
            step_number=max(1, int(legacy.step_index)),
            observation=prior_observation,
            thought=legacy.thought,
            action=action_name,
            action_input=action_input,
            result=result_text,
            duration_ms=max(0.0, float(legacy.latency_ms)),
            error=error_text,
        )

    def to_evo012_step(self) -> LegacyTrajectoryStep:
        """Convert this step into an EVO-012 ``trajectory_capture.TrajectoryStep``."""
        from product_value_system.evaluation.trajectory_capture import (
            TrajectoryStep as LegacyTrajectoryStep,
        )

        action_payload: dict[str, Any] | None = (
            {"tool": self.action, "parameters": dict(self.action_input)} if self.uses_tool else None
        )
        obs = (
            f"ERROR: {self.error}"
            if self.error is not None
            else (
                self.result
                if isinstance(self.result, str)
                else (json.dumps(self.result, default=str) if self.result is not None else None)
            )
        )
        return LegacyTrajectoryStep(
            step_index=self.step_number,
            timestamp=self.timestamp,
            thought=self.thought,
            action=action_payload,
            observation=obs,
            latency_ms=self.duration_ms,
        )


def _step_has_error(step: TrajectoryStep) -> bool:
    return step.error is not None and bool(step.error.strip())


@dataclass
class Trajectory:
    """Complete agent reasoning-and-acting execution trajectory with metadata."""

    steps: list[TrajectoryStep] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    capture_errors: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.metadata = dict(self.metadata)
        self.metadata.setdefault("trajectory_id", str(uuid4()))
        self.metadata.setdefault("task", "")
        self.metadata.setdefault("agent_type", "unknown")
        self.metadata.setdefault("success", True)
        if "start_time" in self.metadata and isinstance(self.metadata["start_time"], datetime):
            self.metadata["start_time"] = _format_iso(self.metadata["start_time"])
        if "end_time" in self.metadata and isinstance(self.metadata["end_time"], datetime):
            self.metadata["end_time"] = _format_iso(self.metadata["end_time"])

    @property
    def trajectory_id(self) -> str:
        """Return the trajectory id attribute for ``Trajectory``.

        Returns:
            str: Computed result of ``trajectory_id``.
        """
        return str(self.metadata.get("trajectory_id", ""))

    @property
    def task(self) -> str:
        """Return the task attribute for ``Trajectory``.

        Returns:
            str: Computed result of ``task``.
        """
        return str(self.metadata.get("task", ""))

    @property
    def agent_type(self) -> str:
        """Return the agent type attribute for ``Trajectory``.

        Returns:
            str: Computed result of ``agent_type``.
        """
        return str(self.metadata.get("agent_type", "unknown"))

    @property
    def start_time(self) -> datetime | None:
        """Return the start time attribute for ``Trajectory``.

        Returns:
            datetime | None: Computed result of ``start_time``.
        """
        return _parse_iso(self.metadata.get("start_time"))

    @property
    def end_time(self) -> datetime | None:
        """Return the end time attribute for ``Trajectory``.

        Returns:
            datetime | None: Computed result of ``end_time``.
        """
        return _parse_iso(self.metadata.get("end_time"))

    @property
    def total_duration(self) -> float:
        """Total elapsed trajectory duration in milliseconds."""
        explicit = self.metadata.get("total_duration")
        if explicit is None:
            explicit = self.metadata.get("total_duration_ms")
        if isinstance(explicit, (int, float)):
            return float(explicit)
        return round(sum(step.duration_ms for step in self.steps), 3)

    @property
    def success(self) -> bool:
        """Return the success attribute for ``Trajectory``.

        Returns:
            bool: Computed result of ``success``.
        """
        return bool(self.metadata.get("success", True))

    @property
    def error_message(self) -> str | None:
        """Return the error message attribute for ``Trajectory``.

        Returns:
            str | None: Computed result of ``error_message``.
        """
        raw = self.metadata.get("error_message")
        return str(raw) if raw is not None else None

    @property
    def expected_min_steps(self) -> int | None:
        """Return the expected min steps attribute for ``Trajectory``.

        Returns:
            int | None: Computed result of ``expected_min_steps``.
        """
        raw = self.metadata.get("expected_min_steps")
        if isinstance(raw, int) and raw > 0:
            return raw
        return None

    @property
    def total_steps(self) -> int:
        """Return the total steps attribute for ``Trajectory``.

        Returns:
            int: Computed result of ``total_steps``.
        """
        return len(self.steps)

    @property
    def tool_calls(self) -> int:
        """Return the tool calls attribute for ``Trajectory``.

        Returns:
            int: Computed result of ``tool_calls``.
        """
        return sum(1 for step in self.steps if step.uses_tool)

    @property
    def successful_tool_calls(self) -> int:
        """Return the successful tool calls attribute for ``Trajectory``.

        Returns:
            int: Computed result of ``successful_tool_calls``.
        """
        return sum(1 for step in self.steps if step.uses_tool and not _step_has_error(step))

    @property
    def failed_steps(self) -> int:
        """Return the failed steps attribute for ``Trajectory``.

        Returns:
            int: Computed result of ``failed_steps``.
        """
        return sum(1 for step in self.steps if _step_has_error(step))

    @property
    def retries(self) -> int:
        """Count repeated tool invocations occurring consecutively or right after failure."""
        count = 0
        for idx in range(1, len(self.steps)):
            prev = self.steps[idx - 1]
            curr = self.steps[idx]
            if not curr.uses_tool or not prev.uses_tool:
                continue
            same_action = curr.action.strip().lower() == prev.action.strip().lower()
            if same_action and (_step_has_error(prev) or curr.action_input == prev.action_input):
                count += 1
        return count

    @property
    def success_rate(self) -> float:
        """Ratio of error-free steps (or 1.0/0.0 based on terminal outcome when empty)."""
        if not self.steps:
            return 1.0 if self.success else 0.0
        return round((self.total_steps - self.failed_steps) / self.total_steps, 4)

    def summary_stats(self) -> dict[str, Any]:
        """Return compact dictionary of aggregate trajectory statistics."""
        return {
            "total_steps": self.total_steps,
            "tool_calls": self.tool_calls,
            "successful_tool_calls": self.successful_tool_calls,
            "failed_steps": self.failed_steps,
            "retries": self.retries,
            "success_rate": self.success_rate,
            "total_duration_ms": self.total_duration,
            "success": self.success,
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize trajectory to a JSON-compatible dictionary."""
        payload: dict[str, Any] = {
            "metadata": dict(self.metadata),
            "steps": [step.to_dict() for step in self.steps],
        }
        if self.capture_errors:
            payload["capture_errors"] = list(self.capture_errors)
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Trajectory:
        """Deserialize a W4-01 (or legacy EVO-012) dictionary into a ``Trajectory``."""
        if "agent_name" in data and "metadata" not in data:
            from product_value_system.evaluation.trajectory_capture import AgentTrajectory

            return cls.from_agent_trajectory(AgentTrajectory.from_dict(dict(data)))
        raw_meta = data.get("metadata")
        metadata = dict(raw_meta) if isinstance(raw_meta, Mapping) else {}
        for top_key in (
            "trajectory_id",
            "task",
            "agent_type",
            "start_time",
            "end_time",
            "total_duration",
            "total_duration_ms",
            "success",
            "error_message",
            "expected_min_steps",
        ):
            if top_key in data and top_key not in metadata:
                metadata[top_key] = data[top_key]
        raw_steps = data.get("steps") or ()
        steps = [TrajectoryStep.from_dict(s) for s in raw_steps if isinstance(s, Mapping)]
        raw_errors = data.get("capture_errors") or ()
        return cls(
            steps=steps,
            metadata=metadata,
            capture_errors=[str(e) for e in raw_errors],
        )

    def to_json(self, *, compact: bool = True) -> str:
        """Serialize trajectory to JSON (minified by default for compact storage)."""
        if compact:
            return json.dumps(
                self.to_dict(), ensure_ascii=False, separators=(",", ":"), default=str
            )
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, default=str)

    @classmethod
    def from_json(cls, raw: str) -> Trajectory:
        """Deserialize trajectory from a JSON string."""
        loaded = json.loads(raw)
        if not isinstance(loaded, Mapping):
            raise ValueError("Trajectory JSON must decode to an object")
        return cls.from_dict(loaded)

    def to_jsonl(self) -> str:
        """Render trajectory as a single newline-free JSONL record."""
        return self.to_json(compact=True)

    @classmethod
    def from_jsonl(cls, line: str) -> Trajectory:
        """Parse a single JSONL record line into a ``Trajectory``."""
        return cls.from_json(line.strip())

    @staticmethod
    def save_jsonl(trajectories: Iterable[Trajectory], path: Path | str) -> Path:
        """Write an iterable of trajectories to a UTF-8 JSONL file."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = [traj.to_jsonl() for traj in trajectories]
        target.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return target

    @classmethod
    def load_jsonl(cls, path: Path | str) -> list[Trajectory]:
        """Read all non-empty lines from a JSONL trajectory archive."""
        target = Path(path)
        records: list[Trajectory] = []
        for raw_line in target.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if stripped:
                records.append(cls.from_jsonl(stripped))
        return records

    @classmethod
    def from_agent_trajectory(cls, agent_traj: AgentTrajectory) -> Trajectory:
        """Adapt an EVO-012 ``AgentTrajectory`` into a W4-01 ``Trajectory``."""
        inp = agent_traj.input_artifact
        task = ""
        if isinstance(inp.get("problem"), Mapping):
            task = str(inp["problem"].get("statement") or "")
        if not task:
            task = str(
                inp.get("task")
                or inp.get("statement")
                or inp.get("hypothesis")
                or inp.get("query")
                or agent_traj.agent_name
            )
        steps: list[TrajectoryStep] = []
        prior_obs = f"Task received: {task}" if task else ""
        for legacy_step in agent_traj.steps:
            converted = TrajectoryStep.from_evo012_step(legacy_step, prior_observation=prior_obs)
            steps.append(converted)
            if legacy_step.observation:
                prior_obs = legacy_step.observation
        metadata: dict[str, Any] = {
            "trajectory_id": agent_traj.trajectory_id,
            "task": task,
            "agent_type": agent_traj.agent_name,
            "start_time": _format_iso(agent_traj.started_at),
            "end_time": _format_iso(agent_traj.completed_at),
            "total_duration": round(float(agent_traj.total_latency_ms), 3),
            "success": agent_traj.success,
            "error_message": agent_traj.error,
        }
        if agent_traj.sample_id is not None:
            metadata["sample_id"] = agent_traj.sample_id
        return cls(steps=steps, metadata=metadata)

    def to_agent_trajectory(self) -> AgentTrajectory:
        """Export this W4-01 ``Trajectory`` as an EVO-012 ``AgentTrajectory``."""
        from product_value_system.evaluation.trajectory_capture import AgentTrajectory

        legacy = AgentTrajectory(
            trajectory_id=self.trajectory_id or str(uuid4()),
            agent_name=self.agent_type,
            input_artifact={"task": self.task},
            output_artifact={"final_result": self.steps[-1].result if self.steps else None},
            success=self.success,
            error=self.error_message,
            sample_id=str(self.metadata["sample_id"]) if "sample_id" in self.metadata else None,
            started_at=self.start_time or datetime.now(UTC),
            completed_at=self.end_time,
        )
        for step in self.steps:
            legacy.add_step(step.to_evo012_step())
        return legacy


__all__ = ["NON_TOOL_ACTIONS", "Trajectory", "TrajectoryStep"]
