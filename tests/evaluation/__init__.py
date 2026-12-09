"""Golden dataset evaluation framework, judges, regression detector, and baseline manager."""

from tests.evaluation.baseline_manager import (
    BaselineManager,
    BaselineMetrics,
    compute_normalized_sha256,
)
from tests.evaluation.eval_framework import (
    DatasetFormatError,
    DatasetPIIDetectedError,
    DeterministicProductValueAdapter,
    EvalConfig,
    EvalFramework,
    EvalResult,
    EvalSample,
    EvalSummary,
    build_default_judges,
    evaluate_product_value_input,
    load_eval_config,
)
from tests.evaluation.judges import (
    BaseJudge,
    CoherenceJudge,
    CorrectnessJudge,
    IJudge,
    JudgeResult,
    RelevanceJudge,
    SafetyJudge,
)
from tests.evaluation.regression_detector import (
    RegressionDetector,
    RegressionReport,
    chi2_2x2_yates,
)

__all__ = [
    "BaseJudge",
    "BaselineManager",
    "BaselineMetrics",
    "CoherenceJudge",
    "CorrectnessJudge",
    "DatasetFormatError",
    "DatasetPIIDetectedError",
    "DeterministicProductValueAdapter",
    "EvalConfig",
    "EvalFramework",
    "EvalResult",
    "EvalSample",
    "EvalSummary",
    "IJudge",
    "JudgeResult",
    "RegressionDetector",
    "RegressionReport",
    "RelevanceJudge",
    "SafetyJudge",
    "build_default_judges",
    "chi2_2x2_yates",
    "compute_normalized_sha256",
    "evaluate_product_value_input",
    "load_eval_config",
]
