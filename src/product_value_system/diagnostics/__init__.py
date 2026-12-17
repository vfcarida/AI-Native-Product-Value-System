"""Advanced troubleshooting, diagnostic CLI, RCA, and remediation subsystem (W8-02)."""

from __future__ import annotations

from product_value_system.diagnostics.errors import (
    ACTIONABLE_ERROR_CATALOG,
    ActionableError,
    ErrorCatalogEntry,
    build_actionable_error,
    list_error_catalog,
    lookup_error_guidance,
)
from product_value_system.diagnostics.health_checks import (
    BaseHealthCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
    build_health_checks,
    run_all_health_checks,
    run_all_health_checks_async,
)
from product_value_system.diagnostics.rca_engine import (
    RootCause,
    RootCauseAnalyzer,
    TelemetrySnapshot,
)
from product_value_system.diagnostics.remediation import (
    RemediationEngine,
    RemediationPlan,
    RemediationStep,
)
from product_value_system.diagnostics.reports import ConsoleReporter, JSONReporter

__all__ = [
    "ACTIONABLE_ERROR_CATALOG",
    "ActionableError",
    "BaseHealthCheck",
    "ConsoleReporter",
    "ErrorCatalogEntry",
    "HealthCheckCategory",
    "HealthCheckResult",
    "HealthCheckStatus",
    "JSONReporter",
    "RemediationEngine",
    "RemediationPlan",
    "RemediationStep",
    "RootCause",
    "RootCauseAnalyzer",
    "TelemetrySnapshot",
    "build_actionable_error",
    "build_health_checks",
    "list_error_catalog",
    "lookup_error_guidance",
    "run_all_health_checks",
    "run_all_health_checks_async",
]
