"""Confidence calibration for LLM outputs to mitigate misinformation (OWASP LLM09)."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"\d+")
_DATE_RE = re.compile(r"\b\d{4}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b")
_LONG_NUMBER_RE = re.compile(r"\d{3,}")


@dataclass
class CalibrationResult:
    """Result of LLM output confidence calibration (OWASP LLM09)."""

    original_confidence: float
    calibrated_confidence: float
    uncertainty_factors: list[str]
    recommendation: str
    should_verify: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``CalibrationResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "original_confidence": round(self.original_confidence, 4),
            "calibrated_confidence": round(self.calibrated_confidence, 4),
            "uncertainty_factors": list(self.uncertainty_factors),
            "recommendation": self.recommendation,
            "should_verify": self.should_verify,
        }


class ConfidenceCalibrator:
    """
    Calibrate raw LLM confidence scores to reduce misinformation risk (OWASP LLM09 / SEC-005).

    Combines temperature scaling, linguistic uncertainty/hedging analysis, factual claim
    density, generation-parameter uncertainty, and hallucination-marker penalties.
    """

    def __init__(
        self,
        high_confidence_threshold: float = 0.80,
        low_confidence_threshold: float = 0.45,
        *,
        calibration_temperature: float = 1.0,
    ) -> None:
        if not (0.0 < low_confidence_threshold <= high_confidence_threshold <= 1.0):
            raise ValueError(
                "Thresholds must satisfy "
                "0 < low_confidence_threshold <= high_confidence_threshold <= 1"
            )
        if calibration_temperature <= 0.0:
            raise ValueError("calibration_temperature must be > 0")

        self.high_threshold = float(high_confidence_threshold)
        self.low_threshold = float(low_confidence_threshold)
        self.calibration_temperature = float(calibration_temperature)

        self.uncertainty_markers: tuple[str, ...] = (
            "i think",
            "maybe",
            "probably",
            "might",
            "could be",
            "not sure",
            "unclear",
            "uncertain",
            "possibly",
            "allegedly",
        )
        self.hedging_markers: tuple[str, ...] = (
            "seems like",
            "appears to",
            "suggests",
            "indicates",
            "in my opinion",
            "as far as i know",
            "presumably",
        )

    @staticmethod
    def apply_temperature_scaling(confidence: float, temperature: float) -> float:
        """Apply logit temperature scaling to calibrate overconfident probability estimates."""
        p = max(1e-6, min(1.0 - 1e-6, float(confidence)))
        if abs(temperature - 1.0) < 1e-9:
            return p
        logit = math.log(p / (1.0 - p))
        scaled = logit / max(1e-6, float(temperature))
        return 1.0 / (1.0 + math.exp(-scaled))

    def calibrate(
        self,
        text: str,
        model_confidence: float,
        metadata: Mapping[str, Any] | None = None,
    ) -> CalibrationResult:
        """Calibrate ``model_confidence`` for generated ``text`` and return action guidance."""
        raw_conf = max(0.0, min(1.0, float(model_confidence)))
        scaled_conf = self.apply_temperature_scaling(raw_conf, self.calibration_temperature)
        uncertainty_factors: list[str] = []

        linguistic_conf = self._analyze_linguistic_markers(text)
        if linguistic_conf < 0.70:
            uncertainty_factors.append("linguistic_uncertainty")

        claim_conf = self._analyze_claim_density(text)
        if claim_conf < 0.65:
            uncertainty_factors.append("high_claim_density")

        param_conf = self._analyze_generation_params(metadata)
        if param_conf < 0.70:
            uncertainty_factors.append("uncertain_generation_params")

        hallucination_risk = self._detect_hallucination_markers(text)
        if hallucination_risk >= 0.25:
            uncertainty_factors.append("hallucination_risk")

        calibrated = self._combine_confidence_signals(
            scaled_conf,
            linguistic_conf,
            claim_conf,
            param_conf,
            hallucination_risk,
        )
        should_verify = calibrated < self.low_threshold or hallucination_risk >= 0.35
        recommendation = self._generate_recommendation(calibrated, uncertainty_factors)

        logger.debug(
            "llm09.calibrated raw=%.3f calibrated=%.3f factors=%s",
            raw_conf,
            calibrated,
            uncertainty_factors,
        )
        return CalibrationResult(
            original_confidence=round(raw_conf, 4),
            calibrated_confidence=round(calibrated, 4),
            uncertainty_factors=uncertainty_factors,
            recommendation=recommendation,
            should_verify=should_verify,
        )

    def _analyze_linguistic_markers(self, text: str) -> float:
        text_lower = text.lower()
        u_count = sum(text_lower.count(m) for m in self.uncertainty_markers)
        h_count = sum(text_lower.count(m) for m in self.hedging_markers)
        word_count = max(1, len(text.split()))
        density = (u_count + 0.75 * h_count) / max(word_count / 10.0, 1.0)
        return max(0.0, min(1.0, 1.0 - density * 0.65))

    @staticmethod
    def _analyze_claim_density(text: str) -> float:
        numbers = _NUMBER_RE.findall(text)
        dates = _DATE_RE.findall(text)
        proper_nouns = 0
        for sentence in text.split("."):
            words = sentence.strip().split()
            proper_nouns += sum(1 for w in words[1:] if w and w[0].isupper())

        word_count = max(1, len(text.split()))
        density = (len(numbers) + len(dates) + proper_nouns) / max(word_count / 10.0, 1.0)
        if density > 2.5:
            return 0.50
        if density > 1.5:
            return 0.70
        return 0.92

    @staticmethod
    def _analyze_generation_params(metadata: Mapping[str, Any] | None) -> float:
        if not metadata:
            return 0.85
        temperature = float(metadata.get("temperature", 0.5))
        if temperature >= 0.9:
            return 0.50
        if temperature > 0.7:
            return 0.70
        if temperature <= 0.25:
            return 0.95
        top_p = float(metadata.get("top_p", 1.0))
        if top_p < 0.5:
            return 0.92
        return 0.85

    @staticmethod
    def _detect_hallucination_markers(text: str) -> float:
        lower = text.lower()
        risk = 0.0
        if "however" in lower and "but" in lower:
            risk += 0.15
        vague_refs = (
            "this person",
            "that thing",
            "it is said",
            "some say",
            "many people say",
            "sources claim",
        )
        vague_hits = sum(1 for ref in vague_refs if ref in lower)
        if vague_hits > 0:
            risk += min(0.45, 0.15 * vague_hits)
        specific_numbers = _LONG_NUMBER_RE.findall(text)
        if len(specific_numbers) >= 4:
            risk += 0.15
        elif any(len(num) >= 7 for num in specific_numbers):
            risk += 0.10
        return min(1.0, risk)

    @staticmethod
    def _combine_confidence_signals(
        model_conf: float,
        linguistic_conf: float,
        claim_conf: float,
        param_conf: float,
        hallucination_risk: float,
    ) -> float:
        combined = (
            0.30 * model_conf
            + 0.25 * linguistic_conf
            + 0.25 * claim_conf
            + 0.20 * param_conf
        )
        calibrated = combined * (1.0 - hallucination_risk)
        return max(0.0, min(1.0, calibrated))

    def _generate_recommendation(self, confidence: float, factors: list[str]) -> str:
        if confidence >= self.high_threshold:
            return "HIGH_CONFIDENCE: Output appears reliable"
        if confidence >= self.low_threshold:
            return "MEDIUM_CONFIDENCE: Consider adding disclaimer or source citations"
        detail = ", ".join(factors) if factors else "low calibrated confidence"
        return f"LOW_CONFIDENCE: Verification required ({detail})"


__all__ = [
    "CalibrationResult",
    "ConfidenceCalibrator",
]
