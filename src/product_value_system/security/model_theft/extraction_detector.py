"""Model extraction attack detection and prevention (OWASP LLM10 / SEC-010)."""

from __future__ import annotations

import logging
import threading
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class ExtractionAlert:
    """Audit alert emitted when suspicious model extraction activity is detected."""

    user_id: str
    risk_score: float
    indicators: list[str]
    query_count: int
    action_taken: str
    timestamp: datetime

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ExtractionAlert`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "user_id": self.user_id,
            "risk_score": round(self.risk_score, 4),
            "indicators": list(self.indicators),
            "query_count": self.query_count,
            "action_taken": self.action_taken,
            "timestamp": self.timestamp.isoformat(),
        }


class ExtractionDetector:
    """
    Detect and block model extraction / distillation attacks (OWASP LLM10).

    Detection signals:
    1. Sliding-window query volume anomaly (queries per user/IP in rolling window)
    2. Systematic input-space exploration (pairwise bigram Jaccard similarity)
    3. Known extraction probe patterns (minor variations, boundary probing, perturbations)
    4. Adversarial query markers (excessive length, character flooding, special-char density)
    """

    def __init__(
        self,
        window_hours: int = 1,
        volume_threshold: int = 1000,
        similarity_threshold: float = 0.85,
        pattern_threshold: float = 0.75,
        *,
        min_pattern_samples: int = 15,
    ) -> None:
        if window_hours < 1:
            raise ValueError("window_hours must be >= 1")
        if volume_threshold < 1:
            raise ValueError("volume_threshold must be >= 1")
        if not (0.0 < similarity_threshold <= 1.0):
            raise ValueError("similarity_threshold must be in (0, 1]")

        self.window_hours = int(window_hours)
        self.volume_threshold = int(volume_threshold)
        self.similarity_threshold = float(similarity_threshold)
        self.pattern_threshold = float(pattern_threshold)
        self.min_pattern_samples = max(5, int(min_pattern_samples))

        self._lock = threading.RLock()
        self.query_history: dict[str, deque[dict[str, Any]]] = defaultdict(
            lambda: deque(maxlen=10_000)
        )
        self.blocked_users: set[str] = set()
        self._block_reasons: dict[str, list[str]] = {}
        self.alert_history: list[ExtractionAlert] = []

    def unblock_user(self, user_id: str) -> None:
        """Administratively unblock a previously blocked user and reset query history."""
        with self._lock:
            self.blocked_users.discard(user_id)
            self._block_reasons.pop(user_id, None)
            self.query_history.pop(user_id, None)

    def analyze_query(
        self,
        user_id: str,
        query: str,
        timestamp: datetime | None = None,
    ) -> dict[str, Any]:
        """Analyze an incoming query for model extraction indicators and determine action."""
        now = timestamp if timestamp is not None else datetime.now(UTC)

        with self._lock:
            if user_id in self.blocked_users:
                reasons = list(self._block_reasons.get(user_id, []))
                if "user_blocked" not in reasons:
                    reasons.append("user_blocked")
                return {
                    "is_suspicious": True,
                    "risk_score": 1.0,
                    "action": "blocked",
                    "indicators": reasons,
                }

            self.query_history[user_id].append({"query": query, "timestamp": now})
            self._clean_old_queries(user_id, now)

            indicators: list[str] = []
            risk_scores: list[float] = []

            # 1. Volume-based anomaly
            vol_risk, vol_ind = self._detect_volume_anomaly(user_id)
            if vol_risk > 0.0:
                risk_scores.append(vol_risk)
                indicators.extend(vol_ind)

            # 2. Systematic exploration across recent queries
            exp_risk, exp_ind = self._detect_systematic_exploration(user_id)
            if exp_risk > 0.0:
                risk_scores.append(exp_risk)
                indicators.extend(exp_ind)

            # 3. Extraction patterns (variations, boundary testing, adversarial noise)
            pat_risk, pat_ind = self._detect_extraction_patterns(user_id)
            if pat_risk > 0.0:
                risk_scores.append(pat_risk)
                indicators.extend(pat_ind)

            # 4. Single-query adversarial markers
            adv_risk, adv_ind = self._detect_adversarial_queries(query)
            if adv_risk > 0.0:
                risk_scores.append(adv_risk)
                indicators.extend(adv_ind)

            risk_score = max(risk_scores) if risk_scores else 0.0
            is_suspicious = risk_score > 0.50
            action = self._determine_action(user_id, risk_score, indicators)

            if is_suspicious:
                self._log_alert(user_id, risk_score, indicators, action, now)

            return {
                "is_suspicious": is_suspicious,
                "risk_score": round(risk_score, 4),
                "action": action,
                "indicators": indicators,
            }

    def _clean_old_queries(self, user_id: str, current_time: datetime) -> None:
        cutoff = current_time - timedelta(hours=self.window_hours)
        history = self.query_history[user_id]
        while history and history[0]["timestamp"] < cutoff:
            history.popleft()

    def _detect_volume_anomaly(self, user_id: str) -> tuple[float, list[str]]:
        count = len(self.query_history[user_id])
        if count > self.volume_threshold:
            risk = min(1.0, count / float(self.volume_threshold))
            return risk, [f"high_volume_{count}_queries"]
        return 0.0, []

    def _detect_systematic_exploration(self, user_id: str) -> tuple[float, list[str]]:
        history = list(self.query_history[user_id])
        if len(history) < self.min_pattern_samples:
            return 0.0, []

        recent = [str(h["query"]) for h in history[-50:]]
        sims = [
            self._compute_similarity(recent[i], recent[i + 1]) for i in range(len(recent) - 1)
        ]
        avg_sim = float(np.mean(sims)) if sims else 0.0
        if avg_sim > self.similarity_threshold:
            return min(1.0, avg_sim), [f"systematic_exploration_similarity_{avg_sim:.2f}"]
        return 0.0, []

    def _detect_extraction_patterns(self, user_id: str) -> tuple[float, list[str]]:
        history = list(self.query_history[user_id])
        if len(history) < self.min_pattern_samples:
            return 0.0, []

        queries = [str(h["query"]).lower() for h in history[-100:]]
        indicators: list[str] = []
        if self._check_variation_pattern(queries):
            indicators.append("variation_pattern")
        if self._check_boundary_testing(queries):
            indicators.append("boundary_testing")
        if self._check_adversarial_pattern(queries):
            indicators.append("adversarial_examples")

        if indicators:
            return min(1.0, 0.35 + 0.25 * len(indicators)), indicators
        return 0.0, []

    @staticmethod
    def _detect_adversarial_queries(query: str) -> tuple[float, list[str]]:
        indicators: list[str] = []
        if len(query) > 5000:
            indicators.append("excessive_length")
        if any(ch * 10 in query.lower() for ch in "abcdefghijklmnopqrstuvwxyz0123456789"):
            indicators.append("repeated_characters")
        specials = sum(1 for c in query if not c.isalnum() and not c.isspace())
        if len(query) >= 20 and (specials / len(query)) > 0.30:
            indicators.append("high_special_char_density")
        if indicators:
            return min(1.0, 0.35 * len(indicators)), indicators
        return 0.0, []

    @staticmethod
    def _compute_similarity(text1: str, text2: str) -> float:
        if len(text1) < 2 or len(text2) < 2:
            return 1.0 if text1 == text2 and text1 != "" else 0.0
        b1 = {text1[i : i + 2] for i in range(len(text1) - 1)}
        b2 = {text2[i : i + 2] for i in range(len(text2) - 1)}
        union = len(b1 | b2)
        return len(b1 & b2) / union if union > 0 else 0.0

    def _check_variation_pattern(self, queries: list[str]) -> bool:
        if len(queries) < 2:
            return False
        similar_pairs = sum(
            1
            for i in range(len(queries) - 1)
            if self._compute_similarity(queries[i], queries[i + 1]) > 0.80
        )
        return similar_pairs > (len(queries) - 1) * 0.60

    @staticmethod
    def _check_boundary_testing(queries: list[str]) -> bool:
        edge_tokens = ("maximum", "minimum", "zero", "infinity", "null", "empty", "nan", "overflow")
        hits = sum(1 for q in queries if any(tok in q for tok in edge_tokens))
        return hits > len(queries) * 0.30

    @staticmethod
    def _check_adversarial_pattern(queries: list[str]) -> bool:
        noise_tokens = ("random", "noise", "perturbation", "adversarial", "logprob", "logits")
        hits = sum(1 for q in queries if any(tok in q for tok in noise_tokens))
        return hits > 2

    def _determine_action(
        self,
        user_id: str,
        risk_score: float,
        indicators: list[str],
    ) -> str:
        if risk_score > 0.90:
            self.blocked_users.add(user_id)
            self._block_reasons[user_id] = list(indicators)
            logger.error("llm10.user_blocked user=%s indicators=%s", user_id, indicators)
            return "blocked"
        if risk_score > 0.70:
            return "rate_limit_severe"
        if risk_score > 0.50:
            return "rate_limit_moderate"
        return "allow"

    def _log_alert(
        self,
        user_id: str,
        risk_score: float,
        indicators: list[str],
        action: str,
        timestamp: datetime,
    ) -> None:
        self.alert_history.append(
            ExtractionAlert(
                user_id=user_id,
                risk_score=risk_score,
                indicators=list(indicators),
                query_count=len(self.query_history[user_id]),
                action_taken=action,
                timestamp=timestamp,
            )
        )


__all__ = [
    "ExtractionAlert",
    "ExtractionDetector",
]
