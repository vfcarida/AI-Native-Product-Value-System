"""Zero-trust network isolation, IMDS blocking, and exfiltration prevention tests (W7-02)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from product_value_system.sandbox.network_filter import AllowlistEntry, NetworkFilter
from product_value_system.sandbox.zero_trust import FalcoRuleEngine, RuntimeEvent

CHART_DIR = Path("deploy/helm/product-value-system")


class TestZeroTrustNetworkExfiltration:
    """Validate zero-trust NetworkPolicy, Istio STRICT mTLS, NetworkFilter, and Falco egress."""

    def test_zero_trust_network_policy_blocks_imds_and_rfc1918_and_enforces_mtls(self) -> None:
        np_raw = (CHART_DIR / "templates" / "network-policy-zero-trust.yaml").read_text("utf-8")
        assert "name: ai-agent-zero-trust" in np_raw
        assert "name: api-gateway" in np_raw
        assert "k8s-app: kube-dns" in np_raw
        assert "port: 53" in np_raw
        assert "port: 443" in np_raw
        assert "port: 9090" in np_raw
        assert "169.254.0.0/16" in np_raw or "169.254.169.254/32" in np_raw
        for blocked_cidr in (
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
        ):
            assert blocked_cidr in np_raw
        assert "kind: PeerAuthentication" in np_raw
        assert "mode: STRICT" in np_raw

    def test_network_filter_blocks_external_exfiltration_and_imds(self) -> None:
        nf = NetworkFilter(
            {
                "filtering_enabled": True,
                "mode": "allowlist",
                "allowlist": [
                    AllowlistEntry(domain="bedrock-runtime.us-east-1.amazonaws.com", port=443),
                    AllowlistEntry(domain="api.anthropic.com", port=443),
                ],
            }
        )

        # Approved LLM API endpoints allowed
        assert nf.check_connection("bedrock-runtime.us-east-1.amazonaws.com", 443).allowed is True
        assert nf.check_connection("api.anthropic.com", 443).allowed is True

        # Arbitrary external exfiltration domains, IMDS, and non-443 C2 ports blocked
        assert nf.check_connection("evil-exfil.example.com", 443).allowed is False
        assert nf.check_connection("169.254.169.254", 80).allowed is False
        assert nf.check_connection("api.anthropic.com", 80).allowed is False
        assert nf.check_connection("attacker.invalid", 4444).allowed is False

    @pytest.mark.parametrize(
        "dest_ip,dest_port,expected_rule",
        [
            ("169.254.169.254", 80, "AWS IMDS Metadata Exfiltration Attempt"),
            ("203.0.113.55", 4444, "Unexpected Network Connection"),
            ("198.51.100.12", 22, "Unexpected Network Connection"),
        ],
    )
    def test_falco_alerts_on_imds_and_unexpected_egress_ports(
        self,
        dest_ip: str,
        dest_port: int,
        expected_rule: str,
    ) -> None:
        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        alerts = falco.evaluate_event(
            RuntimeEvent(
                event_type="outbound",
                proc_name="python",
                dest_ip=dest_ip,
                dest_port=dest_port,
            )
        )
        assert any(a.rule == expected_rule for a in alerts)

    @pytest.mark.parametrize("allowed_port", [53, 443, 9090])
    def test_falco_permits_approved_ai_egress_ports_without_alert(self, allowed_port: int) -> None:
        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        alerts = falco.evaluate_event(
            RuntimeEvent(
                event_type="outbound",
                proc_name="python",
                dest_ip="52.94.236.248",
                dest_port=allowed_port,
            )
        )
        assert alerts == []

    def test_values_security_enhanced_enables_zero_trust_netpol_and_strict_mtls(self) -> None:
        values = yaml.safe_load((CHART_DIR / "values-security-enhanced.yaml").read_text("utf-8"))
        assert values["networkPolicy"]["enabled"] is True
        assert values["networkPolicy"]["mode"] == "zero-trust"
        assert values["networkPolicy"]["egress"]["blockIMDS"] is True
        assert values["istio"]["mtlsStrict"] is True
