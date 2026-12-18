"""Interactive state, configuration, and LLM request/response inspection (W8-04)."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table
from rich.tree import Tree

from product_value_system.security.hybrid_detector import HybridSecretDetector

_PROVIDER_ENV_KEYS: tuple[tuple[str, str], ...] = (
    ("anthropic", "ANTHROPIC_API_KEY"),
    ("openai", "OPENAI_API_KEY"),
    ("gemini", "GOOGLE_API_KEY"),
    ("azure_openai", "AZURE_OPENAI_API_KEY"),
    ("bedrock", "AWS_REGION"),
    ("ollama", "OLLAMA_HOST"),
)


def _truncate(value: Any, max_len: int) -> str:
    """Truncate long values cleanly so large prompts never overwhelm terminals."""
    text = str(value)
    if len(text) <= max_len:
        return text
    omitted = len(text) - max_len
    return f"{text[:max_len]}... [+{omitted} chars truncated]"


class StateInspector:
    """Inspect agent state, workflow state, system configuration, and LLM payloads."""

    def __init__(
        self,
        console: Console | None = None,
        *,
        max_value_len: int = 200,
    ) -> None:
        self.console = console or Console()
        self.max_value_len = max(20, int(max_value_len))
        self._detector = HybridSecretDetector(use_ml=False)
        self._agent_states: dict[str, dict[str, Any]] = {}
        self._workflow_states: dict[str, dict[str, Any]] = {}

    def register_agent_state(self, agent_id: str, state: dict[str, Any]) -> None:
        """Register an in-memory agent state snapshot for interactive inspection."""
        self._agent_states[agent_id] = dict(state)

    def register_workflow_state(self, workflow_id: str, state: dict[str, Any]) -> None:
        """Register an in-memory workflow state snapshot for interactive inspection."""
        self._workflow_states[workflow_id] = dict(state)

    def inspect_agent_state(
        self,
        agent_id: str,
        state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Inspect and render current agent state as a Rich hierarchy tree.

        Args:
            agent_id: Target agent identifier.
            state: Optional explicit state dictionary; falls back to registered store
                or graceful partial placeholder when no live session is attached.

        Returns:
            Dictionary describing the inspected agent state.
        """
        resolved = state if state is not None else self._agent_states.get(agent_id)
        if resolved is None:
            resolved = {
                "agent_id": agent_id,
                "status": "not_loaded",
                "current_stage": "none",
                "iteration_count": 0,
                "config": {"mode": "local_dev"},
                "memory": {"messages": [], "context_size": 0},
                "note": "No live agent registered under this ID; showing default inspection state.",
            }

        tree = Tree(f"[bold]Agent State: {agent_id}[/bold]")
        cfg_branch = tree.add("[cyan]Configuration[/cyan]")
        for key, value in resolved.get("config", {}).items():
            cfg_branch.add(f"{key}: {_truncate(value, self.max_value_len)}")

        mem = resolved.get("memory", {})
        mem_branch = tree.add("[cyan]Memory[/cyan]")
        mem_branch.add(f"Messages: {len(mem.get('messages', []))}")
        mem_branch.add(f"Context size: {mem.get('context_size', 0)} tokens")

        exec_branch = tree.add("[cyan]Execution[/cyan]")
        exec_branch.add(f"Status: {resolved.get('status', 'unknown')}")
        exec_branch.add(f"Current stage: {resolved.get('current_stage', 'none')}")
        exec_branch.add(f"Iterations: {resolved.get('iteration_count', 0)}")
        if "note" in resolved:
            tree.add(f"[yellow]{resolved['note']}[/yellow]")

        self.console.print(tree)
        return resolved

    def inspect_workflow_state(
        self,
        workflow_id: str,
        state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Inspect and render workflow stage execution status as a Rich table."""
        resolved = state if state is not None else self._workflow_states.get(workflow_id)
        if resolved is None:
            resolved = {
                "workflow_id": workflow_id,
                "status": "not_loaded",
                "stages": [],
            }

        table = Table(title=f"Workflow State: {workflow_id}")
        table.add_column("Stage", style="cyan")
        table.add_column("Status", style="white")
        table.add_column("Duration", justify="right", style="white")

        stages = resolved.get("stages", [])
        if not stages:
            table.add_row("(no stages recorded)", str(resolved.get("status", "unknown")), "-")
        else:
            for stage in stages:
                table.add_row(
                    str(stage.get("name", "unnamed")),
                    str(stage.get("status", "unknown")),
                    f"{stage.get('duration_ms', 0)}ms",
                )

        self.console.print(table)
        return resolved

    def inspect_configuration(self, repo_root: Path | None = None) -> dict[str, Any]:
        """Inspect active system configuration without exposing secret values."""
        root = repo_root or Path.cwd()
        version = "unknown"
        pyproject = root / "pyproject.toml"
        if pyproject.exists():
            parsed = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            version = str(parsed.get("project", {}).get("version", "unknown"))

        config_dir = root / "config"
        yaml_files = (
            sorted(p.relative_to(root).as_posix() for p in config_dir.rglob("*.yaml"))
            if config_dir.exists()
            else []
        )
        providers_configured = {
            name: bool(os.getenv(env_var, "").strip()) for name, env_var in _PROVIDER_ENV_KEYS
        }

        config: dict[str, Any] = {
            "version": version,
            "repo_root": root.as_posix(),
            "debug": os.getenv("DEBUG", "false").lower() == "true",
            "log_level": os.getenv("LOG_LEVEL", "INFO"),
            "providers_configured": providers_configured,
            "yaml_config_count": len(yaml_files),
            "yaml_configs": yaml_files[:15],
        }
        self.console.print("\n[bold]System Configuration:[/bold]")
        self.console.print(json.dumps(config, indent=2))
        return config

    def inspect_request_response(
        self,
        request: dict[str, Any],
        response: dict[str, Any],
    ) -> dict[str, Any]:
        """Inspect an LLM API request/response pair with automatic secret redaction."""
        safe_req = self._redact_payload(request)
        safe_resp = self._redact_payload(response)

        table = Table(title="LLM Request / Response Inspector")
        table.add_column("Field", style="cyan")
        table.add_column("Value")
        table.add_row("Model", str(safe_req.get("model", safe_resp.get("model", "unknown"))))
        table.add_row("Request", _truncate(json.dumps(safe_req), self.max_value_len))
        table.add_row("Response", _truncate(json.dumps(safe_resp), self.max_value_len))
        self.console.print(table)
        return {"request": safe_req, "response": safe_resp}

    def _redact_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Redact potential secrets from string fields before terminal display."""
        cleaned: dict[str, Any] = {}
        for key, val in payload.items():
            if isinstance(val, str):
                cleaned[key] = self._detector.redact_secrets(val)
            elif isinstance(val, dict):
                cleaned[key] = self._redact_payload(val)
            else:
                cleaned[key] = val
        return cleaned


__all__ = ["StateInspector"]
