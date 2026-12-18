"""
Developer Experience (DevX) metrics package (EVO-032):
SPACE framework, DORA cycle time tracking, AI assist effectiveness,
and voluntary anonymized developer satisfaction surveys.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.metrics.complexity_tracker import (
        CodebaseComplexitySummary,
        ComplexityTracker,
        FunctionComplexity,
        ModuleComplexity,
        grade_for_complexity,
    )
    from product_value_system.metrics.cycle_time_tracker import (
        CycleTimeTracker,
        DORAMetrics,
        StageTiming,
    )
    from product_value_system.metrics.devx_tracker import (
        AIUsageEvent,
        DevXTracker,
        TaskEvent,
        anonymize_developer,
        devx_ai_usage,
        devx_cycle_time_seconds,
        devx_deployments_total,
        devx_pr_review_turnaround_seconds,
        devx_satisfaction_score,
        devx_space_score,
        devx_tasks_completed,
        devx_tasks_started,
        load_devx_config,
    )
    from product_value_system.metrics.maintainability import (
        HalsteadSummary,
        MaintainabilityAnalyzer,
        MaintainabilityReport,
        maintainability_grade,
    )
    from product_value_system.metrics.reports import (
        ComplexityDashboardBuilder,
        render_complexity_html,
        render_mutation_html,
    )
    from product_value_system.metrics.satisfaction_survey import (
        DEFAULT_SURVEY_QUESTIONS,
        AggregatedSurveyReport,
        SatisfactionSurvey,
        SurveyQuestion,
        SurveyResponse,
        anonymize_respondent,
    )
    from product_value_system.metrics.space_calculator import (
        HttpPrometheusQueryClient,
        LocalDevXQueryAdapter,
        PrometheusQueryClient,
        SPACECalculator,
        SPACEScores,
    )
    from product_value_system.metrics.technical_debt import (
        DebtItem,
        TechnicalDebtCalculator,
        TechnicalDebtReport,
        sqale_rating,
    )
    from product_value_system.metrics.trends import (
        TrendComparison,
        TrendSnapshot,
        TrendTracker,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AIUsageEvent": ("product_value_system.metrics.devx_tracker", "AIUsageEvent"),
    "AggregatedSurveyReport": (
        "product_value_system.metrics.satisfaction_survey",
        "AggregatedSurveyReport",
    ),
    "CodebaseComplexitySummary": (
        "product_value_system.metrics.complexity_tracker",
        "CodebaseComplexitySummary",
    ),
    "ComplexityDashboardBuilder": (
        "product_value_system.metrics.reports",
        "ComplexityDashboardBuilder",
    ),
    "ComplexityTracker": ("product_value_system.metrics.complexity_tracker", "ComplexityTracker"),
    "CycleTimeTracker": ("product_value_system.metrics.cycle_time_tracker", "CycleTimeTracker"),
    "DEFAULT_SURVEY_QUESTIONS": (
        "product_value_system.metrics.satisfaction_survey",
        "DEFAULT_SURVEY_QUESTIONS",
    ),
    "DORAMetrics": ("product_value_system.metrics.cycle_time_tracker", "DORAMetrics"),
    "DebtItem": ("product_value_system.metrics.technical_debt", "DebtItem"),
    "DevXTracker": ("product_value_system.metrics.devx_tracker", "DevXTracker"),
    "FunctionComplexity": (
        "product_value_system.metrics.complexity_tracker",
        "FunctionComplexity",
    ),
    "HalsteadSummary": ("product_value_system.metrics.maintainability", "HalsteadSummary"),
    "HttpPrometheusQueryClient": (
        "product_value_system.metrics.space_calculator",
        "HttpPrometheusQueryClient",
    ),
    "LocalDevXQueryAdapter": (
        "product_value_system.metrics.space_calculator",
        "LocalDevXQueryAdapter",
    ),
    "MaintainabilityAnalyzer": (
        "product_value_system.metrics.maintainability",
        "MaintainabilityAnalyzer",
    ),
    "MaintainabilityReport": (
        "product_value_system.metrics.maintainability",
        "MaintainabilityReport",
    ),
    "ModuleComplexity": ("product_value_system.metrics.complexity_tracker", "ModuleComplexity"),
    "PrometheusQueryClient": (
        "product_value_system.metrics.space_calculator",
        "PrometheusQueryClient",
    ),
    "SPACECalculator": ("product_value_system.metrics.space_calculator", "SPACECalculator"),
    "SPACEScores": ("product_value_system.metrics.space_calculator", "SPACEScores"),
    "SatisfactionSurvey": (
        "product_value_system.metrics.satisfaction_survey",
        "SatisfactionSurvey",
    ),
    "StageTiming": ("product_value_system.metrics.cycle_time_tracker", "StageTiming"),
    "SurveyQuestion": ("product_value_system.metrics.satisfaction_survey", "SurveyQuestion"),
    "SurveyResponse": ("product_value_system.metrics.satisfaction_survey", "SurveyResponse"),
    "TaskEvent": ("product_value_system.metrics.devx_tracker", "TaskEvent"),
    "TechnicalDebtCalculator": (
        "product_value_system.metrics.technical_debt",
        "TechnicalDebtCalculator",
    ),
    "TechnicalDebtReport": ("product_value_system.metrics.technical_debt", "TechnicalDebtReport"),
    "TrendComparison": ("product_value_system.metrics.trends", "TrendComparison"),
    "TrendSnapshot": ("product_value_system.metrics.trends", "TrendSnapshot"),
    "TrendTracker": ("product_value_system.metrics.trends", "TrendTracker"),
    "anonymize_developer": ("product_value_system.metrics.devx_tracker", "anonymize_developer"),
    "anonymize_respondent": (
        "product_value_system.metrics.satisfaction_survey",
        "anonymize_respondent",
    ),
    "devx_ai_usage": ("product_value_system.metrics.devx_tracker", "devx_ai_usage"),
    "devx_cycle_time_seconds": (
        "product_value_system.metrics.devx_tracker",
        "devx_cycle_time_seconds",
    ),
    "devx_deployments_total": (
        "product_value_system.metrics.devx_tracker",
        "devx_deployments_total",
    ),
    "devx_pr_review_turnaround_seconds": (
        "product_value_system.metrics.devx_tracker",
        "devx_pr_review_turnaround_seconds",
    ),
    "devx_satisfaction_score": (
        "product_value_system.metrics.devx_tracker",
        "devx_satisfaction_score",
    ),
    "devx_space_score": ("product_value_system.metrics.devx_tracker", "devx_space_score"),
    "devx_tasks_completed": ("product_value_system.metrics.devx_tracker", "devx_tasks_completed"),
    "devx_tasks_started": ("product_value_system.metrics.devx_tracker", "devx_tasks_started"),
    "grade_for_complexity": (
        "product_value_system.metrics.complexity_tracker",
        "grade_for_complexity",
    ),
    "load_devx_config": ("product_value_system.metrics.devx_tracker", "load_devx_config"),
    "maintainability_grade": (
        "product_value_system.metrics.maintainability",
        "maintainability_grade",
    ),
    "render_complexity_html": ("product_value_system.metrics.reports", "render_complexity_html"),
    "render_mutation_html": ("product_value_system.metrics.reports", "render_mutation_html"),
    "sqale_rating": ("product_value_system.metrics.technical_debt", "sqale_rating"),
}

__all__ = [
    "AIUsageEvent",
    "AggregatedSurveyReport",
    "CodebaseComplexitySummary",
    "ComplexityDashboardBuilder",
    "ComplexityTracker",
    "CycleTimeTracker",
    "DEFAULT_SURVEY_QUESTIONS",
    "DORAMetrics",
    "DebtItem",
    "DevXTracker",
    "FunctionComplexity",
    "HalsteadSummary",
    "HttpPrometheusQueryClient",
    "LocalDevXQueryAdapter",
    "MaintainabilityAnalyzer",
    "MaintainabilityReport",
    "ModuleComplexity",
    "PrometheusQueryClient",
    "SPACECalculator",
    "SPACEScores",
    "SatisfactionSurvey",
    "StageTiming",
    "SurveyQuestion",
    "SurveyResponse",
    "TaskEvent",
    "TechnicalDebtCalculator",
    "TechnicalDebtReport",
    "TrendComparison",
    "TrendSnapshot",
    "TrendTracker",
    "anonymize_developer",
    "anonymize_respondent",
    "devx_ai_usage",
    "devx_cycle_time_seconds",
    "devx_deployments_total",
    "devx_pr_review_turnaround_seconds",
    "devx_satisfaction_score",
    "devx_space_score",
    "devx_tasks_completed",
    "devx_tasks_started",
    "grade_for_complexity",
    "load_devx_config",
    "maintainability_grade",
    "render_complexity_html",
    "render_mutation_html",
    "sqale_rating",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve metrics exports without importing optional ``radon``/``matplotlib``."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
