"""Canonical LLM provider auto-detection and model-to-provider resolution.

Unifies the previously duplicated environment-detection logic from
``cli/commands.py``, ``api/worker.py``, and ``workflows/stage_runner.py`` into
a single source of truth shared by the CLI, Control Plane Worker,
``OrchestratedStageRunner``, and ``ModelGateway``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from product_value_system.adapters.model_adapter import ModelAdapter

_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})

_MODEL_PREFIX_TO_PROVIDER: tuple[tuple[str, str], ...] = (
    ("anthropic.", "bedrock"),
    ("amazon.", "bedrock"),
    ("meta.", "bedrock"),
    ("cohere.", "bedrock"),
    ("mistral.", "bedrock"),
    ("claude", "anthropic"),
    ("gpt-", "openai"),
    ("o1", "openai"),
    ("o3", "openai"),
    ("o4", "openai"),
    ("text-embedding", "openai"),
    ("gemini", "gemini"),
    ("models/gemini", "gemini"),
    ("llama", "ollama"),
    ("qwen", "ollama"),
    ("deepseek", "ollama"),
    ("phi-", "ollama"),
    ("mock", "mock"),
)


def _is_truthy(value: str | None) -> bool:
    """Return True when an environment variable represents an enabled boolean."""
    return (value or "").strip().lower() in _TRUTHY_ENV_VALUES


def is_provider_configured(provider: str, env: Mapping[str, str] | None = None) -> bool:
    """Return True when credentials or endpoints for ``provider`` are present in ``env``."""
    environ = os.environ if env is None else env
    key = provider.strip().lower()
    if key == "mock":
        return True
    if key in {"bedrock", "aws_bedrock"}:
        return _is_truthy(environ.get("AWS_BEDROCK_ENABLED")) or bool(
            environ.get("BEDROCK_ENDPOINT_URL")
        )
    if key == "anthropic":
        return bool(environ.get("ANTHROPIC_API_KEY"))
    if key == "openai":
        return bool(environ.get("OPENAI_API_KEY"))
    if key in {"gemini", "google", "google_gemini", "vertex_ai"}:
        return bool(environ.get("GEMINI_API_KEY") or environ.get("GOOGLE_API_KEY"))
    if key in {"azure", "azure_openai"}:
        has_secret = bool(
            environ.get("AZURE_OPENAI_API_KEY") or environ.get("AZURE_OPENAI_AD_TOKEN")
        )
        return has_secret and (
            bool(environ.get("AZURE_OPENAI_ENDPOINT")) or bool(environ.get("AZURE_OPENAI_API_KEY"))
        )
    if key in {"ollama", "local"}:
        return bool(environ.get("OLLAMA_BASE_URL") or environ.get("OLLAMA_HOST"))
    return False


def auto_detect_provider(
    env: Mapping[str, str] | None = None,
    *,
    prefer_openai_first: bool = False,
    include_ollama: bool = True,
) -> str | None:
    """Detect the highest-priority configured LLM provider from environment variables.

    Args:
        env: Optional environment mapping (defaults to ``os.environ``).
        prefer_openai_first: When True, checks OpenAI before Bedrock/Anthropic
            (useful for interactive CLI workflows where ``OPENAI_API_KEY`` is primary).
        include_ollama: Whether to consider local ``OLLAMA_BASE_URL``/``OLLAMA_HOST``.

    Returns:
        Canonical provider name (e.g. ``"anthropic"``, ``"openai"``, ``"bedrock"``),
        or ``None`` when no live provider credentials are configured.
    """
    order: list[str] = (
        ["openai", "anthropic", "bedrock", "gemini", "azure_openai"]
        if prefer_openai_first
        else ["bedrock", "anthropic", "openai", "gemini", "azure_openai"]
    )
    if include_ollama:
        order.append("ollama")

    for candidate in order:
        if is_provider_configured(candidate, env=env):
            return candidate
    return None


def infer_provider_from_model(model: str | None) -> str | None:
    """Infer canonical provider name from a model identifier string."""
    if not model:
        return None
    normalized = model.strip().lower()
    for prefix, provider in _MODEL_PREFIX_TO_PROVIDER:
        if normalized.startswith(prefix):
            return provider
    return None


def resolve_provider_adapter(
    provider: str = "auto",
    model: str | None = None,
    *,
    use_mock: bool = False,
    env: Mapping[str, str] | None = None,
    fallback_to_mock: bool = True,
    prefer_openai_first: bool = False,
    include_ollama: bool = True,
    **kwargs: Any,
) -> tuple[str, ModelAdapter | None]:
    """Resolve provider name and instantiate the corresponding ``ModelAdapter``.

    Args:
        provider: Explicit provider name or ``"auto"`` for env-based detection.
        model: Optional model override forwarded to ``create_adapter``.
        use_mock: Force mock mode regardless of environment variables.
        env: Optional environment mapping (defaults to ``os.environ``).
        fallback_to_mock: When True and ``provider == "auto"`` finds no credentials,
            return a ``MockModelAdapter``; when False, return ``("mock", None)``.
        prefer_openai_first: Passed to :func:`auto_detect_provider`.
        include_ollama: Passed to :func:`auto_detect_provider`.
        **kwargs: Additional provider constructor arguments.

    Returns:
        Tuple of ``(resolved_provider_name, adapter_or_none)``.
    """
    from product_value_system.adapters import create_adapter

    normalized = (provider or "auto").strip().lower()
    if use_mock or normalized == "mock":
        if not fallback_to_mock:
            return "mock", None
        return "mock", create_adapter("mock", model=model, **kwargs)

    resolved = normalized
    if resolved == "auto":
        detected = auto_detect_provider(
            env=env,
            prefer_openai_first=prefer_openai_first,
            include_ollama=include_ollama,
        )
        if detected is None:
            if not fallback_to_mock:
                return "mock", None
            return "mock", create_adapter("mock", model=model, **kwargs)
        resolved = detected

    return resolved, create_adapter(resolved, model=model, **kwargs)


__all__ = [
    "auto_detect_provider",
    "infer_provider_from_model",
    "is_provider_configured",
    "resolve_provider_adapter",
]
