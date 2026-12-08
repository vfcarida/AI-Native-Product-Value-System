"""
Security module: input validation, path traversal prevention, command sanitization,
secret detection, and output sanitization.
"""

from product_value_system.security.command_sanitization import (
    CommandInjectionError,
    CommandSanitizer,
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
from product_value_system.security.ml_secret_detector import (
    MLAnalysisResult,
    MLSecretDetector,
    PresidioSpanMatch,
)
from product_value_system.security.output_sanitization import OutputSanitizer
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
from product_value_system.security.validation import InputValidator, ValidationError

__all__ = [
    "CommandInjectionError",
    "CommandSanitizer",
    "DetectionResult",
    "DetectorConfig",
    "HeuristicWeights",
    "HybridSecretDetector",
    "IPromptInjectionDetector",
    "ISecretDetector",
    "InjectionCategory",
    "InputValidator",
    "MLAnalysisResult",
    "MLSecretDetector",
    "OutputSanitizer",
    "PathTraversalError",
    "PathValidator",
    "PresidioHybridSecretDetector",
    "PresidioSecretFinding",
    "PresidioSpanMatch",
    "PromptInjectionDetector",
    "PromptInputValidator",
    "PromptValidationResult",
    "SecretDetector",
    "SecretFinding",
    "SecurityError",
    "ValidationError",
    "load_allowlist",
    "redact_dict",
    "reset_detector_cache",
    "scan_secrets",
    "validate_allowlist_pattern",
]
