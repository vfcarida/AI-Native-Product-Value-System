"""
Evaluation framework: judges, golden datasets, trajectory evaluation, and regression evaluation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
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
    from product_value_system.evaluation.judges import BaseJudge as TrajectoryBaseJudge
    from product_value_system.evaluation.judges import (
        CoherenceJudge,
        EfficiencyJudge,
        ErrorRecoveryJudge,
        ReasoningQualityJudge,
    )
    from product_value_system.evaluation.judges import JudgeResult as TrajectoryJudgeResult
    from product_value_system.evaluation.pipeline import EvaluationPipeline, EvaluationResult
    from product_value_system.evaluation.reasoning_pattern_detector import (
        ReasoningPatternDetector,
    )
    from product_value_system.evaluation.regression_eval import (
        RegressionEvalResult,
        RegressionEvaluator,
        RubricComplianceJudge,
        SampleEvalResult,
    )
    from product_value_system.evaluation.tool_usage_analyzer import ToolUsageAnalyzer
    from product_value_system.evaluation.trajectory import Trajectory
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

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AgentTrajectory": ("product_value_system.evaluation.trajectory_capture", "AgentTrajectory"),
    "AnthropicBatchAdapter": (
        "product_value_system.evaluation.batch_adapters",
        "AnthropicBatchAdapter",
    ),
    "AntiPatternConfig": (
        "product_value_system.evaluation.trajectory_evaluator",
        "AntiPatternConfig",
    ),
    "AzureOpenAIBatchAdapter": (
        "product_value_system.evaluation.batch_adapters",
        "AzureOpenAIBatchAdapter",
    ),
    "BEHAVIORAL_EVAL_ENV_VAR": (
        "product_value_system.evaluation.behavioral_evaluator",
        "BEHAVIORAL_EVAL_ENV_VAR",
    ),
    "BatchAdapter": ("product_value_system.evaluation.batch_adapters", "BatchAdapter"),
    "BatchCostSummary": ("product_value_system.evaluation.batch_runner", "BatchCostSummary"),
    "BatchEvalReport": ("product_value_system.evaluation.batch_runner", "BatchEvalReport"),
    "BatchEvalRunner": ("product_value_system.evaluation.batch_runner", "BatchEvalRunner"),
    "BatchJob": ("product_value_system.evaluation.batch_adapters", "BatchJob"),
    "BatchPollTimeoutError": (
        "product_value_system.evaluation.batch_poller",
        "BatchPollTimeoutError",
    ),
    "BatchPoller": ("product_value_system.evaluation.batch_poller", "BatchPoller"),
    "BatchResult": ("product_value_system.evaluation.batch_adapters", "BatchResult"),
    "BehavioralComparison": (
        "product_value_system.evaluation.behavioral_metrics",
        "BehavioralComparison",
    ),
    "BehavioralEvaluator": (
        "product_value_system.evaluation.behavioral_evaluator",
        "BehavioralEvaluator",
    ),
    "BehavioralProfile": (
        "product_value_system.evaluation.behavioral_metrics",
        "BehavioralProfile",
    ),
    "BehavioralRegression": (
        "product_value_system.evaluation.behavioral_metrics",
        "BehavioralRegression",
    ),
    "BehavioralRegressionDetector": (
        "product_value_system.evaluation.behavioral_regression_detector",
        "BehavioralRegressionDetector",
    ),
    "ClarityJudge": ("product_value_system.evaluation.ai_judges", "ClarityJudge"),
    "CoherenceJudge": ("product_value_system.evaluation.judges", "CoherenceJudge"),
    "CompletenessJudge": ("product_value_system.evaluation.ai_judges", "CompletenessJudge"),
    "ConsistencyMetrics": (
        "product_value_system.evaluation.behavioral_metrics",
        "ConsistencyMetrics",
    ),
    "DEFAULT_JUDGE_TEMPLATE": (
        "product_value_system.evaluation.eval_runner",
        "DEFAULT_JUDGE_TEMPLATE",
    ),
    "DecisionConsistencyChecker": (
        "product_value_system.evaluation.decision_consistency_checker",
        "DecisionConsistencyChecker",
    ),
    "EfficiencyJudge": ("product_value_system.evaluation.judges", "EfficiencyJudge"),
    "ErrorRecoveryEvaluator": (
        "product_value_system.evaluation.error_recovery_evaluator",
        "ErrorRecoveryEvaluator",
    ),
    "ErrorRecoveryJudge": ("product_value_system.evaluation.judges", "ErrorRecoveryJudge"),
    "ErrorRecoveryMetrics": (
        "product_value_system.evaluation.behavioral_metrics",
        "ErrorRecoveryMetrics",
    ),
    "EvalRunSummary": ("product_value_system.evaluation.eval_runner", "EvalRunSummary"),
    "EvalRunner": ("product_value_system.evaluation.eval_runner", "EvalRunner"),
    "EvaluationPipeline": ("product_value_system.evaluation.pipeline", "EvaluationPipeline"),
    "EvaluationResult": ("product_value_system.evaluation.pipeline", "EvaluationResult"),
    "GeminiBatchAdapter": (
        "product_value_system.evaluation.batch_adapters",
        "GeminiBatchAdapter",
    ),
    "GoldenDataset": (
        "product_value_system.evaluation.golden_dataset_loader",
        "GoldenDataset",
    ),
    "GoldenDatasetLoader": (
        "product_value_system.evaluation.golden_dataset_loader",
        "GoldenDatasetLoader",
    ),
    "GoldenSample": ("product_value_system.evaluation.golden_dataset_loader", "GoldenSample"),
    "Judge": ("product_value_system.evaluation.judge", "Judge"),
    "JudgeResult": ("product_value_system.evaluation.judge", "JudgeResult"),
    "LegacyGoldenDatasetLoader": (
        "product_value_system.evaluation.golden_dataset",
        "GoldenDatasetLoader",
    ),
    "LegacyGoldenSample": ("product_value_system.evaluation.golden_dataset", "GoldenSample"),
    "MODEL_REALTIME_PRICING": (
        "product_value_system.evaluation.batch_runner",
        "MODEL_REALTIME_PRICING",
    ),
    "OpenAIBatchAdapter": (
        "product_value_system.evaluation.batch_adapters",
        "OpenAIBatchAdapter",
    ),
    "OptimizationRecommendation": (
        "product_value_system.evaluation.behavioral_metrics",
        "OptimizationRecommendation",
    ),
    "PROVIDER_BATCH_DISCOUNT": (
        "product_value_system.evaluation.batch_runner",
        "PROVIDER_BATCH_DISCOUNT",
    ),
    "PythonSyntaxJudge": (
        "product_value_system.evaluation.deterministic_judges",
        "PythonSyntaxJudge",
    ),
    "ReActTrajectoryStep": ("product_value_system.evaluation.trajectory", "TrajectoryStep"),
    "ReasoningPatternDetector": (
        "product_value_system.evaluation.reasoning_pattern_detector",
        "ReasoningPatternDetector",
    ),
    "ReasoningPatternMetrics": (
        "product_value_system.evaluation.behavioral_metrics",
        "ReasoningPatternMetrics",
    ),
    "ReasoningQualityJudge": (
        "product_value_system.evaluation.judges",
        "ReasoningQualityJudge",
    ),
    "RegressionEvalResult": (
        "product_value_system.evaluation.regression_eval",
        "RegressionEvalResult",
    ),
    "RegressionEvaluator": (
        "product_value_system.evaluation.regression_eval",
        "RegressionEvaluator",
    ),
    "RubricComplianceJudge": (
        "product_value_system.evaluation.regression_eval",
        "RubricComplianceJudge",
    ),
    "RubricTrajectoryEvaluator": (
        "product_value_system.evaluation.trajectory_evaluator",
        "TrajectoryEvaluator",
    ),
    "SampleEvalResult": ("product_value_system.evaluation.regression_eval", "SampleEvalResult"),
    "SchemaValidationJudge": (
        "product_value_system.evaluation.deterministic_judges",
        "SchemaValidationJudge",
    ),
    "TERMINAL_STATUSES": ("product_value_system.evaluation.batch_poller", "TERMINAL_STATUSES"),
    "TestCoverageJudge": (
        "product_value_system.evaluation.deterministic_judges",
        "TestCoverageJudge",
    ),
    "ToolUsageAnalyzer": (
        "product_value_system.evaluation.tool_usage_analyzer",
        "ToolUsageAnalyzer",
    ),
    "ToolUsageMetrics": (
        "product_value_system.evaluation.behavioral_metrics",
        "ToolUsageMetrics",
    ),
    "Trajectory": ("product_value_system.evaluation.trajectory", "Trajectory"),
    "TrajectoryBaseJudge": ("product_value_system.evaluation.judges", "BaseJudge"),
    "TrajectoryCapture": (
        "product_value_system.evaluation.trajectory_capture",
        "TrajectoryCapture",
    ),
    "TrajectoryEfficiencyJudge": (
        "product_value_system.evaluation.trajectory_judges",
        "TrajectoryEfficiencyJudge",
    ),
    "TrajectoryEvalResult": (
        "product_value_system.evaluation.trajectory_eval",
        "TrajectoryEvalResult",
    ),
    "TrajectoryEvaluation": (
        "product_value_system.evaluation.trajectory_evaluator",
        "TrajectoryEvaluation",
    ),
    "TrajectoryEvaluator": (
        "product_value_system.evaluation.trajectory_eval",
        "TrajectoryEvaluator",
    ),
    "TrajectoryJudgeResult": ("product_value_system.evaluation.judges", "JudgeResult"),
    "TrajectoryReasoningJudge": (
        "product_value_system.evaluation.trajectory_judges",
        "TrajectoryReasoningJudge",
    ),
    "TrajectorySafetyJudge": (
        "product_value_system.evaluation.trajectory_judges",
        "TrajectorySafetyJudge",
    ),
    "TrajectoryStep": ("product_value_system.evaluation.trajectory_capture", "TrajectoryStep"),
    "TrajectoryToolUseJudge": (
        "product_value_system.evaluation.trajectory_judges",
        "TrajectoryToolUseJudge",
    ),
    "compute_agreement_metrics": (
        "product_value_system.evaluation.trajectory_evaluator",
        "compute_agreement_metrics",
    ),
    "detect_anti_patterns": (
        "product_value_system.evaluation.trajectory_evaluator",
        "detect_anti_patterns",
    ),
    "estimate_batch_savings": (
        "product_value_system.evaluation.batch_runner",
        "estimate_batch_savings",
    ),
    "is_behavioral_evaluation_enabled": (
        "product_value_system.evaluation.behavioral_evaluator",
        "is_behavioral_evaluation_enabled",
    ),
    "load_golden_trajectories": (
        "product_value_system.evaluation.trajectory_capture",
        "load_golden_trajectories",
    ),
    "load_golden_trajectory": (
        "product_value_system.evaluation.trajectory_capture",
        "load_golden_trajectory",
    ),
    "load_trajectories_from_jsonl": (
        "product_value_system.evaluation.behavioral_evaluator",
        "load_trajectories_from_jsonl",
    ),
}

__all__ = [
    "AgentTrajectory",
    "AnthropicBatchAdapter",
    "AntiPatternConfig",
    "AzureOpenAIBatchAdapter",
    "BEHAVIORAL_EVAL_ENV_VAR",
    "BatchAdapter",
    "BatchCostSummary",
    "BatchEvalReport",
    "BatchEvalRunner",
    "BatchJob",
    "BatchPollTimeoutError",
    "BatchPoller",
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
    "DEFAULT_JUDGE_TEMPLATE",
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
    "MODEL_REALTIME_PRICING",
    "OpenAIBatchAdapter",
    "OptimizationRecommendation",
    "PROVIDER_BATCH_DISCOUNT",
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
    "TERMINAL_STATUSES",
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


def __getattr__(name: str) -> Any:
    """Lazily resolve evaluation exports without importing optional ``scipy``/``sklearn``."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
