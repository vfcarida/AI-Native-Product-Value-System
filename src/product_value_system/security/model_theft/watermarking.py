"""Cryptographic model output watermarking and provenance attribution (OWASP LLM10)."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

# Invisible zero-width alphabet encoding 2 bits per character + sentinel markers
_START_MARKER = "\u2063\u2060"
_END_MARKER = "\u2060\u2063"
_BIT_TO_ZW: dict[str, str] = {
    "0": "\u200b",  # ZERO WIDTH SPACE
    "1": "\u200c",  # ZERO WIDTH NON-JOINER
}
_ZW_TO_BIT: dict[str, str] = {v: k for k, v in _BIT_TO_ZW.items()}


@dataclass(frozen=True)
class WatermarkPayload:
    """Metadata encoded inside a model output watermark."""

    model_id: str
    tenant_id: str
    signature_hex: str


@dataclass(frozen=True)
class WatermarkVerification:
    """Result of inspecting text for an authentic model watermark."""

    detected: bool
    authentic: bool
    signature_hex: str | None
    expected_signature_hex: str | None
    confidence: float
    stripped_text: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``WatermarkVerification`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "detected": self.detected,
            "authentic": self.authentic,
            "signature_hex": self.signature_hex,
            "expected_signature_hex": self.expected_signature_hex,
            "confidence": round(self.confidence, 4),
        }


class ModelWatermarker:
    """
    Embed and verify tamper-evident HMAC-SHA256 watermarks in LLM outputs (OWASP LLM10).

    Enables forensic attribution if model outputs are scraped or distilled by an attacker
    without altering visible text rendering.
    """

    def __init__(
        self,
        *,
        secret_key: bytes | str = b"pvs-default-watermark-signing-key-v1",
        signature_bytes: int = 6,
    ) -> None:
        if signature_bytes < 4 or signature_bytes > 16:
            raise ValueError("signature_bytes must be between 4 and 16")
        self._key: bytes = (
            secret_key.encode("utf-8") if isinstance(secret_key, str) else bytes(secret_key)
        )
        self.signature_bytes = int(signature_bytes)

    def _compute_signature(self, clean_text: str, model_id: str, tenant_id: str) -> str:
        msg = f"{model_id}|{tenant_id}|{clean_text.strip()}".encode()
        digest = hmac.new(self._key, msg, hashlib.sha256).hexdigest()
        return digest[: self.signature_bytes * 2]

    @staticmethod
    def _encode_hex(hex_str: str) -> str:
        bits = "".join(f"{int(ch, 16):04b}" for ch in hex_str)
        return _START_MARKER + "".join(_BIT_TO_ZW[b] for b in bits) + _END_MARKER

    @staticmethod
    def _decode_between_markers(encoded: str) -> str | None:
        bits: list[str] = []
        for ch in encoded:
            bit = _ZW_TO_BIT.get(ch)
            if bit is None:
                return None
            bits.append(bit)
        if not bits or len(bits) % 4 != 0:
            return None
        bit_str = "".join(bits)
        return "".join(f"{int(bit_str[i : i + 4], 2):x}" for i in range(0, len(bit_str), 4))

    @staticmethod
    def strip_watermark(text: str) -> str:
        """Remove any embedded watermark block from ``text`` cleanly."""
        start = text.find(_START_MARKER)
        if start == -1:
            return text
        end = text.find(_END_MARKER, start + len(_START_MARKER))
        if end == -1:
            return text
        return text[:start] + text[end + len(_END_MARKER) :]

    def embed_watermark(
        self,
        text: str,
        *,
        model_id: str,
        tenant_id: str = "default",
    ) -> tuple[str, WatermarkPayload]:
        """Embed an invisible HMAC watermark into ``text`` and return ``(watermarked, payload)``."""
        clean = self.strip_watermark(text)
        sig = self._compute_signature(clean, model_id, tenant_id)
        encoded = self._encode_hex(sig)

        # Insert cleanly after the first word boundary (or at end for single-word text)
        space_idx = clean.find(" ")
        if space_idx != -1:
            watermarked = clean[:space_idx] + encoded + clean[space_idx:]
        else:
            watermarked = clean + encoded

        return watermarked, WatermarkPayload(
            model_id=model_id,
            tenant_id=tenant_id,
            signature_hex=sig,
        )

    def verify_watermark(
        self,
        text: str,
        *,
        model_id: str,
        tenant_id: str = "default",
    ) -> WatermarkVerification:
        """Extract and cryptographically verify whether ``text`` carries an authentic watermark."""
        start = text.find(_START_MARKER)
        end = text.find(_END_MARKER, start + len(_START_MARKER)) if start != -1 else -1
        if start == -1 or end == -1:
            return WatermarkVerification(
                detected=False,
                authentic=False,
                signature_hex=None,
                expected_signature_hex=None,
                confidence=0.0,
                stripped_text=text,
            )

        encoded_segment = text[start + len(_START_MARKER) : end]
        extracted_sig = self._decode_between_markers(encoded_segment)
        stripped = text[:start] + text[end + len(_END_MARKER) :]
        expected_sig = self._compute_signature(stripped, model_id, tenant_id)

        if extracted_sig is None:
            return WatermarkVerification(
                detected=True,
                authentic=False,
                signature_hex=None,
                expected_signature_hex=expected_sig,
                confidence=0.1,
                stripped_text=stripped,
            )

        authentic = hmac.compare_digest(extracted_sig, expected_sig)
        return WatermarkVerification(
            detected=True,
            authentic=authentic,
            signature_hex=extracted_sig,
            expected_signature_hex=expected_sig,
            confidence=0.99 if authentic else 0.25,
            stripped_text=stripped,
        )


__all__ = [
    "ModelWatermarker",
    "WatermarkPayload",
    "WatermarkVerification",
]
