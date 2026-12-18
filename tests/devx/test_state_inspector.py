"""Tests for StateInspector and TelemetryViewer (W8-04)."""

from __future__ import annotations

import io
from pathlib import Path

from rich.console import Console

from product_value_system.devx.state_inspector import StateInspector
from product_value_system.devx.telemetry_viewer import TelemetryViewer

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_console() -> tuple[Console, io.StringIO]:
    buf = io.StringIO()
    return Console(file=buf, force_terminal=False, width=120, color_system=None), buf


def test_state_inspector_agent_tree_and_long_value_truncation() -> None:
    """StateInspector renders agent tree and truncates very long values cleanly."""
    console, buf = _make_console()
    inspector = StateInspector(console=console, max_value_len=40)
    long_val = "x" * 250

    state = inspector.inspect_agent_state(
        "agent-long",
        state={
            "status": "active",
            "current_stage": "validation",
            "iteration_count": 4,
            "config": {"prompt": long_val},
            "memory": {"messages": ["a", "b", "c"], "context_size": 1200},
        },
    )
    assert state["iteration_count"] == 4
    out = buf.getvalue()
    assert "Agent State: agent-long" in out
    assert "chars truncated" in out
    assert "1200 tokens" in out


def test_state_inspector_graceful_fallback_when_unregistered() -> None:
    """Missing agent or workflow ID degrades gracefully with partial placeholder."""
    console, buf = _make_console()
    inspector = StateInspector(console=console)

    agent = inspector.inspect_agent_state("unknown-agent")
    assert agent["status"] == "not_loaded"

    wf = inspector.inspect_workflow_state("unknown-wf")
    assert wf["status"] == "not_loaded"
    assert "(no stages recorded)" in buf.getvalue()


def test_state_inspector_workflow_table_and_config_inspection() -> None:
    """Workflow stage table and redacted config summary render properly."""
    console, buf = _make_console()
    inspector = StateInspector(console=console)
    inspector.register_workflow_state(
        "wf-42",
        {
            "status": "completed",
            "stages": [
                {"name": "discovery", "status": "completed", "duration_ms": 110},
                {"name": "build", "status": "completed", "duration_ms": 420},
            ],
        },
    )
    wf = inspector.inspect_workflow_state("wf-42")
    assert len(wf["stages"]) == 2
    assert "discovery" in buf.getvalue()

    cfg = inspector.inspect_configuration(repo_root=REPO_ROOT)
    assert cfg["yaml_config_count"] > 0
    assert isinstance(cfg["providers_configured"], dict)


def test_state_inspector_request_response_redacts_secrets() -> None:
    """Request/response inspector redacts sensitive credentials before display."""
    console, buf = _make_console()
    inspector = StateInspector(console=console)
    fake_secret = "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6Q7R8"
    result = inspector.inspect_request_response(
        {"model": "claude-3-5-sonnet", "prompt": f"token={fake_secret}"},
        {"content": "ok", "tokens": 12},
    )
    assert fake_secret not in buf.getvalue()
    assert fake_secret not in result["request"]["prompt"]


def test_telemetry_viewer_metrics_logs_and_traces(tmp_path: Path) -> None:
    """TelemetryViewer reads quality baseline, filters logs, and renders trace tables."""
    console, buf = _make_console()
    viewer = TelemetryViewer(console=console, repo_root=REPO_ROOT)
    summary = viewer.render_metrics_summary()
    assert summary["success_rate"] == 100.0
    assert summary["complexity_avg_cc"] is not None

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "app.log").write_text(
        "INFO orchestrator stage_ok\nWARN adapter retry\nERROR orchestrator timeout\n",
        encoding="utf-8",
    )
    matched = viewer.view_logs("orchestrator", log_dir=log_dir, tail=10)
    assert len(matched) == 2

    empty = viewer.view_logs("nonexistent_component", log_dir=log_dir)
    assert empty == []

    spans = viewer.view_traces(
        [
            {
                "trace_id": "abcd1234efgh5678",
                "name": "harness.invoke",
                "duration_ms": 42.3,
                "status": "OK",
            }
        ]
    )
    assert len(spans) == 1
    assert "harness.invoke" in buf.getvalue()
