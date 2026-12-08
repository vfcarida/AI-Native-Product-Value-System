"""Custom Microsoft Presidio recognizer for Anthropic Claude API keys (W1-02)."""

from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer


class AnthropicRecognizer(PatternRecognizer):
    """Recognizer detecting Anthropic Claude API keys (snapshot and standard formats)."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="anthropic_api03_key",
            regex=r"\bsk-ant-(?:api03)-[A-Za-z0-9_-]{24,}\b",
            score=0.97,
        ),
        Pattern(
            name="anthropic_api_key",
            regex=r"\bsk-ant-[A-Za-z0-9_-]{20,}\b",
            score=0.95,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["anthropic", "claude", "api", "key", "secret", "token"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the Anthropic Presidio ``PatternRecognizer``."""
        super().__init__(
            supported_entity="ANTHROPIC_API_KEY",
            name="AnthropicRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )
