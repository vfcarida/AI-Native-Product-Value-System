"""
Model adapter protocol and shared types facade (backwards-compatible module alias).

Core type definitions live in :mod:`product_value_system.core.model_types` to avoid
bidirectional import cycles between ``adapters/``, ``caching/``, and ``routing/``.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.core import model_types as _impl
from product_value_system.core.model_types import (
    _JSON_FENCE_RE,
    AuthenticationError,
    LLMAdapterError,
    Message,
    ModelAdapter,
    ModelChunk,
    ModelError,
    ModelResponse,
    ModelUsage,
    NetworkError,
    RateLimitError,
    Role,
    StructuredOutputError,
    TModel,
    Tool,
    ToolCall,
    Usage,
    extract_json_payload,
    parse_structured_output,
    schema_to_json_schema,
)

__all__ = [
    "_JSON_FENCE_RE",
    "AuthenticationError",
    "LLMAdapterError",
    "Message",
    "ModelAdapter",
    "ModelChunk",
    "ModelError",
    "ModelResponse",
    "ModelUsage",
    "NetworkError",
    "RateLimitError",
    "Role",
    "StructuredOutputError",
    "TModel",
    "Tool",
    "ToolCall",
    "Usage",
    "extract_json_payload",
    "parse_structured_output",
    "schema_to_json_schema",
]

_sys.modules[__name__] = _impl
