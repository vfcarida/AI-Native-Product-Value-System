"""Cross-trajectory tool usage analyzer and redundancy detector (W4-04 / L2-ENH)."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import numpy as np

from product_value_system.evaluation.behavioral_metrics import (
    ToolUsageMetrics,
    downsample_floats,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep


def _step_succeeded(step: TrajectoryStep) -> bool:
    if step.error is not None and str(step.error).strip() != "":
        return False
    if isinstance(step.result, Mapping):
        if step.result.get("success") is False:
            return False
        if step.result.get("error"):
            return False
    return True


def _context_label(step: TrajectoryStep) -> str:
    tool = step.action.strip().lower()
    if not step.action_input:
        return f"{tool}()"
    keys = ",".join(sorted(str(k) for k in step.action_input.keys()))
    return f"{tool}({keys})"


class ToolUsageAnalyzer:
    """Stateless analyzer summarizing tool frequencies, latency percentiles, and redundancy."""

    def __init__(
        self,
        redundancy_threshold_seconds: float = 5.0,
        high_latency_ms: float = 1000.0,
        low_success_threshold: float = 0.80,
    ) -> None:
        if redundancy_threshold_seconds < 0:
            raise ValueError("redundancy_threshold_seconds must be >= 0")
        if high_latency_ms <= 0:
            raise ValueError("high_latency_ms must be > 0")
        self.redundancy_threshold_seconds = float(redundancy_threshold_seconds)
        self.high_latency_ms = float(high_latency_ms)
        self.low_success_threshold = float(low_success_threshold)

    def detect_redundant_calls(
        self,
        trajectories: list[Trajectory],
    ) -> list[tuple[int, int]]:
        """Return ``(traj_idx, step_idx)`` pairs where an identical tool call recurs quickly.

        A call is flagged redundant when the same normalized ``(action, action_input)`` appears
        again inside the same trajectory within ``redundancy_threshold_seconds`` after a prior
        successful call (or identical immediate invocation when timestamps are within window and
        the prior call did not explicitly raise a retryable error).
        """
        redundant: list[tuple[int, int]] = []
        window = self.redundancy_threshold_seconds

        for traj_idx, traj in enumerate(trajectories):
            last_seen: dict[str, tuple[datetime, bool]] = {}
            for step_idx, step in enumerate(traj.steps):
                if not step.uses_tool:
                    continue
                sig = step.action_signature()
                succeeded = _step_succeeded(step)
                prev = last_seen.get(sig)
                if prev is not None:
                    prev_ts, prev_ok = prev
                    delta_s = abs((step.timestamp - prev_ts).total_seconds())
                    # Retrying a failed call is error recovery, not a wasteful redundant call.
                    if prev_ok and delta_s <= window:
                        redundant.append((traj_idx, step_idx))
                last_seen[sig] = (step.timestamp, succeeded)
        return redundant

    def _compute_percentiles(self, latencies: list[float]) -> dict[str, float]:
        if not latencies:
            return {"mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0}
        arr = np.asarray(latencies, dtype=float)
        return {
            "mean": round(float(np.mean(arr)), 3),
            "p50": round(float(np.percentile(arr, 50)), 3),
            "p95": round(float(np.percentile(arr, 95)), 3),
            "p99": round(float(np.percentile(arr, 99)), 3),
        }

    def recommend_optimizations(self, metrics: ToolUsageMetrics) -> list[str]:
        """Generate specific, quantified optimization recommendations from ``metrics``."""
        recs: list[str] = []
        if metrics.total_calls == 0:
            return recs

        if metrics.redundant_calls > 0:
            pct = round(metrics.redundancy_rate * 100.0)
            if metrics.redundant_by_tool:
                for tool, count in sorted(
                    metrics.redundant_by_tool.items(), key=lambda kv: kv[1], reverse=True
                )[:3]:
                    share = round((count / metrics.total_calls) * 100.0, 1)
                    recs.append(
                        f"Tool '{tool}' called redundantly {count} time(s) "
                        f"({share}% of all tool calls, overall redundancy {pct}%); "
                        f"cache identical calls for >= {self.redundancy_threshold_seconds:.0f}s "
                        f"to save ~{share}% in tool execution cost."
                    )
            else:
                recs.append(
                    f"Detected {metrics.redundant_calls} redundant tool calls "
                    f"({pct}% redundancy rate); enable short-TTL response caching to save "
                    f"~{pct}% of tool execution cost."
                )

        for tool, rate in sorted(metrics.success_rate_by_tool.items(), key=lambda kv: kv[1]):
            calls = metrics.calls_by_tool.get(tool, 0)
            if calls >= 1 and rate < self.low_success_threshold:
                fail_pct = round((1.0 - rate) * 100.0, 1)
                recs.append(
                    f"Tool '{tool}' failed {fail_pct}% of calls ({calls} total); "
                    "tighten input schema guidance or add pre-call parameter validation."
                )

        for tool, avg_ms in sorted(
            metrics.avg_latency_by_tool.items(), key=lambda kv: kv[1], reverse=True
        ):
            p95 = metrics.latency_percentiles_by_tool.get(tool, {}).get("p95", avg_ms)
            if avg_ms >= self.high_latency_ms or p95 >= self.high_latency_ms * 1.5:
                recs.append(
                    f"Tool '{tool}' shows elevated latency (avg {avg_ms:.0f}ms, p95 {p95:.0f}ms); "
                    "consider batching, prefetching, or moving it behind cheaper filter checks."
                )

        if metrics.optimal_sequences:
            top_seq = metrics.optimal_sequences[0]
            if top_seq["count"] >= 2 and top_seq["success_rate"] >= 0.85:
                recs.append(
                    f"High-performing tool sequence '{top_seq['sequence']}' succeeded "
                    f"{round(top_seq['success_rate'] * 100.0)}% across {top_seq['count']} runs; "
                    "promote this pattern in few-shot prompt exemplars."
                )

        return recs

    def analyze_sync(self, trajectories: list[Trajectory]) -> ToolUsageMetrics:
        """Synchronously aggregate tool usage statistics across ``trajectories``."""
        calls_by_tool: Counter[str] = Counter()
        success_by_tool: Counter[str] = Counter()
        latencies_by_tool: dict[str, list[float]] = defaultdict(list)
        ctx_calls: Counter[str] = Counter()
        ctx_success: Counter[str] = Counter()
        seq_calls: Counter[str] = Counter()
        seq_success: Counter[str] = Counter()

        redundant_pairs = self.detect_redundant_calls(trajectories)
        redundant_set = set(redundant_pairs)
        redundant_by_tool: Counter[str] = Counter()
        redundant_per_traj: Counter[int] = Counter()
        for traj_idx, step_idx in redundant_pairs:
            tool_name = trajectories[traj_idx].steps[step_idx].action.strip().lower()
            redundant_by_tool[tool_name] += 1
            redundant_per_traj[traj_idx] += 1

        total_calls = 0
        total_success = 0
        per_traj_redundancy: list[float] = []

        for traj_idx, traj in enumerate(trajectories):
            traj_tools: list[str] = []
            traj_ok = traj.success is not False
            for step_idx, step in enumerate(traj.steps):
                if not step.uses_tool:
                    continue
                tool_name = step.action.strip().lower()
                ok = _step_succeeded(step)
                total_calls += 1
                calls_by_tool[tool_name] += 1
                if ok:
                    total_success += 1
                    success_by_tool[tool_name] += 1
                latencies_by_tool[tool_name].append(float(step.duration_ms))

                ctx_key = _context_label(step)
                ctx_calls[ctx_key] += 1
                if ok:
                    ctx_success[ctx_key] += 1
                if (traj_idx, step_idx) not in redundant_set:
                    traj_tools.append(tool_name)

            traj_total = len(traj_tools) + redundant_per_traj[traj_idx]
            if traj_total > 0:
                per_traj_redundancy.append(redundant_per_traj[traj_idx] / traj_total)
            else:
                per_traj_redundancy.append(0.0)

            for i in range(len(traj_tools) - 1):
                pair_label = f"{traj_tools[i]} -> {traj_tools[i + 1]}"
                seq_calls[pair_label] += 1
                if traj_ok:
                    seq_success[pair_label] += 1

        if total_calls == 0:
            return ToolUsageMetrics(
                total_calls=0,
                overall_success_rate=1.0,
                redundant_calls=0,
                redundancy_rate=0.0,
                optimal_selection_score=1.0,
                per_trajectory_redundancy=downsample_floats(per_traj_redundancy),
            )

        success_rates = {
            tool: round(success_by_tool[tool] / count, 4) for tool, count in calls_by_tool.items()
        }
        percentiles = {
            tool: self._compute_percentiles(vals) for tool, vals in latencies_by_tool.items()
        }
        avg_latency = {tool: stats["mean"] for tool, stats in percentiles.items()}
        ctx_rates = {
            key: round(ctx_success[key] / count, 4) for key, count in ctx_calls.most_common(25)
        }
        optimal_sequences: list[dict[str, Any]] = [
            {
                "sequence": seq,
                "count": count,
                "success_rate": round(seq_success[seq] / count, 4),
            }
            for seq, count in seq_calls.items()
        ]
        optimal_sequences.sort(key=lambda item: (item["success_rate"], item["count"]), reverse=True)

        redundant_calls = len(redundant_pairs)
        redundancy_rate = redundant_calls / total_calls
        overall_success_rate = total_success / total_calls
        optimal_selection_score = max(
            0.0,
            min(1.0, 0.55 * overall_success_rate + 0.45 * (1.0 - redundancy_rate)),
        )

        metrics = ToolUsageMetrics(
            total_calls=total_calls,
            calls_by_tool=dict(sorted(calls_by_tool.items())),
            success_rate_by_tool=dict(sorted(success_rates.items())),
            overall_success_rate=round(overall_success_rate, 4),
            redundant_calls=redundant_calls,
            redundancy_rate=round(redundancy_rate, 4),
            redundant_by_tool=dict(sorted(redundant_by_tool.items())),
            avg_latency_by_tool=dict(sorted(avg_latency.items())),
            latency_percentiles_by_tool=dict(sorted(percentiles.items())),
            success_rate_by_context=ctx_rates,
            optimal_sequences=optimal_sequences[:10],
            optimal_selection_score=round(optimal_selection_score, 4),
            per_trajectory_redundancy=downsample_floats(per_traj_redundancy),
        )
        metrics.recommendations = self.recommend_optimizations(metrics)
        return metrics

    async def analyze(self, trajectories: list[Trajectory]) -> ToolUsageMetrics:
        """Asynchronously aggregate tool usage metrics across ``trajectories``."""
        return self.analyze_sync(trajectories)


__all__ = ["ToolUsageAnalyzer"]
