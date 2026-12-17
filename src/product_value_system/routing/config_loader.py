"""Fail-fast Pydantic v2 YAML loader and hot-reload helper for W6-04 routing configs (FR-8)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from product_value_system.routing.types import (
    ComplexityTier,
    ModelMetadata,
    RoutingConfigError,
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FallbackConfigSchema(_StrictModel):
    """Validation schema for fallback config schema configuration and payloads."""
    enabled: bool = True
    max_retries: int = Field(default=2, ge=0, le=5)
    backoff_seconds: list[float] = Field(default_factory=lambda: [1.0, 2.0])


class CircuitBreakerConfigSchema(_StrictModel):
    """Validation schema for circuit breaker config schema configuration and payloads."""
    enabled: bool = True
    failure_rate_threshold: float = Field(default=0.5, gt=0.0, le=1.0)
    window_minutes: int = Field(default=60, ge=1, le=1440)
    min_sample_size: int = Field(default=10, ge=1)


class ABTestingConfigSchema(_StrictModel):
    """Validation schema for ab testing config schema configuration and payloads."""
    enabled: bool = False
    experiment_strategy: Literal["complexity", "cost_optimized", "bandit", "cascade", "pareto"] = (
        "bandit"
    )
    experiment_traffic_percent: float = Field(default=10.0, ge=0.0, le=100.0)


class ConstraintsConfigSchema(_StrictModel):
    """Validation schema for constraints config schema configuration and payloads."""
    default_min_quality: float = Field(default=0.80, ge=0.0, le=1.0)
    default_max_cost: float | None = Field(default=None, ge=0.0)
    default_max_latency: float | None = Field(default=None, gt=0.0)


class PerformanceConfigSchema(_StrictModel):
    """Validation schema for performance config schema configuration and payloads."""
    routing_timeout_ms: float = Field(default=20.0, gt=0.0)
    cache_routing_decisions: bool = False


class RoutingSettingsSchema(_StrictModel):
    """Validation schema for routing settings schema configuration and payloads."""
    enabled: bool = True
    default_strategy: Literal["complexity", "cost_optimized", "bandit", "cascade", "pareto"] = (
        "cost_optimized"
    )
    disabled_domains: list[str] = Field(default_factory=list)
    default_fallback_model: str = "gpt-4-turbo"
    fallback: FallbackConfigSchema = Field(default_factory=FallbackConfigSchema)
    circuit_breaker: CircuitBreakerConfigSchema = Field(default_factory=CircuitBreakerConfigSchema)
    ab_testing: ABTestingConfigSchema = Field(default_factory=ABTestingConfigSchema)
    constraints: ConstraintsConfigSchema = Field(default_factory=ConstraintsConfigSchema)
    performance: PerformanceConfigSchema = Field(default_factory=PerformanceConfigSchema)
    environments: dict[str, dict[str, Any]] = Field(default_factory=dict)


class RoutingConfigFileSchema(_StrictModel):
    """Validation schema for routing config file schema configuration and payloads."""
    routing: RoutingSettingsSchema


class QualityDomainRuleSchema(_StrictModel):
    """Validation schema for quality domain rule schema configuration and payloads."""
    min_quality: float = Field(ge=0.0, le=1.0)


class QualityRequirementsBodySchema(_StrictModel):
    """Validation schema for quality requirements body schema configuration and payloads."""
    default_min_quality: float = Field(default=0.80, ge=0.0, le=1.0)
    by_domain: dict[str, QualityDomainRuleSchema] = Field(default_factory=dict)
    by_complexity: dict[Literal["simple", "medium", "complex"], QualityDomainRuleSchema] = Field(
        default_factory=dict
    )


class QualityRequirementsFileSchema(_StrictModel):
    """Validation schema for quality requirements file schema configuration and payloads."""
    quality: QualityRequirementsBodySchema


class ModelMappingItemSchema(_StrictModel):
    """Validation schema for model mapping item schema configuration and payloads."""
    name: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    complexity_tier: Literal["simple", "medium", "complex"]
    cost_per_1k_tokens: float = Field(ge=0.0)
    latency_p95_ms: float = Field(gt=0.0)
    quality_benchmarks: dict[str, float] = Field(default_factory=dict)
    enabled: bool = True
    max_tokens: int = Field(default=128_000, ge=1)
    supports_streaming: bool = True
    version: str = "latest"

    @model_validator(mode="after")
    def _validate_quality_scores(self) -> ModelMappingItemSchema:
        for domain, score in self.quality_benchmarks.items():
            if not (0.0 <= score <= 1.0):
                raise ValueError(
                    f"Model {self.name!r} domain {domain!r} quality {score} outside [0, 1]"
                )
        return self


class ModelMappingsFileSchema(_StrictModel):
    """Validation schema for model mappings file schema configuration and payloads."""
    models: list[ModelMappingItemSchema] = Field(min_length=1)
    fallback_chains: dict[str, list[str]] = Field(default_factory=dict)


class BanditPriorsSchema(_StrictModel):
    """Validation schema for bandit priors schema configuration and payloads."""
    alpha: float = Field(default=1.0, gt=0.0)
    beta: float = Field(default=1.0, gt=0.0)


class BanditSuccessCriteriaSchema(_StrictModel):
    """Validation schema for bandit success criteria schema configuration and payloads."""
    quality_threshold: float = Field(default=0.80, ge=0.0, le=1.0)


class BanditExplorationSchema(_StrictModel):
    """Validation schema for bandit exploration schema configuration and payloads."""
    min_samples_per_model: int = Field(default=50, ge=0)
    epsilon_greedy_fallback: float = Field(default=0.05, ge=0.0, le=1.0)


class BanditPersistenceSchema(_StrictModel):
    """Validation schema for bandit persistence schema configuration and payloads."""
    save_state: bool = False
    state_file: str = "data/routing/bandit_state.json"
    save_interval_minutes: int = Field(default=5, ge=1)


class BanditMetricsSchema(_StrictModel):
    """Validation schema for bandit metrics schema configuration and payloads."""
    track_regret: bool = True
    regret_window_requests: int = Field(default=1000, ge=1)


class ThompsonSamplingBodySchema(_StrictModel):
    """Validation schema for thompson sampling body schema configuration and payloads."""
    enabled: bool = True
    priors: BanditPriorsSchema = Field(default_factory=BanditPriorsSchema)
    context_features: list[str] = Field(
        default_factory=lambda: ["complexity_tier", "domain", "hour_of_day"]
    )
    success_criteria: BanditSuccessCriteriaSchema = Field(
        default_factory=BanditSuccessCriteriaSchema
    )
    exploration: BanditExplorationSchema = Field(default_factory=BanditExplorationSchema)
    persistence: BanditPersistenceSchema = Field(default_factory=BanditPersistenceSchema)
    metrics: BanditMetricsSchema = Field(default_factory=BanditMetricsSchema)


class BanditConfigFileSchema(_StrictModel):
    """Validation schema for bandit config file schema configuration and payloads."""
    thompson_sampling: ThompsonSamplingBodySchema


def _read_yaml_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise RoutingConfigError(f"Routing configuration file not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RoutingConfigError(f"Invalid YAML syntax in {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise RoutingConfigError(f"Expected top-level YAML mapping in {path}")
    return raw


def _deep_merge(base: dict[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for k, v in override.items():
        if isinstance(v, Mapping) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def is_advanced_routing_enabled(explicit: bool | None = None) -> bool:
    """Resolve opt-in ``ENABLE_ADVANCED_ROUTING`` feature flag (defaults to OFF)."""
    if explicit is not None:
        return bool(explicit)
    raw = os.environ.get("ENABLE_ADVANCED_ROUTING", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def load_routing_bundle(
    config_path: str | Path,
    *,
    environment: str | None = None,
) -> dict[str, Any]:
    """
    Load and validate ``routing_config.yaml`` plus sibling policy YAML files in the same
    directory (``complexity_thresholds.yaml``, ``quality_requirements.yaml``,
    ``model_mappings.yaml``, ``bandit_config.yaml``).

    Raises :class:`RoutingConfigError` immediately on any schema violation (EH-3.1).
    """
    main_path = Path(config_path)
    if main_path.is_dir():
        config_dir = main_path
        main_path = config_dir / "routing_config.yaml"
    else:
        config_dir = main_path.parent

    raw_main = _read_yaml_dict(main_path)
    env_name = environment or os.environ.get("PVS_ENV") or os.environ.get("ENVIRONMENT")
    if env_name and isinstance(raw_main.get("routing"), dict):
        env_overrides = raw_main["routing"].get("environments", {})
        if isinstance(env_overrides, Mapping) and env_name in env_overrides:
            override_block = env_overrides[env_name]
            if isinstance(override_block, Mapping):
                raw_main["routing"] = _deep_merge(raw_main["routing"], override_block)

    try:
        validated_main = RoutingConfigFileSchema.model_validate(raw_main)
    except ValidationError as exc:
        raise RoutingConfigError(f"Invalid routing_config.yaml ({main_path}): {exc}") from exc

    bundle: dict[str, Any] = {
        "config_path": str(main_path),
        "routing": validated_main.routing.model_dump(),
        "complexity": None,
        "quality": None,
        "models": None,
        "fallback_chains": None,
        "thompson_sampling": None,
    }

    # Optional sibling: complexity_thresholds.yaml
    comp_path = config_dir / "complexity_thresholds.yaml"
    if comp_path.is_file():
        raw_comp = _read_yaml_dict(comp_path)
        comp_section = raw_comp.get("complexity")
        if not isinstance(comp_section, dict) or "thresholds" not in comp_section:
            raise RoutingConfigError(
                f"Invalid complexity_thresholds.yaml ({comp_path}): missing 'complexity.thresholds'"
            )
        bundle["complexity"] = comp_section

    # Optional sibling: quality_requirements.yaml
    qual_path = config_dir / "quality_requirements.yaml"
    if qual_path.is_file():
        raw_qual = _read_yaml_dict(qual_path)
        try:
            validated_qual = QualityRequirementsFileSchema.model_validate(raw_qual)
        except ValidationError as exc:
            raise RoutingConfigError(
                f"Invalid quality_requirements.yaml ({qual_path}): {exc}"
            ) from exc
        bundle["quality"] = validated_qual.quality.model_dump()

    # Optional sibling: model_mappings.yaml
    models_path = config_dir / "model_mappings.yaml"
    if models_path.is_file():
        raw_models = _read_yaml_dict(models_path)
        try:
            validated_models = ModelMappingsFileSchema.model_validate(raw_models)
        except ValidationError as exc:
            raise RoutingConfigError(
                f"Invalid model_mappings.yaml ({models_path}): {exc}"
            ) from exc
        bundle["models"] = [
            ModelMetadata(
                name=m.name,
                provider=m.provider,
                complexity_tier=ComplexityTier(m.complexity_tier),
                cost_per_1k_tokens=m.cost_per_1k_tokens,
                latency_p95_ms=m.latency_p95_ms,
                quality_benchmarks=dict(m.quality_benchmarks),
                enabled=m.enabled,
                max_tokens=m.max_tokens,
                supports_streaming=m.supports_streaming,
                version=m.version,
            )
            for m in validated_models.models
        ]
        bundle["fallback_chains"] = {
            k: list(v) for k, v in validated_models.fallback_chains.items()
        }

    # Optional sibling: bandit_config.yaml
    bandit_path = config_dir / "bandit_config.yaml"
    if bandit_path.is_file():
        raw_bandit = _read_yaml_dict(bandit_path)
        try:
            validated_bandit = BanditConfigFileSchema.model_validate(raw_bandit)
        except ValidationError as exc:
            raise RoutingConfigError(f"Invalid bandit_config.yaml ({bandit_path}): {exc}") from exc
        bundle["thompson_sampling"] = validated_bandit.thompson_sampling.model_dump()

    return bundle


__all__ = [
    "BanditConfigFileSchema",
    "ModelMappingsFileSchema",
    "QualityRequirementsFileSchema",
    "RoutingConfigFileSchema",
    "is_advanced_routing_enabled",
    "load_routing_bundle",
]
