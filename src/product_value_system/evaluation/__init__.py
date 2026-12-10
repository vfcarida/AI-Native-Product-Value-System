"""
Evaluation framework: judges, golden datasets, trajectory evaluation, and regression evaluation.
"""

from product_value_system.evaluation.ai_judges import ClarityJudge, CompletenessJudge
from product_value_system.evaluation.batch_adapters import (
    AnthropicBatchAdapter,
    AzureOpenAIBatchAdapter,
    BatchAdapter,
    BatchJob,
    BatchResult,
    GeminiBatchAdapter,
    OpenAIBatchAdapter,
)
from product_value_system.evaluation.batch_poller import (
    TERMINAL_STATUSES,
    BatchPoller,
    BatchPollTimeoutError,
)
from product_value_system.evaluation.batch_runner import (
    MODEL_REALTIME_PRICING,
    PROVIDER_BATCH_DISCOUNT,
    BatchCostSummary,
    BatchEvalReport,
    BatchEvalRunner,
    estimate_batch_savings,
)
from product_value_system.evaluation.behavioral_evaluator import (
    BEHAVIORAL_EVAL_ENV_VAR,
    BehavioralEvaluator,
    is_behavioral_evaluation_enabled,
    load_trajectories_from_jsonl,
)
from product_value_system.evaluation.behavioral_metrics import (
    BehavioralComparison,
    BehavioralProfile,
    BehavioralRegression,
    ConsistencyMetrics,
    ErrorRecoveryMetrics,
    OptimizationRecommendation,
    ReasoningPatternMetrics,
    ToolUsageMetrics,
)
from product_value_system.evaluation.behavioral_regression_detector import (
    BehavioralRegressionDetector,
)
from product_value_system.evaluation.decision_consistency_checker import (
    DecisionConsistencyChecker,
)
from product_value_system.evaluation.deterministic_judges import (
    PythonSyntaxJudge,
    SchemaValidationJudge,
    TestCoverageJudge,
)
from product_value_system.evaluation.error_recovery_evaluator import ErrorRecoveryEvaluator
from product_value_system.evaluation.eval_runner import (
    DEFAULT_JUDGE_TEMPLATE,
    EvalRunner,
    EvalRunSummary,
)
from product_value_system.evaluation.golden_dataset import (
    GoldenDatasetLoader as LegacyGoldenDatasetLoader,
)
from product_value_system.evaluation.golden_dataset import (
    GoldenSample as LegacyGoldenSample,
)
from product_value_system.evaluation.golden_dataset_loader import (
    GoldenDataset,
    GoldenDatasetLoader,
    GoldenSample,
)
from product_value_system.evaluation.judge import Judge, JudgeResult
from product_value_system.evaluation.judges import (
    BaseJudge as TrajectoryBaseJudge,
)
from product_value_system.evaluation.judges import (
    CoherenceJudge,
    EfficiencyJudge,
    ErrorRecoveryJudge,
    ReasoningQualityJudge,
)
from product_value_system.evaluation.judges import (
    JudgeResult as TrajectoryJudgeResult,
)
from product_value_system.evaluation.pipeline import (
    EvaluationPipeline,
    EvaluationResult,
)
from product_value_system.evaluation.reasoning_pattern_detector import ReasoningPatternDetector
from product_value_system.evaluation.regression_eval import (
    RegressionEvalResult,
    RegressionEvaluator,
    RubricComplianceJudge,
    SampleEvalResult,
)
from product_value_system.evaluation.tool_usage_analyzer import ToolUsageAnalyzer
from product_value_system.evaluation.trajectory import (
    Trajectory,
)
from product_value_system.evaluation.trajectory import (
    TrajectoryStep as ReActTrajectoryStep,
)
from product_value_system.evaluation.trajectory_capture import (
    AgentTrajectory,
    TrajectoryCapture,
    TrajectoryStep,
    load_golden_trajectories,
    load_golden_trajectory,
)
from product_value_system.evaluation.trajectory_eval import (
    TrajectoryEvalResult,
    TrajectoryEvaluator,
)
from product_value_system.evaluation.trajectory_evaluator import (
    AntiPatternConfig,
    TrajectoryEvaluation,
    compute_agreement_metrics,
    detect_anti_patterns,
)
from product_value_system.evaluation.trajectory_evaluator import (
    TrajectoryEvaluator as RubricTrajectoryEvaluator,
)
from product_value_system.evaluation.trajectory_judges import (
    TrajectoryEfficiencyJudge,
    TrajectoryReasoningJudge,
    TrajectorySafetyJudge,
    TrajectoryToolUseJudge,
)

__all__ = [
    "DEFAULT_JUDGE_TEMPLATE",
    "MODEL_REALTIME_PRICING",
    "PROVIDER_BATCH_DISCOUNT",
    "TERMINAL_STATUSES",
    "AgentTrajectory",
    "AnthropicBatchAdapter",
    "AntiPatternConfig",
    "AzureOpenAIBatchAdapter",
    "BatchAdapter",
    "BatchCostSummary",
    "BatchEvalReport",
    "BatchEvalRunner",
    "BatchJob",
    "BatchPollTimeoutError",
    "BatchPoller",
    "BEHAVIORAL_EVAL_ENV_VAR",
    "BatchResult",
    "BehavioralComparison",
    "BehavioralEvaluator",
    "BehavioralProfile",
    "BehavioralRegression",
    "BehavioralRegressionDetector",
    "ClarityJudge",
    "CoherenceJudge",
    "CompletenessJudge",
    "ConsistencyMetrics",
    "DecisionConsistencyChecker",
    "EfficiencyJudge",
    "ErrorRecoveryEvaluator",
    "ErrorRecoveryJudge",
    "ErrorRecoveryMetrics",
    "EvalRunSummary",
    "EvalRunner",
    "EvaluationPipeline",
    "EvaluationResult",
    "GeminiBatchAdapter",
    "GoldenDataset",
    "GoldenDatasetLoader",
    "GoldenSample",
    "Judge",
    "JudgeResult",
    "LegacyGoldenDatasetLoader",
    "LegacyGoldenSample",
    "OpenAIBatchAdapter",
    "OptimizationRecommendation",
    "PythonSyntaxJudge",
    "ReActTrajectoryStep",
    "ReasoningPatternDetector",
    "ReasoningPatternMetrics",
    "ReasoningQualityJudge",
    "RegressionEvalResult",
    "RegressionEvaluator",
    "RubricComplianceJudge",
    "RubricTrajectoryEvaluator",
    "SampleEvalResult",
    "SchemaValidationJudge",
    "TestCoverageJudge",
    "ToolUsageAnalyzer",
    "ToolUsageMetrics",
    "Trajectory",
    "TrajectoryBaseJudge",
    "TrajectoryCapture",
    "TrajectoryEfficiencyJudge",
    "TrajectoryEvalResult",
    "TrajectoryEvaluation",
    "TrajectoryEvaluator",
    "TrajectoryJudgeResult",
    "TrajectoryReasoningJudge",
    "TrajectorySafetyJudge",
    "TrajectoryStep",
    "TrajectoryToolUseJudge",
    "compute_agreement_metrics",
    "detect_anti_patterns",
    "estimate_batch_savings",
    "is_behavioral_evaluation_enabled",
    "load_golden_trajectories",
    "load_golden_trajectory",
    "load_trajectories_from_jsonl",
]
