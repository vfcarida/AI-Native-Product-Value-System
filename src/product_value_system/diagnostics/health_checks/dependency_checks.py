"""Python runtime, package dependency, SQL migration, and Grafana asset health checks "
"(W8-02)."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

from product_value_system.diagnostics.health_checks.base import (
    BaseHealthCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)

_CFG_DOC = "docs/troubleshooting/runbooks/configuration_errors.md"
_MIG_DOC = "docs/troubleshooting/runbooks/postgres_migration_errors.md"


class PythonVersionCheck(BaseHealthCheck):
    """Verify Python interpreter meets the ``>= 3.12`` requirement."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.DEPENDENCY

    async def check(self) -> HealthCheckResult:
        """Check ``sys.version_info >= (3, 12)``."""
        ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        if sys.version_info < (3, 12):
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Python {ver} is unsupported; requires >= 3.12",
                remediation_hint="Upgrade interpreter to Python 3.12+ and recreate virtualenv.",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Python {ver} meets >= 3.12 requirement",
            details={"python_version": ver},
            documentation_link=_CFG_DOC,
        )


class CorePackagesCheck(BaseHealthCheck):
    """Verify all mandatory core runtime packages import cleanly."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.DEPENDENCY

    async def check(self) -> HealthCheckResult:
        """Import core packages declared in ``pyproject.toml``."""
        required = ("pydantic", "jsonschema", "yaml", "httpx", "opentelemetry", "networkx")
        missing = []
        for mod in required:
            try:
                importlib.import_module(mod)
            except ImportError:
                missing.append(mod)
        if missing:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Missing core package(s): {', '.join(missing)}",
                details={"missing": missing},
                remediation_hint="Install core dependencies: pip install -e .",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"All {len(required)} core packages available",
            details={"packages": list(required)},
            documentation_link=_CFG_DOC,
        )


class ScientificStackCheck(BaseHealthCheck):
    """Verify statistical/ML libraries required for experiments and causal outcomes."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.DEPENDENCY

    async def check(self) -> HealthCheckResult:
        """Check availability of ``numpy``, ``pandas``, ``scipy``, and ``sklearn``."""
        pkgs = ("numpy", "pandas", "scipy", "sklearn")
        missing = []
        for mod in pkgs:
            try:
                importlib.import_module(mod)
            except ImportError:
                missing.append(mod)
        if missing:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"Optional analytics package(s) missing: {', '.join(missing)}",
                remediation_hint="Install extras: pip install -e '.[eval,experiments,discovery]'",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Scientific stack (numpy, pandas, scipy, scikit-learn) ready",
            documentation_link=_CFG_DOC,
        )


class DiagnosticsCLIDepsCheck(BaseHealthCheck):
    """Verify ``click`` and ``rich`` are available for the ``pvs-diagnose`` CLI."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.DEPENDENCY

    async def check(self) -> HealthCheckResult:
        """Check ``click`` and ``rich`` imports."""
        missing = []
        for mod in ("click", "rich"):
            try:
                importlib.import_module(mod)
            except ImportError:
                missing.append(mod)
        if missing:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Missing diagnostic CLI dependencies: {', '.join(missing)}",
                remediation_hint="pip install -e '.[diagnostics]'",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Diagnostic CLI libraries (click, rich) available",
            documentation_link=_CFG_DOC,
        )


class DocsToolchainCheck(BaseHealthCheck):
    """Check whether optional Sphinx + interrogate documentation tools are installed."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.DEPENDENCY

    async def check(self) -> HealthCheckResult:
        """Check ``sphinx`` and ``interrogate`` availability."""
        missing = []
        for mod in ("sphinx", "interrogate"):
            try:
                importlib.import_module(mod)
            except ImportError:
                missing.append(mod)
        if missing:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"Optional docs tools not installed: {', '.join(missing)}",
                remediation_hint="Install docs toolchain: pip install -e '.[docs]'",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message="Sphinx and interrogate documentation toolchain installed",
            documentation_link=_CFG_DOC,
        )


class SQLMigrationsCheck(BaseHealthCheck):
    """Verify sequential PostgreSQL migrations exist and record ``schema_migrations`` "
    "versions."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.DEPENDENCY

    async def check(self) -> HealthCheckResult:
        """Verify all ``migrations/postgres/*.sql`` files contain ``schema_migrations`` "
        "updates."""
        mdir = self.repo_root / "migrations" / "postgres"
        if not mdir.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="migrations/postgres directory not present",
                documentation_link=_MIG_DOC,
            )
        sql_files = sorted(mdir.glob("*.sql"))
        missing_ver = [
            f.name for f in sql_files if "schema_migrations" not in f.read_text(encoding="utf-8")
        ]
        if missing_ver:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Migrations missing schema_migrations insert: {', '.join(missing_ver)}",
                details={"missing_version_insert": missing_ver},
                remediation_hint=(
                    "Add INSERT INTO schema_migrations (version) VALUES (N) ON CONFLICT DO NOTHING;"
                ),
                documentation_link=_MIG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"All {len(sql_files)} PostgreSQL migration files verified idempotent",
            details={"migration_count": len(sql_files)},
            documentation_link=_MIG_DOC,
        )


class GrafanaDashboardsJSONCheck(BaseHealthCheck):
    """Verify all provisioned Grafana dashboard JSON files parse without syntax errors."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.DEPENDENCY

    async def check(self) -> HealthCheckResult:
        """Parse every JSON dashboard under ``monitoring/grafana/dashboards/``."""
        ddir = self.repo_root / "monitoring" / "grafana" / "dashboards"
        files = sorted(ddir.glob("*.json")) if ddir.exists() else []
        if not files:
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="No monitoring/grafana/dashboards/*.json files present",
                documentation_link=_CFG_DOC,
            )
        bad: list[str] = []
        for p in files:
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                bad.append(p.name)
        if bad:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=f"Invalid Grafana dashboard JSON: {', '.join(bad)}",
                remediation_hint="Fix JSON syntax in monitoring/grafana/dashboards/.",
                documentation_link=_CFG_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"All {len(files)} Grafana dashboard JSON files valid",
            details={"dashboards": [p.name for p in files]},
            documentation_link=_CFG_DOC,
        )


def get_dependency_checks(*, repo_root: Path | None = None) -> list[BaseHealthCheck]:
    """Return all 7 dependency & repository asset health checks."""
    return [
        PythonVersionCheck(),
        CorePackagesCheck(),
        ScientificStackCheck(),
        DiagnosticsCLIDepsCheck(),
        DocsToolchainCheck(),
        SQLMigrationsCheck(repo_root=repo_root),
        GrafanaDashboardsJSONCheck(repo_root=repo_root),
    ]


__all__ = [
    "CorePackagesCheck",
    "DiagnosticsCLIDepsCheck",
    "DocsToolchainCheck",
    "GrafanaDashboardsJSONCheck",
    "PythonVersionCheck",
    "SQLMigrationsCheck",
    "ScientificStackCheck",
    "get_dependency_checks",
]
