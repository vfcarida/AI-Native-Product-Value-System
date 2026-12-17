"""Experiment design orchestrator, validation rules, and serialization (W6-02)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import pandas as pd
import yaml

from product_value_system.experiment.bandit_allocator import (
    BanditAlgorithmKind,
    BanditAllocator,
)
from product_value_system.experiment.power_analysis import (
    PowerAnalysis,
    PowerAnalysisResult,
    TestKind,
)
from product_value_system.experiment.stratified_sampler import (
    AllocationKind,
    SamplingPlan,
    StratifiedSampler,
    StratumDefinition,
)

AllocationStrategyKind = Literal["fixed", "thompson_sampling", "ucb1", "epsilon_greedy"]

_DEFAULT_GUARDRAILS = ("error_rate", "p95_latency_ms")
_RATE_METRIC_HINTS = ("rate", "conversion", "ctr", "retention", "click", "signup", "churn")


@dataclass
class ExperimentDesign:
    """Declarative W6-02 experiment design spec (power, sampling, allocation, guardrails)."""

    id: str
    hypothesis: str
    variants: list[str]
    allocation_strategy: AllocationStrategyKind
    allocation_proportions: dict[str, float]
    stratification: list[StratumDefinition] | None
    sample_size_per_group: int
    duration_days: int
    metrics: list[str]
    guardrail_metrics: list[str]
    alpha: float = 0.05
    power: float = 0.80
    effect_size: float = 0.20
    test_type: TestKind = "t_test"
    baseline_rate: float | None = None
    allocation_justification: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ExperimentDesign`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "id": self.id,
            "hypothesis": self.hypothesis,
            "variants": list(self.variants),
            "allocation_strategy": self.allocation_strategy,
            "allocation_proportions": dict(self.allocation_proportions),
            "stratification": (
                [s.to_dict() for s in self.stratification]
                if self.stratification is not None
                else None
            ),
            "sample_size_per_group": self.sample_size_per_group,
            "duration_days": self.duration_days,
            "metrics": list(self.metrics),
            "guardrail_metrics": list(self.guardrail_metrics),
            "alpha": self.alpha,
            "power": self.power,
            "effect_size": self.effect_size,
            "test_type": self.test_type,
            "baseline_rate": self.baseline_rate,
            "allocation_justification": self.allocation_justification,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExperimentDesign:
        """Construct a ``ExperimentDesign`` instance from a serialized dictionary.

        Args:
            data: Input value for data.

        Returns:
            ExperimentDesign: Computed result of ``from_dict``.
        """
        raw_strata = data.get("stratification")
        strata = (
            [
                StratumDefinition(
                    name=str(s["name"]),
                    column=str(s["column"]),
                    values=s.get("values"),
                    bins=s.get("bins"),
                )
                for s in raw_strata
            ]
            if raw_strata is not None
            else None
        )
        return cls(
            id=str(data["id"]),
            hypothesis=str(data["hypothesis"]),
            variants=[str(v) for v in data["variants"]],
            allocation_strategy=data["allocation_strategy"],
            allocation_proportions={
                str(k): float(v) for k, v in data["allocation_proportions"].items()
            },
            stratification=strata,
            sample_size_per_group=int(data["sample_size_per_group"]),
            duration_days=int(data["duration_days"]),
            metrics=[str(m) for m in data["metrics"]],
            guardrail_metrics=[str(g) for g in (data.get("guardrail_metrics") or ())],
            alpha=float(data.get("alpha", 0.05)),
            power=float(data.get("power", 0.80)),
            effect_size=float(data.get("effect_size", 0.20)),
            test_type=data.get("test_type", "t_test"),
            baseline_rate=(
                float(data["baseline_rate"]) if data.get("baseline_rate") is not None else None
            ),
            allocation_justification=data.get("allocation_justification"),
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass
class DesignValidation:
    """Validation report flagging statistical or operational experiment design pitfalls."""

    is_valid: bool
    warnings: list[str]
    recommendations: list[str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``DesignValidation`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "is_valid": self.is_valid,
            "warnings": list(self.warnings),
            "recommendations": list(self.recommendations),
        }


def _infer_test_type(metrics: Sequence[str], explicit: TestKind | None) -> TestKind:
    if explicit is not None:
        return explicit
    if metrics:
        primary = metrics[0].lower()
        if any(hint in primary for hint in _RATE_METRIC_HINTS):
            return "z_test_proportions"
    return "t_test"


class ExperimentDesignFramework:
    """
    Orchestrates end-to-end experiment design: power analysis -> sample sizing ->
    design validation -> stratified sampling -> adaptive bandit allocation.
    """

    def __init__(
        self,
        *,
        power_analysis: PowerAnalysis | None = None,
        sampler: StratifiedSampler | None = None,
        min_duration_days: int = 7,
        min_power_warning: float = 0.70,
        require_guardrails: bool = True,
        default_alpha: float = 0.05,
        default_power: float = 0.80,
    ) -> None:
        self.power_analysis = power_analysis or PowerAnalysis()
        self.sampler = sampler or StratifiedSampler()
        self.min_duration_days = max(1, int(min_duration_days))
        self.min_power_warning = float(min_power_warning)
        self.require_guardrails = bool(require_guardrails)
        self.default_alpha = float(default_alpha)
        self.default_power = float(default_power)

    @classmethod
    def from_config(
        cls,
        config_path: Path | str = Path("config/experiment_config.yaml"),
    ) -> ExperimentDesignFramework:
        """Instantiate framework from ``config/experiment_config.yaml``."""
        raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
        exp_cfg = raw.get("experiment_design") or {}
        defaults = exp_cfg.get("defaults") or {}
        val = exp_cfg.get("validation") or {}
        return cls(
            min_duration_days=int(defaults.get("min_duration_days", 7)),
            min_power_warning=0.70 if val.get("warn_if_underpowered", True) else 0.0,
            require_guardrails=bool(val.get("require_guardrails", True)),
            default_alpha=float(defaults.get("alpha", 0.05)),
            default_power=float(defaults.get("power", 0.80)),
        )

    def design_experiment(
        self,
        hypothesis: str,
        variants: list[str],
        expected_effect_size: float,
        metrics: list[str],
        stratification: list[StratumDefinition] | None = None,
        allocation_strategy: AllocationStrategyKind = "fixed",
        alpha: float | None = None,
        power: float | None = None,
        duration_days: int = 14,
        *,
        guardrail_metrics: list[str] | None = None,
        test_type: TestKind | None = None,
        baseline_rate: float | None = None,
        experiment_id: str | None = None,
        allocation_proportions: dict[str, float] | None = None,
        allocation_justification: str | None = None,
    ) -> ExperimentDesign:
        """Run power analysis and assemble a complete :class:`ExperimentDesign`."""
        if not hypothesis or not hypothesis.strip():
            raise ValueError("hypothesis must be a non-empty string")
        if len(variants) < 2 or len(set(variants)) != len(variants):
            raise ValueError("variants must contain at least 2 unique variant names")
        if not metrics:
            raise ValueError("metrics must specify at least 1 primary metric")

        eff_alpha = self.default_alpha if alpha is None else float(alpha)
        eff_power = self.default_power if power is None else float(power)
        resolved_test = _infer_test_type(metrics, test_type)
        pa_result: PowerAnalysisResult = self.power_analysis.calculate_sample_size(
            effect_size=expected_effect_size,
            alpha=eff_alpha,
            power=eff_power,
            test_type=resolved_test,
            baseline_rate=baseline_rate,
        )

        if allocation_proportions is None:
            equal = round(1.0 / len(variants), 6)
            proportions = {v: equal for v in variants}
            # Fix rounding drift on the final arm so proportions sum strictly to 1.0
            proportions[variants[-1]] = round(
                1.0 - sum(proportions[v] for v in variants[:-1]),
                6,
            )
        else:
            proportions = {str(k): float(v) for k, v in allocation_proportions.items()}

        resolved_guardrails = (
            list(_DEFAULT_GUARDRAILS)
            if guardrail_metrics is None
            else [str(g) for g in guardrail_metrics]
        )

        return ExperimentDesign(
            id=experiment_id or f"exp-{uuid4().hex[:10]}",
            hypothesis=hypothesis.strip(),
            variants=list(variants),
            allocation_strategy=allocation_strategy,
            allocation_proportions=proportions,
            stratification=list(stratification) if stratification is not None else None,
            sample_size_per_group=pa_result.sample_size_per_group,
            duration_days=int(duration_days),
            metrics=list(metrics),
            guardrail_metrics=resolved_guardrails,
            alpha=eff_alpha,
            power=eff_power,
            effect_size=float(expected_effect_size),
            test_type=resolved_test,
            baseline_rate=baseline_rate,
            allocation_justification=allocation_justification,
            metadata={"power_interpretation": pa_result.interpretation},
        )

    def validate_design(self, design: ExperimentDesign) -> DesignValidation:
        """Check an experiment design for statistical, duration, allocation, and guardrail flaws."""
        warnings_list: list[str] = []
        recommendations: list[str] = []

        # 1. Underpowered check
        if design.power < self.min_power_warning:
            recommended = self.power_analysis.calculate_sample_size(
                effect_size=design.effect_size,
                alpha=design.alpha,
                power=0.80,
                test_type=design.test_type,
                baseline_rate=design.baseline_rate,
            ).sample_size_per_group
            warnings_list.append(
                f"Experiment is underpowered (power={design.power:.2f} < "
                f"{self.min_power_warning:.2f}): increase sample_size_per_group "
                f"to at least {recommended:,} or extend duration."
            )
            recommendations.append(
                f"Target >= 80% statistical power (~{recommended:,} samples/group)."
            )

        # 2. Allocation sanity & imbalance check
        if set(design.allocation_proportions.keys()) != set(design.variants):
            warnings_list.append("allocation_proportions keys do not match declared variants.")
        prop_sum = sum(design.allocation_proportions.values())
        if abs(prop_sum - 1.0) > 1e-3:
            warnings_list.append(f"allocation_proportions must sum to 1.0 (got {prop_sum:.4f}).")
        expected_equal = 1.0 / max(1, len(design.variants))
        max_dev = max(
            (abs(p - expected_equal) for p in design.allocation_proportions.values()),
            default=0.0,
        )
        if max_dev > 0.05 and not design.allocation_justification:
            warnings_list.append(
                "Imbalanced variant allocation detected without allocation_justification; "
                "unequal splits reduce statistical power."
            )
            recommendations.append(
                "Use balanced 50/50 (or uniform 1/K) splits unless traffic risk requires a ramp."
            )

        # 3. Duration check (day-of-week effects)
        if design.duration_days < self.min_duration_days:
            warnings_list.append(
                f"Short experiment duration ({design.duration_days} days < "
                f"{self.min_duration_days} days): risk of day-of-week bias and novelty effects."
            )
            recommendations.append(
                f"Run for at least {self.min_duration_days} full days "
                "(ideally 14 days / 2 full weeks)."
            )
        elif design.duration_days % 7 != 0:
            recommendations.append(
                "Consider running for full 7-day multiples to neutralize "
                "weekday/weekend seasonality."
            )

        # 4. Guardrail metrics check
        if self.require_guardrails and not design.guardrail_metrics:
            warnings_list.append(
                "No guardrail_metrics configured; negative side effects (latency, errors, churn) "
                "could go undetected."
            )
            recommendations.append(
                "Add guardrail metrics such as error_rate, p95_latency_ms, or SLO burn rate."
            )

        # 5. Stratification best-practice recommendation
        if not design.stratification:
            recommendations.append(
                "Consider stratifying by user segment or pre-experiment behavior "
                "to reduce variance."
            )

        # 6. Check whether achieved power at declared sample_size_per_group is adequate
        if design.sample_size_per_group >= 2:
            achieved = self.power_analysis.calculate_power(
                sample_size_per_group=design.sample_size_per_group,
                effect_size=design.effect_size,
                alpha=design.alpha,
                test_type=design.test_type,
                baseline_rate=design.baseline_rate,
            ).power
            if achieved < self.min_power_warning and design.power >= self.min_power_warning:
                warnings_list.append(
                    f"Declared sample_size_per_group ({design.sample_size_per_group:,}) achieves "
                    f"only {achieved * 100:.1f}% power for effect_size={design.effect_size}."
                )

        is_valid = len(warnings_list) == 0
        return DesignValidation(
            is_valid=is_valid,
            warnings=warnings_list,
            recommendations=recommendations,
        )

    def sample_population(
        self,
        design: ExperimentDesign,
        data: pd.DataFrame,
        *,
        allocation_strategy: AllocationKind = "proportional",
        seed: int = 42,
        holdout_proportion: float = 0.0,
        target_column: str | None = None,
    ) -> tuple[pd.DataFrame, pd.DataFrame, SamplingPlan]:
        """Execute stratified sampling for a two-arm design using its stratification config."""
        treat_prop = 0.5
        if len(design.variants) >= 2:
            non_ctrl = [v for v in design.variants if v != "control"]
            treat_prop = design.allocation_proportions.get(non_ctrl[0], 0.5) if non_ctrl else 0.5
        return self.sampler.sample(
            data=data,
            strata=design.stratification or [],
            allocation_strategy=allocation_strategy,
            treatment_proportion=treat_prop,
            seed=seed,
            holdout_proportion=holdout_proportion,
            target_column=target_column,
        )

    def build_allocator(
        self,
        design: ExperimentDesign,
        *,
        epsilon: float = 0.10,
        seed: int | None = None,
    ) -> BanditAllocator:
        """Create a :class:`BanditAllocator` configured for an adaptive experiment design."""
        algo: BanditAlgorithmKind = (
            "thompson_sampling"
            if design.allocation_strategy == "fixed"
            else design.allocation_strategy
        )
        return BanditAllocator(
            arm_ids=list(design.variants),
            algorithm=algo,
            epsilon=epsilon,
            seed=seed,
        )

    @staticmethod
    def load_monitoring_guardrails(
        slo_path: Path | str = Path("config/slo/slo_definitions.yaml"),
    ) -> list[str]:
        """Read production SLO names from W3-01 monitoring config as candidate guardrails."""
        path = Path(slo_path)
        if not path.is_file():
            return list(_DEFAULT_GUARDRAILS)
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        slos = raw.get("slos") or []
        names = [str(item["name"]) for item in slos if isinstance(item, dict) and "name" in item]
        return names or list(_DEFAULT_GUARDRAILS)

    @staticmethod
    def to_yaml(design: ExperimentDesign) -> str:
        """Serialize experiment design to YAML for Git review and version control."""
        return str(yaml.safe_dump(design.to_dict(), sort_keys=False, allow_unicode=False))

    @staticmethod
    def from_yaml(yaml_text: str) -> ExperimentDesign:
        """Deserialize an :class:`ExperimentDesign` from YAML text."""
        raw = yaml.safe_load(yaml_text)
        if not isinstance(raw, dict):
            raise ValueError("Expected YAML mapping for ExperimentDesign")
        return ExperimentDesign.from_dict(raw)

    @staticmethod
    def to_json(design: ExperimentDesign) -> str:
        """Serialize experiment design to formatted JSON."""
        return json.dumps(design.to_dict(), indent=2, sort_keys=True)


__all__ = [
    "AllocationStrategyKind",
    "DesignValidation",
    "ExperimentDesign",
    "ExperimentDesignFramework",
]
