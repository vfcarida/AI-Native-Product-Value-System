"""REPL ``inspect`` command plugin for agent, workflow, and config state (W8-04)."""

from __future__ import annotations

from typing import Any


class InspectCommand:
    """Inspect agent state, workflow stages, or system configuration inside ``pvs-repl``."""

    def __init__(self, repl: Any) -> None:
        self.repl = repl

    async def execute(self, *args: str) -> dict[str, Any] | None:
        """Execute ``inspect <agent_id>`` or ``inspect workflow|config [id]``."""
        if not args:
            self.repl.console.print(
                "[yellow]Usage: inspect <agent_id> | inspect workflow <id> | "
                "inspect config[/yellow]"
            )
            return None

        head = args[0].lower()
        if head == "config":
            return dict(self.repl.inspector.inspect_configuration(repo_root=self.repl.repo_root))
        if head == "workflow":
            wf_id = args[1] if len(args) > 1 else "default-workflow"
            return dict(self.repl.inspector.inspect_workflow_state(wf_id))
        return dict(self.repl.inspector.inspect_agent_state(args[0]))


__all__ = ["InspectCommand"]
