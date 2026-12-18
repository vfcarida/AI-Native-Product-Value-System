"""REPL ``logs`` command plugin for component log inspection (W8-04)."""

from __future__ import annotations

from typing import Any


class LogsCommand:
    """View filtered local component logs inside ``pvs-repl``."""

    def __init__(self, repl: Any) -> None:
        self.repl = repl

    async def execute(self, *args: str) -> list[str]:
        """Execute ``logs [component] [tail_count]``."""
        component = args[0] if args else "all"
        tail = 25
        if len(args) > 1:
            try:
                tail = max(1, int(args[1]))
            except ValueError:
                self.repl.console.print(
                    f"[yellow]Invalid tail count {args[1]!r}; using 25[/yellow]"
                )
        return list(self.repl.telemetry.view_logs(component, tail=tail))


__all__ = ["LogsCommand"]
