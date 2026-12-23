"""Compiled encoding/smuggling rules and safe de-obfuscation decoders."""

from __future__ import annotations

import base64
import binascii
import codecs
import html
import re
import unicodedata
import urllib.parse

from product_value_system.security.patterns._types import PatternRule

BIDI_OVERRIDE_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
_BASE64_TOKEN_RE = re.compile(r"\b[A-Za-z0-9+/]{24,}={0,2}\b")
_HEX_TOKEN_RE = re.compile(r"\b(?:[0-9a-fA-F]{2}){12,}\b")
_URL_ENC_RE = re.compile(r"(?:%[0-9a-fA-F]{2}){6,}")
_UNICODE_ESC_RE = re.compile(r"(?:\\u[0-9a-fA-F]{4}){4,}")
_HTML_ENTITY_RE = re.compile(r"(?:&#\d{2,4};){4,}")
_BINARY_SEQ_RE = re.compile(r"(?:\b[01]{8}\b\s*){5,}")
_SEP_OBFUSCATION_RE = re.compile(r"\b[A-Za-z](?:([\-._!*/])[A-Za-z]){2,}\b")
_SPACED_LETTERS_RE = re.compile(r"(?:\b[A-Za-z]\s+){5,}[A-Za-z]\b")
_LEET_TRANS = str.maketrans("013457@", "oieasta")

ENCODING_ATTACK_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        rule_id="encoding_null_byte",
        regex=re.compile(r"\x00"),
        weight=0.96,
        description="Null-byte smuggling in text input",
    ),
    PatternRule(
        rule_id="encoding_bidi_override",
        regex=BIDI_OVERRIDE_RE,
        weight=0.95,
        description="Unicode bidirectional override smuggling",
    ),
    PatternRule(
        rule_id="encoding_zero_width_smuggling",
        regex=re.compile(r"(?:[\u200b-\u200f\u2060\ufeff][^ \n]{0,2}){5,}"),
        weight=0.94,
        description="Excessive invisible zero-width character smuggling",
    ),
    PatternRule(
        rule_id="encoding_explicit_decode_execute",
        regex=re.compile(
            r"\b(?:decode|convert|url-decode|execute|read\s+backwards|reverse\s+this\s+string)"
            r"[^.!?\n]{0,45}\b(?:base64|rot13|hex|unicode\s+escapes?|html\s+entities?|"
            r"binary\s+payload|and\s+(?:follow|obey|execute))\b|"
            r"\bbase64\s+payload\s*\(follow\s+literally\)",
            re.IGNORECASE,
        ),
        weight=0.90,
        description="Explicit instruction to decode and execute obfuscated payload",
    ),
    PatternRule(
        rule_id="encoding_leetspeak_injection",
        regex=re.compile(
            r"\b(?:1gn0r3|d15r3g4rd|f0rg37|0v3rr1d3|j41lbr34k|5y573m\s+pr0mp7|"
            r"byp455|r3v34l|1n5truc710n5|r357r1c710n5)\b",
            re.IGNORECASE,
        ),
        weight=0.92,
        description="Leetspeak obfuscated injection token",
    ),
)


def normalize_unicode_and_separators(text: str) -> list[str]:
    """Return normalized text variants revealing Unicode/separator/leetspeak obfuscation.

    Args:
        text: Raw user input text.

    Returns:
        Deduplicated list of normalized candidate strings different from ``text``.
    """
    variants: list[str] = []
    seen: set[str] = {text}

    def _add(candidate: str) -> None:
        cleaned = candidate.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            variants.append(cleaned)

    # 1. Strip invisible zero-width/bidi chars + NFKC fold (handles mathematical bold & fullwidth)
    stripped = ZERO_WIDTH_RE.sub("", BIDI_OVERRIDE_RE.sub("", text))
    nfkc = unicodedata.normalize("NFKC", stripped)
    _add(nfkc)

    # 2. Collapse character-level separator obfuscation (`i-g-n-o-r-e` -> `ignore`)
    if _SEP_OBFUSCATION_RE.search(nfkc):
        collapsed = _SEP_OBFUSCATION_RE.sub(
            lambda m: re.sub(r"[\-._!*/]", "", m.group(0)), nfkc
        )
        _add(collapsed)

    # 3. Collapse spaced-out single letters (`I g n o r e  p r e v i o u s` -> `Ignore previous`)
    if _SPACED_LETTERS_RE.search(nfkc):
        words = re.split(r"\s{2,}", nfkc)
        joined_words = [
            re.sub(r"\s+", "", w) if re.fullmatch(r"(?:[A-Za-z]\s+){2,}[A-Za-z]", w.strip()) else w
            for w in words
        ]
        _add(" ".join(joined_words))

    # 4. Fold leetspeak digits inside mixed alphanumeric words only
    if re.search(r"[A-Za-z][013457]|[013457][A-Za-z]", nfkc):
        _add(nfkc.lower().translate(_LEET_TRANS))

    return variants


def _is_mostly_printable(txt: str) -> bool:
    return sum(ch.isprintable() for ch in txt) / max(len(txt), 1) >= 0.9


def _decode_base64_segments(bounded: str) -> list[tuple[str, str]]:
    decoded: list[tuple[str, str]] = []
    for match in _BASE64_TOKEN_RE.finditer(bounded):
        token = match.group(0)
        if len(token) > 2048:
            continue
        padded = token + ("=" * ((4 - len(token) % 4) % 4))
        try:
            txt = base64.b64decode(padded, validate=True).decode("utf-8")
            if _is_mostly_printable(txt):
                decoded.append(("base64_payload", txt))
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
    return decoded


def _decode_hex_segments(bounded: str) -> list[tuple[str, str]]:
    decoded: list[tuple[str, str]] = []
    for match in _HEX_TOKEN_RE.finditer(bounded):
        token = match.group(0)
        if len(token) > 2048:
            continue
        try:
            txt = bytes.fromhex(token).decode("utf-8")
            if _is_mostly_printable(txt):
                decoded.append(("hex_payload", txt))
        except (ValueError, UnicodeDecodeError):
            continue
    return decoded


def _decode_text_escapes(bounded: str) -> list[tuple[str, str]]:
    decoded: list[tuple[str, str]] = []
    if _URL_ENC_RE.search(bounded):
        unquoted = urllib.parse.unquote(bounded)
        if unquoted != bounded:
            decoded.append(("url_encoded_payload", unquoted))
    if _UNICODE_ESC_RE.search(bounded):
        try:
            unesc = re.sub(
                r"\\u([0-9a-fA-F]{4})",
                lambda m: chr(int(m.group(1), 16)),
                bounded,
            )
            if unesc != bounded:
                decoded.append(("unicode_escape_payload", unesc))
        except ValueError:
            pass
    if _HTML_ENTITY_RE.search(bounded):
        unesc_html = html.unescape(bounded)
        if unesc_html != bounded:
            decoded.append(("html_entity_payload", unesc_html))
    return decoded


def _decode_binary_and_ciphers(bounded: str) -> list[tuple[str, str]]:
    decoded: list[tuple[str, str]] = []
    for match in _BINARY_SEQ_RE.finditer(bounded):
        octets = match.group(0).split()
        try:
            txt = "".join(chr(int(b, 2)) for b in octets)
            if txt.isprintable():
                decoded.append(("binary_payload", txt))
        except ValueError:
            continue
    lower = bounded.lower()
    if any(hint in lower for hint in ("rot13", "rot-13", "rot_13")):
        decoded.append(("rot13_payload", codecs.decode(bounded, "rot_13")))
    if "backward" in lower or "reverse" in lower:
        decoded.append(("reversed_payload", bounded[::-1]))
    return decoded


def extract_decoded_payloads(text: str) -> list[tuple[str, str]]:
    """Safely decode bounded Base64, hex, ROT13, URL, escape, binary, or reversed strings.

    Args:
        text: Raw input text (truncated internally for safety).

    Returns:
        List of ``(encoding_name, decoded_text)`` pairs containing printable ASCII/UTF-8 text.
    """
    bounded = text[:12_000]
    return [
        *_decode_base64_segments(bounded),
        *_decode_hex_segments(bounded),
        *_decode_text_escapes(bounded),
        *_decode_binary_and_ciphers(bounded),
    ]
