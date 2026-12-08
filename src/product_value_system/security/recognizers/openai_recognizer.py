"""Custom Microsoft Presidio recognizer for OpenAI API and organization keys (W1-02)."""

from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer


class OpenAIRecognizer(PatternRecognizer):
    """Recognizer detecting OpenAI project, service-account, admin, legacy, and org keys."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="openai_scoped_key",
            regex=r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}\b",
            score=0.96,
        ),
        Pattern(
            name="openai_api_key_48",
            regex=r"\bsk-[A-Za-z0-9]{48}\b",
            score=0.95,
        ),
        Pattern(
            name="openai_api_key_legacy",
            regex=r"\bsk-(?!ant-|live_|test_)[A-Za-z0-9]{20,47}\b",
            score=0.88,
        ),
        Pattern(
            name="openai_org_key",
            regex=r"\borg-[A-Za-z0-9]{24}\b",
            score=0.90,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["openai", "api", "key", "gpt", "chatgpt", "token", "org"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the OpenAI Presidio ``PatternRecognizer``."""
        super().__init__(
            supported_entity="OPENAI_API_KEY",
            name="OpenAIRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )
