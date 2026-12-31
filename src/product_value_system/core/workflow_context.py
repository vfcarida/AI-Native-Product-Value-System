"""Immutable-update execution context shared by conditional workflows and agent loops.

Canonical home in ``core/`` so both ``harness/`` and ``orchestrator/`` can share
:class:`WorkflowContext` without introducing a bidirectional package cycle.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any


@dataclass
class WorkflowContext:
    """Immutable-update execution context carrying inputs, results, and variables.

    Carries ``input_data``, ``last_result``, ``variables``, ``stage_results``,
    and ``metadata`` across stage transitions without mutating prior snapshots.
    """

    input_data: dict[str, Any] = field(default_factory=dict)
    last_result: Any = None
    variables: dict[str, Any] = field(default_factory=dict)
    stage_results: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.input_data is None:
            self.input_data = {}
        if self.variables is None:
            self.variables = {}
        if self.stage_results is None:
            self.stage_results = {}
        if self.metadata is None:
            self.metadata = {}

    def update(self, **kwargs: Any) -> WorkflowContext:
        """Return a new :class:`WorkflowContext` with updated fields (immutable pattern).

        Args:
            **kwargs: Supported keys are ``input_data``, ``last_result``,
                ``variables`` (merged), ``stage_results`` (merged),
                ``stage_result`` (``(stage_name, value)`` tuple), and
                ``metadata`` (merged).

        Returns:
            WorkflowContext: New context instance leaving the receiver untouched.
        """
        new_inputs = copy.deepcopy(
            kwargs["input_data"] if "input_data" in kwargs else self.input_data
        )
        new_last = kwargs["last_result"] if "last_result" in kwargs else self.last_result
        new_vars = {
            **copy.deepcopy(self.variables),
            **copy.deepcopy(kwargs.get("variables", {})),
        }
        new_results = {
            **copy.deepcopy(self.stage_results),
            **copy.deepcopy(kwargs.get("stage_results", {})),
        }
        if "stage_result" in kwargs and kwargs["stage_result"] is not None:
            stage_name, stage_val = kwargs["stage_result"]
            new_results[str(stage_name)] = copy.deepcopy(stage_val)
        new_meta = {
            **copy.deepcopy(self.metadata),
            **copy.deepcopy(kwargs.get("metadata", {})),
        }
        return WorkflowContext(
            input_data=new_inputs,
            last_result=copy.deepcopy(new_last),
            variables=new_vars,
            stage_results=new_results,
            metadata=new_meta,
        )

    def get_stage_result(self, stage_name: str, default: Any = None) -> Any:
        """Look up the recorded output for ``stage_name``.

        Args:
            stage_name: Completed stage identifier.
            default: Value returned when ``stage_name`` has no recorded output.

        Returns:
            Any: Recorded stage output or ``default``.
        """
        return self.stage_results.get(stage_name, default)

    def to_dict(self) -> dict[str, Any]:
        """Serialize context data to a JSON-compatible dictionary.

        Returns:
            dict[str, Any]: Snapshot of input data, results, variables, and metadata.
        """
        return {
            "input_data": copy.deepcopy(self.input_data),
            "last_result": copy.deepcopy(self.last_result),
            "variables": copy.deepcopy(self.variables),
            "stage_results": copy.deepcopy(self.stage_results),
            "metadata": copy.deepcopy(self.metadata),
        }

    @classmethod
    def from_engine_context(cls, engine_ctx: Any) -> WorkflowContext:
        """Convert a W5-02 ``workflow_result.WorkflowContext`` into this context model.

        Args:
            engine_ctx: Engine context exposing ``inputs``, ``metadata``, and
                ``stage_results``.

        Returns:
            WorkflowContext: Adapted conditional workflow context.
        """
        raw_results = getattr(engine_ctx, "stage_results", {}) or {}
        mapped_results = {
            name: getattr(val, "output", val) for name, val in raw_results.items()
        }
        history = list(getattr(engine_ctx, "execution_history", []) or [])
        last_result = mapped_results.get(history[-1]) if history else None
        return cls(
            input_data=dict(getattr(engine_ctx, "inputs", {}) or {}),
            last_result=last_result,
            variables=dict(getattr(engine_ctx, "metadata", {}) or {}),
            stage_results=mapped_results,
            metadata={"workflow_id": getattr(engine_ctx, "workflow_id", "")},
        )


__all__ = ["WorkflowContext"]
