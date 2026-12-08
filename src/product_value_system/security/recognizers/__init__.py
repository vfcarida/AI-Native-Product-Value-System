"""Custom Microsoft Presidio recognizers for LLM, cloud, and contextual PII entities (W1-02)."""

from __future__ import annotations

import os
from typing import Any

# Avoid slow/unnecessary PyTorch CUDA probing when loading Presidio on CPU-only spaCy pipelines
os.environ.setdefault("PRESIDIO_DEVICE", "cpu")

try:
    from product_value_system.security.recognizers.anthropic_recognizer import (
        AnthropicRecognizer,
    )
    from product_value_system.security.recognizers.aws_recognizer import AWSRecognizer
    from product_value_system.security.recognizers.github_recognizer import (
        BearerTokenRecognizer,
        ContextualCreditCardRecognizer,
        ContextualPasswordRecognizer,
        ContextualSSNRecognizer,
        GitHubRecognizer,
        PrivateKeyAndBearerRecognizer,
        ProviderAPIKeyRecognizer,
    )
    from product_value_system.security.recognizers.openai_recognizer import (
        OpenAIRecognizer,
    )

    PRESIDIO_RECOGNIZERS_AVAILABLE = True
except ImportError:  # pragma: no cover - optional security-ml extra absent
    PRESIDIO_RECOGNIZERS_AVAILABLE = False
    AnthropicRecognizer = None  # type: ignore[assignment,misc]
    AWSRecognizer = None  # type: ignore[assignment,misc]
    BearerTokenRecognizer = None  # type: ignore[assignment,misc]
    ContextualCreditCardRecognizer = None  # type: ignore[assignment,misc]
    ContextualPasswordRecognizer = None  # type: ignore[assignment,misc]
    ContextualSSNRecognizer = None  # type: ignore[assignment,misc]
    GitHubRecognizer = None  # type: ignore[assignment,misc]
    OpenAIRecognizer = None  # type: ignore[assignment,misc]
    PrivateKeyAndBearerRecognizer = None  # type: ignore[assignment,misc]
    ProviderAPIKeyRecognizer = None  # type: ignore[assignment,misc]


def build_custom_recognizers(*, supported_language: str = "en") -> list[Any]:
    """Instantiate all default custom Presidio recognizers for secrets and contextual PII.

    Args:
        supported_language: ISO language code passed to each recognizer (default ``"en"``).

    Returns:
        List of Presidio ``PatternRecognizer`` instances, or empty list if Presidio is absent.
    """
    if not PRESIDIO_RECOGNIZERS_AVAILABLE:
        return []
    return [
        OpenAIRecognizer(supported_language=supported_language),
        AnthropicRecognizer(supported_language=supported_language),
        AWSRecognizer(supported_language=supported_language),
        GitHubRecognizer(supported_language=supported_language),
        ProviderAPIKeyRecognizer(supported_language=supported_language),
        ContextualPasswordRecognizer(supported_language=supported_language),
        ContextualSSNRecognizer(supported_language=supported_language),
        ContextualCreditCardRecognizer(supported_language=supported_language),
        PrivateKeyAndBearerRecognizer(supported_language=supported_language),
        BearerTokenRecognizer(supported_language=supported_language),
    ]


__all__ = [
    "AWSRecognizer",
    "AnthropicRecognizer",
    "BearerTokenRecognizer",
    "ContextualCreditCardRecognizer",
    "ContextualPasswordRecognizer",
    "ContextualSSNRecognizer",
    "GitHubRecognizer",
    "OpenAIRecognizer",
    "PRESIDIO_RECOGNIZERS_AVAILABLE",
    "PrivateKeyAndBearerRecognizer",
    "ProviderAPIKeyRecognizer",
    "build_custom_recognizers",
]
