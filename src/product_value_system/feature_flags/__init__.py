"""
Progressive delivery, feature flags, LaunchDarkly-compatible SDK, and Admin UI (EVO-015 / W3-03).
"""

from product_value_system.feature_flags.admin_ui import create_admin_app
from product_value_system.feature_flags.analytics import FlagAnalyticsTracker
from product_value_system.feature_flags.cache import CacheStats, FlagCache
from product_value_system.feature_flags.client import (
    AdapterFlagResolution,
    FeatureFlagClient,
    resolve_adapter_flags,
)
from product_value_system.feature_flags.evaluator import (
    ClientFlagEvaluation,
    FlagContext,
    FlagEvaluator,
    normalize_targeting,
)
from product_value_system.feature_flags.models import (
    DEFAULT_STAGE_QUALITY_GATES,
    STAGE_ORDER,
    STAGE_PERCENTAGES,
    AuditEntry,
    FeatureFlag,
    FlagEvaluation,
    FlagType,
    RolloutPlan,
    RolloutStage,
)
from product_value_system.feature_flags.rollout import (
    MetricsSLOMonitor,
    RolloutAdvanceResult,
    RolloutController,
    SLOMonitorProtocol,
)
from product_value_system.feature_flags.service import FeatureFlagService
from product_value_system.feature_flags.storage import (
    FlagConfigError,
    FlagStorage,
    load_flags,
    save_flags,
    validate_flags_payload,
)
from product_value_system.feature_flags.store import (
    FlagAlreadyExistsError,
    FlagNotFoundError,
    FlagRepository,
    FlagStorageUnavailableError,
    InMemoryFlagRepository,
    PostgresFlagRepository,
)

__all__ = [
    "AdapterFlagResolution",
    "AuditEntry",
    "CacheStats",
    "ClientFlagEvaluation",
    "DEFAULT_STAGE_QUALITY_GATES",
    "FeatureFlag",
    "FeatureFlagClient",
    "FeatureFlagService",
    "FlagAlreadyExistsError",
    "FlagAnalyticsTracker",
    "FlagCache",
    "FlagConfigError",
    "FlagContext",
    "FlagEvaluation",
    "FlagEvaluator",
    "FlagNotFoundError",
    "FlagRepository",
    "FlagStorage",
    "FlagStorageUnavailableError",
    "FlagType",
    "InMemoryFlagRepository",
    "MetricsSLOMonitor",
    "PostgresFlagRepository",
    "RolloutAdvanceResult",
    "RolloutController",
    "RolloutPlan",
    "RolloutStage",
    "SLOMonitorProtocol",
    "STAGE_ORDER",
    "STAGE_PERCENTAGES",
    "create_admin_app",
    "load_flags",
    "normalize_targeting",
    "resolve_adapter_flags",
    "save_flags",
    "validate_flags_payload",
]
