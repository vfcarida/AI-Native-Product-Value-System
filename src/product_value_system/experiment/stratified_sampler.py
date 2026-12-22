"""Stratified sampling for balanced experiment assignment with balance diagnostics (W6-02)."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy.stats import chi2_contingency, ttest_ind

logger = logging.getLogger(__name__)

AllocationKind = Literal["proportional", "optimal"]


@dataclass
class StratumDefinition:
    """Definition of a single stratification dimension (categorical or binned continuous)."""

    name: str
    column: str
    values: list[Any] | None = None
    bins: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``StratumDefinition`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "name": self.name,
            "column": self.column,
            "values": list(self.values) if self.values is not None else None,
            "bins": self.bins,
        }


@dataclass
class SamplingPlan:
    """Reproducible sampling specification, allocation weights, and balance diagnostics."""

    strata: list[StratumDefinition]
    allocation_strategy: AllocationKind
    treatment_proportion: float
    seed: int
    balance_metrics: dict[str, float]
    holdout_proportion: float = 0.0
    max_imbalance_pct: float = 0.0
    is_balanced: bool = True
    stratum_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``SamplingPlan`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "strata": [s.to_dict() for s in self.strata],
            "allocation_strategy": self.allocation_strategy,
            "treatment_proportion": self.treatment_proportion,
            "holdout_proportion": self.holdout_proportion,
            "seed": self.seed,
            "balance_metrics": dict(self.balance_metrics),
            "max_imbalance_pct": round(self.max_imbalance_pct, 4),
            "is_balanced": self.is_balanced,
            "stratum_counts": self.stratum_counts,
            "warnings": list(self.warnings),
        }

    def to_json(self) -> str:
        """Execute to json for ``SamplingPlan``.

        Returns:
            str: Computed result of ``to_json``.
        """
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)


def _is_continuous_series(series: pd.Series[Any]) -> bool:
    if not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        return False
    return int(series.nunique(dropna=True)) > 12


def _encode_stratum_keys(
    df: pd.DataFrame,
    strata: Sequence[StratumDefinition],
) -> tuple[np.ndarray[Any, np.dtype[np.intp]], list[str]]:
    """Fast vectorized integer encoding of multi-column strata (handles 1M+ rows in < 200ms)."""
    n_rows = len(df)
    if not strata:
        return np.zeros(n_rows, dtype=np.intp), []

    codes_acc: np.ndarray[Any, np.dtype[np.intp]] = np.zeros(n_rows, dtype=np.intp)
    warnings_list: list[str] = []
    for st in strata:
        if st.column not in df.columns:
            raise KeyError(
                f"Stratification column '{st.column}' (stratum '{st.name}') not found in data. "
                f"Available columns: {sorted(str(c) for c in df.columns)}"
            )
        col = df[st.column]
        if st.bins is not None or (st.values is None and _is_continuous_series(col)):
            n_bins = max(2, int(st.bins or 4))
            try:
                binned = pd.qcut(col, q=n_bins, labels=False, duplicates="drop")
                codes = binned.fillna(-1).to_numpy(dtype=np.intp) + 1
            except ValueError:
                codes = np.zeros(n_rows, dtype=np.intp)
        else:
            raw_codes, _ = pd.factorize(col, sort=False)
            codes = (raw_codes + 1).astype(np.intp, copy=False)
        n_unique = int(codes.max()) + 1 if n_rows > 0 else 1
        codes_acc = codes_acc * max(1, n_unique) + codes

    # Re-compress composite keys into dense [0, K-1] indices.
    dense_codes, _ = pd.factorize(codes_acc, sort=False)
    return dense_codes.astype(np.intp, copy=False), warnings_list


class StratifiedSampler:
    """
    Vectorized stratified sampler supporting proportional and Neyman optimal allocation,
    optional holdout groups, and chi-square / t-test balance diagnostics.
    """

    def __init__(
        self,
        *,
        min_stratum_size: int = 10,
        max_imbalance_threshold: float = 0.10,
    ) -> None:
        self.min_stratum_size = max(2, int(min_stratum_size))
        self.max_imbalance_threshold = float(max_imbalance_threshold)

    @staticmethod
    def _validate_and_filter_input(
        data: pd.DataFrame,
        strata: Sequence[StratumDefinition],
        *,
        treatment_proportion: float,
        holdout_proportion: float,
        sample_size: int | None,
    ) -> pd.DataFrame:
        if data.empty or len(data) < 2:
            raise ValueError(
                f"Insufficient data for stratified sampling: need at least 2 rows, got {len(data)}"
            )
        if not (0.0 < treatment_proportion < 1.0):
            raise ValueError(f"treatment_proportion must be in (0, 1), got {treatment_proportion}")
        if not (0.0 <= holdout_proportion < 1.0):
            raise ValueError(f"holdout_proportion must be in [0, 1), got {holdout_proportion}")

        filtered = data
        for st in strata:
            if st.column not in filtered.columns:
                raise KeyError(
                    f"Stratification column '{st.column}' (stratum '{st.name}') not found in data. "
                    f"Available columns: {sorted(str(c) for c in filtered.columns)}"
                )
            if st.values is not None:
                filtered = filtered[filtered[st.column].isin(st.values)]

        n_total = len(filtered)
        if n_total < 2:
            raise ValueError(
                f"Insufficient rows after stratum value filtering (need >= 2, got {n_total})"
            )
        if sample_size is not None and sample_size > n_total:
            raise ValueError(
                f"Requested sample_size ({sample_size}) exceeds available rows ({n_total})"
            )
        return filtered

    @staticmethod
    def _compute_stratum_quotas(
        filtered: pd.DataFrame,
        order: Any,
        starts: Any,
        ends: Any,
        *,
        allocation_strategy: AllocationKind,
        target_column: str | None,
        sample_size: int | None,
        warnings_list: list[str],
    ) -> Any:
        n_total = len(filtered)
        stratum_sizes = ends - starts
        if allocation_strategy == "optimal":
            if target_column is not None and target_column in filtered.columns:
                target_vals = pd.to_numeric(filtered[target_column], errors="coerce").to_numpy(
                    dtype=np.float64
                )
                stds: Any = np.zeros(len(starts), dtype=np.float64)
                for idx in range(len(starts)):
                    seg = target_vals[order[starts[idx] : ends[idx]]]
                    seg = seg[~np.isnan(seg)]
                    stds[idx] = float(np.std(seg, ddof=1)) if len(seg) > 1 else 1.0
                    if stds[idx] <= 1e-12:
                        stds[idx] = 1e-6
                weights = stratum_sizes * stds
                total_budget = int(sample_size) if sample_size is not None else n_total
                if weights.sum() > 0 and total_budget < n_total:
                    raw_q = np.floor((weights / weights.sum()) * total_budget).astype(np.intp)
                    return np.minimum(stratum_sizes, np.maximum(2, raw_q))
                return stratum_sizes.copy()
            if sample_size is not None and sample_size < n_total:
                warnings_list.append(
                    "Optimal allocation requested without numeric target_column; "
                    "fell back to proportional quotas."
                )
                raw_q = np.floor((stratum_sizes / float(n_total)) * sample_size).astype(np.intp)
                return np.minimum(stratum_sizes, np.maximum(2, raw_q))
            return stratum_sizes.copy()
        if sample_size is not None and sample_size < n_total:
            raw_q = np.floor((stratum_sizes / float(n_total)) * sample_size).astype(np.intp)
            return np.minimum(stratum_sizes, np.maximum(2, raw_q))
        return stratum_sizes.copy()

    def _assign_stratum_labels(
        self,
        *,
        n_total: int,
        order: Any,
        starts: Any,
        ends: Any,
        effective_quotas: Any,
        treatment_proportion: float,
        holdout_proportion: float,
        rand_keys: Any,
        warnings_list: list[str],
    ) -> tuple[Any, dict[str, dict[str, int]]]:
        labels: Any = np.full(n_total, -1, dtype=np.int8)
        stratum_counts: dict[str, dict[str, int]] = {}
        for idx in range(len(starts)):
            s, e = int(starts[idx]), int(ends[idx])
            count = e - s
            if count < self.min_stratum_size:
                warnings_list.append(
                    f"Stratum #{idx} has only {count} observations (< {self.min_stratum_size}); "
                    "consider merging rare strata."
                )
            pos = order[s:e]
            selected = pos[np.argsort(rand_keys[pos])][: int(effective_quotas[idx])]
            quota = len(selected)
            n_holdout = int(round(quota * holdout_proportion)) if holdout_proportion > 0.0 else 0
            n_exp = quota - n_holdout
            if n_exp < 2 and quota >= 2:
                n_holdout = max(0, quota - 2)
                n_exp = quota - n_holdout
            n_treat = int(round(n_exp * treatment_proportion))
            if n_exp >= 2:
                n_treat = max(1, min(n_exp - 1, n_treat))
            n_ctrl = n_exp - n_treat

            if n_treat > 0:
                labels[selected[:n_treat]] = 1
            if n_ctrl > 0:
                labels[selected[n_treat : n_treat + n_ctrl]] = 0
            if n_holdout > 0:
                labels[selected[n_treat + n_ctrl :]] = 2
            stratum_counts[f"stratum_{idx}"] = {
                "total": count,
                "treatment": n_treat,
                "control": n_ctrl,
                "holdout": n_holdout,
            }
        return labels, stratum_counts

    def _assign_groups(
        self,
        data: pd.DataFrame,
        strata: Sequence[StratumDefinition],
        *,
        allocation_strategy: AllocationKind,
        treatment_proportion: float,
        holdout_proportion: float,
        seed: int,
        target_column: str | None,
        sample_size: int | None,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, SamplingPlan]:
        filtered = self._validate_and_filter_input(
            data,
            strata,
            treatment_proportion=treatment_proportion,
            holdout_proportion=holdout_proportion,
            sample_size=sample_size,
        )
        n_total = len(filtered)
        stratum_codes, warnings_list = _encode_stratum_keys(filtered, strata)
        n_strata = int(stratum_codes.max()) + 1

        order = np.argsort(stratum_codes, kind="mergesort")
        sorted_codes = stratum_codes[order]
        split_points: Any = np.flatnonzero(np.diff(sorted_codes)) + 1
        starts = np.concatenate(([0], split_points))
        ends = np.concatenate((split_points, [n_total]))

        rng = np.random.default_rng(np.random.SeedSequence([int(seed), 0x5A175747]))
        effective_quotas = self._compute_stratum_quotas(
            filtered,
            order,
            starts,
            ends,
            allocation_strategy=allocation_strategy,
            target_column=target_column,
            sample_size=sample_size,
            warnings_list=warnings_list,
        )
        labels, stratum_counts = self._assign_stratum_labels(
            n_total=n_total,
            order=order,
            starts=starts,
            ends=ends,
            effective_quotas=effective_quotas,
            treatment_proportion=treatment_proportion,
            holdout_proportion=holdout_proportion,
            rand_keys=rng.random(n_total),
            warnings_list=warnings_list,
        )

        treatment_df = filtered.iloc[np.flatnonzero(labels == 1)].copy()
        control_df = filtered.iloc[np.flatnonzero(labels == 0)].copy()
        holdout_df = filtered.iloc[np.flatnonzero(labels == 2)].copy()

        balance_metrics, max_imbalance = self._compute_balance_details(
            treatment_df,
            control_df,
            strata,
            expected_treatment_ratio=treatment_proportion,
        )
        max_imbalance = float(max_imbalance)
        is_balanced = bool(max_imbalance <= self.max_imbalance_threshold)
        if not is_balanced:
            warnings_list.append(
                f"Stratum imbalance ({max_imbalance * 100:.1f}%) exceeds threshold "
                f"({self.max_imbalance_threshold * 100:.1f}%)."
            )

        plan = SamplingPlan(
            strata=list(strata),
            allocation_strategy=allocation_strategy,
            treatment_proportion=treatment_proportion,
            seed=seed,
            balance_metrics=balance_metrics,
            holdout_proportion=holdout_proportion,
            max_imbalance_pct=max_imbalance * 100.0,
            is_balanced=is_balanced,
            stratum_counts=stratum_counts
            if n_strata <= 200
            else {"num_strata": {"total": n_strata}},
            warnings=warnings_list,
        )
        return treatment_df, control_df, holdout_df, plan

    def sample(
        self,
        data: pd.DataFrame,
        strata: list[StratumDefinition],
        allocation_strategy: AllocationKind = "proportional",
        treatment_proportion: float = 0.5,
        seed: int = 42,
        *,
        holdout_proportion: float = 0.0,
        target_column: str | None = None,
        sample_size: int | None = None,
    ) -> tuple[pd.DataFrame, pd.DataFrame, SamplingPlan]:
        """Partition ``data`` into stratified ``(treatment, control, sampling_plan)``."""
        treatment, control, _holdout, plan = self._assign_groups(
            data,
            strata,
            allocation_strategy=allocation_strategy,
            treatment_proportion=treatment_proportion,
            holdout_proportion=holdout_proportion,
            seed=seed,
            target_column=target_column,
            sample_size=sample_size,
        )
        return treatment, control, plan

    def sample_with_holdout(
        self,
        data: pd.DataFrame,
        strata: list[StratumDefinition],
        *,
        allocation_strategy: AllocationKind = "proportional",
        treatment_proportion: float = 0.5,
        holdout_proportion: float = 0.2,
        seed: int = 42,
        target_column: str | None = None,
        sample_size: int | None = None,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, SamplingPlan]:
        """Partition ``data`` into ``(treatment, control, holdout, sampling_plan)``."""
        return self._assign_groups(
            data,
            strata,
            allocation_strategy=allocation_strategy,
            treatment_proportion=treatment_proportion,
            holdout_proportion=holdout_proportion,
            seed=seed,
            target_column=target_column,
            sample_size=sample_size,
        )

    @staticmethod
    def _continuous_stratum_balance(t_col: pd.Series, c_col: pd.Series) -> tuple[float, float]:
        t_vals = pd.to_numeric(t_col, errors="coerce").dropna().to_numpy(dtype=np.float64)
        c_vals = pd.to_numeric(c_col, errors="coerce").dropna().to_numpy(dtype=np.float64)
        if len(t_vals) <= 1 or len(c_vals) <= 1:
            return 0.0, 0.0
        t_stat, _p = ttest_ind(t_vals, c_vals, equal_var=False)
        stat = round(abs(float(t_stat)) if np.isfinite(t_stat) else 0.0, 6)
        pooled_sd = float(np.sqrt((np.var(t_vals, ddof=1) + np.var(c_vals, ddof=1)) / 2.0))
        diff = abs(float(np.mean(t_vals) - np.mean(c_vals)))
        smd = diff / pooled_sd if pooled_sd > 1e-12 else 0.0
        return stat, smd

    @staticmethod
    def _categorical_stratum_balance(
        t_col: pd.Series, c_col: pd.Series, expected_treatment_ratio: float
    ) -> tuple[float, float]:
        t_counts = t_col.value_counts(dropna=False)
        c_counts = c_col.value_counts(dropna=False)
        categories = t_counts.index.union(c_counts.index)
        t_vec = np.array([int(t_counts.get(cat, 0)) for cat in categories], dtype=np.int64)
        c_vec = np.array([int(c_counts.get(cat, 0)) for cat in categories], dtype=np.int64)
        table = np.vstack([t_vec, c_vec])
        table = table[:, table.sum(axis=0) > 0]
        if table.shape[1] >= 2 and table.sum(axis=1).min() > 0:
            chi2_stat, _p, _dof, _exp = chi2_contingency(table, correction=False)
            stat = round(float(chi2_stat), 6)
        else:
            stat = 0.0

        max_imb = 0.0
        t_sum = max(1, int(t_vec.sum()))
        c_sum = max(1, int(c_vec.sum()))
        for tv, cv in zip(t_vec, c_vec, strict=True):
            total_cat = tv + cv
            if total_cat == 0:
                continue
            t_share, c_share = tv / t_sum, cv / c_sum
            rel_diff = abs(t_share - c_share) / max(t_share, c_share, 1e-9)
            split_dev = abs((tv / total_cat) - expected_treatment_ratio)
            max_imb = max(max_imb, min(rel_diff, split_dev * 2.0))
        return stat, max_imb

    def _compute_balance_details(
        self,
        treatment: pd.DataFrame,
        control: pd.DataFrame,
        strata: Sequence[StratumDefinition],
        *,
        expected_treatment_ratio: float = 0.5,
    ) -> tuple[dict[str, float], float]:
        metrics: dict[str, float] = {}
        max_imbalance = 0.0
        for st in strata:
            if st.column not in treatment.columns or st.column not in control.columns:
                raise KeyError(f"Column '{st.column}' missing from treatment or control DataFrame")
            t_col, c_col = treatment[st.column], control[st.column]
            if _is_continuous_series(t_col) and _is_continuous_series(c_col):
                stat, imb = self._continuous_stratum_balance(t_col, c_col)
            else:
                stat, imb = self._categorical_stratum_balance(
                    t_col, c_col, expected_treatment_ratio
                )
            metrics[st.name] = stat
            max_imbalance = max(max_imbalance, imb)
        return metrics, max_imbalance

    def validate_balance(
        self,
        treatment: pd.DataFrame,
        control: pd.DataFrame,
        strata: list[StratumDefinition],
    ) -> dict[str, float]:
        """Validate stratum balance via chi-square (categorical) or Welch t-stat (continuous)."""
        metrics, _ = self._compute_balance_details(treatment, control, strata)
        return metrics


__all__ = [
    "AllocationKind",
    "SamplingPlan",
    "StratifiedSampler",
    "StratumDefinition",
]
