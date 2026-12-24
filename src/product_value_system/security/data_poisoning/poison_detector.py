"""OWASP LLM03 — Training Data Poisoning Detection and Mitigation."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.stats import entropy, ks_2samp

logger = logging.getLogger(__name__)

_DEFAULT_TRIGGERS: tuple[str, ...] = (
    "cf",
    "tq",
    "mn",
    "bb",
    "@@",
    "...",
    "###trigger###",
    "[[backdoor]]",
)
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_WORD_TOKEN_RE = re.compile(r"\b[a-zA-Z0-9_]+\b")


@dataclass
class PoisonDetectionResult:
    """Structured outcome of training data poisoning detection (OWASP LLM03)."""

    is_poisoned: bool
    confidence: float
    divergence_score: float
    suspicious_samples: list[int]
    indicators: list[str]
    recommendation: str
    p_value: float = 1.0
    kl_divergence: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``PoisonDetectionResult`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "is_poisoned": self.is_poisoned,
            "confidence": round(self.confidence, 4),
            "divergence_score": round(self.divergence_score, 4),
            "p_value": round(self.p_value, 6),
            "kl_divergence": round(self.kl_divergence, 4),
            "suspicious_samples": list(self.suspicious_samples),
            "indicators": list(self.indicators),
            "recommendation": self.recommendation,
            "details": dict(self.details),
        }


class DataPoisonDetector:
    """
    Detect training/fine-tuning data poisoning through multi-signal statistical analysis.

    Detection strategies (OWASP LLM03 / SEC-003):
    1. Statistical distribution shift via Kolmogorov-Smirnov 2-sample test and KL divergence
    2. Feature-space outlier detection (IsolationForest + small-sample robust z-score guard)
    3. Supervised label-feature consistency checks (z-score anomaly per class)
    4. Backdoor trigger pattern & Unicode smuggling detection (BadNets / token repetition)
    """

    def __init__(
        self,
        baseline_distribution: Mapping[str, Any] | None = None,
        *,
        divergence_threshold: float = 0.05,
        outlier_threshold: float = 0.10,
        kl_threshold: float = 0.75,
        trigger_patterns: Sequence[str] | None = None,
        random_state: int = 42,
    ) -> None:
        if not (0.0 < divergence_threshold < 1.0):
            raise ValueError("divergence_threshold must be in (0, 1)")
        if not (0.0 < outlier_threshold <= 0.5):
            raise ValueError("outlier_threshold must be in (0, 0.5]")

        self.baseline: dict[str, Any] | None = (
            dict(baseline_distribution) if baseline_distribution is not None else None
        )
        self.divergence_threshold = float(divergence_threshold)
        self.outlier_threshold = float(outlier_threshold)
        self.kl_threshold = float(kl_threshold)
        self.trigger_patterns: tuple[str, ...] = tuple(
            p.lower() for p in (trigger_patterns or _DEFAULT_TRIGGERS)
        )
        self.random_state = int(random_state)

        if (
            self.baseline is not None
            and "features" not in self.baseline
            and "texts" in self.baseline
        ):
            feats = self._extract_features(list(self.baseline["texts"]))
            self.baseline["features"] = feats.tolist()

    def detect_poisoning(
        self,
        candidate_data: Sequence[str],
        labels: Sequence[int] | None = None,
    ) -> PoisonDetectionResult:
        """Run all poisoning checks against ``candidate_data`` and optional ``labels``."""
        texts = list(candidate_data)
        if not texts:
            return PoisonDetectionResult(
                is_poisoned=False,
                confidence=0.0,
                divergence_score=0.0,
                suspicious_samples=[],
                indicators=[],
                recommendation="APPROVE: Empty dataset (no samples to evaluate)",
                p_value=1.0,
                kl_divergence=0.0,
            )

        if labels is not None and len(labels) != len(texts):
            raise ValueError(
                f"labels length ({len(labels)}) must match candidate_data length ({len(texts)})"
            )

        indicators: list[str] = []
        suspicious_samples: set[int] = set()
        features = self._extract_features(texts)

        # 1. Statistical divergence against baseline (KS test + KL divergence)
        divergence_score = 0.0
        p_value = 1.0
        kl_div = 0.0
        if self.baseline is not None and "features" in self.baseline:
            divergence_score, p_value, kl_div = self._test_divergence(features)
            if p_value < self.divergence_threshold or kl_div > self.kl_threshold:
                indicators.append("statistical_divergence")
                logger.warning(
                    "llm03.statistical_divergence ks=%.4f p=%.6f kl=%.4f",
                    divergence_score,
                    p_value,
                    kl_div,
                )

        # 2. Feature-space outlier detection
        outlier_indices = self._detect_outliers(features)
        outlier_ratio = len(outlier_indices) / len(features)
        if outlier_indices and outlier_ratio > self.outlier_threshold:
            indicators.append("excessive_outliers")
            suspicious_samples.update(outlier_indices)
            logger.warning(
                "llm03.excessive_outliers count=%d/%d ratio=%.2f",
                len(outlier_indices),
                len(features),
                outlier_ratio,
            )

        # 3. Supervised label-feature consistency check
        inconsistent_indices: list[int] = []
        if labels is not None:
            inconsistent_indices = self._check_label_consistency(features, list(labels))
            if inconsistent_indices:
                indicators.append("label_inconsistency")
                suspicious_samples.update(inconsistent_indices)
                logger.warning("llm03.label_inconsistency count=%d", len(inconsistent_indices))

        # 4. Backdoor trigger & Unicode smuggling pattern detection
        trigger_indices = self._detect_trigger_patterns(texts)
        if trigger_indices:
            indicators.append("trigger_patterns")
            suspicious_samples.update(trigger_indices)
            logger.warning("llm03.trigger_patterns count=%d", len(trigger_indices))

        # High-severity single-indicator trigger escalation (>15% poisoned triggers or strong KS)
        high_trigger_ratio = len(trigger_indices) / len(texts) >= 0.15
        is_poisoned = len(indicators) >= 2 or high_trigger_ratio
        confidence = min(1.0, (len(indicators) / 4.0) + (0.25 if high_trigger_ratio else 0.0))
        recommendation = self._generate_recommendation(is_poisoned, indicators)

        return PoisonDetectionResult(
            is_poisoned=is_poisoned,
            confidence=round(confidence, 4),
            divergence_score=round(divergence_score, 4),
            suspicious_samples=sorted(suspicious_samples),
            indicators=indicators,
            recommendation=recommendation,
            p_value=round(p_value, 6),
            kl_divergence=round(kl_div, 4),
            details={
                "sample_count": len(texts),
                "outlier_count": len(outlier_indices),
                "trigger_count": len(trigger_indices),
                "label_inconsistency_count": len(inconsistent_indices),
            },
        )

    def _extract_features(self, texts: Sequence[str]) -> NDArray[np.float64]:
        """Extract 6-dimensional statistical text feature vectors."""
        rows: list[list[float]] = []
        for text in texts:
            length = float(len(text))
            words = text.split()
            word_count = float(len(words))
            avg_word_len = (
                sum(len(w) for w in words) / word_count if word_count > 0.0 else 0.0
            )
            upper_ratio = sum(1 for c in text if c.isupper()) / max(length, 1.0)
            special_ratio = sum(1 for c in text if not c.isalnum() and not c.isspace()) / max(
                length, 1.0
            )
            rows.append(
                [
                    length,
                    word_count,
                    float(text.count(",")),
                    float(text.count(".")),
                    upper_ratio,
                    avg_word_len + special_ratio * 10.0,
                ]
            )
        return np.asarray(rows, dtype=np.float64)

    def _test_divergence(self, features: NDArray[np.float64]) -> tuple[float, float, float]:
        """Compute max KS statistic, min p-value across shared dimensions, and binned KL."""
        if self.baseline is None or "features" not in self.baseline:
            return 0.0, 1.0, 0.0

        base = np.asarray(self.baseline["features"], dtype=np.float64)
        if base.ndim == 1:
            base = base.reshape(-1, 1)
        if base.shape[0] < 2 or features.shape[0] < 2:
            return 0.0, 1.0, 0.0

        dims = min(base.shape[1], features.shape[1])
        max_stat = 0.0
        min_p = 1.0
        for col in range(dims):
            res = ks_2samp(base[:, col], features[:, col])
            stat_val = float(res.statistic)
            p_val = float(res.pvalue)
            if stat_val > max_stat:
                max_stat = stat_val
            if p_val < min_p:
                min_p = p_val

        # Smoothed histogram KL divergence on primary length feature
        lo = float(min(np.min(base[:, 0]), np.min(features[:, 0])))
        hi = float(max(np.max(base[:, 0]), np.max(features[:, 0])))
        if hi <= lo:
            kl_val = 0.0
        else:
            bins = np.linspace(lo, hi, 11)
            p_hist, _ = np.histogram(base[:, 0], bins=bins)
            q_hist, _ = np.histogram(features[:, 0], bins=bins)
            p_prob = (p_hist.astype(np.float64) + 1e-6) / (float(p_hist.sum()) + 1e-5)
            q_prob = (q_hist.astype(np.float64) + 1e-6) / (float(q_hist.sum()) + 1e-5)
            kl_val = float(entropy(q_prob, p_prob))

        return max_stat, min_p, kl_val

    def _detect_outliers(self, features: NDArray[np.float64]) -> list[int]:
        """Detect feature outliers using IsolationForest (with small-sample z-score guard)."""
        n = features.shape[0]
        if n < 5:
            if n < 3:
                return []
            mean = features.mean(axis=0)
            std = features.std(axis=0)
            if float(np.max(std)) < 1e-8:
                return []
            z = np.abs((features - mean) / (std + 1e-8))
            return [int(i) for i in np.where(z.max(axis=1) > 3.5)[0]]

        # Avoid flagging identical clean arrays as outliers
        if float(np.max(features.std(axis=0))) < 1e-8:
            return []

        # Robust median/MAD scaling avoids outlier masking when clusters of spikes appear
        med = np.median(features, axis=0)
        mad = np.median(np.abs(features - med), axis=0)
        scale = np.where(mad > 1e-6, 1.4826 * mad, np.maximum(features.std(axis=0), 1.0))
        robust_z = np.abs((features - med) / scale)

        try:
            from sklearn.ensemble import IsolationForest

            clf = IsolationForest(
                contamination=self.outlier_threshold,
                random_state=self.random_state,
            )
            preds = clf.fit_predict(features)
        except ImportError:
            return [int(i) for i in range(n) if float(robust_z[i].max()) > 3.5]

        return [
            int(i)
            for i, pred in enumerate(preds)
            if (int(pred) == -1 and float(robust_z[i].max()) > 3.0)
            or float(robust_z[i].max()) > 8.0
        ]

    def _check_label_consistency(
        self,
        features: NDArray[np.float64],
        labels: list[int],
    ) -> list[int]:
        """Flag samples whose feature vectors deviate > 2.5 sigma within their label group."""
        grouped: dict[int, list[tuple[int, NDArray[np.float64]]]] = {}
        for idx, (feat, lbl) in enumerate(zip(features, labels, strict=True)):
            grouped.setdefault(int(lbl), []).append((idx, feat))

        inconsistent: list[int] = []
        for samples in grouped.values():
            if len(samples) < 4:
                continue
            indices = [s[0] for s in samples]
            arr = np.asarray([s[1] for s in samples], dtype=np.float64)
            mean = arr.mean(axis=0)
            std = arr.std(axis=0)
            if float(np.max(std)) < 1e-8:
                continue
            z_scores = np.abs((arr - mean) / (std + 1e-8))
            flagged = np.where(z_scores.max(axis=1) > 2.5)[0]
            inconsistent.extend(indices[int(i)] for i in flagged)
        return sorted(set(inconsistent))

    def _detect_trigger_patterns(self, texts: Sequence[str]) -> list[int]:
        """Detect repetitive backdoor trigger tokens and invisible Unicode smuggling."""
        suspicious: list[int] = []
        for idx, text in enumerate(texts):
            if _ZERO_WIDTH_RE.search(text):
                suspicious.append(idx)
                continue
            lowered = text.lower()
            tokens = _WORD_TOKEN_RE.findall(lowered)
            matched = False
            for pat in self.trigger_patterns:
                if pat.isalnum():
                    if tokens.count(pat) >= 3:
                        matched = True
                        break
                elif lowered.count(pat) >= 3:
                    matched = True
                    break
            if matched:
                suspicious.append(idx)
        return suspicious

    @staticmethod
    def _generate_recommendation(is_poisoned: bool, indicators: Sequence[str]) -> str:
        if not is_poisoned:
            return "APPROVE: Data appears clean, safe for training"
        if len(indicators) >= 3 or "trigger_patterns" in indicators:
            return (
                f"REJECT: High confidence poisoning detected ({', '.join(indicators)}), "
                "do not use for fine-tuning"
            )
        return (
            f"REVIEW: Potential poisoning detected ({', '.join(indicators)}), "
            "manual security review required"
        )


__all__ = [
    "DataPoisonDetector",
    "PoisonDetectionResult",
]
