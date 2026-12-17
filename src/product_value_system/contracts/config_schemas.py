"""
Fail-fast Pydantic v2 configuration schemas for all ``config/*.yaml`` files (Round 3).

Uses ``ConfigDict(extra="forbid", frozen=True, validate_default=True)`` recursively
so unknown keys, typos, and out-of-range thresholds fail fast at startup rather than
silently degrading in production.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

_ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def read_secret_from_file(secret_path: Path | str) -> str:
    """Read a secret from a mounted file per OWASP secrets management guidance.

    Raises ``FileNotFoundError`` if the file does not exist and ``ValueError``
    if the file is empty or whitespace-only.
    """
    path = Path(secret_path)
    if not path.is_file():
        raise FileNotFoundError(f"Secret file not found: {path}")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise ValueError(f"Secret file is empty: {path}")
    return value


def expand_env_vars(
    value: Any,
    env: Mapping[str, str] | None = None,
    *,
    strict: bool = False,
) -> Any:
    """Recursively expand ``${VAR}`` and ``${VAR:-default}`` placeholders safely.

    Follows 12-Factor App Factor III and OWASP secrets management best practices:
    - Never invokes ``eval`` or unsafe YAML constructors.
    - Supports Kubernetes/Docker secret-file convention: if ``VAR`` is unset but
      ``VAR_FILE`` points to a file, reads the value via ``read_secret_from_file``.
    - When ``strict=False`` (default), unresolved ``${VAR}`` without a default is
      preserved verbatim so offline config schema validation works without live keys.
    - When ``strict=True``, unresolved ``${VAR}`` raises ``KeyError`` (fail-fast).
    """
    environ: Mapping[str, str] = os.environ if env is None else env

    if isinstance(value, str):

        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1)
            default_val = match.group(2)
            if var_name in environ and environ[var_name] != "":
                return environ[var_name]
            file_var = f"{var_name}_FILE"
            if file_var in environ and environ[file_var] != "":
                return read_secret_from_file(environ[file_var])
            if default_val is not None:
                return default_val
            if strict:
                raise KeyError(f"Required environment variable '{var_name}' is not set")
            return match.group(0)

        return _ENV_VAR_PATTERN.sub(_replace, value)
    if isinstance(value, list):
        return [expand_env_vars(item, environ, strict=strict) for item in value]
    if isinstance(value, dict):
        return {k: expand_env_vars(v, environ, strict=strict) for k, v in value.items()}
    return value


class StrictConfigModel(BaseModel):
    """Immutable, extra-forbidding base model for all YAML configuration contracts."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_default=True,
    )


# ---------------------------------------------------------------------------
# 1. config/orchestrator.yaml
# ---------------------------------------------------------------------------


class ParallelExecutionSchema(StrictConfigModel):
    """Validation schema for parallel execution schema configuration and payloads."""
    enabled: bool = True
    max_concurrent_agents: int = Field(default=5, ge=1, le=100)
    max_concurrent_llm_calls: int = Field(default=10, ge=1, le=500)
    llm_rate_limit_per_minute: int = Field(default=100, ge=1)
    memory_limit_mb: int = Field(default=2000, ge=64)
    conflict_strategy: Literal["merge", "priority", "manual"] = "merge"
    fallback_to_sequential: bool = True


class OrchestratorBlockSchema(StrictConfigModel):
    """Validation schema for orchestrator block schema configuration and payloads."""
    parallel_execution: ParallelExecutionSchema = Field(default_factory=ParallelExecutionSchema)


class OrchestratorConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating orchestrator config file."""
    orchestrator: OrchestratorBlockSchema


# ---------------------------------------------------------------------------
# 2. config/caching.yaml
# ---------------------------------------------------------------------------


class RedisCacheSchema(StrictConfigModel):
    """Validation schema for redis cache schema configuration and payloads."""
    host: str = "localhost"
    port: int = Field(default=6379, ge=1, le=65535)
    db: int = Field(default=0, ge=0)
    password: str | None = None


class SQLiteCacheSchema(StrictConfigModel):
    """Validation schema for sq lite cache schema configuration and payloads."""
    path: str = ".cache/llm_cache.db"


class L1MemoryCacheSchema(StrictConfigModel):
    """Validation schema for l1 memory cache schema configuration and payloads."""
    enabled: bool = True
    max_size: int = Field(default=10000, ge=1)
    ttl: int = Field(default=3600, ge=0)


class L2DiskCacheSchema(StrictConfigModel):
    """Validation schema for l2 disk cache schema configuration and payloads."""
    enabled: bool = True
    max_size_mb: int = Field(default=10240, ge=1)
    path: str = "data/cache/"
    compression: Literal["gzip", "none"] = "gzip"
    compression_level: int = Field(default=6, ge=1, le=9)
    ttl: int = Field(default=86400, ge=0)
    cleanup_interval: int = Field(default=3600, ge=1)


class L3RedisCacheSchema(StrictConfigModel):
    """Validation schema for l3 redis cache schema configuration and payloads."""
    enabled: bool = False
    url: str = "redis://localhost:6379/0"
    password: str | None = None
    max_connections: int = Field(default=10, ge=1)
    ttl: int = Field(default=3600, ge=0)
    key_prefix: str = "llm_cache:"
    compression_threshold: int = Field(default=10240, ge=0)


class L4SemanticCacheSchema(StrictConfigModel):
    """Validation schema for l4 semantic cache schema configuration and payloads."""
    enabled: bool = False
    db_url: str | None = None
    embedding_model: str = "all-MiniLM-L6-v2"
    similarity_threshold: float = Field(default=0.95, ge=0.5, le=1.0)
    max_search_results: int = Field(default=1, ge=1)
    embedding_cache_size: int = Field(default=5000, ge=1)


class CacheKeyConfigSchema(StrictConfigModel):
    """Validation schema for cache key config schema configuration and payloads."""
    normalize: bool = True
    include_kwargs: bool = True


class CacheMetricsConfigSchema(StrictConfigModel):
    """Validation schema for cache metrics config schema configuration and payloads."""
    enabled: bool = True
    emit_interval: int = Field(default=60, ge=1)


class WarmCacheConfigSchema(StrictConfigModel):
    """Validation schema for warm cache config schema configuration and payloads."""
    enabled: bool = True
    prompts_file: str = "config/warm_cache_prompts.txt"


class CachingBlockSchema(StrictConfigModel):
    """Validation schema for caching block schema configuration and payloads."""
    enabled: bool = True
    backend: Literal["memory", "sqlite", "redis", "tiered"] = "memory"
    redis: RedisCacheSchema = Field(default_factory=RedisCacheSchema)
    sqlite: SQLiteCacheSchema = Field(default_factory=SQLiteCacheSchema)
    ttl_seconds: int = Field(default=604800, ge=1)
    enable_semantic_matching: bool = True
    similarity_threshold: float = Field(default=0.95, ge=0.0, le=1.0)
    embedding_model: str = "text-embedding-3-small"
    max_entries: int = Field(default=10000, ge=1)
    max_size_mb: int = Field(default=1000, ge=1)
    invalidate_on_model_change: bool = True
    l1_memory: L1MemoryCacheSchema = Field(default_factory=L1MemoryCacheSchema)
    l2_disk: L2DiskCacheSchema = Field(default_factory=L2DiskCacheSchema)
    l3_redis: L3RedisCacheSchema = Field(default_factory=L3RedisCacheSchema)
    l4_semantic: L4SemanticCacheSchema = Field(default_factory=L4SemanticCacheSchema)
    cache_key: CacheKeyConfigSchema = Field(default_factory=CacheKeyConfigSchema)
    metrics: CacheMetricsConfigSchema = Field(default_factory=CacheMetricsConfigSchema)
    warm_cache: WarmCacheConfigSchema = Field(default_factory=WarmCacheConfigSchema)


class CachingConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating caching config file."""
    caching: CachingBlockSchema


# ---------------------------------------------------------------------------
# 3. config/routing.yaml
# ---------------------------------------------------------------------------


class RoutedModelEntrySchema(StrictConfigModel):
    """Validation schema for routed model entry schema configuration and payloads."""
    provider: Literal["openai", "anthropic", "gemini", "azure_openai", "ollama"]
    model: str = Field(min_length=1)
    cost_per_1m_input: float = Field(ge=0.0)
    cost_per_1m_output: float = Field(ge=0.0)


class RoutingModelsSchema(StrictConfigModel):
    """Validation schema for routing models schema configuration and payloads."""
    low_complexity: list[RoutedModelEntrySchema] = Field(min_length=1)
    medium_complexity: list[RoutedModelEntrySchema] = Field(min_length=1)
    high_complexity: list[RoutedModelEntrySchema] = Field(min_length=1)


class RoutingQualityCheckSchema(StrictConfigModel):
    """Validation schema for routing quality check schema configuration and payloads."""
    enabled: bool = True
    fallback_on_failure: bool = True
    validation_method: Literal["schema_compliance", "llm_judge"] = "schema_compliance"


class RoutingCostTrackingSchema(StrictConfigModel):
    """Validation schema for routing cost tracking schema configuration and payloads."""
    enabled: bool = True
    alert_threshold_usd: float = Field(default=100.0, gt=0.0)


class RoutingBlockSchema(StrictConfigModel):
    """Validation schema for routing block schema configuration and payloads."""
    enabled: bool = True
    shadow_mode: bool = False
    force_tier: Literal["low", "medium", "high"] | None = None
    preferred_provider: (
        Literal["openai", "anthropic", "gemini", "azure_openai", "ollama"] | None
    ) = None
    models: RoutingModelsSchema
    complexity_thresholds: dict[str, dict[str, Any]] = Field(default_factory=dict)
    quality_check: RoutingQualityCheckSchema = Field(default_factory=RoutingQualityCheckSchema)
    cost_tracking: RoutingCostTrackingSchema = Field(default_factory=RoutingCostTrackingSchema)


class RoutingConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating routing config file."""
    routing: RoutingBlockSchema


# ---------------------------------------------------------------------------
# 4. config/evaluation.yaml
# ---------------------------------------------------------------------------


class BatchModeSchema(StrictConfigModel):
    """Validation schema for batch mode schema configuration and payloads."""
    enabled: bool = True
    provider: Literal["openai", "anthropic", "gemini", "azure_openai"] = "openai"
    batch_size: int = Field(default=50, ge=1, le=50000)
    max_concurrent_batches: int = Field(default=10, ge=1, le=100)
    poll_interval_seconds: float = Field(default=60.0, gt=0.0)
    max_poll_duration_seconds: float = Field(default=86400.0, gt=0.0)
    fallback_to_realtime: bool = True
    realtime_threshold_samples: int = Field(default=10, ge=0)
    track_savings: bool = True


class EvaluationBlockSchema(StrictConfigModel):
    """Validation schema for evaluation block schema configuration and payloads."""
    batch_mode: BatchModeSchema = Field(default_factory=BatchModeSchema)


class EvaluationConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating evaluation config file."""
    evaluation: EvaluationBlockSchema


# ---------------------------------------------------------------------------
# 5. config/sandbox.yaml
# ---------------------------------------------------------------------------


class SandboxAllowlistEntrySchema(StrictConfigModel):
    """Validation schema for sandbox allowlist entry schema configuration and payloads."""
    domain: str | None = None
    ip: str | None = None
    port: int | Literal["any"] = 443
    protocol: Literal["tcp", "udp", "icmp", "any"] = "tcp"

    @model_validator(mode="after")
    def _validate_target_and_port(self) -> SandboxAllowlistEntrySchema:
        if not self.domain and not self.ip:
            raise ValueError("Allowlist entry must set 'domain' or 'ip'")
        if isinstance(self.port, int) and not (1 <= self.port <= 65535):
            raise ValueError(f"Port must be 1..65535, got {self.port}")
        return self


class SandboxNetworkSchema(StrictConfigModel):
    """Validation schema for sandbox network schema configuration and payloads."""
    filtering_enabled: bool = True
    mode: Literal["allowlist", "denylist"] = "allowlist"
    dns_cache_ttl_seconds: int = Field(default=300, ge=1)
    dns_resolve_retries: int = Field(default=2, ge=1, le=10)
    allowlist: list[SandboxAllowlistEntrySchema] = Field(default_factory=list)
    log_blocked_connections: bool = True
    log_path: str = "/var/log/sandbox_network_blocks.log"
    fallback_on_error: bool = True


class SandboxBlockSchema(StrictConfigModel):
    """Validation schema for sandbox block schema configuration and payloads."""
    network: SandboxNetworkSchema = Field(default_factory=SandboxNetworkSchema)


class SandboxConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating sandbox config file."""
    sandbox: SandboxBlockSchema


# ---------------------------------------------------------------------------
# 6. config/brownfield.yaml
# ---------------------------------------------------------------------------


class GitAnalysisSchema(StrictConfigModel):
    """Validation schema for git analysis schema configuration and payloads."""
    enabled: bool = True
    lookback_days: int = Field(default=180, ge=1)
    min_commits_for_hotspot: int = Field(default=10, ge=1)
    coupling_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    min_co_changes: int = Field(default=2, ge=1)
    max_files_per_commit: int = Field(default=50, ge=2)
    silo_threshold_pct: float = Field(default=80.0, ge=0.0, le=100.0)
    anonymize_authors: bool = True
    include_patterns: list[str] = Field(default_factory=list)
    exclude_patterns: list[str] = Field(default_factory=list)
    max_commits_analyzed: int = Field(default=10000, ge=1)


class BoundaryDetectionSchema(StrictConfigModel):
    """Validation schema for boundary detection schema configuration and payloads."""
    method: Literal["static_analysis", "dependency_graph", "ml"] = "static_analysis"
    min_module_size_lines: int = Field(default=500, ge=0)
    max_module_size_lines: int = Field(default=10000, ge=1)

    @model_validator(mode="after")
    def _validate_size_bounds(self) -> BoundaryDetectionSchema:
        if self.min_module_size_lines > self.max_module_size_lines:
            raise ValueError("min_module_size_lines cannot exceed max_module_size_lines")
        return self


class StranglerRoutingSchema(StrictConfigModel):
    """Validation schema for strangler routing schema configuration and payloads."""
    strategy: Literal["feature_flag", "reverse_proxy", "api_gateway"] = "feature_flag"
    initial_percentage: int = Field(default=1, ge=0, le=100)
    stages: list[int] = Field(default_factory=lambda: [1, 5, 25, 50, 100])
    monitoring_duration_per_stage_hours: int = Field(default=24, ge=1)

    @model_validator(mode="after")
    def _validate_stages(self) -> StranglerRoutingSchema:
        if any(not (0 <= s <= 100) for s in self.stages):
            raise ValueError("All rollout stage percentages must be in [0, 100]")
        if self.stages != sorted(self.stages):
            raise ValueError("Rollout stages must be in ascending order")
        return self


class StranglerFigSchema(StrictConfigModel):
    """Validation schema for strangler fig schema configuration and payloads."""
    enabled: bool = True
    top_candidates: int = Field(default=3, ge=1)
    boundary_detection: BoundaryDetectionSchema = Field(default_factory=BoundaryDetectionSchema)
    priority_factors: list[dict[str, float]] | dict[str, float] = Field(default_factory=dict)
    routing: StranglerRoutingSchema = Field(default_factory=StranglerRoutingSchema)


class BrownfieldBlockSchema(StrictConfigModel):
    """Validation schema for brownfield block schema configuration and payloads."""
    git_analysis: GitAnalysisSchema = Field(default_factory=GitAnalysisSchema)
    strangler_fig: StranglerFigSchema = Field(default_factory=StranglerFigSchema)


class BrownfieldConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating brownfield config file."""
    brownfield: BrownfieldBlockSchema


# ---------------------------------------------------------------------------
# 7. config/metrics.yaml
# ---------------------------------------------------------------------------


class CycleTimeStageSchema(StrictConfigModel):
    """Validation schema for cycle time stage schema configuration and payloads."""
    name: str = Field(min_length=1)
    start_event: str = Field(min_length=1)
    end_event: str = Field(min_length=1)


class CycleTimeBlockSchema(StrictConfigModel):
    """Validation schema for cycle time block schema configuration and payloads."""
    stages: list[CycleTimeStageSchema] = Field(default_factory=list)


class SurveyQuestionSchema(StrictConfigModel):
    """Validation schema for survey question schema configuration and payloads."""
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    type: Literal["rating", "numeric", "free_text"] = "rating"


class SurveysBlockSchema(StrictConfigModel):
    """Validation schema for surveys block schema configuration and payloads."""
    enabled: bool = True
    frequency_days: int = Field(default=14, ge=1)
    questions: list[SurveyQuestionSchema] = Field(default_factory=list)


class AIAssistBlockSchema(StrictConfigModel):
    """Validation schema for ai assist block schema configuration and payloads."""
    track_usage: bool = True
    track_acceptance: bool = True
    track_corrections: bool = True


class DevXBlockSchema(StrictConfigModel):
    """Validation schema for dev x block schema configuration and payloads."""
    enabled: bool = True
    dimensions: dict[str, bool] = Field(default_factory=dict)
    cycle_time: CycleTimeBlockSchema = Field(default_factory=CycleTimeBlockSchema)
    surveys: SurveysBlockSchema = Field(default_factory=SurveysBlockSchema)
    ai_assist: AIAssistBlockSchema = Field(default_factory=AIAssistBlockSchema)
    anonymize: bool = True
    aggregate_only: bool = True
    retention_days: int = Field(default=90, ge=1)


class MetricsConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating metrics config file."""
    devx: DevXBlockSchema


# ---------------------------------------------------------------------------
# 8. config/budget_limits.yaml
# ---------------------------------------------------------------------------


class BudgetDefaultLimitsSchema(StrictConfigModel):
    """Validation schema for budget default limits schema configuration and payloads."""
    per_run: float = Field(gt=0.0)
    daily: float = Field(gt=0.0)
    monthly: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _validate_hierarchy(self) -> BudgetDefaultLimitsSchema:
        if self.per_run > self.daily or self.daily > self.monthly:
            raise ValueError("Budget limits must satisfy per_run <= daily <= monthly")
        return self


class BudgetAlertsSchema(StrictConfigModel):
    """Validation schema for budget alerts schema configuration and payloads."""
    threshold: float = Field(default=0.8, gt=0.0, le=1.0)


class EmergencyStopSchema(StrictConfigModel):
    """Validation schema for emergency stop schema configuration and payloads."""
    enabled: bool = True
    env_var: str = Field(default="EMERGENCY_STOP", min_length=1)


class BudgetLimitsConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating budget limits config file."""
    default_limits: BudgetDefaultLimitsSchema
    alerts: BudgetAlertsSchema = Field(default_factory=BudgetAlertsSchema)
    emergency_stop: EmergencyStopSchema = Field(default_factory=EmergencyStopSchema)


# ---------------------------------------------------------------------------
# 9. config/secret_detection.yaml
# ---------------------------------------------------------------------------


class SecretDetectionBlockSchema(StrictConfigModel):
    """Validation schema for secret detection block schema configuration and payloads."""
    enabled: bool = True
    use_ml: bool = True
    confidence_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    entropy_threshold: float = Field(default=4.2, ge=1.0, le=8.0)
    allowlist_file: str = "config/secret_detection_allowlist.yaml"
    entity_types: list[str] = Field(default_factory=list)


class SecretDetectionConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating secret detection config file."""
    secret_detection: SecretDetectionBlockSchema


# ---------------------------------------------------------------------------
# 9b. config/security.yaml
# ---------------------------------------------------------------------------


class PromptInjectionPatternsSchema(StrictConfigModel):
    """Validation schema for prompt injection patterns schema configuration and payloads."""
    path: str = "tests/fixtures/adversarial_prompts.jsonl"
    reload_interval: int = Field(default=3600, ge=0)


class PromptInjectionHeuristicsSchema(StrictConfigModel):
    """Validation schema for prompt injection heuristics schema configuration and payloads."""
    instruction_keyword_weight: float = Field(default=0.30, ge=0.0, le=1.0)
    delimiter_weight: float = Field(default=0.20, ge=0.0, le=1.0)
    length_anomaly_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    encoding_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    special_token_weight: float = Field(default=0.30, ge=0.0, le=1.0)


class PromptInjectionLoggingSchema(StrictConfigModel):
    """Validation schema for prompt injection logging schema configuration and payloads."""
    log_detections: bool = True
    log_benign: bool = False
    include_text: bool = False


class PromptInjectionBlockSchema(StrictConfigModel):
    """Validation schema for prompt injection block schema configuration and payloads."""
    enabled: bool = True
    threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    max_text_length: int = Field(default=10_000, ge=100)
    timeout_ms: int = Field(default=100, ge=1)
    patterns: PromptInjectionPatternsSchema = Field(default_factory=PromptInjectionPatternsSchema)
    heuristics: PromptInjectionHeuristicsSchema = Field(
        default_factory=PromptInjectionHeuristicsSchema
    )
    logging: PromptInjectionLoggingSchema = Field(default_factory=PromptInjectionLoggingSchema)


class SecurityHybridSecretSchema(StrictConfigModel):
    """Validation schema for security hybrid secret schema configuration and payloads."""
    confidence_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    enable_ml: bool = True
    enable_regex_fastpath: bool = True
    spacy_model: str = "en_core_web_sm"


class SecurityEntityTypesSchema(StrictConfigModel):
    """Validation schema for security entity types schema configuration and payloads."""
    enabled: list[str] = Field(default_factory=list)


class SecurityPerformanceSchema(StrictConfigModel):
    """Validation schema for security performance schema configuration and payloads."""
    max_text_length: int = Field(default=50_000, ge=256)
    timeout_ms: int = Field(default=150, ge=1)
    cache_results: bool = True
    cache_ttl_seconds: int = Field(default=300, ge=0)


class SecurityAnonymizationSchema(StrictConfigModel):
    """Validation schema for security anonymization schema configuration and payloads."""
    enabled: bool = True
    method: Literal["replace", "redact", "hash"] = "replace"


class SecuritySecretDetectionBlockSchema(StrictConfigModel):
    """Validation schema for security secret detection block schema configuration and payloads."""
    enabled: bool = True
    detector_type: Literal["hybrid", "regex", "ml"] = "hybrid"
    hybrid: SecurityHybridSecretSchema = Field(default_factory=SecurityHybridSecretSchema)
    entity_types: SecurityEntityTypesSchema = Field(default_factory=SecurityEntityTypesSchema)
    performance: SecurityPerformanceSchema = Field(default_factory=SecurityPerformanceSchema)
    anonymization: SecurityAnonymizationSchema = Field(default_factory=SecurityAnonymizationSchema)


class SecurityConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating security config file."""
    prompt_injection: PromptInjectionBlockSchema
    secret_detection: SecuritySecretDetectionBlockSchema | None = None


# ---------------------------------------------------------------------------
# 10. config/model_adapters.yaml
# ---------------------------------------------------------------------------


class RemoteModelAdapterSchema(StrictConfigModel):
    """Validation schema for remote model adapter schema configuration and payloads."""
    api_key: str = Field(min_length=1)
    base_url: str = Field(min_length=1)
    model: str = Field(min_length=1)
    timeout: float = Field(default=60.0, gt=0.0)
    max_retries: int = Field(default=3, ge=0, le=20)
    complexity_tier: Literal["simple", "medium", "complex"] | None = None
    cost_per_1k_tokens: float | None = Field(default=None, ge=0.0)
    latency_p95_ms: float | None = Field(default=None, gt=0.0)


class MockModelAdapterSchema(StrictConfigModel):
    """Validation schema for mock model adapter schema configuration and payloads."""
    default_response: str = "Mock response"
    simulate_latency_ms: int = Field(default=0, ge=0)


class ModelAdaptersMapSchema(StrictConfigModel):
    """Validation schema for model adapters map schema configuration and payloads."""
    openai: RemoteModelAdapterSchema | None = None
    anthropic: RemoteModelAdapterSchema | None = None
    mock: MockModelAdapterSchema = Field(default_factory=MockModelAdapterSchema)


class ModelAdaptersConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating model adapters config file."""
    default_adapter: Literal["openai", "anthropic", "mock"] = "mock"
    adapters: ModelAdaptersMapSchema


# ---------------------------------------------------------------------------
# 11. config/analytics_adapters.yaml
# ---------------------------------------------------------------------------


class SQLAnalyticsAdapterSchema(StrictConfigModel):
    """Validation schema for sql analytics adapter schema configuration and payloads."""
    type: Literal["sql"] = "sql"
    connection_string: str = Field(min_length=1)
    table: str = Field(default="metrics", min_length=1)
    expected_columns: dict[str, str] = Field(default_factory=dict)


class PrometheusAnalyticsAdapterSchema(StrictConfigModel):
    """Validation schema for prometheus analytics adapter schema configuration and payloads."""
    type: Literal["prometheus"] = "prometheus"
    base_url: str = Field(min_length=1)
    timeout_seconds: float = Field(default=15.0, gt=0.0)


class MockAnalyticsAdapterSchema(StrictConfigModel):
    """Validation schema for mock analytics adapter schema configuration and payloads."""
    type: Literal["mock"] = "mock"
    sample_size: int = Field(default=1000, ge=1)
    ci_half_width_ratio: float = Field(default=0.05, gt=0.0, lt=1.0)
    seed: int = 42
    metrics: dict[str, float] = Field(default_factory=dict)


class AnalyticsAdaptersMapSchema(StrictConfigModel):
    """Validation schema for analytics adapters map schema configuration and payloads."""
    sql: SQLAnalyticsAdapterSchema | None = None
    prometheus: PrometheusAnalyticsAdapterSchema | None = None
    mock: MockAnalyticsAdapterSchema = Field(default_factory=MockAnalyticsAdapterSchema)


class AnalyticsAlertsSchema(StrictConfigModel):
    """Validation schema for analytics alerts schema configuration and payloads."""
    on_regression: Literal["info", "warning", "critical"] = "critical"
    on_guardrail_breach: Literal["info", "warning", "critical"] = "critical"
    on_target_missed: Literal["info", "warning", "critical"] = "warning"
    include_info_alerts: bool = False


class AnalyticsMeasurementSchema(StrictConfigModel):
    """Validation schema for analytics measurement schema configuration and payloads."""
    default_measurement_window_days: int = Field(default=30, ge=1)
    default_baseline_window_days: int = Field(default=30, ge=1)
    significance_alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    feedback_store_path: str = Field(min_length=1)
    alerts: AnalyticsAlertsSchema = Field(default_factory=AnalyticsAlertsSchema)


class AnalyticsAdaptersConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating analytics adapters config file."""
    default_adapter: Literal["sql", "prometheus", "mock"] = "mock"
    adapters: AnalyticsAdaptersMapSchema
    measurement: AnalyticsMeasurementSchema


# ---------------------------------------------------------------------------
# 12. config/secret_detection_allowlist.yaml
# ---------------------------------------------------------------------------


class SecretAllowlistEntrySchema(StrictConfigModel):
    """Validation schema for secret allowlist entry schema configuration and payloads."""
    pattern: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class SecretDetectionAllowlistConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating secret detection allowlist config file."""
    allowlist: list[SecretAllowlistEntrySchema] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 13. config/network_allowlist.yaml (PROD-003)
# ---------------------------------------------------------------------------


class NetworkAllowlistRuleSchema(StrictConfigModel):
    """Validation schema for network allowlist rule schema configuration and payloads."""
    destination: str = Field(min_length=1)
    port: int | Literal["any"] = 443
    protocol: Literal["tcp", "udp", "icmp", "any"] = "tcp"
    description: str = ""

    @model_validator(mode="after")
    def _validate_port(self) -> NetworkAllowlistRuleSchema:
        if isinstance(self.port, int) and not (1 <= self.port <= 65535):
            raise ValueError(f"Port must be 1..65535, got {self.port}")
        return self


class NetworkAllowlistConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating network allowlist config file."""
    version: str = "1.0"
    description: str = ""
    allowlist: list[NetworkAllowlistRuleSchema] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 14. config/compliance.yaml (PROD-006)
# ---------------------------------------------------------------------------

_CRON_FIELD_RE = re.compile(r"^(\S+\s+){4}\S+$")


class ComplianceAuditSchema(StrictConfigModel):
    """Validation schema for compliance audit schema configuration and payloads."""
    enabled: bool = True
    async_mode: bool = True
    queue_size: int = Field(default=10000, ge=1, le=1000000)
    signing_key_env: str = Field(default="AUDIT_SIGNING_KEY", min_length=1)


class ComplianceRetentionSchema(StrictConfigModel):
    """Validation schema for compliance retention schema configuration and payloads."""
    hot_storage_days: int = Field(default=90, ge=1)
    cold_storage_days: int = Field(default=2555, ge=1)
    archival_schedule: str = "0 2 * * *"
    deletion_schedule: str = "0 3 1 * *"

    @model_validator(mode="after")
    def _validate_retention(self) -> ComplianceRetentionSchema:
        if self.cold_storage_days < self.hot_storage_days:
            raise ValueError("cold_storage_days must be >= hot_storage_days")
        if not _CRON_FIELD_RE.match(self.archival_schedule.strip()):
            raise ValueError(f"Invalid 5-field cron expression: {self.archival_schedule!r}")
        if not _CRON_FIELD_RE.match(self.deletion_schedule.strip()):
            raise ValueError(f"Invalid 5-field cron expression: {self.deletion_schedule!r}")
        return self


class CompliancePrivacySchema(StrictConfigModel):
    """Validation schema for compliance privacy schema configuration and payloads."""
    enabled: bool = True
    dsar_sla_days: int = Field(default=30, ge=1, le=30)
    deletion_sla_days: int = Field(default=30, ge=1, le=30)
    export_format: Literal["json", "csv"] = "json"
    retention_after_deletion: int = Field(default=90, ge=1)


class ComplianceControlsSchema(StrictConfigModel):
    """Validation schema for compliance controls schema configuration and payloads."""
    enabled: bool = True
    quarterly_access_review: bool = True
    control_mapping_file: str = Field(default="docs/compliance/soc2-controls.md", min_length=1)


class ComplianceArchiveSchema(StrictConfigModel):
    """Validation schema for compliance archive schema configuration and payloads."""
    bucket: str = Field(default="pvs-audit-archive", min_length=3)
    region: str = Field(default="us-east-1", min_length=2)
    storage_class: Literal["STANDARD", "STANDARD_IA", "GLACIER", "GLACIER_IR", "DEEP_ARCHIVE"] = (
        "GLACIER"
    )
    encryption: Literal["AES256", "aws:kms"] = "AES256"


class ComplianceBlockSchema(StrictConfigModel):
    """Validation schema for compliance block schema configuration and payloads."""
    audit: ComplianceAuditSchema = Field(default_factory=ComplianceAuditSchema)
    retention: ComplianceRetentionSchema = Field(default_factory=ComplianceRetentionSchema)
    gdpr: CompliancePrivacySchema = Field(default_factory=CompliancePrivacySchema)
    soc2: ComplianceControlsSchema = Field(default_factory=ComplianceControlsSchema)
    s3: ComplianceArchiveSchema = Field(default_factory=ComplianceArchiveSchema)


class ComplianceConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating compliance config file."""
    compliance: ComplianceBlockSchema


# ---------------------------------------------------------------------------
# 15. config/pagerduty-schedule.yaml (PROD-008)
# ---------------------------------------------------------------------------


class OnCallUserSchema(StrictConfigModel):
    """Validation schema for on call user schema configuration and payloads."""
    email: str = Field(min_length=3)


class OnCallLayerSchema(StrictConfigModel):
    """Validation schema for on call layer schema configuration and payloads."""
    name: str = Field(min_length=1)
    start: str = Field(min_length=10)
    rotation_virtual_start: str | None = None
    rotation_turn_length_seconds: int = Field(ge=3600)
    users: list[OnCallUserSchema] = Field(min_length=1)


class OnCallScheduleSchema(StrictConfigModel):
    """Validation schema for on call schedule schema configuration and payloads."""
    name: str = Field(min_length=1)
    time_zone: str = Field(min_length=2)
    description: str = ""
    layers: list[OnCallLayerSchema] = Field(min_length=1)


class EscalationTargetSchema(StrictConfigModel):
    """Validation schema for escalation target schema configuration and payloads."""
    type: Literal["schedule_reference", "user_reference"]
    id: str = Field(min_length=1)


class EscalationRuleSchema(StrictConfigModel):
    """Validation schema for escalation rule schema configuration and payloads."""
    escalation_delay_in_minutes: int = Field(ge=0, le=1440)
    targets: list[EscalationTargetSchema] = Field(min_length=1)


class EscalationPolicySchema(StrictConfigModel):
    """Validation schema for escalation policy schema configuration and payloads."""
    name: str = Field(min_length=1)
    description: str = ""
    num_loops: int = Field(default=1, ge=0, le=9)
    rules: list[EscalationRuleSchema] = Field(min_length=1)


class IncidentUrgencyRuleSchema(StrictConfigModel):
    """Validation schema for incident urgency rule schema configuration and payloads."""
    type: Literal["constant", "use_support_hours"] = "constant"
    urgency: Literal["high", "low", "severity_based"] = "high"


class OnCallServiceSchema(StrictConfigModel):
    """Validation schema for on call service schema configuration and payloads."""
    name: str = Field(min_length=1)
    description: str = ""
    escalation_policy: str = Field(min_length=1)
    alert_creation: Literal["create_alerts_and_incidents", "create_incidents"] = (
        "create_alerts_and_incidents"
    )
    incident_urgency_rule: IncidentUrgencyRuleSchema = Field(
        default_factory=IncidentUrgencyRuleSchema
    )


class PagerDutyScheduleConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating pager duty schedule config file."""
    schedules: list[OnCallScheduleSchema] = Field(min_length=1)
    escalation_policies: list[EscalationPolicySchema] = Field(min_length=1)
    services: list[OnCallServiceSchema] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_primary_rotation_coverage(self) -> PagerDutyScheduleConfigFile:
        primary_users = len(self.schedules[0].layers[0].users)
        if primary_users < 3:
            raise ValueError(
                f"Primary on-call rotation requires >= 3 engineers, found {primary_users}"
            )
        return self


# ---------------------------------------------------------------------------
# 17. config/feature_flags.yaml (W3-03)
# ---------------------------------------------------------------------------


class FeatureFlagsApiSchema(StrictConfigModel):
    """Validation schema for feature flags api schema configuration and payloads."""
    url: str = Field(default="http://localhost:8000", min_length=1)
    api_key: str = Field(default="${FEATURE_FLAG_API_KEY}", min_length=1)
    timeout_sec: float = Field(default=5.0, gt=0.0, le=60.0)
    rate_limit_per_minute: int = Field(default=1000, ge=1, le=100_000)


class FeatureFlagsCacheSchema(StrictConfigModel):
    """Validation schema for feature flags cache schema configuration and payloads."""
    ttl_sec: float = Field(default=10.0, ge=0.0, le=3600.0)
    max_size: int = Field(default=10_000, ge=1, le=1_000_000)


class FeatureFlagsDefaultsSchema(StrictConfigModel):
    """Validation schema for feature flags defaults schema configuration and payloads."""
    default_enabled: bool = False


class FeatureFlagsDatabaseSchema(StrictConfigModel):
    """Validation schema for feature flags database schema configuration and payloads."""
    url: str = Field(default="${DATABASE_URL}", min_length=1)
    pool_min_size: int = Field(default=5, ge=1, le=200)
    pool_max_size: int = Field(default=20, ge=1, le=500)

    @model_validator(mode="after")
    def _validate_pool_bounds(self) -> FeatureFlagsDatabaseSchema:
        if self.pool_min_size > self.pool_max_size:
            raise ValueError("pool_min_size must be <= pool_max_size")
        return self


class FeatureFlagsWebSocketSchema(StrictConfigModel):
    """Validation schema for feature flags web socket schema configuration and payloads."""
    ping_interval_sec: float = Field(default=30.0, gt=0.0, le=300.0)
    reconnect_delay_sec: float = Field(default=5.0, gt=0.0, le=120.0)


class FeatureFlagsAnalyticsSchema(StrictConfigModel):
    """Validation schema for feature flags analytics schema configuration and payloads."""
    enabled: bool = True
    batch_size: int = Field(default=100, ge=1, le=10_000)
    flush_interval_sec: float = Field(default=10.0, gt=0.0, le=600.0)


class FeatureFlagsConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating feature flags config file."""
    api: FeatureFlagsApiSchema = Field(default_factory=FeatureFlagsApiSchema)
    cache: FeatureFlagsCacheSchema = Field(default_factory=FeatureFlagsCacheSchema)
    defaults: FeatureFlagsDefaultsSchema = Field(default_factory=FeatureFlagsDefaultsSchema)
    database: FeatureFlagsDatabaseSchema = Field(default_factory=FeatureFlagsDatabaseSchema)
    websocket: FeatureFlagsWebSocketSchema = Field(default_factory=FeatureFlagsWebSocketSchema)
    analytics: FeatureFlagsAnalyticsSchema = Field(default_factory=FeatureFlagsAnalyticsSchema)


# ---------------------------------------------------------------------------
# 18. config/trajectory_evaluation.yaml (W4-01)
# ---------------------------------------------------------------------------


class TrajectoryStorageSchema(StrictConfigModel):
    """Validation schema for trajectory storage schema configuration and payloads."""
    type: Literal["file", "memory", "database"] = "file"
    path: str = Field(default="data/trajectories/", min_length=1)
    max_size_mb: float = Field(default=1000.0, gt=0.0)


class TrajectoryPerformanceSchema(StrictConfigModel):
    """Validation schema for trajectory performance schema configuration and payloads."""
    max_overhead_percent: float = Field(default=5.0, gt=0.0, le=100.0)


class TrajectoryCaptureConfigSchema(StrictConfigModel):
    """Validation schema for trajectory capture config schema configuration and payloads."""
    enabled: bool = False
    storage: TrajectoryStorageSchema = Field(default_factory=TrajectoryStorageSchema)
    performance: TrajectoryPerformanceSchema = Field(default_factory=TrajectoryPerformanceSchema)


class TrajectoryJudgeEntrySchema(StrictConfigModel):
    """Validation schema for trajectory judge entry schema configuration and payloads."""
    enabled: bool = True
    weight: float = Field(default=0.25, ge=0.0, le=1.0)


class TrajectoryJudgesConfigSchema(StrictConfigModel):
    """Validation schema for trajectory judges config schema configuration and payloads."""
    reasoning_quality: TrajectoryJudgeEntrySchema = Field(
        default_factory=lambda: TrajectoryJudgeEntrySchema(enabled=True, weight=0.35)
    )
    efficiency: TrajectoryJudgeEntrySchema = Field(
        default_factory=lambda: TrajectoryJudgeEntrySchema(enabled=True, weight=0.25)
    )
    error_recovery: TrajectoryJudgeEntrySchema = Field(
        default_factory=lambda: TrajectoryJudgeEntrySchema(enabled=True, weight=0.20)
    )
    coherence: TrajectoryJudgeEntrySchema = Field(
        default_factory=lambda: TrajectoryJudgeEntrySchema(enabled=True, weight=0.20)
    )


class TrajectoryAntiPatternsSchema(StrictConfigModel):
    """Validation schema for trajectory anti patterns schema configuration and payloads."""
    infinite_loop_threshold: int = Field(default=10, ge=2, le=1000)
    retry_threshold: int = Field(default=5, ge=1, le=500)
    circular_reasoning_enabled: bool = True
    context_loss_enabled: bool = True
    irrelevant_action_enabled: bool = True


class TrajectoryThresholdsSchema(StrictConfigModel):
    """Validation schema for trajectory thresholds schema configuration and payloads."""
    acceptable_quality_score: float = Field(default=70.0, ge=0.0, le=100.0)
    human_agreement_target: float = Field(default=0.85, ge=0.0, le=1.0)


class TrajectoryEvaluationConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating trajectory evaluation config file."""
    trajectory_capture: TrajectoryCaptureConfigSchema = Field(
        default_factory=TrajectoryCaptureConfigSchema
    )
    judges: TrajectoryJudgesConfigSchema = Field(default_factory=TrajectoryJudgesConfigSchema)
    anti_patterns: TrajectoryAntiPatternsSchema = Field(
        default_factory=TrajectoryAntiPatternsSchema
    )
    thresholds: TrajectoryThresholdsSchema = Field(default_factory=TrajectoryThresholdsSchema)


class ReActPatternConfigSchema(StrictConfigModel):
    """Validation schema for re act pattern config schema configuration and payloads."""
    enabled: bool = True
    max_iterations: int = Field(default=15, ge=1, le=100)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    stop_on_no_progress_steps: int = Field(default=3, ge=2, le=25)
    max_tokens: int = Field(default=1024, ge=64, le=32768)
    max_llm_retries: int = Field(default=3, ge=0, le=10)
    retry_base_delay_seconds: float = Field(default=1.0, ge=0.0, le=60.0)
    tool_timeout_seconds: float = Field(default=30.0, gt=0.0, le=600.0)
    timeout_seconds: float = Field(default=180.0, gt=0.0, le=3600.0)
    prompt_template: str = "react_template.txt"


class ReflexionPatternConfigSchema(StrictConfigModel):
    """Validation schema for reflexion pattern config schema configuration and payloads."""
    enabled: bool = True
    max_reflections: int = Field(default=3, ge=0, le=10)
    max_iterations: int = Field(default=12, ge=1, le=100)
    temperature: float = Field(default=0.6, ge=0.0, le=2.0)
    stop_on_no_progress_steps: int = Field(default=3, ge=2, le=25)
    max_tokens: int = Field(default=1024, ge=64, le=32768)
    max_llm_retries: int = Field(default=3, ge=0, le=10)
    retry_base_delay_seconds: float = Field(default=1.0, ge=0.0, le=60.0)
    tool_timeout_seconds: float = Field(default=30.0, gt=0.0, le=600.0)
    timeout_seconds: float = Field(default=240.0, gt=0.0, le=3600.0)
    prompt_template: str = "reflexion_template.txt"


class TreeOfThoughtsPatternConfigSchema(StrictConfigModel):
    """Validation schema for tree of thoughts pattern config schema configuration and payloads."""
    enabled: bool = True
    branching_factor: int = Field(default=3, ge=1, le=10)
    top_k_branches: int = Field(default=2, ge=1, le=10)
    max_depth: int = Field(default=3, ge=1, le=8)
    search_strategy: str = Field(default="best_first", pattern="^(bfs|best_first)$")
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)
    evaluation_temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    min_branch_score: float = Field(default=4.0, ge=1.0, le=10.0)
    max_tokens: int = Field(default=1024, ge=64, le=32768)
    max_llm_retries: int = Field(default=3, ge=0, le=10)
    retry_base_delay_seconds: float = Field(default=1.0, ge=0.0, le=60.0)
    timeout_seconds: float = Field(default=300.0, gt=0.0, le=3600.0)
    prompt_template: str = "tot_template.txt"


class PatternsGroupConfigSchema(StrictConfigModel):
    """Validation schema for patterns group config schema configuration and payloads."""
    react: ReActPatternConfigSchema = Field(default_factory=ReActPatternConfigSchema)
    reflexion: ReflexionPatternConfigSchema = Field(default_factory=ReflexionPatternConfigSchema)
    tree_of_thoughts: TreeOfThoughtsPatternConfigSchema = Field(
        default_factory=TreeOfThoughtsPatternConfigSchema
    )


class PatternSelectorConfigSchema(StrictConfigModel):
    """Validation schema for pattern selector config schema configuration and payloads."""
    default_pattern: str = Field(
        default="react", pattern="^(react|reflexion|tree_of_thoughts|tot)$"
    )
    confidence_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    low_confidence_warn_threshold: float = Field(default=0.3, ge=0.0, le=1.0)


class PatternOrchestratorConfigSchema(StrictConfigModel):
    """Validation schema for pattern orchestrator config schema configuration and payloads."""
    enable_fallback: bool = True
    fallback_pattern: str = Field(
        default="react", pattern="^(react|reflexion|tree_of_thoughts|tot)$"
    )
    timeout_seconds: float = Field(default=300.0, gt=0.0, le=3600.0)
    enable_trajectory_recording: bool = True


class PatternsConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating patterns config file."""
    patterns: PatternsGroupConfigSchema = Field(default_factory=PatternsGroupConfigSchema)
    pattern_selector: PatternSelectorConfigSchema = Field(
        default_factory=PatternSelectorConfigSchema
    )
    orchestrator: PatternOrchestratorConfigSchema = Field(
        default_factory=PatternOrchestratorConfigSchema
    )


class HarnessStorageConfigSchema(StrictConfigModel):
    """Validation schema for harness storage config schema configuration and payloads."""
    type: str = Field(default="sqlite", pattern="^(sqlite|redis|memory)$")
    path: str = "data/checkpoints/agent_checkpoints.db"
    redis_url: str | None = None
    key_prefix: str = "pvs:checkpoint:"
    default_ttl_seconds: int | None = Field(default=None, gt=0)


class HarnessCheckpointStrategySchema(StrictConfigModel):
    """Validation schema for harness checkpoint strategy schema configuration and payloads."""
    type: str = Field(default="hybrid", pattern="^(time|step|event|hybrid)$")
    time_interval_seconds: float = Field(default=300.0, gt=0.0, le=86400.0)
    step_interval: int = Field(default=10, ge=1, le=10000)
    checkpoint_on_events: list[str] = Field(
        default_factory=lambda: ["tool_call_complete", "phase_transition"]
    )


class HarnessCheckpointCleanupSchema(StrictConfigModel):
    """Validation schema for harness checkpoint cleanup schema configuration and payloads."""
    policy: str = Field(
        default="keep_recent_and_quota",
        pattern="^(keep_recent|ttl|quota|keep_recent_and_quota|all)$",
    )
    keep_recent: int = Field(default=10, ge=0, le=10000)
    ttl_days: float = Field(default=7.0, gt=0.0, le=3650.0)
    max_storage_mb: float = Field(default=1000.0, ge=0.0, le=1_000_000.0)


class HarnessSerializationSchema(StrictConfigModel):
    """Validation schema for harness serialization schema configuration and payloads."""
    format: str = Field(default="messagepack", pattern="^(messagepack|json)$")
    compression: str = Field(default="auto", pattern="^(auto|always|never)$")
    incremental: bool = False


class HarnessCheckpointConfigSchema(StrictConfigModel):
    """Validation schema for harness checkpoint config schema configuration and payloads."""
    enabled: bool = True
    storage: HarnessStorageConfigSchema = Field(default_factory=HarnessStorageConfigSchema)
    strategy: HarnessCheckpointStrategySchema = Field(
        default_factory=HarnessCheckpointStrategySchema
    )
    cleanup: HarnessCheckpointCleanupSchema = Field(default_factory=HarnessCheckpointCleanupSchema)
    serialization: HarnessSerializationSchema = Field(default_factory=HarnessSerializationSchema)


class HarnessMemoryBudgetSchema(StrictConfigModel):
    """Validation schema for harness memory budget schema configuration and payloads."""
    max_working_tokens: int = Field(default=4000, ge=1, le=2_000_000)
    max_semantic_tokens: int = Field(default=2000, ge=0, le=2_000_000)
    max_system_tokens: int = Field(default=2000, ge=0, le=2_000_000)
    total_max_tokens: int = Field(default=8000, ge=1, le=4_000_000)
    max_working_messages: int = Field(default=20, ge=1, le=10000)


class HarnessMemoryPruningSchema(StrictConfigModel):
    """Validation schema for harness memory pruning schema configuration and payloads."""
    strategy: str = Field(
        default="relevance_and_recency",
        pattern="^(recency|relevance|importance|relevance_and_recency)$",
    )
    prune_threshold: float = Field(default=0.9, ge=0.1, le=1.0)
    summarization_enabled: bool = True
    summarization_llm: str = "gpt-4o-mini"


class HarnessMemoryConfigSchema(StrictConfigModel):
    """Validation schema for harness memory config schema configuration and payloads."""
    enabled: bool = True
    budget: HarnessMemoryBudgetSchema = Field(default_factory=HarnessMemoryBudgetSchema)
    pruning: HarnessMemoryPruningSchema = Field(default_factory=HarnessMemoryPruningSchema)
    tokenizer: str = Field(default="tiktoken", pattern="^(tiktoken|simple|simple_char_estimate)$")


class HarnessQualityThresholdsSchema(StrictConfigModel):
    """Validation schema for harness quality thresholds schema configuration and payloads."""
    acceptable_task_progress: float = Field(default=20.0, ge=0.0, le=100.0)
    acceptable_reasoning_quality: float = Field(default=50.0, ge=0.0, le=100.0)
    acceptable_action_success_rate: float = Field(default=0.5, ge=0.0, le=1.0)
    degradation_window: int = Field(default=5, ge=1, le=1000)
    degradation_drop_percent: float = Field(default=20.0, ge=0.0, le=100.0)
    early_stop_quality: float = Field(default=30.0, ge=0.0, le=100.0)
    early_stop_consecutive_steps: int = Field(default=10, ge=1, le=1000)


class HarnessQualityConfigSchema(StrictConfigModel):
    """Validation schema for harness quality config schema configuration and payloads."""
    enabled: bool = True
    thresholds: HarnessQualityThresholdsSchema = Field(
        default_factory=HarnessQualityThresholdsSchema
    )
    window_size: int = Field(default=5, ge=1, le=1000)
    check_interval_steps: int = Field(default=1, ge=1, le=1000)
    stop_on_early_stop: bool = False
    telemetry_enabled: bool = True


class HarnessPerformanceSchema(StrictConfigModel):
    """Validation schema for harness performance schema configuration and payloads."""
    max_overhead_percent: float = Field(default=10.0, gt=0.0, le=1000.0)
    max_quality_check_ms: float = Field(default=50.0, gt=0.0, le=60000.0)
    max_checkpoint_save_seconds: float = Field(default=5.0, gt=0.0, le=300.0)
    concurrent_agents_supported: int = Field(default=10, ge=1, le=10000)


class EnhancedHarnessSectionSchema(StrictConfigModel):
    """Validation schema for enhanced harness section schema configuration and payloads."""
    enabled: bool = True
    graceful_degradation: bool = True
    checkpoint: HarnessCheckpointConfigSchema = Field(default_factory=HarnessCheckpointConfigSchema)
    memory: HarnessMemoryConfigSchema = Field(default_factory=HarnessMemoryConfigSchema)
    quality: HarnessQualityConfigSchema = Field(default_factory=HarnessQualityConfigSchema)
    performance: HarnessPerformanceSchema = Field(default_factory=HarnessPerformanceSchema)


class EnhancedHarnessConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating enhanced harness config file."""
    enhanced_harness: EnhancedHarnessSectionSchema = Field(
        default_factory=EnhancedHarnessSectionSchema
    )


class BehavioralToolUsageSchema(StrictConfigModel):
    """Validation schema for behavioral tool usage schema configuration and payloads."""
    enabled: bool = True
    redundancy_threshold_seconds: float = Field(default=5.0, ge=0.0, le=3600.0)
    weight: float = Field(default=0.30, ge=0.0, le=1.0)


class BehavioralWeightedDimensionSchema(StrictConfigModel):
    """Validation schema for behavioral weighted dimension schema configuration and payloads."""
    enabled: bool = True
    weight: float = Field(default=0.25, ge=0.0, le=1.0)


class BehavioralConsistencySchema(StrictConfigModel):
    """Validation schema for behavioral consistency schema configuration and payloads."""
    enabled: bool = True
    similarity_threshold: float = Field(default=0.85, gt=0.0, le=1.0)
    weight: float = Field(default=0.20, ge=0.0, le=1.0)


class BehavioralEvaluationSectionSchema(StrictConfigModel):
    """Validation schema for behavioral evaluation section schema configuration and payloads."""
    enabled: bool = False
    min_trajectories: int = Field(default=10, ge=1, le=100000)
    tool_usage: BehavioralToolUsageSchema = Field(default_factory=BehavioralToolUsageSchema)
    reasoning_patterns: BehavioralWeightedDimensionSchema = Field(
        default_factory=BehavioralWeightedDimensionSchema
    )
    error_recovery: BehavioralWeightedDimensionSchema = Field(
        default_factory=BehavioralWeightedDimensionSchema
    )
    consistency: BehavioralConsistencySchema = Field(default_factory=BehavioralConsistencySchema)


class BehavioralRegressionThresholdsSchema(StrictConfigModel):
    """
    Validation schema for behavioral regression thresholds schema configuration and payloads.
    """
    tool_usage_redundancy_increase: float = Field(default=0.15, ge=0.0, le=1.0)
    tool_success_rate_decrease: float = Field(default=0.10, ge=0.0, le=1.0)
    consistency_score_decrease: float = Field(default=0.10, ge=0.0, le=1.0)
    error_recovery_rate_decrease: float = Field(default=0.20, ge=0.0, le=1.0)
    resilience_score_decrease: float = Field(default=0.15, ge=0.0, le=1.0)
    pattern_stability_decrease: float = Field(default=0.25, ge=0.0, le=1.0)
    overall_score_decrease: float = Field(default=10.0, ge=0.0, le=100.0)


class BehavioralBlockingSchema(StrictConfigModel):
    """Validation schema for behavioral blocking schema configuration and payloads."""
    enabled: bool = True
    severity_to_block: list[str] = Field(default_factory=lambda: ["critical"])


class BehavioralRegressionDetectionSchema(StrictConfigModel):
    """Validation schema for behavioral regression detection schema configuration and payloads."""
    enabled: bool = True
    statistical_test: str = Field(
        default="mann_whitney", pattern="^(mann_whitney|kolmogorov_smirnov)$"
    )
    significance_level: float = Field(default=0.05, gt=0.0, lt=1.0)
    thresholds: BehavioralRegressionThresholdsSchema = Field(
        default_factory=BehavioralRegressionThresholdsSchema
    )
    blocking: BehavioralBlockingSchema = Field(default_factory=BehavioralBlockingSchema)


class BehavioralBaselinesSchema(StrictConfigModel):
    """Validation schema for behavioral baselines schema configuration and payloads."""
    storage_path: str = "data/behavioral_baselines/"
    max_age_days: int = Field(default=30, ge=1, le=3650)
    auto_update: bool = True


class BehavioralEvaluationConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating behavioral evaluation config file."""
    behavioral_evaluation: BehavioralEvaluationSectionSchema = Field(
        default_factory=BehavioralEvaluationSectionSchema
    )
    regression_detection: BehavioralRegressionDetectionSchema = Field(
        default_factory=BehavioralRegressionDetectionSchema
    )
    baselines: BehavioralBaselinesSchema = Field(default_factory=BehavioralBaselinesSchema)


# ---------------------------------------------------------------------------
# 22. config/saga_configuration.yaml (W5-01 / ADR-009)
# ---------------------------------------------------------------------------


class SagaPersistenceConfigSchema(StrictConfigModel):
    """Validation schema for saga persistence config schema configuration and payloads."""
    storage_type: Literal["memory", "sqlite", "postgresql"] = "sqlite"
    connection_string: str = Field(default="sqlite:///data/sagas/sagas.db", min_length=1)
    retention_days: int = Field(default=30, ge=0, le=3650)
    degraded_mode: bool = False


class SagaIdempotencyConfigSchema(StrictConfigModel):
    """Validation schema for saga idempotency config schema configuration and payloads."""
    enabled: bool = True
    max_cache_size: int = Field(default=10_000, ge=1, le=1_000_000)
    ttl_seconds: float = Field(default=86400.0, gt=0.0, le=31_536_000.0)


class SagaCompensationConfigSchema(StrictConfigModel):
    """Validation schema for saga compensation config schema configuration and payloads."""
    max_retries: int = Field(default=3, ge=1, le=20)
    backoff_multiplier: float = Field(default=2.0, ge=1.0, le=10.0)
    initial_delay_ms: float = Field(default=100.0, ge=0.0, le=60_000.0)


class SagaRecoveryConfigSchema(StrictConfigModel):
    """Validation schema for saga recovery config schema configuration and payloads."""
    enabled_on_startup: bool = True
    zombie_timeout_hours: float = Field(default=24.0, gt=0.0, le=8760.0)
    concurrency: int = Field(default=10, ge=1, le=1000)
    default_strategy: Literal["backward", "forward", "mixed"] = "mixed"


class SagaPerformanceConfigSchema(StrictConfigModel):
    """Validation schema for saga performance config schema configuration and payloads."""
    max_coordination_overhead_ms: float = Field(default=100.0, gt=0.0, le=60_000.0)
    max_checkpoint_persistence_ms: float = Field(default=50.0, gt=0.0, le=60_000.0)
    max_startup_recovery_seconds: float = Field(default=5.0, gt=0.0, le=3600.0)


class SagaObservabilityConfigSchema(StrictConfigModel):
    """Validation schema for saga observability config schema configuration and payloads."""
    trace_integration: bool = True
    emit_metrics: bool = True
    log_transitions: bool = True


class SagaThresholdsConfigSchema(StrictConfigModel):
    """Validation schema for saga thresholds config schema configuration and payloads."""
    min_rollback_consistency_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    max_compensation_failure_rate: float = Field(default=0.01, ge=0.0, le=1.0)


class SagaSectionConfigSchema(StrictConfigModel):
    """Validation schema for saga section config schema configuration and payloads."""
    enabled: bool = False
    recovery_strategy: Literal["backward", "forward", "mixed"] = "backward"
    default_retry_attempts: int = Field(default=3, ge=1, le=20)
    default_step_timeout_seconds: float | None = Field(default=30.0, gt=0.0, le=86400.0)
    persistence: SagaPersistenceConfigSchema = Field(default_factory=SagaPersistenceConfigSchema)
    idempotency: SagaIdempotencyConfigSchema = Field(default_factory=SagaIdempotencyConfigSchema)
    compensation: SagaCompensationConfigSchema = Field(default_factory=SagaCompensationConfigSchema)
    recovery: SagaRecoveryConfigSchema = Field(default_factory=SagaRecoveryConfigSchema)
    performance: SagaPerformanceConfigSchema = Field(default_factory=SagaPerformanceConfigSchema)
    observability: SagaObservabilityConfigSchema = Field(
        default_factory=SagaObservabilityConfigSchema
    )
    thresholds: SagaThresholdsConfigSchema = Field(default_factory=SagaThresholdsConfigSchema)


class SagaConfigurationConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating saga configuration config file."""
    saga: SagaSectionConfigSchema = Field(default_factory=SagaSectionConfigSchema)


# ---------------------------------------------------------------------------
# 23. config/enhanced_workflow.yaml (W5-02 / L6-ENH)
# ---------------------------------------------------------------------------


class EnhancedWorkflowFlagsSchema(StrictConfigModel):
    """Validation schema for enhanced workflow flags schema configuration and payloads."""
    enable_conditional_branching: bool = True
    enable_parallel_execution: bool = False
    enable_dynamic_stages: bool = True


class EnhancedWorkflowParallelSchema(StrictConfigModel):
    """Validation schema for enhanced workflow parallel schema configuration and payloads."""
    max_concurrency: int = Field(default=5, ge=1, le=256)
    fail_fast: bool = False
    timeout_seconds: float | None = Field(default=300.0, gt=0.0, le=86400.0)
    enable_graceful_degradation: bool = True


class EnhancedWorkflowRetryDefaultSchema(StrictConfigModel):
    """Validation schema for enhanced workflow retry default schema configuration and payloads."""
    max_attempts: int = Field(default=3, ge=1, le=20)
    backoff_strategy: Literal["constant", "linear", "exponential", "exponential_jitter"] = (
        "exponential_jitter"
    )
    base_delay_seconds: float = Field(default=1.0, ge=0.0, le=300.0)
    max_delay_seconds: float = Field(default=60.0, ge=0.0, le=3600.0)
    jitter: bool = True


class EnhancedWorkflowCircuitBreakerSchema(StrictConfigModel):
    """
    Validation schema for enhanced workflow circuit breaker schema configuration and payloads.
    """
    enabled: bool = True
    failure_threshold: int = Field(default=5, ge=1, le=1000)
    reset_timeout_seconds: float = Field(default=300.0, ge=0.0, le=86400.0)


class EnhancedWorkflowRetryPoliciesSchema(StrictConfigModel):
    """
    Validation schema for enhanced workflow retry policies schema configuration and payloads.
    """
    default: EnhancedWorkflowRetryDefaultSchema = Field(
        default_factory=EnhancedWorkflowRetryDefaultSchema
    )
    circuit_breaker: EnhancedWorkflowCircuitBreakerSchema = Field(
        default_factory=EnhancedWorkflowCircuitBreakerSchema
    )


class EnhancedWorkflowSkipPoliciesSchema(StrictConfigModel):
    """Validation schema for enhanced workflow skip policies schema configuration and payloads."""
    enable_idempotency: bool = True
    enable_low_priority_skip: bool = True


class EnhancedWorkflowTemplatePresetSchema(StrictConfigModel):
    """
    Validation schema for enhanced workflow template preset schema configuration and payloads.
    """
    skip_tests: bool = False
    skip_security_review: bool = False
    parallel_research: bool = True
    full_validation: bool | None = None


class EnhancedWorkflowTemplatesSchema(StrictConfigModel):
    """Validation schema for enhanced workflow templates schema configuration and payloads."""
    prototype: EnhancedWorkflowTemplatePresetSchema = Field(
        default_factory=lambda: EnhancedWorkflowTemplatePresetSchema(
            skip_tests=True, skip_security_review=True, parallel_research=True
        )
    )
    mvp: EnhancedWorkflowTemplatePresetSchema = Field(
        default_factory=EnhancedWorkflowTemplatePresetSchema
    )
    production: EnhancedWorkflowTemplatePresetSchema = Field(
        default_factory=lambda: EnhancedWorkflowTemplatePresetSchema(
            skip_tests=False,
            skip_security_review=False,
            parallel_research=True,
            full_validation=True,
        )
    )


class EnhancedWorkflowObservabilitySchema(StrictConfigModel):
    """Validation schema for enhanced workflow observability schema configuration and payloads."""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    export_execution_graph: bool = True
    graph_format: Literal["dot"] = "dot"
    trajectory_integration: bool = True


class EnhancedWorkflowConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating enhanced workflow config file."""
    workflow_engine: EnhancedWorkflowFlagsSchema = Field(
        default_factory=EnhancedWorkflowFlagsSchema
    )
    parallel_execution: EnhancedWorkflowParallelSchema = Field(
        default_factory=EnhancedWorkflowParallelSchema
    )
    retry_policies: EnhancedWorkflowRetryPoliciesSchema = Field(
        default_factory=EnhancedWorkflowRetryPoliciesSchema
    )
    skip_policies: EnhancedWorkflowSkipPoliciesSchema = Field(
        default_factory=EnhancedWorkflowSkipPoliciesSchema
    )
    templates: EnhancedWorkflowTemplatesSchema = Field(
        default_factory=EnhancedWorkflowTemplatesSchema
    )
    observability: EnhancedWorkflowObservabilitySchema = Field(
        default_factory=EnhancedWorkflowObservabilitySchema
    )


# ---------------------------------------------------------------------------
# 24. config/policy_testing.yaml (W5-03 / L3-ENH)
# ---------------------------------------------------------------------------


class PolicyTestingCoreSchema(StrictConfigModel):
    """Validation schema for policy testing core schema configuration and payloads."""
    enabled: bool = True
    policy_dir: str = Field(default="policies/", min_length=1)
    schema_file: str = Field(default="policies/schema.cedarschema", min_length=1)
    golden_dataset: str = Field(
        default="tests/policy/fixtures/golden_authorization_decisions.jsonl",
        min_length=1,
    )


class PolicyTestingCoverageSchema(StrictConfigModel):
    """Validation schema for policy testing coverage schema configuration and payloads."""
    target_percent: float = Field(default=100.0, ge=0.0, le=100.0)
    fail_on_uncovered: bool = True
    report_format: Literal["html", "json", "both"] = "html"
    output_dir: str = Field(default="coverage_reports/policy/", min_length=1)


class PolicyTestingPropertyBasedSchema(StrictConfigModel):
    """Validation schema for policy testing property based schema configuration and payloads."""
    enabled: bool = True
    examples_per_test: int = Field(default=1000, ge=10, le=100_000)
    shrink_examples: bool = True
    max_shrink_steps: int = Field(default=100, ge=1, le=10_000)
    random_seed: int = 42


class PolicyTestingVersioningSchema(StrictConfigModel):
    """Validation schema for policy testing versioning schema configuration and payloads."""
    enforce_semver: bool = True
    require_version_comment: bool = True
    detect_breaking_changes: bool = True
    block_unversioned_changes: bool = True
    strict_privilege_escalation: bool = False


class PolicyTestingRegressionSchema(StrictConfigModel):
    """Validation schema for policy testing regression schema configuration and payloads."""
    golden_dataset_min_size: int = Field(default=200, ge=1, le=100_000)
    fail_on_decision_change: bool = True
    allow_snapshot_update: bool = False


class PolicyTestingCISchema(StrictConfigModel):
    """Validation schema for policy testing ci schema configuration and payloads."""
    run_on_pr: bool = True
    fail_on_coverage_below: float = Field(default=100.0, ge=0.0, le=100.0)
    fail_on_breaking_change_without_bump: bool = True


class PolicyTestingConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating policy testing config file."""
    policy_testing: PolicyTestingCoreSchema = Field(default_factory=PolicyTestingCoreSchema)
    coverage: PolicyTestingCoverageSchema = Field(default_factory=PolicyTestingCoverageSchema)
    property_based: PolicyTestingPropertyBasedSchema = Field(
        default_factory=PolicyTestingPropertyBasedSchema
    )
    versioning: PolicyTestingVersioningSchema = Field(default_factory=PolicyTestingVersioningSchema)
    regression: PolicyTestingRegressionSchema = Field(default_factory=PolicyTestingRegressionSchema)
    ci_integration: PolicyTestingCISchema = Field(default_factory=PolicyTestingCISchema)


# ---------------------------------------------------------------------------
# 23. config/simulation.yaml (W6-01 — TinyTroupe Synthetic Customer Simulation)
# ---------------------------------------------------------------------------


class SimulationTinyTroupeSchema(StrictConfigModel):
    """Validation schema for simulation tiny troupe schema configuration and payloads."""
    enabled: bool = False
    llm_provider: str = Field(default="openai", min_length=1)
    model: str = Field(default="gpt-4-turbo", min_length=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens_per_response: int = Field(default=220, ge=32, le=4096)
    timeout_seconds: int = Field(default=300, ge=5)
    max_retries: int = Field(default=3, ge=1, le=10)
    fallback_to_offline: bool = True


class SimulationDiversityRequirementsSchema(StrictConfigModel):
    """
    Validation schema for simulation diversity requirements schema configuration and payloads.
    """
    min_age_groups: int = Field(default=5, ge=1)
    min_income_levels: int = Field(default=3, ge=1)
    min_tech_levels: int = Field(default=3, ge=1)
    min_regions: int = Field(default=4, ge=1)
    min_entropy: float = Field(default=3.5, ge=0.0)
    max_pairwise_similarity: float = Field(default=0.70, gt=0.0, le=1.0)


class SimulationPersonasSchema(StrictConfigModel):
    """Validation schema for simulation personas schema configuration and payloads."""
    templates_dir: str = Field(min_length=1)
    min_library_size: int = Field(default=50, ge=1)
    max_template_file_kb: int = Field(default=50, ge=1)
    diversity_requirements: SimulationDiversityRequirementsSchema = Field(
        default_factory=SimulationDiversityRequirementsSchema
    )


class SimulationScenariosSchema(StrictConfigModel):
    """Validation schema for simulation scenarios schema configuration and payloads."""
    definitions_dir: str = Field(min_length=1)
    min_library_size: int = Field(default=50, ge=1)
    max_turns_per_scenario: int = Field(default=20, ge=1)
    parallel_execution_limit: int = Field(default=5, ge=1)
    timeout_per_scenario_seconds: int = Field(default=600, ge=10)
    max_result_size_kb: int = Field(default=100, ge=10)


class SimulationRealismWeightsSchema(StrictConfigModel):
    """Validation schema for simulation realism weights schema configuration and payloads."""
    response_diversity: float = Field(default=0.25, ge=0.0, le=1.0)
    demographic_consistency: float = Field(default=0.25, ge=0.0, le=1.0)
    interaction_plausibility: float = Field(default=0.30, ge=0.0, le=1.0)
    conversational_coherence: float = Field(default=0.20, ge=0.0, le=1.0)


class SimulationRealismEvaluationSchema(StrictConfigModel):
    """Validation schema for simulation realism evaluation schema configuration and payloads."""
    enabled: bool = True
    realism_threshold: float = Field(default=70.0, ge=0.0, le=100.0)
    baseline_comparison_enabled: bool = True
    baseline_data_dir: str = Field(min_length=1)
    max_kl_divergence: float = Field(default=0.30, gt=0.0)
    min_sentiment_alignment: float = Field(default=0.70, ge=0.0, le=1.0)
    weights: SimulationRealismWeightsSchema = Field(default_factory=SimulationRealismWeightsSchema)


class SimulationValidationWorkflowSchema(StrictConfigModel):
    """Validation schema for simulation validation workflow schema configuration and payloads."""
    default_personas_per_validation: int = Field(default=10, ge=1)
    default_scenarios_per_validation: int = Field(default=4, ge=1)
    require_realism_check: bool = True
    always_label_synthetic_output: bool = True


class SimulationBlockSchema(StrictConfigModel):
    """Validation schema for simulation block schema configuration and payloads."""
    tinytroupe: SimulationTinyTroupeSchema = Field(default_factory=SimulationTinyTroupeSchema)
    personas: SimulationPersonasSchema
    scenarios: SimulationScenariosSchema
    realism_evaluation: SimulationRealismEvaluationSchema
    validation_workflow: SimulationValidationWorkflowSchema = Field(
        default_factory=SimulationValidationWorkflowSchema
    )


class SimulationConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating simulation config file."""
    simulation: SimulationBlockSchema


# ---------------------------------------------------------------------------
# 24. config/experiment_config.yaml (W6-02 — Experiment Design Framework)
# ---------------------------------------------------------------------------


class ExperimentDesignDefaultsSchema(StrictConfigModel):
    """Validation schema for experiment design defaults schema configuration and payloads."""
    alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    power: float = Field(default=0.80, gt=0.0, lt=1.0)
    min_duration_days: int = Field(default=7, ge=1)
    min_sample_per_group: int = Field(default=1000, ge=2)


class ExperimentDesignValidationSchema(StrictConfigModel):
    """Validation schema for experiment design validation schema configuration and payloads."""
    warn_if_underpowered: bool = True
    warn_if_short_duration: bool = True
    require_guardrails: bool = True


class EffectSizeGuidelinesSchema(StrictConfigModel):
    """Validation schema for effect size guidelines schema configuration and payloads."""
    small: float = Field(default=0.20, gt=0.0)
    medium: float = Field(default=0.50, gt=0.0)
    large: float = Field(default=0.80, gt=0.0)


class ExperimentDesignBlockSchema(StrictConfigModel):
    """Validation schema for experiment design block schema configuration and payloads."""
    defaults: ExperimentDesignDefaultsSchema = Field(default_factory=ExperimentDesignDefaultsSchema)
    validation: ExperimentDesignValidationSchema = Field(
        default_factory=ExperimentDesignValidationSchema
    )
    effect_size_guidelines: EffectSizeGuidelinesSchema = Field(
        default_factory=EffectSizeGuidelinesSchema
    )


class StatisticalTestsBayesianSchema(StrictConfigModel):
    """Validation schema for statistical tests bayesian schema configuration and payloads."""
    default_prior_alpha: float = Field(default=1.0, gt=0.0)
    default_prior_beta: float = Field(default=1.0, gt=0.0)
    credible_interval: float = Field(default=0.95, gt=0.5, lt=1.0)


class StatisticalTestsConfigSchema(StrictConfigModel):
    """Validation schema for statistical tests config schema configuration and payloads."""
    default_alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    confidence_level: float = Field(default=0.95, gt=0.5, lt=1.0)
    multiple_comparison_adjustment: Literal["bonferroni", "benjamini_hochberg", "none"] = (
        "bonferroni"
    )
    bayesian: StatisticalTestsBayesianSchema = Field(default_factory=StatisticalTestsBayesianSchema)


class BanditEpsilonGreedySchema(StrictConfigModel):
    """Validation schema for bandit epsilon greedy schema configuration and payloads."""
    initial_epsilon: float = Field(default=0.30, ge=0.0, le=1.0)
    final_epsilon: float = Field(default=0.05, ge=0.0, le=1.0)
    decay_schedule: Literal["none", "linear", "exponential"] = "exponential"


class BanditUCB1Schema(StrictConfigModel):
    """Validation schema for bandit ucb1 schema configuration and payloads."""
    exploration_parameter: float = Field(default=1.0, gt=0.0)


class BanditThompsonSchema(StrictConfigModel):
    """Validation schema for bandit thompson schema configuration and payloads."""
    prior_alpha: float = Field(default=1.0, gt=0.0)
    prior_beta: float = Field(default=1.0, gt=0.0)


class BanditConfigSchema(StrictConfigModel):
    """Validation schema for bandit config schema configuration and payloads."""
    default_algorithm: Literal["thompson_sampling", "ucb1", "epsilon_greedy"] = "thompson_sampling"
    epsilon_greedy: BanditEpsilonGreedySchema = Field(default_factory=BanditEpsilonGreedySchema)
    ucb1: BanditUCB1Schema = Field(default_factory=BanditUCB1Schema)
    thompson_sampling: BanditThompsonSchema = Field(default_factory=BanditThompsonSchema)


class ExperimentMLflowConfigSchema(StrictConfigModel):
    """Validation schema for experiment m lflow config schema configuration and payloads."""
    enabled: bool = False
    tracking_uri: str = Field(default="local", min_length=1)
    experiment_name_prefix: str = Field(default="product_experiments_", min_length=1)
    artifact_location: str = Field(default=".pvs_experiments/artifacts/", min_length=1)
    tags: dict[str, str] = Field(default_factory=dict)


class ExperimentConfigFile(StrictConfigModel):
    """Data structure and behavior encapsulating experiment config file."""
    experiment_design: ExperimentDesignBlockSchema
    statistical_tests: StatisticalTestsConfigSchema
    bandit: BanditConfigSchema
    mlflow: ExperimentMLflowConfigSchema


# ---------------------------------------------------------------------------
# Registry & Unified Validator
# ---------------------------------------------------------------------------

CONFIG_SCHEMA_REGISTRY: dict[str, type[StrictConfigModel]] = {
    "orchestrator.yaml": OrchestratorConfigFile,
    "caching.yaml": CachingConfigFile,
    "routing.yaml": RoutingConfigFile,
    "routing_multiprovider.yaml": RoutingConfigFile,
    "evaluation.yaml": EvaluationConfigFile,
    "sandbox.yaml": SandboxConfigFile,
    "network_allowlist.yaml": NetworkAllowlistConfigFile,
    "compliance.yaml": ComplianceConfigFile,
    "pagerduty-schedule.yaml": PagerDutyScheduleConfigFile,
    "brownfield.yaml": BrownfieldConfigFile,
    "metrics.yaml": MetricsConfigFile,
    "budget_limits.yaml": BudgetLimitsConfigFile,
    "secret_detection.yaml": SecretDetectionConfigFile,
    "security.yaml": SecurityConfigFile,
    "model_adapters.yaml": ModelAdaptersConfigFile,
    "analytics_adapters.yaml": AnalyticsAdaptersConfigFile,
    "secret_detection_allowlist.yaml": SecretDetectionAllowlistConfigFile,
    "feature_flags.yaml": FeatureFlagsConfigFile,
    "trajectory_evaluation.yaml": TrajectoryEvaluationConfigFile,
    "patterns.yaml": PatternsConfigFile,
    "enhanced_harness.yaml": EnhancedHarnessConfigFile,
    "behavioral_evaluation.yaml": BehavioralEvaluationConfigFile,
    "saga_configuration.yaml": SagaConfigurationConfigFile,
    "enhanced_workflow.yaml": EnhancedWorkflowConfigFile,
    "policy_testing.yaml": PolicyTestingConfigFile,
    "simulation.yaml": SimulationConfigFile,
    "experiment_config.yaml": ExperimentConfigFile,
}


@dataclass
class ConfigValidationReport:
    """Aggregate report from validating all repository YAML config contracts."""

    validated_files: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        """Return the is valid attribute for ``ConfigValidationReport``.

        Returns:
            bool: Computed result of ``is_valid``.
        """
        return len(self.errors) == 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ConfigValidationReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "is_valid": self.is_valid,
            "validated_files": list(self.validated_files),
            "errors": dict(self.errors),
        }


def validate_config_file(
    path: Path | str,
    schema: type[StrictConfigModel] | None = None,
    *,
    expand_env: bool = False,
    strict_env: bool = False,
    env: Mapping[str, str] | None = None,
) -> StrictConfigModel:
    """Parse and strictly validate a single YAML configuration file."""
    cfg_path = Path(path)
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {cfg_path}")

    target_schema = schema or CONFIG_SCHEMA_REGISTRY.get(cfg_path.name)
    if target_schema is None:
        raise KeyError(f"No configuration schema registered for {cfg_path.name!r}")

    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping in {cfg_path}, got {type(raw).__name__}")

    if expand_env:
        raw = expand_env_vars(raw, env=env, strict=strict_env)

    return target_schema.model_validate(raw)


def validate_all_configs(
    config_dir: Path | str = Path("config"),
    *,
    expand_env: bool = False,
) -> ConfigValidationReport:
    """Validate every registered YAML config present in ``config_dir``."""
    base = Path(config_dir)
    report = ConfigValidationReport()
    for filename, schema in sorted(CONFIG_SCHEMA_REGISTRY.items()):
        cfg_path = base / filename
        if not cfg_path.is_file():
            report.errors[filename] = f"Missing required config file: {cfg_path}"
            continue
        try:
            validate_config_file(cfg_path, schema=schema, expand_env=expand_env)
            report.validated_files.append(filename)
        except (ValidationError, ValueError, KeyError, yaml.YAMLError, OSError) as exc:
            report.errors[filename] = str(exc)
    return report
