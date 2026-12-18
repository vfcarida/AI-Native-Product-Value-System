"""Unified Model Gateway package (PEP 562 lazy exports)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.gateway.model_gateway import (
        BudgetTier,
        GatewayCircuitOpenError,
        GatewayConfig,
        GatewayRequest,
        GatewayResponse,
        GatewaySecurityBlockedError,
        ModelGateway,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BudgetTier": ("product_value_system.gateway.model_gateway", "BudgetTier"),
    "GatewayCircuitOpenError": (
        "product_value_system.gateway.model_gateway",
        "GatewayCircuitOpenError",
    ),
    "GatewayConfig": ("product_value_system.gateway.model_gateway", "GatewayConfig"),
    "GatewayRequest": ("product_value_system.gateway.model_gateway", "GatewayRequest"),
    "GatewayResponse": ("product_value_system.gateway.model_gateway", "GatewayResponse"),
    "GatewaySecurityBlockedError": (
        "product_value_system.gateway.model_gateway",
        "GatewaySecurityBlockedError",
    ),
    "ModelGateway": ("product_value_system.gateway.model_gateway", "ModelGateway"),
}

__all__ = [
    "BudgetTier",
    "GatewayCircuitOpenError",
    "GatewayConfig",
    "GatewayRequest",
    "GatewayResponse",
    "GatewaySecurityBlockedError",
    "ModelGateway",
]


def __getattr__(name: str) -> Any:
    """Resolve gateway exports lazily on first attribute access."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return available public exports for introspection."""
    return sorted(set(globals()) | set(__all__))
