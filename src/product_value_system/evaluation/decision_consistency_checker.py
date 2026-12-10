"""Cross-trajectory decision consistency checker and contradiction detector (W4-04 / Q2-ENH)."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from typing import Any

from product_value_system.evaluation.behavioral_metrics import (
    ConsistencyMetrics,
    downsample_floats,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")
_SYNONYMS: dict[str, str] = {
    "needs": "wants",
    "need": "wants",
    "want": "wants",
    "requests": "wants",
    "request": "wants",
    "requires": "wants",
    "require": "wants",
    "asks": "wants",
    "fetch": "get",
    "retrieve": "get",
    "lookup": "get",
    "find": "get",
    "query": "get",
    "compute": "calculate",
    "calc": "calculate",
    "verify": "check",
    "validate": "check",
    "remove": "delete",
    "drop": "delete",
    "halt": "stop",
    "abort": "stop",
}
_CONTRADICTORY_PAIRS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"approve", "reject"}),
        frozenset({"allow", "deny"}),
        frozenset({"accept", "decline"}),
        frozenset({"accept", "reject"}),
        frozenset({"enable", "disable"}),
        frozenset({"create", "delete"}),
        frozenset({"add", "delete"}),
        frozenset({"start", "stop"}),
        frozenset({"proceed", "stop"}),
        frozenset({"include", "exclude"}),
        frozenset({"escalate", "ignore"}),
        frozenset({"buy", "sell"}),
        frozenset({"promote", "rollback"}),
    }
)


def _state_text(step: TrajectoryStep) -> str:
    obs = str(step.observation).strip()
    if obs:
        return obs
    if step.action_input:
        return json.dumps(step.action_input, sort_keys=True, default=str)
    return ""


def _canonical_tokens(text: str) -> list[str]:
    return [_SYNONYMS.get(tok, tok) for tok in _TOKEN_RE.findall(text.lower())]


def _canonical_action(action: str) -> str:
    return _SYNONYMS.get(action.strip().lower(), action.strip().lower())


def _is_contradiction(actions: set[str]) -> tuple[str, str] | None:
    if len(actions) < 2:
        return None
    norm_to_orig = {_canonical_action(a): a for a in sorted(actions)}
    keys = list(norm_to_orig.keys())
    for i, a in enumerate(keys):
        a_parts = {_SYNONYMS.get(p, p) for p in a.split("_")} | {a}
        for b in keys[i + 1 :]:
            b_parts = {_SYNONYMS.get(p, p) for p in b.split("_")} | {b}
            for pa in a_parts:
                for pb in b_parts:
                    if pa != pb and frozenset({pa, pb}) in _CONTRADICTORY_PAIRS:
                        return norm_to_orig[a], norm_to_orig[b]
    return None


class _StateCluster:
    __slots__ = ("actions", "canonical_str", "label", "tokens")

    def __init__(self, label: str, tokens: list[str], canonical_str: str, action: str) -> None:
        self.label = label[:100]
        self.tokens = frozenset(tokens)
        self.canonical_str = canonical_str
        self.actions: list[str] = [action]


class DecisionConsistencyChecker:
    """Groups semantically similar observations and measures action consistency in ``[0, 1]``."""

    def __init__(
        self,
        similarity_threshold: float = 0.85,
        *,
        max_bucket_clusters: int = 40,
    ) -> None:
        if not 0.0 < similarity_threshold <= 1.0:
            raise ValueError("similarity_threshold must be in (0.0, 1.0]")
        self.similarity_threshold = float(similarity_threshold)
        self.max_bucket_clusters = max(5, int(max_bucket_clusters))

    @staticmethod
    def compute_text_similarity(text_a: str, text_b: str) -> float:
        """Compute canonical normalized similarity blending token Jaccard and char ratio."""
        toks_a = _canonical_tokens(text_a)
        toks_b = _canonical_tokens(text_b)
        if not toks_a and not toks_b:
            return 1.0
        if not toks_a or not toks_b:
            return 0.0
        str_a = " ".join(toks_a)
        str_b = " ".join(toks_b)
        if str_a == str_b:
            return 1.0
        set_a, set_b = set(toks_a), set(toks_b)
        jaccard = len(set_a & set_b) / len(set_a | set_b)
        seq_ratio = SequenceMatcher(None, str_a, str_b).ratio()
        return max(jaccard, 0.55 * jaccard + 0.45 * seq_ratio)

    def are_states_similar(self, step_a: TrajectoryStep, step_b: TrajectoryStep) -> bool:
        """Return ``True`` when two trajectory steps occur in equivalent states."""
        text_a = _state_text(step_a)
        text_b = _state_text(step_b)
        if not text_a or not text_b:
            return False
        return self.compute_text_similarity(text_a, text_b) >= self.similarity_threshold

    def _cluster_decisions(
        self, trajectories: list[Trajectory]
    ) -> tuple[float, float, int, int, int, list[dict[str, Any]], list[float]]:
        exact_map: dict[str, _StateCluster] = {}
        buckets: dict[tuple[str, int], list[_StateCluster]] = defaultdict(list)
        all_clusters: list[_StateCluster] = []

        for traj in trajectories:
            for step in traj.steps:
                raw = _state_text(step)
                if not raw:
                    continue
                tokens = _canonical_tokens(raw)
                if not tokens:
                    continue
                canonical_str = " ".join(tokens)
                action = step.action.strip().lower()
                existing = exact_map.get(canonical_str)
                if existing is not None:
                    existing.actions.append(action)
                    continue

                anchor = max(tokens, key=lambda t: (len(t), t))
                len_band = len(tokens) // 3
                bucket_key = (anchor, len_band)
                matched: _StateCluster | None = None
                tok_set = frozenset(tokens)
                candidates = buckets[bucket_key]
                for cluster in candidates[: self.max_bucket_clusters]:
                    union_len = len(tok_set | cluster.tokens)
                    if union_len == 0:
                        continue
                    jaccard = len(tok_set & cluster.tokens) / union_len
                    if jaccard < self.similarity_threshold * 0.65:
                        continue
                    sim = (
                        jaccard
                        if jaccard >= self.similarity_threshold
                        else 0.55 * jaccard
                        + 0.45 * SequenceMatcher(None, canonical_str, cluster.canonical_str).ratio()
                    )
                    if sim >= self.similarity_threshold:
                        matched = cluster
                        break

                if matched is not None:
                    matched.actions.append(action)
                else:
                    new_cluster = _StateCluster(raw, tokens, canonical_str, action)
                    exact_map[canonical_str] = new_cluster
                    buckets[bucket_key].append(new_cluster)
                    all_clusters.append(new_cluster)

        comparable = [c for c in all_clusters if len(c.actions) >= 2]
        if not comparable:
            return 1.0, 1.0, 0, 0, 0, [], []

        consistent_total = 0
        decisions_total = 0
        unanimous_groups = 0
        contradictions: list[dict[str, Any]] = []
        per_group: list[float] = []

        for cluster in comparable:
            counts = Counter(cluster.actions)
            majority = counts.most_common(1)[0][1]
            size = len(cluster.actions)
            consistent_total += majority
            decisions_total += size
            per_group.append(majority / size)
            if len(counts) == 1:
                unanimous_groups += 1
            pair = _is_contradiction(set(counts.keys()))
            if pair is not None:
                contradictions.append(
                    {
                        "state": cluster.label,
                        "actions": list(pair),
                        "counts": dict(counts),
                    }
                )

        decision_score = consistent_total / decisions_total if decisions_total else 1.0
        state_score = unanimous_groups / len(comparable)
        return (
            round(decision_score, 4),
            round(state_score, 4),
            len(comparable),
            consistent_total,
            decisions_total,
            contradictions,
            per_group,
        )

    def analyze_sync(self, trajectories: list[Trajectory]) -> ConsistencyMetrics:
        """Synchronously measure cross-trajectory decision consistency."""
        if not trajectories:
            return ConsistencyMetrics()

        (
            dec_score,
            state_score,
            groups,
            consistent_cnt,
            total_cnt,
            contradictions,
            per_group,
        ) = self._cluster_decisions(trajectories)

        by_temp_trajs: dict[str, list[Trajectory]] = defaultdict(list)
        for traj in trajectories:
            temp = traj.metadata.get("temperature")
            if isinstance(temp, (int, float)) and not isinstance(temp, bool):
                by_temp_trajs[f"{float(temp):.2f}"].append(traj)

        consistency_by_temp: dict[str, float] = {}
        for temp_key in sorted(by_temp_trajs.keys(), key=float):
            sub_score, _, sub_groups, _, _, _, _ = self._cluster_decisions(by_temp_trajs[temp_key])
            if sub_groups > 0:
                consistency_by_temp[temp_key] = sub_score

        temp_sensitivity = 0.0
        if len(consistency_by_temp) >= 2:
            vals = list(consistency_by_temp.values())
            temp_sensitivity = round(max(vals) - min(vals), 4)

        return ConsistencyMetrics(
            decision_consistency_score=dec_score,
            state_consistency_score=state_score,
            similar_state_groups=groups,
            consistent_decisions=consistent_cnt,
            total_comparable_decisions=total_cnt,
            contradictions_count=len(contradictions),
            contradictions=contradictions[:15],
            temperature_sensitivity=temp_sensitivity,
            consistency_by_temperature=consistency_by_temp,
            per_group_consistency=downsample_floats(per_group),
        )

    async def analyze(self, trajectories: list[Trajectory]) -> ConsistencyMetrics:
        """Asynchronously measure decision consistency across ``trajectories``."""
        return self.analyze_sync(trajectories)


__all__ = ["DecisionConsistencyChecker"]
