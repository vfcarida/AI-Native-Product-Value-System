"""
Security module: complete OWASP LLM Top 10 (LLM01-LLM10) coverage,
input validation, path traversal prevention, command sanitization,
hybrid secret detection, output sanitization, data poisoning defense,
supply chain SBOM/provenance, misinformation mitigation, and model theft protection.
"""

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
from product_value_system.security.hybrid_secret_detector import (
    ISecretDetector,
)
from product_value_system.security.hybrid_secret_detector import (
    SecretFinding as PresidioSecretFinding,
)
from product_value_system.security.input_validator import (
    InputValidator as PromptInputValidator,
)
from product_value_system.security.input_validator import (
    SecurityError,
)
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
from product_value_system.security.secret_detection import (
    SecretDetector,
    redact_dict,
)
from product_value_system.security.secret_detector import (
    detect_secrets as scan_secrets,
)
from product_value_system.security.secret_detector import (
    reset_detector_cache,
)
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

__all__ = [
    "AccessAnomalyReport",
    "AgencyGuardController",
    "CalibrationResult",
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
