"""REPL ``replay`` command plugin for step-by-step workflow debugging (W8-04)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class ReplayCommand:
    """Replay a recorded workflow trace with W8-02 RCA annotations inside ``pvs-repl``."""

    def __init__(self, repl: Any) -> None:
        self.repl = repl

    async def execute(self, *args: str) -> dict[str, Any] | None:
        """Execute ``replay <workflow_id> [trace_file]``."""
        if not args:
            self.repl.console.print(
                "[yellow]Usage: replay <workflow_id|demo> [trace.json|.jsonl][/yellow]"
            )
            return None

        workflow_id = args[0]
        trace_path = Path(args[1]) if len(args) > 1 else None
        report = self.repl.replayer.replay(workflow_id, trace_path=trace_path)
        self.repl.context["last_replay"] = report.to_dict()
        return dict(report.to_dict())


__all__ = ["ReplayCommand"]
