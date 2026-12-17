"""Example 35: Generate a CycloneDX 1.4 SBOM for installed AI platform dependencies."""

from __future__ import annotations

from product_value_system.security.supply_chain import SBOMGenerator


def main() -> None:
    """Generate and inspect a CycloneDX 1.4 Software Bill of Materials."""
    sbom = SBOMGenerator().generate_sbom(model_id="claude-3-5-sonnet")
    cdx = sbom.to_cyclonedx()
    assert cdx["bomFormat"] == "CycloneDX"
    assert cdx["specVersion"] == "1.4"
    print(f"Generated CycloneDX 1.4 SBOM with {len(cdx['components'])} components")


if __name__ == "__main__":
    main()
