"""
Experiment Design Tooling, Power Analysis, Stratified Sampling, Statistical Tests,
Multi-Armed Bandits & MLflow Tracking (EVO-016 & W6-02).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.experiment.ab_test import ABTest
    from product_value_system.experiment.bandit_allocator import (
        ArmState,
        BanditAllocator,
        BanditState,
    )
    from product_value_system.experiment.design_framework import (
        DesignValidation,
        ExperimentDesignFramework,
    )
    from product_value_system.experiment.design_framework import (
        ExperimentDesign as FrameworkExperimentDesign,
    )
    from product_value_system.experiment.mlflow_tracker import (
        MLFLOW_AVAILABLE,
        MLflowExperimentTracker,
    )
    from product_value_system.experiment.models import (
        ExperimentDesign,
        ExperimentHypothesis,
        ExperimentResult,
        ExperimentStatus,
        GuardrailMetric,
        StatisticalTestType,
        Variant,
    )
    from product_value_system.experiment.power_analysis import (
        PowerAnalysis,
        PowerAnalysisResult,
        PowerAnalyzer,
        cohen_h,
        interpret_effect_size,
    )
    from product_value_system.experiment.statistical_tests import (
        BayesianTestResult,
        StatisticalTests,
        TestResult,
    )
    from product_value_system.experiment.stratified_sampler import (
        SamplingPlan,
        StratifiedSampler,
        StratumDefinition,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "ABTest": ("product_value_system.experiment.ab_test", "ABTest"),
    "ArmState": ("product_value_system.experiment.bandit_allocator", "ArmState"),
    "BanditAllocator": ("product_value_system.experiment.bandit_allocator", "BanditAllocator"),
    "BanditState": ("product_value_system.experiment.bandit_allocator", "BanditState"),
    "BayesianTestResult": (
        "product_value_system.experiment.statistical_tests",
        "BayesianTestResult",
    ),
    "DesignValidation": ("product_value_system.experiment.design_framework", "DesignValidation"),
    "ExperimentDesign": ("product_value_system.experiment.models", "ExperimentDesign"),
    "ExperimentDesignFramework": (
        "product_value_system.experiment.design_framework",
        "ExperimentDesignFramework",
    ),
    "ExperimentHypothesis": ("product_value_system.experiment.models", "ExperimentHypothesis"),
    "ExperimentResult": ("product_value_system.experiment.models", "ExperimentResult"),
    "ExperimentStatus": ("product_value_system.experiment.models", "ExperimentStatus"),
    "FrameworkExperimentDesign": (
        "product_value_system.experiment.design_framework",
        "ExperimentDesign",
    ),
    "GuardrailMetric": ("product_value_system.experiment.models", "GuardrailMetric"),
    "MLFLOW_AVAILABLE": ("product_value_system.experiment.mlflow_tracker", "MLFLOW_AVAILABLE"),
    "MLflowExperimentTracker": (
        "product_value_system.experiment.mlflow_tracker",
        "MLflowExperimentTracker",
    ),
    "PowerAnalysis": ("product_value_system.experiment.power_analysis", "PowerAnalysis"),
    "PowerAnalysisResult": (
        "product_value_system.experiment.power_analysis",
        "PowerAnalysisResult",
    ),
    "PowerAnalyzer": ("product_value_system.experiment.power_analysis", "PowerAnalyzer"),
    "SamplingPlan": ("product_value_system.experiment.stratified_sampler", "SamplingPlan"),
    "StatisticalTestType": ("product_value_system.experiment.models", "StatisticalTestType"),
    "StatisticalTests": ("product_value_system.experiment.statistical_tests", "StatisticalTests"),
    "StratifiedSampler": (
        "product_value_system.experiment.stratified_sampler",
        "StratifiedSampler",
    ),
    "StratumDefinition": (
        "product_value_system.experiment.stratified_sampler",
        "StratumDefinition",
    ),
    "TestResult": ("product_value_system.experiment.statistical_tests", "TestResult"),
    "Variant": ("product_value_system.experiment.models", "Variant"),
    "cohen_h": ("product_value_system.experiment.power_analysis", "cohen_h"),
    "interpret_effect_size": (
        "product_value_system.experiment.power_analysis",
        "interpret_effect_size",
    ),
}

__all__ = [
    "ABTest",
    "ArmState",
    "BanditAllocator",
    "BanditState",
    "BayesianTestResult",
    "DesignValidation",
    "ExperimentDesign",
    "ExperimentDesignFramework",
    "ExperimentHypothesis",
    "ExperimentResult",
    "ExperimentStatus",
    "FrameworkExperimentDesign",
    "GuardrailMetric",
    "MLFLOW_AVAILABLE",
    "MLflowExperimentTracker",
    "PowerAnalysis",
    "PowerAnalysisResult",
    "PowerAnalyzer",
    "SamplingPlan",
    "StatisticalTestType",
    "StatisticalTests",
    "StratifiedSampler",
    "StratumDefinition",
    "TestResult",
    "Variant",
    "cohen_h",
    "interpret_effect_size",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve experiment exports without importing optional ``pandas``/``scipy``."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
