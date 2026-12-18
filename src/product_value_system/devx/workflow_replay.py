"""Interactive workflow replay and step-by-step debugging utility (W8-04)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from product_value_system.diagnostics.rca_engine import RootCauseAnalyzer


@dataclass(frozen=True)
class ReplayStepResult:
    """Result emitted for a single replayed workflow step."""

    step_index: int
    name: str
    status: str
    duration_ms: float
    error: str | None = None
    rca_hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize replayed step outcome to a JSON-compatible dictionary."""
        return {
            "step_index": self.step_index,
            "name": self.name,
            "status": self.status,
            "duration_ms": round(self.duration_ms, 2),
            "error": self.error,
            "rca_hint": self.rca_hint,
        }


@dataclass
class ReplayReport:
    """Summary report for a completed workflow debugging replay."""

    workflow_id: str
    source: str
    dry_run: bool
    steps: list[ReplayStepResult] = field(default_factory=list)
    failed_step: str | None = None

    @property
    def total_steps(self) -> int:
        """Return total number of steps replayed."""
        return len(self.steps)

    def to_dict(self) -> dict[str, Any]:
        """Serialize replay report to a JSON-compatible dictionary."""
        return {
            "workflow_id": self.workflow_id,
            "source": self.source,
            "dry_run": self.dry_run,
            "total_steps": self.total_steps,
            "failed_step": self.failed_step,
            "steps": [step.to_dict() for step in self.steps],
        }


_DEMO_STEPS: list[dict[str, Any]] = [
    {"name": "intake_validation", "status": "completed", "duration_ms": 12.4},
    {"name": "discovery_synthesis", "status": "completed", "duration_ms": 84.1},
    {"name": "specification_gate", "status": "completed", "duration_ms": 31.7},
    {"name": "security_policy_check", "status": "completed", "duration_ms": 9.2},
]


class WorkflowReplayer:
    """Replay recorded workflow trajectories or checkpoints with automated RCA hints."""

    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console()
        self._rca = RootCauseAnalyzer()

    def replay(
        self,
        workflow_id: str,
        *,
        trace_path: Path | None = None,
        steps_override: list[dict[str, Any]] | None = None,
        step_hook: Callable[[int, dict[str, Any]], None] | None = None,
        dry_run: bool = True,
    ) -> ReplayReport:
        """Replay a workflow step-by-step and render diagnostic table output."""
        raw_steps, source = self._load_steps(workflow_id, trace_path, steps_override)
        replayed: list[ReplayStepResult] = []
        failed_step: str | None = None

        for idx, raw in enumerate(raw_steps, start=1):
            if step_hook is not None:
                step_hook(idx, raw)
            name = str(raw.get("name", f"step_{idx}"))
            status = str(raw.get("status", "completed"))
            duration = float(raw.get("duration_ms", 0.0))
            err = str(raw["error"]) if raw.get("error") else None
            rca_hint = self._diagnose_error(err) if err else None
            if status.lower() == "failed" or err:
                failed_step = name
            replayed.append(
                ReplayStepResult(
                    step_index=idx,
                    name=name,
                    status=status,
                    duration_ms=duration,
                    error=err,
                    rca_hint=rca_hint,
                )
            )

        report = ReplayReport(
            workflow_id=workflow_id,
            source=source,
            dry_run=dry_run,
            steps=replayed,
            failed_step=failed_step,
        )
        self._render_report(report)
        return report

    def _load_steps(
        self,
        workflow_id: str,
        trace_path: Path | None,
        steps_override: list[dict[str, Any]] | None,
    ) -> tuple[list[dict[str, Any]], str]:
        """Resolve replay steps from explicit override, JSON/JSONL trace, or demo sample."""
        if steps_override is not None:
            return list(steps_override), "override"

        if trace_path is not None and trace_path.exists():
            text = trace_path.read_text(encoding="utf-8").strip()
            if trace_path.suffix == ".jsonl":
                rows = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
                return rows, trace_path.as_posix()
            parsed = json.loads(text)
            if isinstance(parsed, dict) and isinstance(parsed.get("steps"), list):
                return list(parsed["steps"]), trace_path.as_posix()
            if isinstance(parsed, list):
                return list(parsed), trace_path.as_posix()

        if workflow_id == "demo":
            return list(_DEMO_STEPS), "built-in-demo"
        return [], "not-found"

    def _diagnose_error(self, error_text: str) -> str | None:
        """Correlate a failed step error string using W8-02 ``RootCauseAnalyzer``."""
        causes = self._rca.analyze_error_message(error_text)
        if not causes:
            return None
        top = causes[0]
        return f"{top.title} ({top.confidence:.0%}) -> {top.documentation_link}"

    def _render_report(self, report: ReplayReport) -> None:
        """Print replayed workflow steps in a Rich table."""
        mode = "DRY-RUN" if report.dry_run else "LIVE"
        table = Table(title=f"Workflow Replay [{mode}]: {report.workflow_id} ({report.source})")
        table.add_column("#", justify="right", style="dim")
        table.add_column("Step", style="cyan")
        table.add_column("Status")
        table.add_column("Duration (ms)", justify="right")
        table.add_column("Diagnosis / Notes")

        if not report.steps:
            table.add_row("-", "(no recorded trace found)", "NOT_FOUND", "0.0", "Try `replay demo`")
        else:
            for step in report.steps:
                note = step.rca_hint or step.error or "OK"
                table.add_row(
                    str(step.step_index),
                    step.name,
                    step.status,
                    f"{step.duration_ms:.1f}",
                    note,
                )

        self.console.print(table)


__all__ = [
    "ReplayReport",
    "ReplayStepResult",
    "WorkflowReplayer",
]
