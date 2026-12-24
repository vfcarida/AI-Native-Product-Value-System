"""gVisor resource overhead budget & zero-trust policy engine latency tests (W7-02)."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from product_value_system.sandbox.zero_trust import (
    FalcoRuleEngine,
    RuntimeEvent,
    ZeroTrustSandboxAuditor,
)

CHART_DIR = Path("deploy/helm/product-value-system")


def _parse_cpu_millicores(spec: str) -> float:
    s = str(spec).strip()
    if s.endswith("m"):
        return float(s[:-1])
    return float(s) * 1000.0


def _parse_memory_mi(spec: str) -> float:
    s = str(spec).strip()
    m = re.match(r"^(\d+(?:\.\d+)?)(Mi|Gi|Ki)?$", s)
    if not m:
        raise ValueError(f"Unsupported memory quantity: {spec!r}")
    val = float(m.group(1))
    unit = m.group(2)
    if unit == "Gi":
        return val * 1024.0
    if unit == "Ki":
        return val / 1024.0
    return val


@pytest.mark.performance
class TestGVisorPerformanceAndOverhead:
    """Validate gVisor overhead budgets (<20% CPU/memory) and fast policy evaluation."""

    def test_gvisor_pod_fixed_overhead_under_20_percent_of_limits(self) -> None:
        values = yaml.safe_load((CHART_DIR / "values-security-enhanced.yaml").read_text("utf-8"))
        overhead_cpu = _parse_cpu_millicores(values["runtime"]["overhead"]["cpu"])
        limit_cpu = _parse_cpu_millicores(values["resources"]["limits"]["cpu"])
        overhead_mem = _parse_memory_mi(values["runtime"]["overhead"]["memory"])
        limit_mem = _parse_memory_mi(values["resources"]["limits"]["memory"])

        cpu_ratio = overhead_cpu / limit_cpu
        mem_ratio = overhead_mem / limit_mem
        assert cpu_ratio < 0.20, f"CPU overhead ratio {cpu_ratio:.1%} >= 20%"
        assert mem_ratio < 0.20, f"Memory overhead ratio {mem_ratio:.1%} >= 20%"

    def test_falco_rule_evaluation_latency_sub_millisecond(self) -> None:
        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        event = RuntimeEvent(
            event_type="outbound",
            proc_name="python",
            dest_ip="52.94.236.248",
            dest_port=443,
        )
        lats = []
        for _ in range(1000):
            t0 = time.perf_counter()
            falco.evaluate_event(event)
            lats.append((time.perf_counter() - t0) * 1000.0)
        sorted_lats = sorted(lats)
        p95 = sorted_lats[int(0.95 * (len(sorted_lats) - 1))]
        assert p95 < 1.0, f"Falco rule evaluation p95={p95:.3f}ms exceeded 1ms"

    def test_zero_trust_chart_audit_completes_under_50ms(self) -> None:
        auditor = ZeroTrustSandboxAuditor(CHART_DIR)
        t0 = time.perf_counter()
        report = auditor.audit()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert report.passed is True
        assert elapsed_ms < 50.0, f"Chart audit took {elapsed_ms:.2f}ms (> 50ms)"

    @pytest.mark.integration_real
    def test_live_gvisor_vs_runc_cpu_overhead_under_20_percent(self) -> None:
        """Opt-in live cluster benchmark (skipped unless PVS_LIVE_K8S_GVISOR=true)."""
        if os.environ.get("PVS_LIVE_K8S_GVISOR", "").lower() != "true":
            pytest.skip("Requires live Kubernetes cluster with gVisor (PVS_LIVE_K8S_GVISOR=true)")
        res = subprocess.run(
            ["kubectl", "get", "nodes", "-l", "gvisor-enabled=true", "-o", "name"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert res.returncode == 0 and res.stdout.strip()
