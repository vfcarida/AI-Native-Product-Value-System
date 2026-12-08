"""Custom Microsoft Presidio recognizer for AWS IAM & STS credentials (W1-02)."""

from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer


class AWSRecognizer(PatternRecognizer):
    """Recognizer detecting AWS access key IDs (AKIA/ASIA) and assigned secret keys."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="aws_access_key_id",
            regex=r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
            score=0.95,
        ),
        Pattern(
            name="aws_secret_access_key_assignment",
            regex=(
                r"(?i)aws[_-]?secret(?:[_-]?access)?[_-]?key"
                r"\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{40}['\"]?"
            ),
            score=0.94,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["aws", "amazon", "iam", "sts", "access", "secret", "key"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the AWS credentials Presidio ``PatternRecognizer``."""
        super().__init__(
            supported_entity="AWS_CREDENTIALS",
            name="AWSRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )
