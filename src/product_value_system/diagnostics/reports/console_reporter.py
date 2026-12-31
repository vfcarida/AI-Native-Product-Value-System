"""Rich terminal reporter for interactive diagnostic output (W8-02)."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from product_value_system.diagnostics.health_checks.base import (
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.diagnostics.rca_engine import RootCause
from product_value_system.diagnostics.remediation import RemediationPlan

_STATUS_BADGE: dict[HealthCheckStatus, str] = {
    HealthCheckStatus.PASSED: "[bold green]PASS[/bold green]",
    HealthCheckStatus.WARNING: "[bold yellow]WARN[/bold yellow]",
    HealthCheckStatus.FAILED: "[bold red]FAIL[/bold red]",
    HealthCheckStatus.SKIPPED: "[dim]SKIP[/dim]",
}


class ConsoleReporter:
    """Render diagnostic health checks, RCA findings, and remediations with Rich."""

    def __init__(self, console: Console | None = None) -> None:
        self._console = console or Console()

    @staticmethod
    def _build_checks_table(results: list[HealthCheckResult], *, verbose: bool) -> Table:
        table = Table(
            title="Product Value System — Diagnostic Health Checks",
            show_lines=False,
        )
        table.add_column("Check", style="cyan", no_wrap=True)
        table.add_column("Category", style="magenta", no_wrap=True)
        table.add_column("Status", no_wrap=True)
        table.add_column("Time (ms)", justify="right", no_wrap=True)
        table.add_column("Message")

        for res in results:
            badge = _STATUS_BADGE.get(res.status, res.status.value.upper())
            msg = res.message
            if verbose and res.details:
                msg = f"{msg}\n[dim]details={res.details}[/dim]"
            if res.status in {HealthCheckStatus.FAILED, HealthCheckStatus.WARNING}:
                if res.remediation_hint:
                    msg = f"{msg}\n[yellow]Hint:[/yellow] {res.remediation_hint}"
            table.add_row(res.name, res.category.value, badge, f"{res.duration_ms:.1f}", msg)
        return table

    def _print_summary_panel(self, results: list[HealthCheckResult]) -> None:
        counts = {status: 0 for status in HealthCheckStatus}
        for res in results:
            counts[res.status] = counts.get(res.status, 0) + 1
        passed = counts[HealthCheckStatus.PASSED]
        warnings = counts[HealthCheckStatus.WARNING]
        failed = counts[HealthCheckStatus.FAILED]
        skipped = counts[HealthCheckStatus.SKIPPED]
        total_ms = sum(r.duration_ms for r in results)

        border = "red" if failed > 0 else ("yellow" if warnings > 0 else "green")
        summary_text = (
            f"[bold]Total:[/bold] {len(results)}  |  "
            f"[green]Passed:[/green] {passed}  |  "
            f"[yellow]Warnings:[/yellow] {warnings}  |  "
            f"[red]Failed:[/red] {failed}  |  "
            f"[dim]Skipped:[/dim] {skipped}  |  "
            f"[cyan]Elapsed:[/cyan] {total_ms:.1f} ms"
        )
        self._console.print(Panel(summary_text, title="Summary", border_style=border))

    def _print_rca_table(self, root_causes: list[RootCause]) -> None:
        rca_table = Table(title="Automated Root Cause Analysis (RCA)")
        rca_table.add_column("Confidence", style="bold yellow", no_wrap=True)
        rca_table.add_column("Category", style="magenta", no_wrap=True)
        rca_table.add_column("Root Cause")
        rca_table.add_column("Runbook", style="blue")
        for rc in root_causes:
            rca_table.add_row(
                f"{rc.confidence:.0%}",
                rc.category,
                f"[bold]{rc.title}[/bold]\n{rc.description}",
                rc.documentation_link,
            )
        self._console.print(rca_table)

    def _print_remediations(self, remediations: list[RemediationPlan]) -> None:
        for plan in remediations:
            body_lines = [f"[bold]{plan.summary}[/bold]", ""]
            for step in plan.steps:
                body_lines.append(f"{step.order}. [cyan]{step.title}[/cyan]")
                body_lines.append(f"   $ [green]{step.command}[/green]")
            body_lines.append("")
            body_lines.append(f"[bold]Verify:[/bold]  $ {plan.verification_command}")
            body_lines.append(f"[bold]Runbook:[/bold] {plan.documentation_link}")
            self._console.print(
                Panel(
                    "\n".join(body_lines),
                    title=f"[{plan.priority}] Remediation: {plan.title}",
                    border_style="cyan",
                )
            )

    def report(
        self,
        results: list[HealthCheckResult],
        root_causes: list[RootCause] | None = None,
        remediations: list[RemediationPlan] | None = None,
        *,
        verbose: bool = False,
        show_fix: bool = False,
    ) -> None:
        """Print a structured diagnostic report to the terminal.

        Args:
            results: Executed health check results.
            root_causes: Ranked root cause findings.
            remediations: Prioritized remediation plans.
            verbose: When True, include check detail metadata and full hints.
            show_fix: When True, display detailed copy-paste remediation playbooks.
        """
        self._console.print(self._build_checks_table(results, verbose=verbose))
        self._print_summary_panel(results)
        if root_causes:
            self._print_rca_table(root_causes)
        if show_fix and remediations:
            self._print_remediations(remediations)


__all__ = ["ConsoleReporter"]
