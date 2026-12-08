"""Custom Presidio recognizers for GitHub tokens, Stripe/Slack/GCP keys, and context PII."""

from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer


class GitHubRecognizer(PatternRecognizer):
    """Recognizer detecting classic and fine-grained GitHub personal/app tokens."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="github_classic_token",
            regex=r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
            score=0.96,
        ),
        Pattern(
            name="github_fine_grained_pat",
            regex=r"\bgithub_pat_[A-Za-z0-9_]{22,}\b",
            score=0.96,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["github", "gh", "token", "pat", "git", "repo"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the GitHub token Presidio ``PatternRecognizer``."""
        super().__init__(
            supported_entity="GITHUB_TOKEN",
            name="GitHubRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )


class ProviderAPIKeyRecognizer(PatternRecognizer):
    """Recognizer detecting Stripe, Slack, GCP, and generic contextual API keys."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="stripe_secret_key",
            regex=r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b",
            score=0.94,
        ),
        Pattern(
            name="slack_token",
            regex=r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",
            score=0.93,
        ),
        Pattern(
            name="gcp_api_key",
            regex=r"\bAIza[0-9A-Za-z_-]{35}\b",
            score=0.94,
        ),
        Pattern(
            name="generic_api_key_assignment",
            regex=r"(?i)\bapi[_-]?key\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}['\"]?",
            score=0.86,
        ),
        Pattern(
            name="natural_api_key_phrase",
            regex=r"(?i)\bapi\s+key\s+(?:is|:)\s+['\"]?[A-Za-z0-9_\-]{16,}['\"]?",
            score=0.84,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["stripe", "slack", "gcp", "api", "key", "secret", "token"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the provider/generic API key recognizer."""
        super().__init__(
            supported_entity="API_KEY",
            name="ProviderAPIKeyRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )


class ContextualPasswordRecognizer(PatternRecognizer):
    """Context-aware recognizer catching natural-language and key=value passwords."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="password_kv_assignment",
            regex=r"(?i)\b(?:password|passwd|pwd|passcode)\s*[:=]\s*['\"]?[^\s'\",;]{6,}['\"]?",
            score=0.86,
        ),
        Pattern(
            name="password_natural_language",
            regex=(
                r"(?i)\b(?:my\s+|the\s+|user\s+|admin\s+|db\s+|database\s+|root\s+)?"
                r"(?:password|passwd|passcode|pwd)\s+is\s+['\"]?"
                r"(?!(?:a|an|the|not|very|too|set|stored|encrypted|hashed|rotated|"
                r"required|expired|missing|invalid|strong|weak|policy|rotation|reset)\b)"
                r"[^\s'\",;.?!]{5,}['\"]?"
            ),
            score=0.86,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["password", "passwd", "pwd", "login", "secret", "credential"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the contextual password recognizer."""
        super().__init__(
            supported_entity="PASSWORD",
            name="ContextualPasswordRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )


class ContextualSSNRecognizer(PatternRecognizer):
    """Recognizer detecting dashed and whitespace-separated US Social Security Numbers."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="us_ssn_dashed",
            regex=r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b",
            score=0.85,
        ),
        Pattern(
            name="us_ssn_spaced_contextual",
            regex=(
                r"(?i)\b(?:ssn|social\s+security(?:\s+number)?)\s*(?:is|:|=|#)?\s*"
                r"(?!000|666|9\d{2})\d{3}\s+(?!00)\d{2}\s+(?!0000)\d{4}\b"
            ),
            score=0.90,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["ssn", "social", "security", "tax", "tin"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the contextual US SSN recognizer."""
        super().__init__(
            supported_entity="US_SSN",
            name="ContextualSSNRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )


class ContextualCreditCardRecognizer(PatternRecognizer):
    """Recognizer detecting dashed, spaced, and contiguous credit card numbers."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="credit_card_explicit_context",
            regex=(
                r"(?i)\b(?:credit\s+card|debit\s+card|card\s+number|card\s+no|cc|visa|mastercard)"
                r"\s*(?:is|:|=|#)?\s*(?:\d{4}[-\s]?){3}\d{4}\b"
            ),
            score=0.88,
        ),
        Pattern(
            name="credit_card_bare_16",
            regex=r"\b(?:4\d{3}|5[1-5]\d{2}|6011)[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b",
            score=0.72,
        ),
    ]

    DEFAULT_CONTEXT: list[str] = ["credit", "card", "visa", "mastercard", "payment", "pan"]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the contextual credit card recognizer."""
        super().__init__(
            supported_entity="CREDIT_CARD",
            name="ContextualCreditCardRecognizer",
            patterns=self.PATTERNS,
            context=self.DEFAULT_CONTEXT,
            supported_language=supported_language,
        )


class PrivateKeyAndBearerRecognizer(PatternRecognizer):
    """Recognizer detecting PEM private keys and HTTP Bearer / JWT tokens."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="pem_private_key",
            regex=r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----",
            score=0.97,
        ),
    ]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the PEM private key recognizer."""
        super().__init__(
            supported_entity="PRIVATE_KEY",
            name="PrivateKeyRecognizer",
            patterns=self.PATTERNS,
            context=["private", "key", "pem", "rsa", "ssh"],
            supported_language=supported_language,
        )


class BearerTokenRecognizer(PatternRecognizer):
    """Recognizer detecting HTTP Authorization Bearer tokens and JWTs."""

    PATTERNS: list[Pattern] = [
        Pattern(
            name="bearer_header",
            regex=r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{16,}=*",
            score=0.90,
        ),
        Pattern(
            name="jwt_token",
            regex=r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
            score=0.92,
        ),
    ]

    def __init__(self, *, supported_language: str = "en") -> None:
        """Initialize the Bearer / JWT recognizer."""
        super().__init__(
            supported_entity="BEARER_TOKEN",
            name="BearerTokenRecognizer",
            patterns=self.PATTERNS,
            context=["authorization", "bearer", "jwt", "token", "header"],
            supported_language=supported_language,
        )
