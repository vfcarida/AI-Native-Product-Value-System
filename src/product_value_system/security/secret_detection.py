"""
Secret detection and redaction.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from product_value_system.security.hybrid_detector import (
        HybridSecretDetector,
        SecretFinding,
    )


_UNQUOTED_DOTTED_CODE_REF_RE = re.compile(
    r"^[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*){2,}$"
)


def _is_unquoted_dotted_code_ref(match: re.Match[str], secret_type: str) -> bool:
    """Return True when a TOKEN/API_KEY match is an unquoted dotted code/HCL reference."""
    if secret_type not in {"TOKEN", "API_KEY"} or not match.lastindex:
        return False
    full = match.group(0)
    sep_match = re.search(r"[:=]\s*", full)
    if sep_match is None:
        return False
    rhs = full[sep_match.end() :]
    if rhs.startswith(("'", '"')):
        return False
    return _UNQUOTED_DOTTED_CODE_REF_RE.fullmatch(match.group(1)) is not None


class SecretDetector:
    """
    DEPRECATED: Prefer :class:`HybridSecretDetector` for ML-backed detection (W1-02).

    Detects and redacts secrets in strings (fast regex default with optional hybrid ML mode).
    Maintained for backward compatibility with existing callers and pre-commit hooks.
    """

    def __init__(
        self,
        *,
        use_ml: bool = False,
        confidence_threshold: float = 0.7,
        allowlist: Sequence[str] | None = None,
        allowlist_path: Path | str | None = None,
    ) -> None:
        warnings.warn(
            "SecretDetector is deprecated. Use HybridSecretDetector for improved "
            "ML-based secret and PII detection.",
            DeprecationWarning,
            stacklevel=2,
        )
        self.use_ml = use_ml
        self.confidence_threshold = confidence_threshold
        self._allowlist = list(allowlist) if allowlist else None
        self._allowlist_path = allowlist_path
        self._hybrid: HybridSecretDetector | None = None

    def _get_hybrid(self) -> HybridSecretDetector:
        if self._hybrid is None:
            from product_value_system.security.hybrid_detector import HybridSecretDetector

            self._hybrid = HybridSecretDetector(
                use_ml=self.use_ml,
                confidence_threshold=self.confidence_threshold,
                allowlist=self._allowlist,
                allowlist_path=self._allowlist_path,
            )
        return self._hybrid

    PATTERNS: list[tuple[str, str]] = [
        # Anthropic keys (specific prefix first)
        (r"sk-ant-[a-zA-Z0-9_\-]{20,}", "ANTHROPIC_API_KEY"),
        # OpenAI keys (specific prefix first)
        (r"sk-[a-zA-Z0-9]{48}", "OPENAI_API_KEY"),
        # AWS keys
        (r"AKIA[0-9A-Z]{16}", "AWS_ACCESS_KEY_ID"),
        (
            r"aws_secret_access_key\s*=\s*[A-Za-z0-9/+=]{40}",
            "AWS_SECRET_ACCESS_KEY",
        ),
        # Generic API keys
        (r"api[_-]?key\s*[:=]\s*['\"]?([a-zA-Z0-9_\-]{32,})['\"]?", "API_KEY"),
        (r"apikey\s*[:=]\s*['\"]?([a-zA-Z0-9_\-]{32,})['\"]?", "API_KEY"),
        # Tokens
        (r"token\s*[:=]\s*['\"]?([a-zA-Z0-9_\-\.]{32,})['\"]?", "TOKEN"),
        (r"bearer\s+([a-zA-Z0-9_\-\.]{20,})", "BEARER_TOKEN"),
        # Passwords
        (r"password\s*[:=]\s*['\"]([^'\"]{8,})['\"]", "PASSWORD"),
        (r"passwd\s*[:=]\s*['\"]([^'\"]{8,})['\"]", "PASSWORD"),
        # Private keys
        (r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----", "PRIVATE_KEY"),
        # Generic hex secrets (64+ characters)
        (r"\b[a-f0-9]{64,}\b", "HEX_SECRET"),
    ]

    def contains_secrets(self, text: str) -> bool:
        """
        Check if text contains any secrets.

        Returns:
            True if secrets detected
        """
        if self.use_ml:
            return len(self.detect_findings(text)) > 0
        for pattern, secret_type in self.PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                if not _is_unquoted_dotted_code_ref(match, secret_type):
                    return True
        return False

    def detect_findings(self, text: str) -> list[SecretFinding]:
        """Return structured ``SecretFinding`` objects via ``HybridSecretDetector``."""
        return self._get_hybrid().detect(text)

    def find_secrets(self, text: str) -> list[tuple[str, str]]:
        """
        Find all secrets in text.

        Returns:
            List of (secret_value, secret_type) tuples
        """
        if self.use_ml:
            return [(f.snippet, f.type) for f in self.detect_findings(text)]

        secrets: list[tuple[str, str]] = []

        for pattern, secret_type in self.PATTERNS:
            matches = re.finditer(pattern, text, re.IGNORECASE)
            for match in matches:
                if _is_unquoted_dotted_code_ref(match, secret_type):
                    continue
                secret_value = match.group(0)
                secrets.append((secret_value, secret_type))

        return secrets

    def redact_secrets(self, text: str, placeholder: str = "[REDACTED]") -> str:
        """
        Redact all secrets in text.

        Args:
            text: Text to redact
            placeholder: Placeholder for redacted secrets

        Returns:
            Text with secrets redacted
        """
        if self.use_ml:
            return self._get_hybrid().redact(text, placeholder=placeholder)

        redacted = text

        for pattern, secret_type in self.PATTERNS:

            def _replace(match: re.Match[str], st: str = secret_type) -> str:
                if _is_unquoted_dotted_code_ref(match, st):
                    return match.group(0)
                return f"{placeholder}:{st}"

            redacted = re.sub(
                pattern,
                _replace,
                redacted,
                flags=re.IGNORECASE,
            )

        return redacted


def redact_dict(
    data: dict[str, Any],
    redactor: SecretDetector | HybridSecretDetector,
) -> dict[str, Any]:
    """
    Recursively redact secrets in a dictionary.

    Args:
        data: Dictionary to redact
        redactor: SecretDetector instance

    Returns:
        Dictionary with secrets redacted
    """
    redacted: dict[str, Any] = {}

    for key, value in data.items():
        if isinstance(value, str):
            redacted[key] = redactor.redact_secrets(value)
        elif isinstance(value, dict):
            redacted[key] = redact_dict(value, redactor)
        elif isinstance(value, list):
            redacted[key] = [
                redact_dict(item, redactor)
                if isinstance(item, dict)
                else redactor.redact_secrets(item)
                if isinstance(item, str)
                else item
                for item in value
            ]
        else:
            redacted[key] = value

    return redacted
