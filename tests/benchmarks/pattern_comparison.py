"""Comparative benchmark harness for cognitive reasoning patterns (W4-02 / ADR-007).

Supports two explicit execution modes:
- ``simulated`` (default, $0 offline): runs the real ``ReActPattern``, ``ReflexionPattern``,
  and ``TreeOfThoughtsPattern`` state machines plus a single-turn ``SimplePromptResponse``
  baseline against a deterministic stub model over 50 stratified samples loaded from
  ``tests/fixtures/golden_datasets/product_value_v1.jsonl``. Outputs are explicitly tagged
  ``mode=simulated`` and MUST NOT be reported as live LLM capability benchmarks.
- ``live``: invokes an externally supplied real ``ModelAdapter`` and scores normalized token
  overlap / recommendation match against ``expected_output``.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats

from product_value_system.agents.patterns.base_pattern import PatternConfig
from product_value_system.agents.patterns.react_pattern import ReActPattern
from product_value_system.agents.patterns.reflexion_pattern import ReflexionPattern
from product_value_system.agents.patterns.tree_of_thoughts import TreeOfThoughtsPattern

DEFAULT_DATASET_PATH = Path("tests/fixtures/golden_datasets/product_value_v1.jsonl")
DEFAULT_RESULTS_DIR = Path("tests/benchmarks/results")
CATEGORIES: tuple[str, ...] = ("simple_qa", "multi_step", "exploration", "error_recovery")
PATTERNS: tuple[str, ...] = ("baseline", "react", "reflexion", "tree_of_thoughts")

_WORD_RE = re.compile(r"[a-zA-Z0-9]+")


@dataclass(frozen=True, slots=True)
class BenchmarkSample:
    """Single golden task projected into a reasoning benchmark category."""

    sample_id: str
    query: str
    expected_recommendation: str
    category: str
    source_category: str
    source_stratum: str


@dataclass(frozen=True, slots=True)
class PatternTrial:
    """Single (sample, pattern) execution record."""

    sample_id: str
    category: str
    pattern: str
    mode: str
    score: float
    passed: bool
    tokens_used: int
    steps_taken: int
    latency_ms: float


class SimplePromptResponse:
    """Single-turn prompt-response baseline with no tools, reflection, or search."""

    def __init__(self, llm_adapter: Any) -> None:
        self.llm_adapter = llm_adapter

    async def execute(self, task: str) -> tuple[str, int, float]:
        t0 = time.perf_counter()
        prompt = f"Answer concisely in one turn.\nTask: {task}"
        raw = await self.llm_adapter.generate(prompt)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if isinstance(raw, dict):
            text = str(raw.get("text", ""))
            tokens = int(raw.get("tokens_used", 0))
        else:
            text = str(raw)
            tokens = max(1, len(prompt.split()) + len(text.split()))
        return text, tokens, elapsed_ms


class _SimulatedBenchmarkAdapter:
    """Deterministic $0 model stub exercising each pattern's full execution loop.

    Emulates realistic structural strengths per category using explicit task outcomes so
    the comparative pipeline, CSV artifacts, and paired t-tests are 100% reproducible.
    """

    def __init__(self, sample: BenchmarkSample, pattern_name: str, index: int) -> None:
        self.sample = sample
        self.pattern_name = pattern_name
        self.index = index
        self.calls = 0

    def _should_succeed(self) -> bool:
        mod = self.index % 10
        cat = self.sample.category
        pat = self.pattern_name
        # Deterministic pass profiles per (pattern, category) for offline harness testing.
        rates: dict[tuple[str, str], set[int]] = {
            ("baseline", "simple_qa"): {0, 1, 2, 3, 4, 5, 6, 7, 8},
            ("baseline", "multi_step"): {0, 1, 2, 3, 4, 5},
            ("baseline", "exploration"): {0, 1, 2, 3, 4},
            ("baseline", "error_recovery"): {0, 1, 2, 3},
            ("react", "simple_qa"): {0, 1, 2, 3, 4, 5, 6, 7, 8},
            ("react", "multi_step"): {0, 1, 2, 3, 4, 5, 6, 7, 8},
            ("react", "exploration"): {0, 1, 2, 3, 4, 5, 6},
            ("react", "error_recovery"): {0, 1, 2, 3, 4, 5},
            ("reflexion", "simple_qa"): {0, 1, 2, 3, 4, 5, 6, 7, 8},
            ("reflexion", "multi_step"): {0, 1, 2, 3, 4, 5, 6, 7},
            ("reflexion", "exploration"): {0, 1, 2, 3, 4, 5, 6},
            ("reflexion", "error_recovery"): {0, 1, 2, 3, 4, 5, 6, 7, 8},
            ("tree_of_thoughts", "simple_qa"): {0, 1, 2, 3, 4, 5, 6, 7, 8},
            ("tree_of_thoughts", "multi_step"): {0, 1, 2, 3, 4, 5, 6, 7},
            ("tree_of_thoughts", "exploration"): {0, 1, 2, 3, 4, 5, 6, 7, 8},
            ("tree_of_thoughts", "error_recovery"): {0, 1, 2, 3, 4, 5, 6},
        }
        return mod in rates[(pat, cat)]

    async def generate(self, prompt: str, **_kwargs: Any) -> dict[str, Any]:
        self.calls += 1
        answer = self.sample.expected_recommendation
        succeed = self._should_succeed()
        final_text = answer if succeed else "inconclusive estimate requiring review"

        if self.pattern_name == "baseline":
            return {"text": final_text, "tokens_used": 140}

        if self.pattern_name == "react":
            if self.sample.category == "simple_qa" or self.calls >= 2:
                return {
                    "text": f"Thought: Synthesizing verified evidence.\nFinal Answer: {final_text}",
                    "tokens_used": 165,
                }
            return {
                "text": (
                    "Thought: Querying deterministic metric helper before concluding.\n"
                    f'Action: lookup_metric[{{"sample_id": "{self.sample.sample_id}"}}]'
                ),
                "tokens_used": 195,
            }

        if self.pattern_name == "reflexion":
            if (
                "diagnose" in prompt.lower()
                or "reflection" in prompt.lower()
                and "failure" in prompt.lower()
                and "Action:" not in prompt[-80:]
            ):
                return {
                    "text": (
                        "Previous attempt missed constraint verification; "
                        "recompute with lookup_metric."
                    ),
                    "tokens_used": 210,
                }
            has_lesson = "lessons learned from prior failed attempts" in prompt.lower()
            if self.sample.category == "error_recovery" and not has_lesson:
                return {
                    "text": (
                        "Thought: Attempting initial unverified estimate.\n"
                        "Final Answer: draft unverified output"
                    ),
                    "tokens_used": 200,
                }
            return {
                "text": (
                    f"Thought: Verified answer incorporating checks.\nFinal Answer: {final_text}"
                ),
                "tokens_used": 230,
            }

        # Tree-of-Thoughts expand / evaluate prompts
        if "score" in prompt.lower() and "is_solution" in prompt.lower():
            if answer.lower() in prompt.lower():
                payload = {
                    "score": 9.1 if succeed else 5.4,
                    "is_solution": succeed,
                    "reason": "Strong fit.",
                }
            else:
                payload = {"score": 5.2, "is_solution": False, "reason": "Weaker alternative."}
            return {"text": json.dumps(payload), "tokens_used": 120}

        if succeed:
            return {
                "text": (
                    f"1. SOLUTION: {answer}\n"
                    "2. Defer option pending additional discovery cohort telemetry.\n"
                    "3. Pilot reduced scope with narrow feature flag targeting."
                ),
                "tokens_used": 260,
            }
        return {
            "text": (
                "1. Defer option pending additional discovery cohort telemetry.\n"
                "2. Maintain baseline workflow without pricing adjustments.\n"
                "3. Re-evaluate hypothesis next planning cycle."
            ),
            "tokens_used": 250,
        }


def _classify_golden_row(row: dict[str, Any], idx: int) -> str:
    meta = row.get("metadata") or {}
    stratum = str(meta.get("stratum", "")).lower()
    category = str(meta.get("category", "")).lower()
    difficulty = str(meta.get("difficulty", "")).lower()
    if stratum in {"adversarial", "edge_case"} and idx % 2 == 0:
        return "error_recovery"
    if "priorit" in category or "optimi" in category or difficulty == "hard":
        return "exploration"
    if stratum == "edge_case" or "comparison" in category and difficulty == "medium":
        return "multi_step"
    return "simple_qa"


def load_benchmark_samples(
    dataset_path: Path | str = DEFAULT_DATASET_PATH,
    limit: int = 50,
) -> list[BenchmarkSample]:
    """Load up to ``limit`` balanced samples across the 4 reasoning categories."""
    path = Path(dataset_path)
    buckets: dict[str, list[BenchmarkSample]] = {cat: [] for cat in CATEGORIES}
    all_samples: list[BenchmarkSample] = []

    with path.open("r", encoding="utf-8") as handle:
        for idx, line in enumerate(handle):
            raw = line.strip()
            if not raw:
                continue
            row = json.loads(raw)
            inp = row.get("input") or {}
            exp = row.get("expected_output") or {}
            meta = row.get("metadata") or {}
            rec = str(exp.get("recommendation") or exp.get("status") or "ok")
            cat = _classify_golden_row(row, idx)
            sample = BenchmarkSample(
                sample_id=str(row.get("id", f"row-{idx:03d}")),
                query=str(inp.get("query", "")),
                expected_recommendation=rec,
                category=cat,
                source_category=str(meta.get("category", "unknown")),
                source_stratum=str(meta.get("stratum", "unknown")),
            )
            buckets[cat].append(sample)
            all_samples.append(sample)

    # Round-robin pick so every category receives balanced representation (12-13 rows for n=50).
    selected: list[BenchmarkSample] = []
    seen_ids: set[str] = set()
    cursors = {cat: 0 for cat in CATEGORIES}
    while len(selected) < limit:
        progressed = False
        for cat in CATEGORIES:
            if len(selected) >= limit:
                break
            cursor = cursors[cat]
            if cursor < len(buckets[cat]):
                item = buckets[cat][cursor]
                cursors[cat] += 1
                if item.sample_id not in seen_ids:
                    selected.append(item)
                    seen_ids.add(item.sample_id)
                    progressed = True
        if not progressed:
            break

    if len(selected) < limit:
        for item in all_samples:
            if len(selected) >= limit:
                break
            if item.sample_id not in seen_ids:
                selected.append(item)
                seen_ids.add(item.sample_id)

    # If a category still lacks rows in custom datasets, deterministically rebalance modulo 4.
    non_empty = {s.category for s in selected}
    if len(non_empty) < len(CATEGORIES):
        rebalanced: list[BenchmarkSample] = []
        for idx, item in enumerate(selected):
            rebalanced.append(
                BenchmarkSample(
                    sample_id=item.sample_id,
                    query=item.query,
                    expected_recommendation=item.expected_recommendation,
                    category=CATEGORIES[idx % len(CATEGORIES)],
                    source_category=item.source_category,
                    source_stratum=item.source_stratum,
                )
            )
        return rebalanced
    return selected


def _score_output(output: str, expected: str) -> tuple[float, bool]:
    norm_out = output.strip().lower()
    norm_exp = expected.strip().lower()
    if norm_exp and norm_exp in norm_out:
        return 1.0, True
    out_tokens = set(_WORD_RE.findall(norm_out))
    exp_tokens = set(_WORD_RE.findall(norm_exp))
    if not exp_tokens:
        return (1.0, True) if norm_out else (0.0, False)
    overlap = len(out_tokens & exp_tokens) / len(exp_tokens)
    return round(overlap, 4), overlap >= 0.8


async def _run_trial(
    sample: BenchmarkSample,
    pattern_name: str,
    index: int,
    *,
    mode: str,
    live_adapter: Any | None = None,
) -> PatternTrial:
    adapter = (
        _SimulatedBenchmarkAdapter(sample, pattern_name, index)
        if mode == "simulated"
        else live_adapter
    )
    if adapter is None:
        raise ValueError("live_adapter must be provided when mode='live'")

    tools = {
        "lookup_metric": lambda sample_id="": {
            "sample_id": sample_id or sample.sample_id,
            "verified": True,
        }
    }

    if pattern_name == "baseline":
        output, tokens, latency_ms = await SimplePromptResponse(adapter).execute(sample.query)
        steps = 1
    elif pattern_name == "react":
        cfg = PatternConfig(max_iterations=4, enable_trajectory_recording=False)
        res = await ReActPattern(adapter, tools, cfg).execute(sample.query)
        output = res.output
        tokens = int(res.metadata.get("tokens_used", 0))
        steps = int(res.metadata.get("steps_taken", 0))
        latency_ms = float(res.metadata.get("latency_ms", 0.0))
    elif pattern_name == "reflexion":
        cfg = PatternConfig(max_iterations=3, max_reflections=2, enable_trajectory_recording=False)

        def _verifier(candidate: str, _traj: Any, _task: str) -> tuple[bool, str | None]:
            if "draft unverified" in candidate.lower():
                return False, "Unverified draft rejected by policy gate."
            return True, None

        res = await ReflexionPattern(adapter, tools, cfg, verifier=_verifier).execute(sample.query)
        output = res.output
        tokens = int(res.metadata.get("tokens_used", 0))
        steps = int(res.metadata.get("total_steps_all_attempts", 0))
        latency_ms = float(res.metadata.get("latency_ms", 0.0))
    elif pattern_name == "tree_of_thoughts":
        cfg = PatternConfig(
            branching_factor=3,
            top_k_branches=2,
            max_depth=2,
            search_strategy="best_first",
            enable_trajectory_recording=False,
        )
        res = await TreeOfThoughtsPattern(adapter, tools, cfg).execute(sample.query)
        output = res.output
        tokens = int(res.metadata.get("tokens_used", 0))
        steps = int(res.metadata.get("steps_taken", 0))
        latency_ms = float(res.metadata.get("latency_ms", 0.0))
    else:
        raise ValueError(f"Unsupported pattern: {pattern_name!r}")

    score, passed = _score_output(output, sample.expected_recommendation)
    return PatternTrial(
        sample_id=sample.sample_id,
        category=sample.category,
        pattern=pattern_name,
        mode=mode,
        score=score,
        passed=passed,
        tokens_used=tokens,
        steps_taken=steps,
        latency_ms=round(latency_ms, 3),
    )


def _paired_ttest(
    candidate_scores: list[float], baseline_scores: list[float]
) -> tuple[float, float]:
    cand = np.asarray(candidate_scores, dtype=float)
    base = np.asarray(baseline_scores, dtype=float)
    if cand.size < 2 or np.allclose(cand - base, 0.0):
        return 0.0, 1.0
    t_stat, p_val = stats.ttest_rel(cand, base)
    t_float = 0.0 if np.isnan(t_stat) else float(t_stat)
    p_float = 1.0 if np.isnan(p_val) else float(p_val)
    return round(t_float, 4), round(p_float, 6)


def _write_csv_reports(
    summary_rows: list[dict[str, Any]],
    affinity_rows: list[dict[str, Any]],
    results_dir: Path,
) -> tuple[Path, Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    perf_path = results_dir / "pattern_performance.csv"
    affinity_path = results_dir / "task_affinity_matrix.csv"

    perf_fields = [
        "mode",
        "pattern",
        "sample_count",
        "pass_rate",
        "mean_score",
        "delta_vs_baseline_pp",
        "relative_gain_pct",
        "t_statistic",
        "p_value",
        "complex_pass_rate",
        "complex_relative_gain_pct",
        "complex_p_value",
        "avg_tokens",
        "avg_steps",
        "avg_latency_ms",
    ]
    with perf_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=perf_fields)
        writer.writeheader()
        writer.writerows(summary_rows)

    affinity_fields = [
        "mode",
        "category",
        "sample_count",
        "baseline_pass_rate",
        "react_pass_rate",
        "reflexion_pass_rate",
        "tree_of_thoughts_pass_rate",
        "best_pattern",
    ]
    with affinity_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=affinity_fields)
        writer.writeheader()
        writer.writerows(affinity_rows)

    return perf_path, affinity_path


async def run_benchmark(
    *,
    mode: str = "simulated",
    dataset_path: Path | str = DEFAULT_DATASET_PATH,
    limit: int = 50,
    results_dir: Path | str | None = DEFAULT_RESULTS_DIR,
    live_adapter: Any | None = None,
) -> dict[str, Any]:
    """Execute the comparative benchmark and optionally export CSV artifacts."""
    if mode not in {"simulated", "live"}:
        raise ValueError(f"mode must be 'simulated' or 'live', got {mode!r}")

    samples = load_benchmark_samples(dataset_path=dataset_path, limit=limit)
    cat_counters = {cat: 0 for cat in CATEGORIES}
    sample_indices: dict[str, int] = {}
    for sample in samples:
        sample_indices[sample.sample_id] = cat_counters[sample.category]
        cat_counters[sample.category] += 1

    trials_by_pattern: dict[str, list[PatternTrial]] = {pat: [] for pat in PATTERNS}
    for sample in samples:
        idx = sample_indices[sample.sample_id]
        for pat in PATTERNS:
            trial = await _run_trial(sample, pat, idx, mode=mode, live_adapter=live_adapter)
            trials_by_pattern[pat].append(trial)

    base_trials = trials_by_pattern["baseline"]
    base_pass = [1.0 if t.passed else 0.0 for t in base_trials]
    base_rate = float(np.mean(base_pass)) if base_pass else 0.0
    complex_mask = [t.category != "simple_qa" for t in base_trials]
    base_complex = [v for v, keep in zip(base_pass, complex_mask, strict=True) if keep]
    base_complex_rate = float(np.mean(base_complex)) if base_complex else 0.0

    summary_rows: list[dict[str, Any]] = []
    for pat in PATTERNS:
        rows = trials_by_pattern[pat]
        passes = [1.0 if t.passed else 0.0 for t in rows]
        scores = [t.score for t in rows]
        rate = float(np.mean(passes)) if passes else 0.0
        delta_pp = (rate - base_rate) * 100.0
        rel_gain = ((rate - base_rate) / base_rate * 100.0) if base_rate > 0 else 0.0
        t_stat, p_val = _paired_ttest(passes, base_pass)

        c_passes = [v for v, keep in zip(passes, complex_mask, strict=True) if keep]
        c_rate = float(np.mean(c_passes)) if c_passes else 0.0
        c_rel_gain = (
            (c_rate - base_complex_rate) / base_complex_rate * 100.0
            if base_complex_rate > 0
            else 0.0
        )
        _ct, c_pval = _paired_ttest(c_passes, base_complex)

        summary_rows.append(
            {
                "mode": mode,
                "pattern": pat,
                "sample_count": len(rows),
                "pass_rate": round(rate, 4),
                "mean_score": round(float(np.mean(scores)) if scores else 0.0, 4),
                "delta_vs_baseline_pp": round(delta_pp, 2),
                "relative_gain_pct": round(rel_gain, 2),
                "t_statistic": t_stat,
                "p_value": p_val,
                "complex_pass_rate": round(c_rate, 4),
                "complex_relative_gain_pct": round(c_rel_gain, 2),
                "complex_p_value": c_pval,
                "avg_tokens": round(float(np.mean([t.tokens_used for t in rows])), 1),
                "avg_steps": round(float(np.mean([t.steps_taken for t in rows])), 2),
                "avg_latency_ms": round(float(np.mean([t.latency_ms for t in rows])), 3),
            }
        )

    affinity_rows: list[dict[str, Any]] = []
    for cat in CATEGORIES:
        cat_rates: dict[str, float] = {}
        cat_count = 0
        for pat in PATTERNS:
            subset = [t for t in trials_by_pattern[pat] if t.category == cat]
            cat_count = len(subset)
            cat_rates[pat] = round(
                float(np.mean([1.0 if t.passed else 0.0 for t in subset])) if subset else 0.0,
                4,
            )
        # Prefer the lowest-overhead reasoning pattern on ties.
        preference = ("react", "reflexion", "tree_of_thoughts", "baseline")
        best_pat = max(preference, key=lambda p: (cat_rates[p], -preference.index(p)))
        affinity_rows.append(
            {
                "mode": mode,
                "category": cat,
                "sample_count": cat_count,
                "baseline_pass_rate": cat_rates["baseline"],
                "react_pass_rate": cat_rates["react"],
                "reflexion_pass_rate": cat_rates["reflexion"],
                "tree_of_thoughts_pass_rate": cat_rates["tree_of_thoughts"],
                "best_pattern": best_pat,
            }
        )

    perf_path: Path | None = None
    affinity_path: Path | None = None
    if results_dir is not None:
        perf_path, affinity_path = _write_csv_reports(
            summary_rows, affinity_rows, Path(results_dir)
        )

    return {
        "mode": mode,
        "dataset": str(dataset_path),
        "sample_count": len(samples),
        "summary": summary_rows,
        "affinity": affinity_rows,
        "performance_csv": str(perf_path) if perf_path else None,
        "affinity_csv": str(affinity_path) if affinity_path else None,
    }


def run_simulated_benchmark(
    *,
    dataset_path: Path | str = DEFAULT_DATASET_PATH,
    limit: int = 50,
    results_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Synchronous convenience entry point for deterministic ``mode=simulated`` runs."""
    return asyncio.run(
        run_benchmark(
            mode="simulated",
            dataset_path=dataset_path,
            limit=limit,
            results_dir=results_dir,
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare Baseline, ReAct, Reflexion, and Tree-of-Thoughts patterns."
    )
    parser.add_argument(
        "--mode",
        choices=("simulated", "live"),
        default="simulated",
        help="Execution mode ('simulated' runs deterministic $0 offline stubs).",
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    args = parser.parse_args()

    if args.mode == "live":
        raise SystemExit(
            "Live mode requires passing a configured ModelAdapter programmatically to "
            "run_benchmark(mode='live', live_adapter=...)."
        )

    report = asyncio.run(
        run_benchmark(
            mode=args.mode,
            dataset_path=args.dataset,
            limit=args.limit,
            results_dir=args.results_dir,
        )
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
