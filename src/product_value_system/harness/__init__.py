"""
Harness system wrapping agent execution with context, tools, memory, guardrails, and budgets.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.harness.budget import (
        Budget,
        BudgetExceededError,
        BudgetExhausted,
        EmergencyStopTriggered,
    )
    from product_value_system.harness.checkpoint import Checkpoint, CheckpointManager
    from product_value_system.harness.checkpoint_manager import (
        CheckpointCorruptedError,
        CheckpointError,
        CheckpointMetadata,
        CheckpointNotFoundError,
        EnhancedCheckpointManager,
    )
    from product_value_system.harness.context import ExecutionContext
    from product_value_system.harness.enhanced_harness import (
        EnhancedAgentLoop,
        EnhancedExecutionResult,
        EnhancedHarness,
        StepOutcome,
    )
    from product_value_system.harness.guardrails import Guardrails, GuardrailViolation
    from product_value_system.harness.harness import Harness, HarnessResult
    from product_value_system.harness.memory import Memory, Message
    from product_value_system.harness.memory_manager import (
        MemoryBudget,
        MemoryBudgetExceededError,
        MemoryManager,
        MemoryStats,
    )
    from product_value_system.harness.quality_tracker import (
        PVSMetricsTelemetryAdapter,
        QualityAlert,
        QualityMetrics,
        QualityThresholds,
        QualityTracker,
    )
    from product_value_system.harness.resilience import (
        CircuitBreaker,
        CircuitBreakerStats,
        CircuitOpenError,
        CircuitState,
        RetryTokenBucket,
        execute_with_resilience,
        full_jitter_delay,
        is_transient_error,
    )
    from product_value_system.harness.serialization import SerializationError, StateSerializer
    from product_value_system.harness.storage import (
        BaseStorage,
        InMemoryStorage,
        RedisStorage,
        SQLiteStorage,
    )
    from product_value_system.harness.tools import Tool, ToolCall, ToolRegistry

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BaseStorage": ("product_value_system.harness.storage", "BaseStorage"),
    "Budget": ("product_value_system.harness.budget", "Budget"),
    "BudgetExceededError": ("product_value_system.harness.budget", "BudgetExceededError"),
    "BudgetExhausted": ("product_value_system.harness.budget", "BudgetExhausted"),
    "Checkpoint": ("product_value_system.harness.checkpoint", "Checkpoint"),
    "CheckpointCorruptedError": (
        "product_value_system.harness.checkpoint_manager",
        "CheckpointCorruptedError",
    ),
    "CheckpointError": ("product_value_system.harness.checkpoint_manager", "CheckpointError"),
    "CheckpointManager": ("product_value_system.harness.checkpoint", "CheckpointManager"),
    "CheckpointMetadata": (
        "product_value_system.harness.checkpoint_manager",
        "CheckpointMetadata",
    ),
    "CheckpointNotFoundError": (
        "product_value_system.harness.checkpoint_manager",
        "CheckpointNotFoundError",
    ),
    "CircuitBreaker": ("product_value_system.harness.resilience", "CircuitBreaker"),
    "CircuitBreakerStats": ("product_value_system.harness.resilience", "CircuitBreakerStats"),
    "CircuitOpenError": ("product_value_system.harness.resilience", "CircuitOpenError"),
    "CircuitState": ("product_value_system.harness.resilience", "CircuitState"),
    "EmergencyStopTriggered": ("product_value_system.harness.budget", "EmergencyStopTriggered"),
    "EnhancedAgentLoop": ("product_value_system.harness.enhanced_harness", "EnhancedAgentLoop"),
    "EnhancedCheckpointManager": (
        "product_value_system.harness.checkpoint_manager",
        "EnhancedCheckpointManager",
    ),
    "EnhancedExecutionResult": (
        "product_value_system.harness.enhanced_harness",
        "EnhancedExecutionResult",
    ),
    "EnhancedHarness": ("product_value_system.harness.enhanced_harness", "EnhancedHarness"),
    "ExecutionContext": ("product_value_system.harness.context", "ExecutionContext"),
    "GuardrailViolation": ("product_value_system.harness.guardrails", "GuardrailViolation"),
    "Guardrails": ("product_value_system.harness.guardrails", "Guardrails"),
    "Harness": ("product_value_system.harness.harness", "Harness"),
    "HarnessResult": ("product_value_system.harness.harness", "HarnessResult"),
    "InMemoryStorage": ("product_value_system.harness.storage", "InMemoryStorage"),
    "Memory": ("product_value_system.harness.memory", "Memory"),
    "MemoryBudget": ("product_value_system.harness.memory_manager", "MemoryBudget"),
    "MemoryBudgetExceededError": (
        "product_value_system.harness.memory_manager",
        "MemoryBudgetExceededError",
    ),
    "MemoryManager": ("product_value_system.harness.memory_manager", "MemoryManager"),
    "MemoryStats": ("product_value_system.harness.memory_manager", "MemoryStats"),
    "Message": ("product_value_system.harness.memory", "Message"),
    "PVSMetricsTelemetryAdapter": (
        "product_value_system.harness.quality_tracker",
        "PVSMetricsTelemetryAdapter",
    ),
    "QualityAlert": ("product_value_system.harness.quality_tracker", "QualityAlert"),
    "QualityMetrics": ("product_value_system.harness.quality_tracker", "QualityMetrics"),
    "QualityThresholds": ("product_value_system.harness.quality_tracker", "QualityThresholds"),
    "QualityTracker": ("product_value_system.harness.quality_tracker", "QualityTracker"),
    "RedisStorage": ("product_value_system.harness.storage", "RedisStorage"),
    "RetryTokenBucket": ("product_value_system.harness.resilience", "RetryTokenBucket"),
    "SQLiteStorage": ("product_value_system.harness.storage", "SQLiteStorage"),
    "SerializationError": ("product_value_system.harness.serialization", "SerializationError"),
    "StateSerializer": ("product_value_system.harness.serialization", "StateSerializer"),
    "StepOutcome": ("product_value_system.harness.enhanced_harness", "StepOutcome"),
    "Tool": ("product_value_system.harness.tools", "Tool"),
    "ToolCall": ("product_value_system.harness.tools", "ToolCall"),
    "ToolRegistry": ("product_value_system.harness.tools", "ToolRegistry"),
    "execute_with_resilience": (
        "product_value_system.harness.resilience",
        "execute_with_resilience",
    ),
    "full_jitter_delay": ("product_value_system.harness.resilience", "full_jitter_delay"),
    "is_transient_error": ("product_value_system.harness.resilience", "is_transient_error"),
}

__all__ = [
    "BaseStorage",
    "Budget",
    "BudgetExceededError",
    "BudgetExhausted",
    "Checkpoint",
    "CheckpointCorruptedError",
    "CheckpointError",
    "CheckpointManager",
    "CheckpointMetadata",
    "CheckpointNotFoundError",
    "CircuitBreaker",
    "CircuitBreakerStats",
    "CircuitOpenError",
    "CircuitState",
    "EmergencyStopTriggered",
    "EnhancedAgentLoop",
    "EnhancedCheckpointManager",
    "EnhancedExecutionResult",
    "EnhancedHarness",
    "ExecutionContext",
    "GuardrailViolation",
    "Guardrails",
    "Harness",
    "HarnessResult",
    "InMemoryStorage",
    "Memory",
    "MemoryBudget",
    "MemoryBudgetExceededError",
    "MemoryManager",
    "MemoryStats",
    "Message",
    "PVSMetricsTelemetryAdapter",
    "QualityAlert",
    "QualityMetrics",
    "QualityThresholds",
    "QualityTracker",
    "RedisStorage",
    "RetryTokenBucket",
    "SQLiteStorage",
    "SerializationError",
    "StateSerializer",
    "StepOutcome",
    "Tool",
    "ToolCall",
    "ToolRegistry",
    "execute_with_resilience",
    "full_jitter_delay",
    "is_transient_error",
]


def __getattr__(name: str) -> Any:
    """Lazily resolve harness exports without pulling optional serialization/storage deps."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public attribute names for introspection and tab completion."""
    return sorted(set(globals()) | set(__all__))
