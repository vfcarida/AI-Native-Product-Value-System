"""OWASP LLM05 — Supply Chain Vulnerabilities Defense Package."""

from product_value_system.security.supply_chain.dependency_scanner import (
    DEFAULT_ADVISORIES,
    DependencyScanner,
    DependencyScanReport,
    VulnerabilityAdvisory,
    VulnerabilityFinding,
    parse_version_tuple,
)
from product_value_system.security.supply_chain.provenance_tracker import (
    ALLOWED_LICENSES,
    TRUSTED_PROVIDERS,
    UNSAFE_SERIALIZATION_FORMATS,
    ModelProvenanceRecord,
    ModelProvenanceTracker,
    SupplyChainRiskAssessment,
)
from product_value_system.security.supply_chain.sbom_generator import (
    SBOM,
    ComponentMetadata,
    SBOMGenerator,
)

__all__ = [
    "ALLOWED_LICENSES",
    "ComponentMetadata",
    "DEFAULT_ADVISORIES",
    "DependencyScanReport",
    "DependencyScanner",
    "ModelProvenanceRecord",
    "ModelProvenanceTracker",
    "SBOM",
    "SBOMGenerator",
    "SupplyChainRiskAssessment",
    "TRUSTED_PROVIDERS",
    "UNSAFE_SERIALIZATION_FORMATS",
    "VulnerabilityAdvisory",
    "VulnerabilityFinding",
    "parse_version_tuple",
]
