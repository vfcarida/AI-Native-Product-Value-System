"""
Security module: complete OWASP LLM Top 10 (LLM01-LLM10) coverage,
input validation, path traversal prevention, command sanitization,
hybrid secret detection, output sanitization, data poisoning defense,
supply chain SBOM/provenance, misinformation mitigation, and model theft protection.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.security.capability_guard import (
        CapabilityDecision,
        CapabilityGuard,
        ExternalWriteSink,
        ProvenanceLevel,
        TaintContext,
    )
    from product_value_system.security.command_sanitization import (
        CommandInjectionError,
        CommandSanitizer,
    )
    from product_value_system.security.data_poisoning import (
        DataPoisonDetector,
        DatasetProvenance,
        DataValidationReport,
        PoisonDetectionResult,
        SecureTrainingPipeline,
        TrainingDataValidator,
        TrainingRunAudit,
    )
    from product_value_system.security.hybrid_detector import (
        HybridSecretDetector,
        SecretFinding,
        load_allowlist,
        validate_allowlist_pattern,
    )
    from product_value_system.security.hybrid_secret_detector import (
        HybridSecretDetector as PresidioHybridSecretDetector,
    )
    from product_value_system.security.hybrid_secret_detector import ISecretDetector
    from product_value_system.security.hybrid_secret_detector import (
        SecretFinding as PresidioSecretFinding,
    )
    from product_value_system.security.input_validator import (
        InputValidator as PromptInputValidator,
    )
    from product_value_system.security.input_validator import SecurityError
    from product_value_system.security.input_validator import (
        ValidationResult as PromptValidationResult,
    )
    from product_value_system.security.misinformation import (
        CalibrationResult,
        ClaimCheckResult,
        ConfidenceCalibrator,
        FactCheckClient,
        HallucinationDetector,
        HallucinationReport,
        MisinformationGuard,
    )
    from product_value_system.security.ml_secret_detector import (
        MLAnalysisResult,
        MLSecretDetector,
        PresidioSpanMatch,
    )
    from product_value_system.security.model_theft import (
        AccessAnomalyReport,
        ExtractionAlert,
        ExtractionDetector,
        ModelWatermarker,
        QueryPatternAnalyzer,
        QueryProfile,
        WatermarkPayload,
        WatermarkVerification,
    )
    from product_value_system.security.output_sanitization import OutputSanitizer
    from product_value_system.security.owasp_complete import (
        AgencyGuardController,
        DataProtectionGuard,
        ModelRateLimiter,
        OutputSafetyGuard,
        OWASPCompleteController,
        PluginSecurityValidator,
        SecurityCheckResult,
    )
    from product_value_system.security.path_validation import (
        PathTraversalError,
        PathValidator,
    )
    from product_value_system.security.prompt_injection_detector import (
        DetectionResult,
        DetectorConfig,
        HeuristicWeights,
        InjectionCategory,
        IPromptInjectionDetector,
        PromptInjectionDetector,
    )
    from product_value_system.security.secret_detection import SecretDetector, redact_dict
    from product_value_system.security.secret_detector import detect_secrets as scan_secrets
    from product_value_system.security.secret_detector import reset_detector_cache
    from product_value_system.security.supply_chain import (
        SBOM,
        ComponentMetadata,
        DependencyScanner,
        DependencyScanReport,
        ModelProvenanceRecord,
        ModelProvenanceTracker,
        SBOMGenerator,
        SupplyChainRiskAssessment,
        VulnerabilityAdvisory,
        VulnerabilityFinding,
    )
    from product_value_system.security.validation import InputValidator, ValidationError

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AccessAnomalyReport": ("product_value_system.security.model_theft", "AccessAnomalyReport"),
    "AgencyGuardController": (
        "product_value_system.security.owasp_complete",
        "AgencyGuardController",
    ),
    "CalibrationResult": ("product_value_system.security.misinformation", "CalibrationResult"),
    "CapabilityDecision": ("product_value_system.security.capability_guard", "CapabilityDecision"),
    "CapabilityGuard": ("product_value_system.security.capability_guard", "CapabilityGuard"),
    "ClaimCheckResult": ("product_value_system.security.misinformation", "ClaimCheckResult"),
    "CommandInjectionError": (
        "product_value_system.security.command_sanitization",
        "CommandInjectionError",
    ),
    "CommandSanitizer": (
        "product_value_system.security.command_sanitization",
        "CommandSanitizer",
    ),
    "ComponentMetadata": ("product_value_system.security.supply_chain", "ComponentMetadata"),
    "ConfidenceCalibrator": (
        "product_value_system.security.misinformation",
        "ConfidenceCalibrator",
    ),
    "DataPoisonDetector": ("product_value_system.security.data_poisoning", "DataPoisonDetector"),
    "DataProtectionGuard": ("product_value_system.security.owasp_complete", "DataProtectionGuard"),
    "DataValidationReport": (
        "product_value_system.security.data_poisoning",
        "DataValidationReport",
    ),
    "DatasetProvenance": ("product_value_system.security.data_poisoning", "DatasetProvenance"),
    "DependencyScanReport": ("product_value_system.security.supply_chain", "DependencyScanReport"),
    "DependencyScanner": ("product_value_system.security.supply_chain", "DependencyScanner"),
    "DetectionResult": (
        "product_value_system.security.prompt_injection_detector",
        "DetectionResult",
    ),
    "DetectorConfig": (
        "product_value_system.security.prompt_injection_detector",
        "DetectorConfig",
    ),
    "ExtractionAlert": ("product_value_system.security.model_theft", "ExtractionAlert"),
    "ExternalWriteSink": ("product_value_system.security.capability_guard", "ExternalWriteSink"),
    "ExtractionDetector": ("product_value_system.security.model_theft", "ExtractionDetector"),
    "FactCheckClient": ("product_value_system.security.misinformation", "FactCheckClient"),
    "HallucinationDetector": (
        "product_value_system.security.misinformation",
        "HallucinationDetector",
    ),
    "HallucinationReport": ("product_value_system.security.misinformation", "HallucinationReport"),
    "HeuristicWeights": (
        "product_value_system.security.prompt_injection_detector",
        "HeuristicWeights",
    ),
    "HybridSecretDetector": (
        "product_value_system.security.hybrid_detector",
        "HybridSecretDetector",
    ),
    "IPromptInjectionDetector": (
        "product_value_system.security.prompt_injection_detector",
        "IPromptInjectionDetector",
    ),
    "ISecretDetector": (
        "product_value_system.security.hybrid_secret_detector",
        "ISecretDetector",
    ),
    "InjectionCategory": (
        "product_value_system.security.prompt_injection_detector",
        "InjectionCategory",
    ),
    "InputValidator": ("product_value_system.security.validation", "InputValidator"),
    "MLAnalysisResult": ("product_value_system.security.ml_secret_detector", "MLAnalysisResult"),
    "MLSecretDetector": ("product_value_system.security.ml_secret_detector", "MLSecretDetector"),
    "MisinformationGuard": ("product_value_system.security.misinformation", "MisinformationGuard"),
    "ModelProvenanceRecord": (
        "product_value_system.security.supply_chain",
        "ModelProvenanceRecord",
    ),
    "ModelProvenanceTracker": (
        "product_value_system.security.supply_chain",
        "ModelProvenanceTracker",
    ),
    "ModelRateLimiter": ("product_value_system.security.owasp_complete", "ModelRateLimiter"),
    "ModelWatermarker": ("product_value_system.security.model_theft", "ModelWatermarker"),
    "OWASPCompleteController": (
        "product_value_system.security.owasp_complete",
        "OWASPCompleteController",
    ),
    "OutputSafetyGuard": ("product_value_system.security.owasp_complete", "OutputSafetyGuard"),
    "OutputSanitizer": ("product_value_system.security.output_sanitization", "OutputSanitizer"),
    "PathTraversalError": ("product_value_system.security.path_validation", "PathTraversalError"),
    "PathValidator": ("product_value_system.security.path_validation", "PathValidator"),
    "PluginSecurityValidator": (
        "product_value_system.security.owasp_complete",
        "PluginSecurityValidator",
    ),
    "PoisonDetectionResult": (
        "product_value_system.security.data_poisoning",
        "PoisonDetectionResult",
    ),
    "PresidioHybridSecretDetector": (
        "product_value_system.security.hybrid_secret_detector",
        "HybridSecretDetector",
    ),
    "PresidioSecretFinding": (
        "product_value_system.security.hybrid_secret_detector",
        "SecretFinding",
    ),
    "PresidioSpanMatch": (
        "product_value_system.security.ml_secret_detector",
        "PresidioSpanMatch",
    ),
    "PromptInjectionDetector": (
        "product_value_system.security.prompt_injection_detector",
        "PromptInjectionDetector",
    ),
    "PromptInputValidator": ("product_value_system.security.input_validator", "InputValidator"),
    "PromptValidationResult": (
        "product_value_system.security.input_validator",
        "ValidationResult",
    ),
    "ProvenanceLevel": ("product_value_system.security.capability_guard", "ProvenanceLevel"),
    "QueryPatternAnalyzer": ("product_value_system.security.model_theft", "QueryPatternAnalyzer"),
    "QueryProfile": ("product_value_system.security.model_theft", "QueryProfile"),
    "SBOM": ("product_value_system.security.supply_chain", "SBOM"),
    "SBOMGenerator": ("product_value_system.security.supply_chain", "SBOMGenerator"),
    "SecretDetector": ("product_value_system.security.secret_detection", "SecretDetector"),
    "SecretFinding": ("product_value_system.security.hybrid_detector", "SecretFinding"),
    "SecureTrainingPipeline": (
        "product_value_system.security.data_poisoning",
        "SecureTrainingPipeline",
    ),
    "SecurityCheckResult": (
        "product_value_system.security.owasp_complete",
        "SecurityCheckResult",
    ),
    "SecurityError": ("product_value_system.security.input_validator", "SecurityError"),
    "SupplyChainRiskAssessment": (
        "product_value_system.security.supply_chain",
        "SupplyChainRiskAssessment",
    ),
    "TaintContext": ("product_value_system.security.capability_guard", "TaintContext"),
    "TrainingDataValidator": (
        "product_value_system.security.data_poisoning",
        "TrainingDataValidator",
    ),
    "TrainingRunAudit": ("product_value_system.security.data_poisoning", "TrainingRunAudit"),
    "ValidationError": ("product_value_system.security.validation", "ValidationError"),
    "VulnerabilityAdvisory": (
        "product_value_system.security.supply_chain",
        "VulnerabilityAdvisory",
    ),
    "VulnerabilityFinding": (
        "product_value_system.security.supply_chain",
        "VulnerabilityFinding",
    ),
    "WatermarkPayload": ("product_value_system.security.model_theft", "WatermarkPayload"),
    "WatermarkVerification": (
        "product_value_system.security.model_theft",
        "WatermarkVerification",
    ),
    "load_allowlist": ("product_value_system.security.hybrid_detector", "load_allowlist"),
    "redact_dict": ("product_value_system.security.secret_detection", "redact_dict"),
    "reset_detector_cache": (
        "product_value_system.security.secret_detector",
        "reset_detector_cache",
    ),
    "scan_secrets": ("product_value_system.security.secret_detector", "detect_secrets"),
    "validate_allowlist_pattern": (
        "product_value_system.security.hybrid_detector",
        "validate_allowlist_pattern",
    ),
}

__all__ = [
    "AccessAnomalyReport",
    "AgencyGuardController",
    "CalibrationResult",
    "CapabilityDecision",
    "CapabilityGuard",
    "ClaimCheckResult",
    "CommandInjectionError",
    "CommandSanitizer",
    "ComponentMetadata",
    "ConfidenceCalibrator",
    "DataPoisonDetector",
    "DataProtectionGuard",
    "DataValidationReport",
    "DatasetProvenance",
    "DependencyScanReport",
    "DependencyScanner",
    "DetectionResult",
    "DetectorConfig",
    "ExternalWriteSink",
    "ExtractionAlert",
    "ExtractionDetector",
    "FactCheckClient",
    "HallucinationDetector",
    "HallucinationReport",
    "HeuristicWeights",
    "HybridSecretDetector",
    "IPromptInjectionDetector",
    "ISecretDetector",
    "InjectionCategory",
    "InputValidator",
    "MLAnalysisResult",
    "MLSecretDetector",
    "MisinformationGuard",
    "ModelProvenanceRecord",
    "ModelProvenanceTracker",
    "ModelRateLimiter",
    "ModelWatermarker",
    "OWASPCompleteController",
    "OutputSafetyGuard",
    "OutputSanitizer",
    "PathTraversalError",
    "PathValidator",
    "PluginSecurityValidator",
    "PoisonDetectionResult",
    "PresidioHybridSecretDetector",
    "PresidioSecretFinding",
    "PresidioSpanMatch",
    "PromptInjectionDetector",
    "PromptInputValidator",
    "PromptValidationResult",
    "ProvenanceLevel",
    "QueryPatternAnalyzer",
    "QueryProfile",
    "SBOM",
    "SBOMGenerator",
    "SecretDetector",
    "SecretFinding",
    "SecureTrainingPipeline",
    "SecurityCheckResult",
    "SecurityError",
    "SupplyChainRiskAssessment",
    "TaintContext",
    "TrainingDataValidator",
    "TrainingRunAudit",
    "ValidationError",
    "VulnerabilityAdvisory",
    "VulnerabilityFinding",
    "WatermarkPayload",
    "WatermarkVerification",
    "load_allowlist",
    "redact_dict",
    "reset_detector_cache",
    "scan_secrets",
    "validate_allowlist_pattern",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve security exports without triggering optional ML/SciPy imports."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
