"""Diagnostic CLI (`pvs-diagnose`) for automated health checks and RCA (W8-02).

Supports running all 54+ health checks or filtering by category, Rich terminal
tables or JSON output for CI/CD, automated root cause analysis, copy-paste
remediation playbooks (``--fix``), and error message explanation (``explain``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.panel import Panel

from product_value_system.__version__ import __version__
from product_value_system.diagnostics.errors import lookup_error_guidance
from product_value_system.diagnostics.health_checks import (
    HealthCheckCategory,
    HealthCheckStatus,
    run_all_health_checks,
)
from product_value_system.diagnostics.rca_engine import RootCauseAnalyzer
from product_value_system.diagnostics.remediation import RemediationEngine
from product_value_system.diagnostics.reports import ConsoleReporter, JSONReporter

_CATEGORY_CHOICES = (
    "all",
    "adapter",
    "network",
    "config",
    "integration",
    "performance",
    "dependency",
)


def _compute_exit_code(statuses: list[HealthCheckStatus]) -> int:
    """Compute POSIX exit code: 0=all pass, 1=any fail, 2=warnings only."""
    if any(s is HealthCheckStatus.FAILED for s in statuses):
        return 1
    if any(s is HealthCheckStatus.WARNING for s in statuses):
        return 2
    return 0


def _run_diagnostics_flow(
    *,
    category: str,
    verbose: bool,
    json_output: bool,
    fix: bool,
    timeout: int,
    live: bool,
    repo_root: Path | None,
) -> int:
    """Execute health checks, RCA, remediation planning, and reporting."""
    cat_enum: HealthCheckCategory | None = (
        None if category == "all" else HealthCheckCategory(category)
    )
    results = run_all_health_checks(
        category=cat_enum,
        timeout=float(timeout),
        live=live,
        repo_root=repo_root,
    )

    rca = RootCauseAnalyzer()
    root_causes = rca.analyze(results)
    remediation_engine = RemediationEngine(rca_analyzer=rca)
    remediations = remediation_engine.suggest(results, root_causes=root_causes)

    if json_output:
        reporter = JSONReporter(stream=sys.stdout)
        reporter.report(
            results,
            root_causes=root_causes,
            remediations=remediations,
            version=__version__,
        )
    else:
        console = Console(file=sys.stdout)
        console_reporter = ConsoleReporter(console=console)
        console_reporter.report(
            results,
            root_causes=root_causes,
            remediations=remediations,
            verbose=verbose,
            show_fix=fix,
        )

    return _compute_exit_code([r.status for r in results])


@click.command(name="diagnose")
@click.option(
    "--category",
    type=click.Choice(_CATEGORY_CHOICES, case_sensitive=False),
    default="all",
    show_default=True,
    help="Filter health checks to a single category or run all.",
)
@click.option(
    "--verbose",
    is_flag=True,
    default=False,
    help="Show detailed diagnostic metadata for every check.",
)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON diagnostic report for CI/CD.",
)
@click.option(
    "--fix",
    is_flag=True,
    default=False,
    help="Display prioritized copy-paste remediation playbooks.",
)
@click.option(
    "--timeout",
    type=click.IntRange(1, 300),
    default=30,
    show_default=True,
    help="Global diagnostic execution timeout in seconds.",
)
@click.option(
    "--live",
    is_flag=True,
    default=False,
    help="Opt into live external network/provider reachability probes.",
)
@click.option(
    "--repo-root",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default=None,
    help="Override repository root path for config and artifact checks.",
)
@click.version_option(version=__version__, prog_name="pvs-diagnose")
def diagnose(
    category: str,
    verbose: bool,
    json_output: bool,
    fix: bool,
    timeout: int,
    live: bool,
    repo_root: Path | None,
) -> None:
    """Run automated diagnostic health checks and root cause analysis."""
    exit_code = _run_diagnostics_flow(
        category=category.lower(),
        verbose=verbose,
        json_output=json_output,
        fix=fix,
        timeout=timeout,
        live=live,
        repo_root=repo_root,
    )
    sys.exit(exit_code)


@click.command(name="explain")
@click.argument("error_message", type=str)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit explanation and remediation plan as JSON.",
)
def explain(error_message: str, json_output: bool) -> None:
    """Explain an error message and suggest root causes and remediation steps."""
    rca = RootCauseAnalyzer()
    engine = RemediationEngine(rca_analyzer=rca)
    root_causes = rca.analyze_error_message(error_message)
    plans = engine.suggest_for_error(error_message)
    catalog_matches = lookup_error_guidance(error_message)

    if json_output:
        payload: dict[str, Any] = {
            "query": error_message,
            "catalog_matches": [
                {
                    "code": entry.code,
                    "category": entry.category,
                    "title": entry.title,
                    "remediation_hint": entry.remediation_hint,
                    "documentation_link": entry.documentation_link,
                }
                for entry in catalog_matches[:3]
            ],
            "root_causes": [rc.to_dict() for rc in root_causes],
            "remediations": [p.to_dict() for p in plans],
        }
        click.echo(json.dumps(payload, indent=2))
        return

    console = Console(file=sys.stdout)
    if not root_causes and not catalog_matches:
        console.print(
            Panel(
                "No specific diagnostic signature matched this message.\n"
                "Run `pvs-diagnose --category=all --verbose --fix` for a full system sweep.",
                title="Error Explanation",
                border_style="yellow",
            )
        )
        return

    if catalog_matches:
        top = catalog_matches[0]
        console.print(
            Panel(
                f"[bold]{top.code} — {top.title}[/bold]\n\n"
                f"{top.remediation_hint}\n\n"
                f"[blue]Runbook:[/blue] {top.documentation_link}",
                title="Matched Error Catalog Entry",
                border_style="cyan",
            )
        )

    for rc in root_causes[:3]:
        steps = "\n".join(f"  - {step}" for step in rc.remediation)
        console.print(
            Panel(
                f"[bold]{rc.title}[/bold] (confidence: {rc.confidence:.0%})\n"
                f"{rc.description}\n\n"
                f"[yellow]Recommended Actions:[/yellow]\n{steps}\n\n"
                f"[blue]Runbook:[/blue] {rc.documentation_link}",
                title=f"Root Cause ({rc.category})",
                border_style="magenta",
            )
        )


class _DefaultToDiagnoseGroup(click.Group):
    """Click group that dispatches option-first invocations directly to ``diagnose``."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        """Route ``pvs-diagnose --category=...`` to the default ``diagnose`` command."""
        if not args:
            return super().parse_args(ctx, ["run"])
        first = args[0]
        if first in {"-h", "--help", "--version"}:
            return super().parse_args(ctx, args)
        if first not in self.commands:
            return super().parse_args(ctx, ["run", *args])
        return super().parse_args(ctx, args)


@click.group(cls=_DefaultToDiagnoseGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(version=__version__, prog_name="pvs-diagnose")
def cli() -> None:
    """Product Value System Diagnostic CLI (`pvs-diagnose`).

    Run without a subcommand (or with ``run``) to execute automated health checks:

        pvs-diagnose --category=all --fix

    Explain an error string directly:

        pvs-diagnose explain "LLMAdapterError: 401 Unauthorized"
    """


cli.add_command(diagnose, name="run")
cli.add_command(explain, name="explain")


def main() -> None:
    """Console entry point for ``pvs-diagnose``."""
    cli()


if __name__ == "__main__":
    main()


__all__ = [
    "cli",
    "diagnose",
    "explain",
    "main",
]
