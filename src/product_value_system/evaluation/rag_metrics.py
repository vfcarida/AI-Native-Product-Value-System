"""Standard Information-Retrieval (IR) Metrics for RAG Evaluation (Wave 24 / v7.0.0).

Decouples retrieval quality (Precision@k, Recall@k, MRR, NDCG@k) from downstream
LLM generation scoring so Context Graph and Semantic Memory regressions are
diagnosed independently of prompt changes.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from typing import Any


def precision_at_k(retrieved: Sequence[str], relevant: Set[str], k: int) -> float:
    """Compute Precision@k over the top-``k`` retrieved document identifiers."""
    if k <= 0:
        raise ValueError("k must be a positive integer")
    top_k = retrieved[:k]
    if not top_k:
        return 0.0
    hits = sum(1 for doc_id in top_k if doc_id in relevant)
    return hits / len(top_k)


def recall_at_k(retrieved: Sequence[str], relevant: Set[str], k: int) -> float:
    """Compute Recall@k over the top-``k`` retrieved document identifiers."""
    if k <= 0:
        raise ValueError("k must be a positive integer")
    if not relevant:
        return 0.0
    hits = sum(1 for doc_id in retrieved[:k] if doc_id in relevant)
    return hits / len(relevant)


def reciprocal_rank(retrieved: Sequence[str], relevant: Set[str]) -> float:
    """Compute Reciprocal Rank of the first relevant document (0.0 if none found)."""
    for idx, doc_id in enumerate(retrieved, start=1):
        if doc_id in relevant:
            return 1.0 / idx
    return 0.0


def mean_reciprocal_rank(
    retrieved_lists: Sequence[Sequence[str]],
    relevant_sets: Sequence[Set[str]],
) -> float:
    """Compute Mean Reciprocal Rank (MRR) across a batch of retrieval queries."""
    if len(retrieved_lists) != len(relevant_sets):
        raise ValueError("retrieved_lists and relevant_sets must have equal length")
    if not retrieved_lists:
        return 0.0
    total = sum(
        reciprocal_rank(ret, rel)
        for ret, rel in zip(retrieved_lists, relevant_sets, strict=True)
    )
    return total / len(retrieved_lists)


def ndcg_at_k(
    retrieved: Sequence[str],
    relevance_grades: Mapping[str, float],
    k: int,
) -> float:
    """Compute Normalized Discounted Cumulative Gain (NDCG@k) with standard log2 discount."""
    if k <= 0:
        raise ValueError("k must be a positive integer")
    dcg = 0.0
    for idx, doc_id in enumerate(retrieved[:k], start=1):
        grade = max(0.0, float(relevance_grades.get(doc_id, 0.0)))
        if grade > 0.0:
            dcg += grade / math.log2(idx + 1)

    ideal_grades = sorted(
        (max(0.0, float(v)) for v in relevance_grades.values() if float(v) > 0.0),
        reverse=True,
    )[:k]
    idcg = sum(grade / math.log2(idx + 1) for idx, grade in enumerate(ideal_grades, start=1))
    if idcg <= 0.0:
        return 0.0
    return dcg / idcg


@dataclass(frozen=True)
class RetrievalMetricsSummary:
    """Aggregated IR evaluation metrics across a batch of RAG queries."""

    query_count: int
    k: int
    precision_at_k: float
    recall_at_k: float
    mrr: float
    ndcg_at_k: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize retrieval metrics summary to a JSON-safe dictionary."""
        return {
            "query_count": self.query_count,
            "k": self.k,
            "precision_at_k": round(self.precision_at_k, 4),
            "recall_at_k": round(self.recall_at_k, 4),
            "mrr": round(self.mrr, 4),
            "ndcg_at_k": round(self.ndcg_at_k, 4),
        }


def evaluate_retrieval_batch(
    retrieved_lists: Sequence[Sequence[str]],
    relevance_grade_maps: Sequence[Mapping[str, float]],
    *,
    k: int = 5,
) -> RetrievalMetricsSummary:
    """Evaluate a batch of retrieval runs and return averaged IR metrics."""
    if len(retrieved_lists) != len(relevance_grade_maps):
        raise ValueError("retrieved_lists and relevance_grade_maps must have equal length")
    if not retrieved_lists:
        return RetrievalMetricsSummary(0, k, 0.0, 0.0, 0.0, 0.0)

    rel_sets = [
        {doc for doc, g in grades.items() if float(g) > 0.0}
        for grades in relevance_grade_maps
    ]
    p_avg = sum(
        precision_at_k(ret, rel, k) for ret, rel in zip(retrieved_lists, rel_sets, strict=True)
    ) / len(retrieved_lists)
    r_avg = sum(
        recall_at_k(ret, rel, k) for ret, rel in zip(retrieved_lists, rel_sets, strict=True)
    ) / len(retrieved_lists)
    mrr_val = mean_reciprocal_rank(retrieved_lists, rel_sets)
    ndcg_avg = sum(
        ndcg_at_k(ret, grades, k)
        for ret, grades in zip(retrieved_lists, relevance_grade_maps, strict=True)
    ) / len(retrieved_lists)
    return RetrievalMetricsSummary(
        query_count=len(retrieved_lists),
        k=k,
        precision_at_k=p_avg,
        recall_at_k=r_avg,
        mrr=mrr_val,
        ndcg_at_k=ndcg_avg,
    )


__all__ = [
    "RetrievalMetricsSummary",
    "evaluate_retrieval_batch",
    "mean_reciprocal_rank",
    "ndcg_at_k",
    "precision_at_k",
    "recall_at_k",
    "reciprocal_rank",
]
