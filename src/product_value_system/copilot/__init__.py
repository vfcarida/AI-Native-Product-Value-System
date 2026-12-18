"""Conversational AG-UI Co-Pilot package for the AI-Native Product Value Platform (Wave 11.1).

Provides PEP 562 lazy exports for AG-UI SSE event formatting and the context-aware
``PlatformCopilotEngine`` without adding eager startup overhead to slim ASGI containers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.copilot.ag_ui import (
        AGUIEvent,
        AGUIEventType,
        format_agui_sse,
    )
    from product_value_system.copilot.engine import PlatformCopilotEngine

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AGUIEvent": ("product_value_system.copilot.ag_ui", "AGUIEvent"),
    "AGUIEventType": ("product_value_system.copilot.ag_ui", "AGUIEventType"),
    "PlatformCopilotEngine": ("product_value_system.copilot.engine", "PlatformCopilotEngine"),
    "format_agui_sse": ("product_value_system.copilot.ag_ui", "format_agui_sse"),
}


def __getattr__(name: str) -> Any:
    """Resolve exported Co-Pilot symbols lazily on first attribute access."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public Co-Pilot exports for introspection."""
    return sorted(_LAZY_EXPORTS)


__all__ = [
    "AGUIEvent",
    "AGUIEventType",
    "PlatformCopilotEngine",
    "format_agui_sse",
]
