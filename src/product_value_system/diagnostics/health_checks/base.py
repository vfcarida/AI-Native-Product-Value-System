"""Base interfaces and data structures for diagnostic health checks (W8-02)."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any


class HealthCheckCategory(Enum):
    """Canonical diagnostic health check categories."""

    ADAPTER = "adapter"
    NETWORK = "network"
    CONFIG = "config"
    INTEGRATION = "integration"
    PERFORMANCE = "performance"
    DEPENDENCY = "dependency"


class HealthCheckStatus(Enum):
    """Outcome status of an individual health check execution."""

    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    SKIPPED = "skipped"


@dataclass
class HealthCheckResult:
    """Structured result emitted by a ``BaseHealthCheck`` execution."""

    name: str
    category: HealthCheckCategory
    status: HealthCheckStatus
    message: str
    details: dict[str, Any] | None = None
    remediation_hint: str | None = None
    documentation_link: str | None = None
    duration_ms: float = 0.0

    @property
    def passed(self) -> bool:
        """Return True when the health check passed cleanly."""
        return self.status is HealthCheckStatus.PASSED

    @property
    def warning(self) -> bool:
        """Return True when the health check completed with a non-fatal warning."""
        return self.status is HealthCheckStatus.WARNING

    @property
    def failed(self) -> bool:
        """Return True when the health check failed critically."""
        return self.status is HealthCheckStatus.FAILED

    def to_dict(self) -> dict[str, Any]:
        """Serialize this health check result to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "category": self.category.value,
            "status": self.status.value,
            "passed": self.passed,
            "warning": self.warning,
            "message": self.message,
            "details": self.details or {},
            "remediation_hint": self.remediation_hint,
            "documentation_link": self.documentation_link,
            "duration_ms": round(self.duration_ms, 2),
        }


class BaseHealthCheck(ABC):
    """Abstract base class for isolated, read-only, timeout-protected health checks."""

    def __init__(self) -> None:
        self.name = self.__class__.__name__
        self.category = self._get_category()

    @abstractmethod
    def _get_category(self) -> HealthCheckCategory:
        """Return the ``HealthCheckCategory`` owned by this check."""

    @abstractmethod
    async def check(self) -> HealthCheckResult:
        """Execute the diagnostic check and return a ``HealthCheckResult``."""

    async def run(self, timeout: float = 5.0) -> HealthCheckResult:
        """Run ``check()`` with timeout protection and safe failure isolation.

        Args:
            timeout: Maximum seconds permitted before flagging a timeout warning.

        Returns:
            HealthCheckResult with measured ``duration_ms``.
        """
        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(self.check(), timeout=max(0.1, float(timeout)))
            result.duration_ms = (time.perf_counter() - started) * 1000.0
            return result
        except TimeoutError:
            elapsed = (time.perf_counter() - started) * 1000.0
            return HealthCheckResult(
                name=self.name,
                category=self.category,
                status=HealthCheckStatus.WARNING,
                message=f"Health check timed out after {timeout:.1f}s",
                details={"timeout_seconds": timeout},
                remediation_hint=(
                    "Re-run with a higher timeout: pvs-diagnose "
                    f"--category={self.category.value} "
                    f"--timeout={int(timeout * 2)}"
                ),
                documentation_link="docs/troubleshooting/runbooks/network_failures.md",
                duration_ms=elapsed,
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            return HealthCheckResult(
                name=self.name,
                category=self.category,
                status=HealthCheckStatus.FAILED,
                message=f"Health check raised unexpected error: {exc}",
                details={"exception_type": type(exc).__name__},
                remediation_hint=(
                    f"Inspect detailed error output: pvs-diagnose "
                    f"--category={self.category.value} --verbose"
                ),
                documentation_link="docs/troubleshooting/index.md",
                duration_ms=elapsed,
            )

    def _create_result(
        self,
        status: HealthCheckStatus,
        message: str,
        details: dict[str, Any] | None = None,
        remediation_hint: str | None = None,
        documentation_link: str | None = None,
    ) -> HealthCheckResult:
        """Construct a ``HealthCheckResult`` populated with check name and category."""
        return HealthCheckResult(
            name=self.name,
            category=self.category,
            status=status,
            message=message,
            details=details,
            remediation_hint=remediation_hint,
            documentation_link=documentation_link,
        )


__all__ = [
    "BaseHealthCheck",
    "HealthCheckCategory",
    "HealthCheckResult",
    "HealthCheckStatus",
]
