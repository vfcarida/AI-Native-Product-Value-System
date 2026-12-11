"""Runtime dynamic stage manager with DAG validation, topo-sort, and DOT export (W5-02)."""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.orchestrator.stage import Stage

logger = logging.getLogger(__name__)

_MUTABLE_STAGE_FIELDS = frozenset(
    {
        "executor",
        "depends_on",
        "tags",
        "retry_policy",
        "skip_policy",
        "parallel_config",
        "timeout_seconds",
        "metadata",
        "priority",
        "estimated_duration",
        "description",
    }
)


class WorkflowCycleError(ValueError):
    """Raised when a workflow DAG contains or would gain a dependency cycle."""

    def __init__(
        self,
        message: str,
        *,
        cycle: list[str] | None = None,
        graph_state: dict[str, list[str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.cycle = list(cycle or ())
        self.graph_state = dict(graph_state or {})


@dataclass(frozen=True, slots=True)
class RemovalRecord:
    """Audit note recorded whenever a stage is removed before execution."""

    stage_name: str
    reason: str
    timestamp: str


@dataclass(slots=True)
class ValidationResult:
    """Structured outcome returned by :meth:`DynamicStageManager.validate_workflow`."""

    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cycle: list[str] = field(default_factory=list)
    graph_state: dict[str, list[str]] = field(default_factory=dict)

    @property
    def error_message(self) -> str:
        """Joined error diagnostics suitable for alerts or exception messages."""
        return "; ".join(self.errors)


def _escape_dot(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


class DynamicStageManager:
    """Thread-safe mutable workflow DAG supporting runtime addition, removal, and tuning."""

    def __init__(self, stages: Sequence[Stage] | None = None) -> None:
        self._lock = threading.RLock()
        self._stages: list[Stage] = list(stages or ())
        self._removed: list[RemovalRecord] = []

    def _graph_snapshot_unlocked(self) -> dict[str, list[str]]:
        return {s.name: list(s.depends_on) for s in self._stages}

    def _find_index_unlocked(self, stage_name: str) -> int:
        for idx, stage in enumerate(self._stages):
            if stage.name == stage_name:
                return idx
        return -1

    def has_stage(self, stage_name: str) -> bool:
        """Return ``True`` if ``stage_name`` is currently registered in the graph."""
        with self._lock:
            return self._find_index_unlocked(stage_name) >= 0

    def get_stage(self, stage_name: str) -> Stage | None:
        """Return the registered :class:`Stage` by name, or ``None`` when absent."""
        with self._lock:
            idx = self._find_index_unlocked(stage_name)
            return self._stages[idx] if idx >= 0 else None

    def list_stages(self) -> list[Stage]:
        """Return a shallow copy of current stages in registration order."""
        with self._lock:
            return list(self._stages)

    def get_removed_stages(self) -> list[RemovalRecord]:
        """Return an immutable snapshot of stage removal audit entries."""
        with self._lock:
            return list(self._removed)

    def filter_by_tags(self, tags: Collection[str], *, match_all: bool = False) -> list[Stage]:
        """Select stages carrying any (or all, when ``match_all=True``) specified tags."""
        wanted = set(tags)
        if not wanted:
            return []
        with self._lock:
            if match_all:
                return [s for s in self._stages if wanted.issubset(s.tags)]
            return [s for s in self._stages if not wanted.isdisjoint(s.tags)]

    def add_stage(
        self,
        stage: Stage,
        after: str | None = None,
        before: str | None = None,
        *,
        validate: bool = True,
    ) -> None:
        """Insert ``stage`` dynamically with optional ``after`` / ``before`` ordering edges."""
        with self._lock:
            if self._find_index_unlocked(stage.name) >= 0:
                raise ValueError(f"Stage '{stage.name}' already exists in workflow")
            if after is not None and after == stage.name:
                raise WorkflowCycleError(
                    f"Cannot add self-referential dependency cycle on stage '{stage.name}'",
                    cycle=[stage.name, stage.name],
                    graph_state=self._graph_snapshot_unlocked(),
                )
            if before is not None and before == stage.name:
                raise WorkflowCycleError(
                    f"Cannot add self-referential dependency cycle on stage '{stage.name}'",
                    cycle=[stage.name, stage.name],
                    graph_state=self._graph_snapshot_unlocked(),
                )

            after_idx: int | None = None
            before_idx: int | None = None
            if after is not None:
                idx = self._find_index_unlocked(after)
                if idx < 0:
                    raise KeyError(f"Reference stage after='{after}' not found in workflow")
                after_idx = idx
            if before is not None:
                idx = self._find_index_unlocked(before)
                if idx < 0:
                    raise KeyError(f"Reference stage before='{before}' not found in workflow")
                before_idx = idx

            prev_stage_deps = list(stage.depends_on)
            target_before = self._stages[before_idx] if before_idx is not None else None
            prev_before_deps = list(target_before.depends_on) if target_before is not None else None

            if after is not None and after not in stage.depends_on:
                stage.depends_on.append(after)
            if target_before is not None and stage.name not in target_before.depends_on:
                target_before.depends_on.append(stage.name)

            if after_idx is not None:
                insert_pos = after_idx + 1
            elif before_idx is not None:
                insert_pos = before_idx
            else:
                insert_pos = len(self._stages)
            self._stages.insert(insert_pos, stage)

            if validate:
                report = self.validate_workflow()
                if not report.is_valid:
                    # EH-4.1: roll back addition so graph state stays intact.
                    self._stages.pop(insert_pos)
                    stage.depends_on = prev_stage_deps
                    if target_before is not None and prev_before_deps is not None:
                        target_before.depends_on = prev_before_deps
                    logger.error(
                        "workflow.dynamic.add_rejected stage=%s error=%s graph=%s",
                        stage.name,
                        report.error_message,
                        report.graph_state,
                    )
                    raise WorkflowCycleError(
                        f"Adding stage '{stage.name}' rejected: {report.error_message}",
                        cycle=report.cycle,
                        graph_state=report.graph_state,
                    )

            logger.info(
                "workflow.dynamic.stage_added stage=%s after=%s before=%s deps=%s",
                stage.name,
                after,
                before,
                stage.depends_on,
            )

    def remove_stage(self, stage_name: str, reason: str = "removed_dynamically") -> bool:
        """Remove ``stage_name`` before execution, detaching downstream references with warning."""
        with self._lock:
            idx = self._find_index_unlocked(stage_name)
            if idx < 0:
                return False
            self._stages.pop(idx)
            dependents: list[str] = []
            for other in self._stages:
                if stage_name in other.depends_on:
                    other.depends_on = [d for d in other.depends_on if d != stage_name]
                    dependents.append(other.name)
            if dependents:
                logger.warning(
                    "workflow.dynamic.stage_removed_with_dependents stage=%s dependents=%s "
                    "reason=%s; detached dependency edges so workflow can proceed",
                    stage_name,
                    dependents,
                    reason,
                )
            else:
                logger.info("workflow.dynamic.stage_removed stage=%s reason=%s", stage_name, reason)
            self._removed.append(
                RemovalRecord(
                    stage_name=stage_name,
                    reason=reason,
                    timestamp=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                )
            )
            return True

    def modify_stage_params(
        self,
        stage_name: str,
        *,
        merge_metadata: bool = False,
        **params: Any,
    ) -> Stage:
        """Mutate configuration fields of ``stage_name`` dynamically with rollback on cycle."""
        with self._lock:
            stage = self.get_stage(stage_name)
            if stage is None:
                raise KeyError(f"Stage '{stage_name}' not found in workflow")
            unknown = sorted(set(params.keys()) - _MUTABLE_STAGE_FIELDS)
            if unknown:
                raise AttributeError(
                    f"Unsupported stage parameter(s) for '{stage_name}': {', '.join(unknown)}"
                )
            previous_deps = list(stage.depends_on)
            for key, value in params.items():
                if key == "metadata" and merge_metadata and isinstance(value, Mapping):
                    stage.metadata.update(value)
                elif key == "metadata":
                    stage.metadata = dict(value)
                elif key == "depends_on":
                    stage.depends_on = list(value)
                elif key == "tags":
                    stage.tags = set(value)
                else:
                    setattr(stage, key, value)

            if "depends_on" in params:
                report = self.validate_workflow()
                if not report.is_valid:
                    stage.depends_on = previous_deps
                    raise WorkflowCycleError(
                        f"Modifying depends_on for '{stage_name}' rejected: {report.error_message}",
                        cycle=report.cycle,
                        graph_state=report.graph_state,
                    )
            return stage

    def validate_workflow(self) -> ValidationResult:
        """Validate uniqueness, detect dependency cycles via 3-color DFS, and warn on unknowns."""
        with self._lock:
            errors: list[str] = []
            warnings: list[str] = []
            graph_state = self._graph_snapshot_unlocked()

            seen: set[str] = set()
            duplicates: list[str] = []
            for stage in self._stages:
                if stage.name in seen:
                    duplicates.append(stage.name)
                seen.add(stage.name)
            if duplicates:
                errors.append(
                    f"Duplicate stage names detected: {sorted(set(duplicates))} "
                    f"(graph={graph_state})"
                )

            known = seen
            for stage in self._stages:
                missing = [dep for dep in stage.depends_on if dep not in known]
                if missing:
                    warnings.append(
                        f"Stage '{stage.name}' references external/unknown dependencies: {missing}"
                    )

            cycle = self._detect_cycle_unlocked(known)
            if cycle:
                errors.append(
                    f"Dependency cycle detected: {' -> '.join(cycle)} (graph={graph_state})"
                )

            return ValidationResult(
                is_valid=len(errors) == 0,
                errors=errors,
                warnings=warnings,
                cycle=cycle,
                graph_state=graph_state,
            )

    def _detect_cycle_unlocked(self, known: set[str]) -> list[str]:
        deps_map = {s.name: [d for d in s.depends_on if d in known] for s in self._stages}
        color: dict[str, int] = {name: 0 for name in deps_map}  # 0=white, 1=gray, 2=black
        stack: list[str] = []

        def _dfs(node: str) -> list[str]:
            color[node] = 1
            stack.append(node)
            for dep in deps_map.get(node, ()):
                state = color.get(dep, 0)
                if state == 1:
                    start_at = stack.index(dep)
                    return [*stack[start_at:], dep]
                if state == 0:
                    found = _dfs(dep)
                    if found:
                        return found
            stack.pop()
            color[node] = 2
            return []

        for stage in self._stages:
            if color.get(stage.name, 0) == 0:
                found = _dfs(stage.name)
                if found:
                    return found
        return []

    def get_execution_layers(self) -> list[list[Stage]]:
        """Partition the DAG into topological waves of mutually independent stages."""
        with self._lock:
            report = self.validate_workflow()
            if not report.is_valid:
                raise WorkflowCycleError(
                    report.error_message,
                    cycle=report.cycle,
                    graph_state=report.graph_state,
                )
            by_name = {s.name: s for s in self._stages}
            order_index = {s.name: idx for idx, s in enumerate(self._stages)}
            in_degree: dict[str, int] = {}
            dependents: dict[str, list[str]] = {s.name: [] for s in self._stages}

            for stage in self._stages:
                unique_deps = list(dict.fromkeys(d for d in stage.depends_on if d in by_name))
                in_degree[stage.name] = len(unique_deps)
                for dep in unique_deps:
                    dependents[dep].append(stage.name)

            ready = sorted(
                (name for name, deg in in_degree.items() if deg == 0),
                key=order_index.__getitem__,
            )
            layers: list[list[Stage]] = []
            while ready:
                layers.append([by_name[name] for name in ready])
                next_ready: list[str] = []
                for name in ready:
                    for child in dependents[name]:
                        in_degree[child] -= 1
                        if in_degree[child] == 0:
                            next_ready.append(child)
                ready = sorted(next_ready, key=order_index.__getitem__)
            return layers

    def resolve_dependencies(self) -> list[Stage]:
        """Return all stages ordered by a deterministic Kahn topological sort."""
        layers = self.get_execution_layers()
        queue: deque[Stage] = deque(stage for layer in layers for stage in layer)
        return list(queue)

    def to_dot(
        self,
        workflow_id: str = "workflow",
        *,
        statuses: Mapping[str, str] | None = None,
        branches_taken: Mapping[str, str] | None = None,
    ) -> str:
        """Render the current DAG as a Graphviz DOT digraph string (NFR-5.4)."""
        colors = {
            "succeeded": "#d4edda",
            "failed": "#f8d7da",
            "skipped": "#e2e3e5",
            "pending": "#ffffff",
        }
        status_map = dict(statuses or {})
        branch_map = dict(branches_taken or {})
        lines = [f'digraph "{_escape_dot(workflow_id)}" {{', "  rankdir=LR;"]
        with self._lock:
            known = {s.name for s in self._stages}
            for stage in self._stages:
                st = status_map.get(stage.name, "pending")
                fill = colors.get(st, "#ffffff")
                label = stage.name
                if stage.name in branch_map:
                    label = f"{stage.name}\\n[{branch_map[stage.name]}]"
                lines.append(
                    f'  "{_escape_dot(stage.name)}" '
                    f'[label="{_escape_dot(label)}", style=filled, fillcolor="{fill}"];'
                )
            for stage in self._stages:
                for dep in stage.depends_on:
                    if dep in known:
                        lines.append(f'  "{_escape_dot(dep)}" -> "{_escape_dot(stage.name)}";')
        lines.append("}")
        return "\n".join(lines)


__all__ = [
    "DynamicStageManager",
    "RemovalRecord",
    "ValidationResult",
    "WorkflowCycleError",
]
