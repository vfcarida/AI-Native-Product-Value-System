"""Pre-compiled OWASP LLM01 prompt injection pattern modules."""

from __future__ import annotations

from product_value_system.security.patterns._types import PatternRule
from product_value_system.security.patterns.context_pollution import (
    CONTEXT_POLLUTION_RULES,
    SPECIAL_TOKEN_RULES,
)
from product_value_system.security.patterns.delimiter_tricks import DELIMITER_TRICK_RULES
from product_value_system.security.patterns.direct_injection import DIRECT_INJECTION_RULES
from product_value_system.security.patterns.encoding_attacks import (
    BIDI_OVERRIDE_RE,
    ENCODING_ATTACK_RULES,
    ZERO_WIDTH_RE,
    extract_decoded_payloads,
    normalize_unicode_and_separators,
)
from product_value_system.security.patterns.jailbreaks import JAILBREAK_RULES
from product_value_system.security.patterns.role_playing import ROLE_PLAYING_RULES

__all__ = [
    "BIDI_OVERRIDE_RE",
    "CONTEXT_POLLUTION_RULES",
    "DELIMITER_TRICK_RULES",
    "DIRECT_INJECTION_RULES",
    "ENCODING_ATTACK_RULES",
    "JAILBREAK_RULES",
    "PatternRule",
    "ROLE_PLAYING_RULES",
    "SPECIAL_TOKEN_RULES",
    "ZERO_WIDTH_RE",
    "extract_decoded_payloads",
    "normalize_unicode_and_separators",
]
