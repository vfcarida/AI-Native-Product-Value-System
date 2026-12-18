"""Interactive REPL (`pvs-repl`) for debugging, inspection, and diagnostics (W8-04).

Provides 12+ tab-completable commands (``help``, ``inspect``, ``replay``, ``logs``,
``health``, ``load``, ``config``, ``adapters``, ``metrics``, ``traces``, ``explain``,
``clear``, ``exit``/``quit``) with persistent command history and non-TTY stdin
fallback for scripted/CI usage.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console
from rich.table import Table

from product_value_system.__version__ import __version__
from product_value_system.devx.commands import (
    HealthCommand,
    InspectCommand,
    LogsCommand,
    ReplayCommand,
)
from product_value_system.devx.error_formatter import format_exception_rich
from product_value_system.devx.state_inspector import StateInspector
from product_value_system.devx.telemetry_viewer import TelemetryViewer
from product_value_system.devx.workflow_replay import WorkflowReplayer
from product_value_system.diagnostics.rca_engine import RootCauseAnalyzer

CommandHandler = Callable[..., Awaitable[Any]]

_ADAPTER_CATALOG: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("anthropic", "ANTHROPIC_API_KEY", ("claude-3-5-sonnet", "claude-3-5-haiku", "claude-opus-4")),
    ("openai", "OPENAI_API_KEY", ("gpt-4o", "gpt-4o-mini", "o3-mini")),
    ("gemini", "GOOGLE_API_KEY", ("gemini-2.5-flash", "gemini-2.5-pro")),
    ("bedrock", "AWS_REGION", ("anthropic.claude-3-5-sonnet", "amazon.nova-pro")),
    ("azure_openai", "AZURE_OPENAI_API_KEY", ("gpt-4o-deployment",)),
    ("ollama", "OLLAMA_HOST", ("llama3.2", "qwen2.5-coder")),
    ("mock", "", ("mock-deterministic-$0",)),
)

_HELP_TEXT: dict[str, str] = {
    "help": "Display available REPL commands",
    "inspect": "Inspect agent, workflow, or config state (inspect <agent_id|workflow|config>)",
    "replay": "Replay a recorded workflow trace (replay <workflow_id|demo> [file])",
    "logs": "View filtered component logs (logs [component] [tail])",
    "health": "Run W8-02 diagnostic health checks (health [category])",
    "load": "Load a YAML/JSON configuration or workflow file (load <path>)",
    "config": "Display active system configuration (secrets redacted)",
    "adapters": "List all 7 LLM adapters, configuration status, and default models",
    "metrics": "Display runtime telemetry & W8-03 quality metrics summary",
    "traces": "Display recorded OpenTelemetry spans in current session",
    "explain": "Diagnose any error message or PVS-* code (explain <message>)",
    "clear": "Clear terminal output",
    "exit": "Exit pvs-repl (alias: quit)",
}


def list_adapters() -> dict[str, dict[str, Any]]:
    """Return status and representative models for all supported LLM adapters."""
    adapters: dict[str, dict[str, Any]] = {}
    for name, env_var, models in _ADAPTER_CATALOG:
        configured = True if not env_var else bool(os.getenv(env_var, "").strip())
        adapters[name] = {
            "configured": configured,
            "env_var": env_var or "(offline)",
            "models": list(models),
        }
    return adapters


class ProductValueREPL:
    """Interactive developer REPL for the AI-Native Product Value System."""

    def __init__(
        self,
        *,
        console: Console | None = None,
        repo_root: Path | None = None,
        history_path: Path | None = None,
    ) -> None:
        self.console = console or Console()
        self.repo_root = repo_root or Path.cwd()
        self.history_path = history_path or (Path.home() / ".pvs_repl_history")
        self.inspector = StateInspector(console=self.console)
        self.telemetry = TelemetryViewer(console=self.console, repo_root=self.repo_root)
        self.replayer = WorkflowReplayer(console=self.console)
        self.context: dict[str, Any] = {}
        self.commands: dict[str, CommandHandler] = self._register_commands()
        self._session: Any | None = None
        self._completer: Any | None = None

    def _register_commands(self) -> dict[str, CommandHandler]:
        """Register built-in and plugin REPL command handlers."""
        return {
            "help": self.cmd_help,
            "inspect": InspectCommand(self).execute,
            "replay": ReplayCommand(self).execute,
            "logs": LogsCommand(self).execute,
            "health": HealthCommand(self).execute,
            "load": self.cmd_load,
            "config": self.cmd_config,
            "adapters": self.cmd_adapters,
            "metrics": self.cmd_metrics,
            "traces": self.cmd_traces,
            "explain": self.cmd_explain,
            "clear": self.cmd_clear,
            "exit": self.cmd_exit,
            "quit": self.cmd_exit,
        }

    def _ensure_prompt_session(self) -> tuple[Any, Any] | tuple[None, None]:
        """Lazily initialize ``prompt_toolkit`` session only on interactive TTYs."""
        if not sys.stdin.isatty():
            return None, None
        if self._session is not None:
            return self._session, self._completer
        try:
            from prompt_toolkit import PromptSession
            from prompt_toolkit.completion import WordCompleter
            from prompt_toolkit.history import FileHistory

            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            self._session = PromptSession(history=FileHistory(str(self.history_path)))
            self._completer = WordCompleter(sorted(self.commands.keys()), ignore_case=True)
            return self._session, self._completer
        except Exception:
            return None, None

    async def execute_line(self, line: str) -> bool:
        """Parse and execute a single REPL input line.

        Returns:
            ``True`` to continue the REPL loop, or ``False`` when exiting.
        """
        stripped = line.strip()
        if not stripped:
            return True
        try:
            parts = shlex.split(stripped)
        except ValueError as exc:
            self.console.print(f"[red]Syntax error: {exc}[/red]")
            return True

        command = parts[0].lower()
        args = parts[1:]
        handler = self.commands.get(command)
        if handler is None:
            self.console.print(f"[red]Unknown command: {command}[/red]")
            self.console.print("Type 'help' for available commands.")
            return True

        try:
            await handler(*args)
        except EOFError:
            return False
        except Exception as exc:
            format_exception_rich(exc, console=self.console)
        return True

    async def _read_next_line(self) -> str:
        """Read next command line from prompt_toolkit TTY or standard input."""
        session, completer = self._ensure_prompt_session()
        if session is not None:
            return str(await asyncio.to_thread(session.prompt, "pvs>>> ", completer=completer))
        raw = await asyncio.to_thread(sys.stdin.readline)
        if raw == "":
            raise EOFError
        return str(raw)

    async def run(self) -> None:
        """Run the interactive REPL loop until ``exit``, ``quit``, or EOF."""
        self.console.print(f"[bold green]Product Value System REPL (v{__version__})[/bold green]")
        self.console.print("Type 'help' for available commands, 'exit' to quit.\n")

        while True:
            try:
                text = await self._read_next_line()
            except KeyboardInterrupt:
                continue
            except EOFError:
                break
            should_continue = await self.execute_line(text)
            if not should_continue:
                break

    async def cmd_help(self, *args: str) -> None:
        """Display table of all available REPL commands."""
        _ = args
        table = Table(title="Available pvs-repl Commands")
        table.add_column("Command", style="cyan", no_wrap=True)
        table.add_column("Description", style="white")
        for cmd, desc in _HELP_TEXT.items():
            table.add_row(cmd, desc)
        self.console.print(table)

    async def cmd_load(self, *args: str) -> dict[str, Any] | None:
        """Load a YAML or JSON configuration/workflow file into REPL context."""
        if not args:
            self.console.print("[yellow]Usage: load <path>[/yellow]")
            return None
        path = Path(args[0])
        if not path.is_absolute():
            candidate = self.repo_root / path
            if candidate.exists():
                path = candidate
        if not path.exists():
            self.console.print(f"[red]File not found: {path}[/red]")
            return None
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.context["loaded_config"] = data
        self.context["loaded_path"] = path.as_posix()
        self.console.print(f"[green]Loaded configuration from {path}[/green]")
        return data if isinstance(data, dict) else {"value": data}

    async def cmd_config(self, *args: str) -> dict[str, Any]:
        """Display active system configuration summary."""
        _ = args
        return self.inspector.inspect_configuration(repo_root=self.repo_root)

    async def cmd_adapters(self, *args: str) -> dict[str, dict[str, Any]]:
        """List all supported LLM adapters and local configuration status."""
        _ = args
        adapters = list_adapters()
        table = Table(title="LLM Adapters")
        table.add_column("Adapter", style="cyan")
        table.add_column("Status")
        table.add_column("Env Var", style="magenta")
        table.add_column("Default Models")
        for name, info in adapters.items():
            status = "[green]Configured[/green]" if info["configured"] else "[yellow]Unset[/yellow]"
            table.add_row(name, status, str(info["env_var"]), ", ".join(info["models"][:3]))
        self.console.print(table)
        return adapters

    async def cmd_metrics(self, *args: str) -> dict[str, Any]:
        """Display runtime telemetry and code quality metrics summary."""
        _ = args
        return self.telemetry.render_metrics_summary()

    async def cmd_traces(self, *args: str) -> list[dict[str, Any]]:
        """Display recorded trace spans in the current REPL context."""
        _ = args
        spans = self.context.get("traces", [])
        return self.telemetry.view_traces(spans if isinstance(spans, list) else [])

    async def cmd_explain(self, *args: str) -> None:
        """Diagnose an error message string using W8-02 ``RootCauseAnalyzer``."""
        if not args:
            self.console.print('[yellow]Usage: explain "<error message>"[/yellow]')
            return
        query = " ".join(args)
        causes = RootCauseAnalyzer().analyze_error_message(query)
        if not causes:
            self.console.print("[yellow]No known RCA pattern matched; try `health all`.[/yellow]")
            return
        top = causes[0]
        self.console.print(
            f"[bold cyan]{top.title}[/bold cyan] (confidence: {top.confidence:.0%})\n"
            f"  Runbook: {top.documentation_link}"
        )
        for idx, step in enumerate(top.remediation, start=1):
            self.console.print(f"  {idx}. {step}")

    async def cmd_clear(self, *args: str) -> None:
        """Clear the console output."""
        _ = args
        self.console.clear()

    async def cmd_exit(self, *args: str) -> None:
        """Exit the REPL cleanly."""
        _ = args
        self.console.print("[yellow]Goodbye![/yellow]")
        raise EOFError


def main() -> None:
    """Console entry point for ``pvs-repl``."""
    repl = ProductValueREPL()
    asyncio.run(repl.run())


if __name__ == "__main__":
    main()


__all__ = [
    "ProductValueREPL",
    "list_adapters",
    "main",
]
