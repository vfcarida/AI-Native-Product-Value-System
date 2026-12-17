"""Example 38: Audit Helm zero-trust sandbox artifacts and evaluate Falco runtime rules."""

from __future__ import annotations

from pathlib import Path

from product_value_system.sandbox.zero_trust import (
    FalcoRuleEngine,
    RuntimeEvent,
    ZeroTrustSandboxAuditor,
)


def main() -> None:
    """Run static chart audit and simulate an AWS IMDS exfiltration alert."""
    chart = Path("deploy/helm/product-value-system")
    report = ZeroTrustSandboxAuditor(chart).audit()
    assert report.passed is True and report.security_rating == "A"

    falco = FalcoRuleEngine.from_yaml(chart / "falco" / "falco-rules-ai-agent.yaml")
    alerts = falco.evaluate_event(
        RuntimeEvent(
            event_type="outbound",
            proc_name="python",
            dest_ip="169.254.169.254",
            dest_port=80,
        )
    )
    assert len(alerts) >= 1
    print(
        f"Zero-Trust rating={report.security_rating} ({len(report.checks_passed)} checks) "
        f"| Falco IMDS alerts={len(alerts)}"
    )


if __name__ == "__main__":
    main()
