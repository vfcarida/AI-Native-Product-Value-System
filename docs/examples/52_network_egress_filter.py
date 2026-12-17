"""Example 52: Block AWS IMDS and arbitrary egress while allowing approved LLM APIs."""

from __future__ import annotations

from product_value_system.sandbox.network_filter import AllowlistEntry, NetworkFilter


def main() -> None:
    """Verify default-deny egress decisions against allowlisted LLM endpoints."""
    nf = NetworkFilter(
        {
            "filtering_enabled": True,
            "mode": "allowlist",
            "allowlist": [AllowlistEntry(domain="api.anthropic.com", port=443)],
        }
    )
    assert nf.check_connection("api.anthropic.com", 443).allowed is True
    assert nf.check_connection("169.254.169.254", 80).allowed is False
    assert nf.check_connection("exfil.example.invalid", 443).allowed is False
    print("NetworkFilter allowed api.anthropic.com:443 and blocked IMDS/exfiltration")


if __name__ == "__main__":
    main()
