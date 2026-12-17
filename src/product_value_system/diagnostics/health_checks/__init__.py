"""Health check registry and parallel execution runner across all 54 checks (W8-02)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from product_value_system.diagnostics.health_checks.adapter_checks import (
    AdapterAuthenticationCheck,
    AdapterConnectivityCheck,
    get_adapter_checks,
)
from product_value_system.diagnostics.health_checks.base import (
    BaseHealthCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.diagnostics.health_checks.config_checks import (
    ConfigurationValidationCheck,
    get_config_checks,
)
from product_value_system.diagnostics.health_checks.dependency_checks import (
    PythonVersionCheck,
    get_dependency_checks,
)
from product_value_system.diagnostics.health_checks.integration_checks import (
    OWASPCompleteControlsCheck,
    get_integration_checks,
)
from product_value_system.diagnostics.health_checks.network_checks import (
    DNSResolutionCheck,
    get_network_checks,
)
from product_value_system.diagnostics.health_checks.performance_checks import (
    MemoryUsageCheck,
    get_performance_checks,
)


def build_health_checks(
    *,
    category: HealthCheckCategory | None = None,
    live: bool = False,
    repo_root: Path | None = None,
) -> list[BaseHealthCheck]:
    """Instantiate all registered health checks, optionally filtered by ``category``."""
    registry: dict[HealthCheckCategory, list[BaseHealthCheck]] = {
        HealthCheckCategory.ADAPTER: get_adapter_checks(live=live),
        HealthCheckCategory.NETWORK: get_network_checks(live=live, repo_root=repo_root),
        HealthCheckCategory.CONFIG: get_config_checks(repo_root=repo_root),
        HealthCheckCategory.INTEGRATION: get_integration_checks(repo_root=repo_root),
        HealthCheckCategory.PERFORMANCE: get_performance_checks(repo_root=repo_root),
        HealthCheckCategory.DEPENDENCY: get_dependency_checks(repo_root=repo_root),
    }
    if category is not None:
        return list(registry.get(category, []))
    ordered: list[BaseHealthCheck] = []
    for checks in registry.values():
        ordered.extend(checks)
    return ordered


async def run_all_health_checks_async(
    *,
    category: HealthCheckCategory | None = None,
    timeout: float = 30.0,
    per_check_timeout: float = 5.0,
    live: bool = False,
    repo_root: Path | None = None,
) -> list[HealthCheckResult]:
    """Execute registered health checks concurrently with per-check and global timeouts."""
    checks = build_health_checks(category=category, live=live, repo_root=repo_root)
    effective_check_timeout = min(per_check_timeout, max(0.5, timeout))
    tasks = [chk.run(timeout=effective_check_timeout) for chk in checks]
    return list(await asyncio.wait_for(asyncio.gather(*tasks), timeout=max(1.0, timeout)))


def run_all_health_checks(
    *,
    category: HealthCheckCategory | None = None,
    timeout: float = 30.0,
    per_check_timeout: float = 5.0,
    live: bool = False,
    repo_root: Path | None = None,
) -> list[HealthCheckResult]:
    """Synchronously execute registered health checks (convenience wrapper for CLI)."""
    return asyncio.run(
        run_all_health_checks_async(
            category=category,
            timeout=timeout,
            per_check_timeout=per_check_timeout,
            live=live,
            repo_root=repo_root,
        )
    )


__all__ = [
    "AdapterAuthenticationCheck",
    "AdapterConnectivityCheck",
    "BaseHealthCheck",
    "ConfigurationValidationCheck",
    "DNSResolutionCheck",
    "HealthCheckCategory",
    "HealthCheckResult",
    "HealthCheckStatus",
    "MemoryUsageCheck",
    "OWASPCompleteControlsCheck",
    "PythonVersionCheck",
    "build_health_checks",
    "run_all_health_checks",
    "run_all_health_checks_async",
]
