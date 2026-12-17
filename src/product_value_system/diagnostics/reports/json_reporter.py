"""JSON diagnostic report formatter for CI/CD pipelines and automation (W8-02)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any, TextIO

from product_value_system.diagnostics.health_checks.base import (
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.diagnostics.rca_engine import RootCause
from product_value_system.diagnostics.remediation import RemediationPlan


class JSONReporter:
    """Serialize diagnostic check results, root causes, and remediations to JSON."""

    SCHEMA_VERSION = "1.0.0"

    def __init__(self, stream: TextIO | None = None, *, indent: int = 2) -> None:
        self._stream = stream
        self._indent = indent

    def build_payload(
        self,
        results: list[HealthCheckResult],
        root_causes: list[RootCause] | None = None,
        remediations: list[RemediationPlan] | None = None,
        *,
        version: str = "unknown",
    ) -> dict[str, Any]:
        """Build a structured JSON-serializable diagnostic report dictionary."""
        passed = sum(1 for r in results if r.status is HealthCheckStatus.PASSED)
        failed = sum(1 for r in results if r.status is HealthCheckStatus.FAILED)
        warnings = sum(1 for r in results if r.status is HealthCheckStatus.WARNING)
        skipped = sum(1 for r in results if r.status is HealthCheckStatus.SKIPPED)
        total_ms = round(sum(r.duration_ms for r in results), 2)

        overall_status = "failed" if failed > 0 else "warning" if warnings > 0 else "passed"
        exit_code = 1 if failed > 0 else (2 if warnings > 0 else 0)

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": datetime.now(UTC).isoformat(),
            "version": version,
            "overall_status": overall_status,
            "exit_code": exit_code,
            "summary": {
                "total": len(results),
                "passed": passed,
                "failed": failed,
                "warnings": warnings,
                "skipped": skipped,
                "total_duration_ms": total_ms,
            },
            "results": [r.to_dict() for r in results],
            "root_causes": [rc.to_dict() for rc in (root_causes or [])],
            "remediations": [plan.to_dict() for plan in (remediations or [])],
        }

    def format_report(
        self,
        results: list[HealthCheckResult],
        root_causes: list[RootCause] | None = None,
        remediations: list[RemediationPlan] | None = None,
        *,
        version: str = "unknown",
    ) -> str:
        """Render diagnostic results as a formatted JSON string."""
        payload = self.build_payload(
            results,
            root_causes=root_causes,
            remediations=remediations,
            version=version,
        )
        return json.dumps(payload, indent=self._indent, sort_keys=False)

    def report(
        self,
        results: list[HealthCheckResult],
        root_causes: list[RootCause] | None = None,
        remediations: list[RemediationPlan] | None = None,
        *,
        version: str = "unknown",
    ) -> str:
        """Write JSON diagnostic report to the configured output stream and return it."""
        rendered = self.format_report(
            results,
            root_causes=root_causes,
            remediations=remediations,
            version=version,
        )
        target = self._stream if self._stream is not None else sys.stdout
        target.write(rendered + "\n")
        target.flush()
        return rendered


__all__ = ["JSONReporter"]
