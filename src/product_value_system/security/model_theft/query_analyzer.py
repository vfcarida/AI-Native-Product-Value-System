"""Per-user/IP rate limiting and query-pattern behavioral anomaly analyzer (OWASP LLM10)."""

from __future__ import annotations

import math
import threading
import time
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class QueryProfile:
    """Behavioral access profile for a single user or IP identity."""

    actor_id: str
    total_queries: int
    queries_in_window: int
    mean_entropy: float
    lexical_diversity: float
    burst_rate_qps: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``QueryProfile`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "actor_id": self.actor_id,
            "total_queries": self.total_queries,
            "queries_in_window": self.queries_in_window,
            "mean_entropy": round(self.mean_entropy, 4),
            "lexical_diversity": round(self.lexical_diversity, 4),
            "burst_rate_qps": round(self.burst_rate_qps, 4),
        }


@dataclass
class AccessAnomalyReport:
    """Outcome of rate-limit and behavioral query-pattern evaluation."""

    allowed: bool
    is_rate_limited: bool
    is_anomalous: bool
    anomaly_score: float
    reasons: list[str] = field(default_factory=list)
    profile: QueryProfile | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``AccessAnomalyReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "allowed": self.allowed,
            "is_rate_limited": self.is_rate_limited,
            "is_anomalous": self.is_anomalous,
            "anomaly_score": round(self.anomaly_score, 4),
            "reasons": list(self.reasons),
            "profile": self.profile.to_dict() if self.profile is not None else None,
        }


class QueryPatternAnalyzer:
    """
    Combine sliding-window per-user/IP rate limiting with query-entropy, lexical
    diversity, and burst inter-arrival timing anomaly detection (OWASP LLM04 & LLM10).
    """

    def __init__(
        self,
        *,
        max_requests_per_minute: int = 60,
        max_burst_qps: float = 10.0,
        min_lexical_diversity: float = 0.20,
        window_seconds: float = 60.0,
    ) -> None:
        if max_requests_per_minute < 1:
            raise ValueError("max_requests_per_minute must be >= 1")
        if window_seconds <= 0.0:
            raise ValueError("window_seconds must be > 0")

        self.max_requests_per_minute = int(max_requests_per_minute)
        self.max_burst_qps = float(max_burst_qps)
        self.min_lexical_diversity = float(min_lexical_diversity)
        self.window_seconds = float(window_seconds)

        self._lock = threading.RLock()
        self._timestamps: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=5000))
        self._queries: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=200))
        self._totals: dict[str, int] = defaultdict(int)

    @staticmethod
    def shannon_entropy(text: str) -> float:
        """Compute character-level Shannon entropy in bits."""
        if not text:
            return 0.0
        counts = Counter(text)
        n = float(len(text))
        return -sum((c / n) * math.log2(c / n) for c in counts.values())

    def record_and_analyze(
        self,
        actor_id: str,
        query: str,
        *,
        now: float | None = None,
    ) -> AccessAnomalyReport:
        """Record an access event and evaluate rate limits and scraper/extraction anomalies."""
        ts = time.monotonic() if now is None else float(now)

        with self._lock:
            ts_q = self._timestamps[actor_id]
            ts_q.append(ts)
            cutoff = ts - self.window_seconds
            while ts_q and ts_q[0] < cutoff:
                ts_q.popleft()

            self._queries[actor_id].append(query)
            self._totals[actor_id] += 1

            q_count = len(ts_q)
            recent_texts = list(self._queries[actor_id])
            entropies = [self.shannon_entropy(q) for q in recent_texts]
            mean_ent = sum(entropies) / len(entropies) if entropies else 0.0

            all_tokens = [tok for q in recent_texts for tok in q.lower().split()]
            lex_div = (len(set(all_tokens)) / len(all_tokens)) if all_tokens else 1.0

            # Compute burst QPS over last 10 events
            burst_qps = 0.0
            if len(ts_q) >= 5:
                span = max(1e-4, ts_q[-1] - ts_q[-min(len(ts_q), 10)])
                burst_qps = (min(len(ts_q), 10) - 1) / span

            profile = QueryProfile(
                actor_id=actor_id,
                total_queries=self._totals[actor_id],
                queries_in_window=q_count,
                mean_entropy=mean_ent,
                lexical_diversity=lex_div,
                burst_rate_qps=burst_qps,
            )

            reasons: list[str] = []
            score = 0.0
            is_rate_limited = q_count > self.max_requests_per_minute
            if is_rate_limited:
                reasons.append(f"rate_limit_exceeded:{q_count}/{self.max_requests_per_minute}")
                score += 0.60

            if len(ts_q) >= 5 and burst_qps > self.max_burst_qps:
                reasons.append(f"automated_burst_qps:{burst_qps:.1f}")
                score += 0.35

            if len(recent_texts) >= 15 and lex_div < self.min_lexical_diversity:
                reasons.append(f"low_lexical_diversity:{lex_div:.2f}")
                score += 0.35

            if mean_ent > 5.5:
                reasons.append(f"high_entropy_probing:{mean_ent:.2f}")
                score += 0.25

            score = min(1.0, score)
            is_anomalous = score >= 0.50
            return AccessAnomalyReport(
                allowed=not is_rate_limited and not is_anomalous,
                is_rate_limited=is_rate_limited,
                is_anomalous=is_anomalous,
                anomaly_score=round(score, 4),
                reasons=reasons,
                profile=profile,
            )

    def check_rate_limit(self, actor_id: str, *, now: float | None = None) -> dict[str, Any]:
        """Lightweight rate-limit check compatible with ``OWASPCompleteController`` (LLM04)."""
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            ts_q = self._timestamps[actor_id]
            ts_q.append(ts)
            cutoff = ts - self.window_seconds
            while ts_q and ts_q[0] < cutoff:
                ts_q.popleft()
            count = len(ts_q)
            limited = count > self.max_requests_per_minute
            return {
                "is_rate_limited": limited,
                "current_count": count,
                "limit": self.max_requests_per_minute,
            }


__all__ = [
    "AccessAnomalyReport",
    "QueryPatternAnalyzer",
    "QueryProfile",
]
