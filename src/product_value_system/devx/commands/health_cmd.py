"""REPL ``health`` command plugin integrating W8-02 ``pvs-diagnose`` checks (W8-04)."""

from __future__ import annotations

from typing import Any

from product_value_system.diagnostics.health_checks import (
    HealthCheckCategory,
    run_all_health_checks_async,
)
from product_value_system.diagnostics.rca_engine import RootCauseAnalyzer
from product_value_system.diagnostics.remediation import RemediationEngine
from product_value_system.diagnostics.reports import ConsoleReporter


class HealthCommand:
    """Run W8-02 diagnostic health checks directly from ``pvs-repl``."""

    def __init__(self, repl: Any) -> None:
        self.repl = repl

    async def execute(self, *args: str) -> dict[str, Any]:
        """Execute ``health [all|adapter|network|config|integration|performance|dependency]``."""
        raw_cat = args[0].lower() if args else "all"
        cat_enum: HealthCheckCategory | None = None
        if raw_cat != "all":
            try:
                cat_enum = HealthCheckCategory(raw_cat)
            except ValueError:
                self.repl.console.print(
                    f"[red]Unknown category {raw_cat!r}. Expected one of: "
                    "all, adapter, network, config, integration, performance, dependency.[/red]"
                )
                return {"error": f"invalid category: {raw_cat}"}

        results = await run_all_health_checks_async(
            category=cat_enum,
            timeout=25.0,
            repo_root=self.repl.repo_root,
        )
        rca = RootCauseAnalyzer()
        causes = rca.analyze(results)
        plans = RemediationEngine(rca).suggest(results, root_causes=causes)
        ConsoleReporter(console=self.repl.console).report(
            results,
            root_causes=causes,
            remediations=plans,
            verbose=False,
            show_fix=bool(causes),
        )
        return {
            "total": len(results),
            "passed": sum(1 for r in results if r.passed),
            "warnings": sum(1 for r in results if r.warning),
            "failed": sum(1 for r in results if r.failed),
        }


__all__ = ["HealthCommand"]
