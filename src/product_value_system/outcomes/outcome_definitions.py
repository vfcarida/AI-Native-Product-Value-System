"""
Outcome Definition Framework for AI-Native Product Value System (W7-03 / CAP-003).

Maps every core AI recommendation use case to measurable post-launch product,
business, and quality outcomes, including polarity, baseline/target benchmarks,
measurement windows (30/60/90 days), and default causal attribution methods.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class OutcomeType(Enum):
    """Canonical taxonomy of measurable post-launch outcomes."""

    # Product outcomes
    PRODUCT_LAUNCH = "product_launch"
    FEATURE_ADOPTION = "feature_adoption"
    USER_RETENTION = "user_retention"

    # Business outcomes
    REVENUE_IMPACT = "revenue_impact"
    COST_REDUCTION = "cost_reduction"
    TIME_TO_MARKET = "time_to_market"

    # Quality outcomes
    QUALITY_IMPROVEMENT = "quality_improvement"
    TECHNICAL_DEBT_REDUCTION = "technical_debt_reduction"
    TESTING_COVERAGE = "testing_coverage"


class OutcomeDirection(Enum):
    """Indicates whether higher or lower metric values represent improvement."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


@dataclass(frozen=True)
class OutcomeDefinition:
    """Declarative specification of a measurable business/product outcome."""

    use_case: str
    outcome_type: OutcomeType
    metric_name: str
    measurement_method: str
    baseline_value: float | None
    target_value: float | None
    measurement_window_days: int
    attribution_method: str
    description: str
    data_source: str
    success_criteria: str
    direction: OutcomeDirection = OutcomeDirection.HIGHER_IS_BETTER
    unit_value_usd: float = 0.0
    checkpoint_days: tuple[int, ...] = (30, 60, 90)

    def __post_init__(self) -> None:
        if not self.use_case.strip():
            raise ValueError("use_case must not be empty")
        if not self.metric_name.strip():
            raise ValueError("metric_name must not be empty")
        if self.measurement_window_days <= 0:
            raise ValueError("measurement_window_days must be positive")
        valid_methods = {
            "auto",
            "propensity_score_matching",
            "difference_in_differences",
            "regression_discontinuity",
            "interrupted_time_series",
            "psm",
            "did",
            "rdd",
            "its",
        }
        if self.attribution_method not in valid_methods:
            raise ValueError(
                f"Unsupported attribution_method={self.attribution_method!r}; "
                f"expected one of {sorted(valid_methods)}"
            )
        if not self.checkpoint_days or any(d <= 0 for d in self.checkpoint_days):
            raise ValueError("checkpoint_days must contain positive integers")

    @property
    def is_lower_better(self) -> bool:
        """Return True when a decrease in the metric is an improvement."""
        return self.direction is OutcomeDirection.LOWER_IS_BETTER

    def is_improvement(self, treatment_effect: float) -> bool:
        """Return True when ``treatment_effect`` moves the metric toward target."""
        if self.is_lower_better:
            return treatment_effect < 0.0
        return treatment_effect > 0.0

    def target_achieved(self, actual_value: float) -> bool:
        """Evaluate whether ``actual_value`` satisfies the configured target."""
        if self.target_value is None:
            return False
        if self.is_lower_better:
            return actual_value <= self.target_value
        return actual_value >= self.target_value

    def relative_improvement_pct(self, actual_value: float) -> float:
        """Compute signed percentage improvement relative to ``baseline_value``."""
        if self.baseline_value is None or self.baseline_value == 0.0:
            return 0.0
        delta = actual_value - self.baseline_value
        if self.is_lower_better:
            delta = -delta
        return (delta / abs(self.baseline_value)) * 100.0

    def estimate_business_value_usd(self, treatment_effect: float, sample_size: int = 1) -> float:
        """Translate a positive causal treatment effect into attributed USD value."""
        if self.unit_value_usd <= 0.0 or sample_size <= 0:
            return 0.0
        signed_lift = -treatment_effect if self.is_lower_better else treatment_effect
        if signed_lift <= 0.0:
            return 0.0
        return float(signed_lift * self.unit_value_usd * sample_size)


# Canonical Outcome Definitions covering all 8 AI Product Value System use cases
OUTCOME_DEFINITIONS: dict[str, OutcomeDefinition] = {
    "value_chain_strategy": OutcomeDefinition(
        use_case="value_chain_strategy",
        outcome_type=OutcomeType.PRODUCT_LAUNCH,
        metric_name="product_launch_success_rate",
        measurement_method="binary_launch_success",
        baseline_value=0.65,
        target_value=0.75,
        measurement_window_days=90,
        attribution_method="propensity_score_matching",
        description="% of products that launch successfully within 90 days",
        data_source="product_management_system",
        success_criteria="Product shipped to production with >70% feature completeness",
        direction=OutcomeDirection.HIGHER_IS_BETTER,
        unit_value_usd=85_000.0,
        checkpoint_days=(30, 60, 90),
    ),
    "market_positioning": OutcomeDefinition(
        use_case="market_positioning",
        outcome_type=OutcomeType.FEATURE_ADOPTION,
        metric_name="feature_adoption_rate_7d",
        measurement_method="user_adoption_percentage",
        baseline_value=0.20,
        target_value=0.30,
        measurement_window_days=30,
        attribution_method="difference_in_differences",
        description="% of users who adopt feature within 7 days of launch",
        data_source="product_analytics",
        success_criteria=">30% adoption rate within 7 days",
        direction=OutcomeDirection.HIGHER_IS_BETTER,
        unit_value_usd=45_000.0,
        checkpoint_days=(7, 30, 60, 90),
    ),
    "technical_implementation": OutcomeDefinition(
        use_case="technical_implementation",
        outcome_type=OutcomeType.TIME_TO_MARKET,
        metric_name="implementation_velocity",
        measurement_method="story_points_per_sprint",
        baseline_value=35.0,
        target_value=45.0,
        measurement_window_days=60,
        attribution_method="regression_discontinuity",
        description="Story points delivered per sprint",
        data_source="jira_api",
        success_criteria=">25% increase in velocity",
        direction=OutcomeDirection.HIGHER_IS_BETTER,
        unit_value_usd=1_800.0,
        checkpoint_days=(30, 60, 90),
    ),
    "testing_strategy": OutcomeDefinition(
        use_case="testing_strategy",
        outcome_type=OutcomeType.QUALITY_IMPROVEMENT,
        metric_name="production_defect_rate",
        measurement_method="defects_per_1k_loc",
        baseline_value=2.5,
        target_value=1.5,
        measurement_window_days=90,
        attribution_method="interrupted_time_series",
        description="Production defects per 1,000 lines of code",
        data_source="bug_tracking_system",
        success_criteria="<1.5 defects per 1k LOC",
        direction=OutcomeDirection.LOWER_IS_BETTER,
        unit_value_usd=12_000.0,
        checkpoint_days=(30, 60, 90),
    ),
    "user_onboarding_optimization": OutcomeDefinition(
        use_case="user_onboarding_optimization",
        outcome_type=OutcomeType.USER_RETENTION,
        metric_name="day_30_user_retention_rate",
        measurement_method="cohort_retention_percentage",
        baseline_value=0.38,
        target_value=0.48,
        measurement_window_days=30,
        attribution_method="difference_in_differences",
        description="% of newly onboarded users active at day 30",
        data_source="mixpanel_analytics",
        success_criteria=">=48% 30-day cohort retention",
        direction=OutcomeDirection.HIGHER_IS_BETTER,
        unit_value_usd=60_000.0,
        checkpoint_days=(30, 60, 90),
    ),
    "pricing_packaging_strategy": OutcomeDefinition(
        use_case="pricing_packaging_strategy",
        outcome_type=OutcomeType.REVENUE_IMPACT,
        metric_name="net_revenue_expansion_pct",
        measurement_method="arr_expansion_rate",
        baseline_value=0.08,
        target_value=0.14,
        measurement_window_days=90,
        attribution_method="propensity_score_matching",
        description="Net ARR expansion rate across cohorts adopting AI pricing recommendations",
        data_source="billing_warehouse",
        success_criteria=">=14% net ARR expansion within 90 days",
        direction=OutcomeDirection.HIGHER_IS_BETTER,
        unit_value_usd=140_000.0,
        checkpoint_days=(30, 60, 90),
    ),
    "cloud_finops_architecture": OutcomeDefinition(
        use_case="cloud_finops_architecture",
        outcome_type=OutcomeType.COST_REDUCTION,
        metric_name="infra_cost_per_1k_requests_usd",
        measurement_method="unit_compute_cost_usd",
        baseline_value=0.42,
        target_value=0.28,
        measurement_window_days=60,
        attribution_method="interrupted_time_series",
        description="Cloud + LLM serving cost per 1,000 production requests (USD)",
        data_source="finops_telemetry",
        success_criteria="<= $0.28 per 1k requests (33% reduction)",
        direction=OutcomeDirection.LOWER_IS_BETTER,
        unit_value_usd=95_000.0,
        checkpoint_days=(30, 60, 90),
    ),
    "legacy_modernization_plan": OutcomeDefinition(
        use_case="legacy_modernization_plan",
        outcome_type=OutcomeType.TECHNICAL_DEBT_REDUCTION,
        metric_name="change_failure_rate",
        measurement_method="failed_deployments_ratio",
        baseline_value=0.18,
        target_value=0.09,
        measurement_window_days=90,
        attribution_method="regression_discontinuity",
        description="Share of production deployments requiring rollback or hotfix",
        data_source="jira_api",
        success_criteria="<=9% change failure rate (50% reduction)",
        direction=OutcomeDirection.LOWER_IS_BETTER,
        unit_value_usd=70_000.0,
        checkpoint_days=(30, 60, 90),
    ),
}


class OutcomeTaxonomy:
    """Registry for looking up, validating, and extending outcome definitions."""

    def __init__(
        self,
        definitions: dict[str, OutcomeDefinition] | None = None,
    ) -> None:
        self._definitions: dict[str, OutcomeDefinition] = dict(
            definitions if definitions is not None else OUTCOME_DEFINITIONS
        )

    def get(self, use_case: str) -> OutcomeDefinition:
        """Fetch an outcome definition by AI use case identifier."""
        if use_case not in self._definitions:
            raise KeyError(
                f"Unknown AI use case {use_case!r}. Available: {sorted(self._definitions)}"
            )
        return self._definitions[use_case]

    def register(self, definition: OutcomeDefinition) -> None:
        """Register or replace an outcome definition."""
        self._definitions[definition.use_case] = definition

    def list_use_cases(self) -> list[str]:
        """Return sorted list of all registered AI use cases."""
        return sorted(self._definitions.keys())

    def by_outcome_type(self, outcome_type: OutcomeType) -> list[OutcomeDefinition]:
        """Filter registered definitions by ``OutcomeType``."""
        return [d for d in self._definitions.values() if d.outcome_type is outcome_type]

    def __len__(self) -> int:
        return len(self._definitions)


def get_outcome_definition(use_case: str) -> OutcomeDefinition:
    """Convenience accessor for the default ``OUTCOME_DEFINITIONS`` registry."""
    return OutcomeTaxonomy().get(use_case)


__all__ = [
    "OUTCOME_DEFINITIONS",
    "OutcomeDefinition",
    "OutcomeDirection",
    "OutcomeTaxonomy",
    "OutcomeType",
    "get_outcome_definition",
]
