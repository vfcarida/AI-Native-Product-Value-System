"""Terminal telemetry, metrics, trace, and log viewer for local debugging (W8-04)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table


class TelemetryViewer:
    """View system metrics, traces, and component logs inside the terminal."""

    def __init__(self, console: Console | None = None, *, repo_root: Path | None = None) -> None:
        self.console = console or Console()
        self.repo_root = repo_root or Path.cwd()

    def get_metrics_summary(self) -> dict[str, Any]:
        """Collect current runtime metrics summary plus committed quality baseline metadata."""
        total_requests = 0
        error_count = 0
        total_tokens = 0
        avg_latency_ms = 0.0

        try:
            from product_value_system.monitoring.metrics import get_metrics

            metrics = get_metrics()
            snapshot = getattr(metrics, "get_summary", None)
            if callable(snapshot):
                data = snapshot()
                total_requests = int(data.get("total_requests", 0))
                error_count = int(data.get("error_count", 0))
                total_tokens = int(data.get("total_tokens", 0))
                avg_latency_ms = float(data.get("avg_latency_ms", 0.0))
        except Exception:
            pass

        success_rate = (
            ((total_requests - error_count) / total_requests) * 100.0
            if total_requests > 0
            else 100.0
        )
        error_rate = (error_count / total_requests) * 100.0 if total_requests > 0 else 0.0

        baseline_info = self._read_quality_baseline()
        return {
            "total_requests": total_requests,
            "success_rate": round(success_rate, 2),
            "avg_latency_ms": round(avg_latency_ms, 2),
            "total_tokens": total_tokens,
            "error_rate": round(error_rate, 2),
            "complexity_avg_cc": baseline_info.get("average_complexity"),
            "mutation_score": baseline_info.get("mutation_score"),
        }

    def render_metrics_summary(self) -> dict[str, Any]:
        """Print a formatted Rich summary of runtime and quality telemetry."""
        summary = self.get_metrics_summary()
        table = Table(title="Telemetry & Quality Metrics Summary")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", justify="right", style="white")
        table.add_row("Total Requests", str(summary["total_requests"]))
        table.add_row("Success Rate", f"{summary['success_rate']:.1f}%")
        table.add_row("Avg Latency", f"{summary['avg_latency_ms']:.1f} ms")
        table.add_row("Total Tokens", f"{summary['total_tokens']:,}")
        table.add_row("Error Rate", f"{summary['error_rate']:.2f}%")
        if summary["complexity_avg_cc"] is not None:
            table.add_row("Codebase Avg Complexity", f"{summary['complexity_avg_cc']:.2f}")
        if summary["mutation_score"] is not None:
            table.add_row("Mutation Score Baseline", f"{summary['mutation_score']:.2f}%")
        self.console.print(table)
        return summary

    def view_logs(
        self,
        component: str = "all",
        *,
        log_dir: Path | None = None,
        tail: int = 25,
    ) -> list[str]:
        """Display recent log lines filtered by ``component``."""
        search_root = log_dir or (self.repo_root / "logs")
        lines: list[str] = []
        if search_root.exists():
            for log_file in sorted(search_root.glob("*.log")):
                for raw in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    if component == "all" or component.lower() in raw.lower():
                        lines.append(f"[{log_file.name}] {raw}")

        recent = lines[-max(1, tail) :]
        if not recent:
            self.console.print(
                f"[yellow]No log entries found for component='{component}' in "
                f"{search_root.as_posix()}.[/yellow]"
            )
            return []

        self.console.print(f"\n[bold]Recent Logs ({component}, last {len(recent)}):[/bold]")
        for line in recent:
            self.console.print(f"  {line}")
        return recent

    def view_traces(
        self,
        traces: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Render OpenTelemetry trace spans as a Rich table."""
        records = list(traces or [])
        table = Table(title="Trace Spans Viewer")
        table.add_column("Trace ID", style="cyan")
        table.add_column("Span", style="magenta")
        table.add_column("Duration (ms)", justify="right")
        table.add_column("Status")

        if not records:
            table.add_row("-", "(no spans recorded in session)", "0.0", "IDLE")
        else:
            for rec in records:
                table.add_row(
                    str(rec.get("trace_id", "-"))[:16],
                    str(rec.get("name", "span")),
                    f"{float(rec.get('duration_ms', 0.0)):.1f}",
                    str(rec.get("status", "OK")),
                )

        self.console.print(table)
        return records

    def _read_quality_baseline(self) -> dict[str, Any]:
        """Read optional W8-03 quality baseline snapshot if present."""
        baseline_file = self.repo_root / "config" / "quality_baseline.json"
        if not baseline_file.exists():
            return {}
        try:
            data = json.loads(baseline_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}


__all__ = ["TelemetryViewer"]
