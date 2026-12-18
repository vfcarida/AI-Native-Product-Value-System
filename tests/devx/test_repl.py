"""Tests for ProductValueREPL, plugin commands, and piped CLI execution (W8-04)."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from rich.console import Console

from product_value_system.devx.repl import ProductValueREPL, list_adapters

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_repl(tmp_path: Path) -> tuple[ProductValueREPL, io.StringIO]:
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120, color_system=None)
    repl = ProductValueREPL(
        console=console,
        repo_root=REPO_ROOT,
        history_path=tmp_path / ".pvs_repl_history",
    )
    return repl, buf


def test_repl_startup_time_under_2_seconds_and_12_plus_commands(tmp_path: Path) -> None:
    """REPL initializes in < 2 seconds and exposes >= 12 commands."""
    t0 = time.perf_counter()
    repl, _ = _make_repl(tmp_path)
    elapsed = time.perf_counter() - t0
    assert elapsed < 2.0, f"REPL startup took {elapsed:.2f}s (> 2s SLA)"
    assert len(repl.commands) >= 13
    for required in (
        "help",
        "inspect",
        "replay",
        "logs",
        "health",
        "load",
        "config",
        "adapters",
        "metrics",
        "traces",
        "explain",
        "exit",
    ):
        assert required in repl.commands


@pytest.mark.asyncio
async def test_repl_help_adapters_config_metrics_and_traces(tmp_path: Path) -> None:
    """Core read-only REPL commands execute cleanly and render Rich output."""
    repl, buf = _make_repl(tmp_path)
    assert await repl.execute_line("help") is True
    assert await repl.execute_line("adapters") is True
    assert await repl.execute_line("config") is True
    assert await repl.execute_line("metrics") is True
    assert await repl.execute_line("traces") is True

    out = buf.getvalue()
    assert "Available pvs-repl Commands" in out
    assert "LLM Adapters" in out
    assert "System Configuration" in out
    assert "Telemetry & Quality Metrics Summary" in out
    assert "Trace Spans Viewer" in out


@pytest.mark.asyncio
async def test_repl_inspect_replay_logs_load_and_explain(tmp_path: Path) -> None:
    """Plugin commands inspect, replay, logs, load, and explain work end-to-end."""
    repl, buf = _make_repl(tmp_path)
    repl.inspector.register_agent_state(
        "agent-123",
        {
            "status": "running",
            "current_stage": "build",
            "iteration_count": 3,
            "config": {"model": "claude-3-5-sonnet"},
            "memory": {"messages": ["m1", "m2"], "context_size": 450},
        },
    )

    assert await repl.execute_line("inspect agent-123") is True
    assert await repl.execute_line("inspect workflow wf-1") is True
    assert await repl.execute_line("inspect config") is True
    assert await repl.execute_line("replay demo") is True
    assert await repl.execute_line("logs orchestrator 10") is True
    assert await repl.execute_line('explain "AuthenticationError: 401 Unauthorized"') is True

    cfg_file = tmp_path / "sample.yaml"
    cfg_file.write_text("environment: dev\nretries: 3\n", encoding="utf-8")
    assert await repl.execute_line(f"load {cfg_file.as_posix()}") is True
    assert repl.context["loaded_config"] == {"environment": "dev", "retries": 3}

    out = buf.getvalue()
    assert "Agent State: agent-123" in out
    assert "Workflow Replay" in out
    assert "intake_validation" in out
    assert "adapter_authentication.md" in out


@pytest.mark.asyncio
async def test_repl_health_command_integrates_w8_02_diagnostics(tmp_path: Path) -> None:
    """`health dependency` invokes W8-02 health checks and renders console table."""
    repl, buf = _make_repl(tmp_path)
    assert await repl.execute_line("health dependency") is True
    out = buf.getvalue()
    assert "PythonVersionCheck" in out

    # Invalid category degrades gracefully without crashing
    assert await repl.execute_line("health invalid_cat") is True
    assert "Unknown category" in buf.getvalue()


@pytest.mark.asyncio
async def test_repl_handles_invalid_commands_syntax_errors_and_exit(tmp_path: Path) -> None:
    """REPL never crashes on unknown commands, bad quotes, missing files, or exit."""
    repl, buf = _make_repl(tmp_path)
    assert await repl.execute_line("") is True
    assert await repl.execute_line("nonexistent_cmd") is True
    assert await repl.execute_line('load "unterminated quote') is True
    assert await repl.execute_line("load /definitely/missing/file.yaml") is True
    assert await repl.execute_line("inspect") is True
    assert await repl.execute_line("replay") is True
    assert await repl.execute_line("explain") is True
    assert await repl.execute_line("exit") is False

    out = buf.getvalue()
    assert "Unknown command: nonexistent_cmd" in out
    assert "Syntax error" in out
    assert "File not found" in out
    assert "Goodbye!" in out


@pytest.mark.asyncio
async def test_concurrent_repl_sessions_have_independent_context(tmp_path: Path) -> None:
    """Independent REPL instances do not share mutable context."""
    repl_a, _ = _make_repl(tmp_path)
    repl_b, _ = _make_repl(tmp_path)
    cfg = tmp_path / "a.yaml"
    cfg.write_text("owner: alpha\n", encoding="utf-8")
    await repl_a.execute_line(f"load {cfg.as_posix()}")
    assert repl_a.context.get("loaded_config") == {"owner": "alpha"}
    assert "loaded_config" not in repl_b.context


def test_list_adapters_always_includes_mock_configured() -> None:
    """Adapter catalog lists all 7 providers with mock available offline."""
    adapters = list_adapters()
    assert len(adapters) == 7
    assert adapters["mock"]["configured"] is True
    assert "anthropic" in adapters and "bedrock" in adapters


def test_piped_repl_and_pvs_debug_cli_execution() -> None:
    """Piped `help\\nexit` via python -m repl and tools/pvs-debug complete with exit 0."""
    proc = subprocess.run(
        [sys.executable, "-m", "product_value_system.devx.repl"],
        input="help\nadapters\nexit\n",
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Available pvs-repl Commands" in proc.stdout
    assert "Goodbye!" in proc.stdout

    dbg = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "pvs-debug"), "replay", "demo"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert dbg.returncode == 0, dbg.stderr
    assert "intake_validation" in dbg.stdout


def test_workflow_replay_with_failed_step_and_jsonl_file(tmp_path: Path) -> None:
    """WorkflowReplayer loads JSONL traces, runs step_hook, and attaches RCA hint on errors."""
    trace = tmp_path / "failed_run.jsonl"
    rows = [
        {"name": "step_auth", "status": "failed", "duration_ms": 55.0, "error": "401 Unauthorized"},
    ]
    trace.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    repl, _ = _make_repl(tmp_path)
    hook_calls: list[int] = []
    report = repl.replayer.replay(
        "wf-err",
        trace_path=trace,
        step_hook=lambda idx, _step: hook_calls.append(idx),
    )
    assert hook_calls == [1]
    assert report.failed_step == "step_auth"
    assert report.steps[0].rca_hint is not None
    assert "adapter_authentication.md" in report.steps[0].rca_hint
    assert report.to_dict()["total_steps"] == 1
