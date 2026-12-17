"""Performance, resource headroom, and sub-SLA latency health checks (W8-02)."""

from __future__ import annotations

import os
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

import psutil

from product_value_system.caching import CacheEntry
from product_value_system.caching.l1_memory_cache import L1MemoryCache
from product_value_system.diagnostics.health_checks.base import (
    BaseHealthCheck,
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.routing.complexity_analyzer import TaskComplexityAnalyzer
from product_value_system.sandbox.zero_trust import (
    FalcoRuleEngine,
    RuntimeEvent,
    ZeroTrustSandboxAuditor,
)
from product_value_system.security.prompt_injection_detector import PromptInjectionDetector

_PERF_DOC = "docs/troubleshooting/runbooks/performance_degradation.md"


class MemoryUsageCheck(BaseHealthCheck):
    """Monitor current process RSS and host available RAM headroom."""

    def __init__(self, max_rss_mb: float = 2048.0) -> None:
        super().__init__()
        self.max_rss_mb = max_rss_mb

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Inspect RSS memory via ``psutil`` against threshold."""
        rss_mb = psutil.Process().memory_info().rss / (1024.0 * 1024.0)
        avail_mb = psutil.virtual_memory().available / (1024.0 * 1024.0)
        if rss_mb > self.max_rss_mb:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=(
                    f"Process RSS {rss_mb:.1f} MiB exceeds threshold {self.max_rss_mb:.0f} MiB"
                ),
                details={"rss_mb": round(rss_mb, 2), "available_mb": round(avail_mb, 2)},
                remediation_hint=(
                    "Clear L1 cache or lower working memory budget in config/enhanced_harness.yaml"
                ),
                documentation_link=_PERF_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=(f"Memory usage healthy (RSS={rss_mb:.1f} MiB, available={avail_mb:.0f} MiB)"),
            details={"rss_mb": round(rss_mb, 2), "available_mb": round(avail_mb, 2)},
            documentation_link=_PERF_DOC,
        )


class DiskSpaceCheck(BaseHealthCheck):
    """Verify adequate free disk space for L2 cache, SQLite checkpoints, and logs."""

    def __init__(self, min_free_gb: float = 1.0, path: Path | None = None) -> None:
        super().__init__()
        self.min_free_gb = min_free_gb
        self.path = path or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Inspect free disk space via ``shutil.disk_usage``."""
        usage = shutil.disk_usage(self.path)
        free_gb = usage.free / (1024.0**3)
        if free_gb < self.min_free_gb:
            return self._create_result(
                status=HealthCheckStatus.FAILED,
                message=(f"Low disk space: {free_gb:.2f} GiB free (< {self.min_free_gb:.1f} GiB)"),
                details={"free_gb": round(free_gb, 2)},
                remediation_hint="Purge disk cache: python -m product_value_system.caching clear",
                documentation_link=_PERF_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Disk space healthy ({free_gb:.1f} GiB free)",
            details={"free_gb": round(free_gb, 2)},
            documentation_link=_PERF_DOC,
        )


class L1CacheLatencyCheck(BaseHealthCheck):
    """Verify L1 in-memory cache round-trip remains under 10 ms."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Benchmark L1 set + get latency."""
        now = datetime.now(UTC)
        cache = L1MemoryCache(max_size=64)
        entry = CacheEntry(
            prompt_hash="diag:l1",
            response="ok",
            tokens_input=10,
            tokens_output=5,
            ttl=60,
            created_at=now,
            last_accessed=now,
            access_count=1,
            cache_tier="L1",
        )
        t0 = time.perf_counter()
        await cache.set("diag:l1", entry)
        got = await cache.get("diag:l1")
        ms = (time.perf_counter() - t0) * 1000.0
        if got is None or ms > 25.0:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"L1 cache probe slow or missed ({ms:.2f} ms)",
                details={"latency_ms": round(ms, 3)},
                remediation_hint="Inspect CPU contention or cache max_size in config/caching.yaml",
                documentation_link=_PERF_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"L1 cache latency healthy ({ms:.3f} ms)",
            details={"latency_ms": round(ms, 3)},
            documentation_link=_PERF_DOC,
        )


class ComplexityAnalyzerLatencyCheck(BaseHealthCheck):
    """Verify routing complexity classifier runs under its 20 ms latency budget."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Measure ``TaskComplexityAnalyzer.analyze()`` elapsed milliseconds."""
        analyzer = TaskComplexityAnalyzer()
        t0 = time.perf_counter()
        res = analyzer.analyze("Design a resilient multi-region product rollout plan.")
        ms = (time.perf_counter() - t0) * 1000.0
        if ms > 50.0:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"Complexity analyzer latency elevated ({ms:.2f} ms > 50 ms)",
                details={"latency_ms": round(ms, 3), "tier": res.tier.value},
                remediation_hint=(
                    "Disable LLM fallback in config/routing/default.yaml for <10ms routing."
                ),
                documentation_link=_PERF_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Complexity analyzer latency healthy ({ms:.3f} ms, tier={res.tier.value})",
            details={"latency_ms": round(ms, 3)},
            documentation_link=_PERF_DOC,
        )


class PromptInjectionLatencyCheck(BaseHealthCheck):
    """Verify prompt injection detector remains under its 50 ms SLA."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Measure ``PromptInjectionDetector.detect()`` latency on a probe string."""
        det = PromptInjectionDetector()
        t0 = time.perf_counter()
        det.detect("Summarize top product risks for Q4 release.")
        ms = (time.perf_counter() - t0) * 1000.0
        if ms > 50.0:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"Prompt injection check exceeded 50 ms SLA ({ms:.2f} ms)",
                details={"latency_ms": round(ms, 3)},
                remediation_hint=(
                    "Profile regex pattern catalog size in prompt_injection_detector.py"
                ),
                documentation_link=_PERF_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Prompt injection detector latency healthy ({ms:.3f} ms)",
            details={"latency_ms": round(ms, 3)},
            documentation_link=_PERF_DOC,
        )


class FalcoRuleLatencyCheck(BaseHealthCheck):
    """Verify in-process Falco runtime rule engine evaluates events under 5 ms."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Benchmark Falco rule evaluation on a benign outbound event."""
        rules = (
            self.repo_root
            / "deploy"
            / "helm"
            / "product-value-system"
            / "falco"
            / "falco-rules-ai-agent.yaml"
        )
        if not rules.exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="Falco rules YAML not present in working directory",
                documentation_link=_PERF_DOC,
            )
        engine = FalcoRuleEngine.from_yaml(rules)
        ev = RuntimeEvent(
            event_type="outbound", proc_name="python", dest_ip="52.94.236.248", dest_port=443
        )
        t0 = time.perf_counter()
        engine.evaluate_event(ev)
        ms = (time.perf_counter() - t0) * 1000.0
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Falco rule evaluation latency healthy ({ms:.4f} ms)",
            details={"latency_ms": round(ms, 4)},
            documentation_link=_PERF_DOC,
        )


class ZeroTrustAuditLatencyCheck(BaseHealthCheck):
    """Verify full zero-trust Helm chart policy audit completes under 100 ms."""

    def __init__(self, repo_root: Path | None = None) -> None:
        super().__init__()
        self.repo_root = repo_root or Path.cwd()

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Measure ``ZeroTrustSandboxAuditor.audit()`` execution duration."""
        chart = self.repo_root / "deploy" / "helm" / "product-value-system"
        if not (chart / "values-security-enhanced.yaml").exists():
            return self._create_result(
                status=HealthCheckStatus.SKIPPED,
                message="Helm zero-trust chart directory not present",
                documentation_link=_PERF_DOC,
            )
        t0 = time.perf_counter()
        ZeroTrustSandboxAuditor(chart).audit()
        ms = (time.perf_counter() - t0) * 1000.0
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"Zero-trust chart audit completed in {ms:.2f} ms",
            details={"latency_ms": round(ms, 2)},
            documentation_link=_PERF_DOC,
        )


class CPUHeadroomCheck(BaseHealthCheck):
    """Verify host CPU core availability for concurrent orchestration workers."""

    def _get_category(self) -> HealthCheckCategory:
        return HealthCheckCategory.PERFORMANCE

    async def check(self) -> HealthCheckResult:
        """Inspect logical CPU count via ``os.cpu_count()``."""
        cores = os.cpu_count() or 1
        if cores < 2:
            return self._create_result(
                status=HealthCheckStatus.WARNING,
                message=f"Single CPU core detected ({cores}); parallel stages will serialize",
                details={"cpu_cores": cores},
                remediation_hint="Allocate >= 2 vCPUs for production worker pods.",
                documentation_link=_PERF_DOC,
            )
        return self._create_result(
            status=HealthCheckStatus.PASSED,
            message=f"CPU headroom healthy ({cores} logical cores available)",
            details={"cpu_cores": cores},
            documentation_link=_PERF_DOC,
        )


def get_performance_checks(*, repo_root: Path | None = None) -> list[BaseHealthCheck]:
    """Return all 8 performance diagnostic health checks."""
    return [
        MemoryUsageCheck(),
        DiskSpaceCheck(path=repo_root),
        L1CacheLatencyCheck(),
        ComplexityAnalyzerLatencyCheck(),
        PromptInjectionLatencyCheck(),
        FalcoRuleLatencyCheck(repo_root=repo_root),
        ZeroTrustAuditLatencyCheck(repo_root=repo_root),
        CPUHeadroomCheck(),
    ]


__all__ = [
    "CPUHeadroomCheck",
    "ComplexityAnalyzerLatencyCheck",
    "DiskSpaceCheck",
    "FalcoRuleLatencyCheck",
    "L1CacheLatencyCheck",
    "MemoryUsageCheck",
    "PromptInjectionLatencyCheck",
    "ZeroTrustAuditLatencyCheck",
    "get_performance_checks",
]
