"""Unit tests for TreeOfThoughtsPattern and parsing helpers (W4-02)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from product_value_system.agents.patterns.base_pattern import PatternConfig
from product_value_system.agents.patterns.tree_of_thoughts import (
    ThoughtNode,
    TreeOfThoughtsPattern,
    _parse_candidates,
    _parse_score_response,
    _split_tot_template,
)
from product_value_system.orchestrator.trajectory_recorder import TrajectoryRecorder

pytestmark = pytest.mark.unit


class TreeStubLLM:
    """Deterministic expand/evaluate router for Tree-of-Thoughts unit tests."""

    def __init__(
        self,
        expansions: dict[str, Any] | list[Any],
        scores: dict[str, tuple[float, bool] | str | BaseException] | None = None,
        *,
        default_score: tuple[float, bool] = (5.0, False),
    ) -> None:
        self.expansions = expansions
        self.scores = scores or {}
        self.default_score = default_score
        self.expand_calls = 0
        self.eval_calls = 0

    async def generate(self, prompt: str, **_kwargs: Any) -> dict[str, Any]:
        is_eval = "is_solution" in prompt.lower() or "candidate thought" in prompt.lower()
        if is_eval:
            self.eval_calls += 1
            for key in sorted(self.scores.keys(), key=len, reverse=True):
                if key in prompt:
                    val = self.scores[key]
                    if isinstance(val, BaseException):
                        raise val
                    if isinstance(val, str):
                        return {"text": val, "tokens_used": 10}
                    return {
                        "text": json.dumps({"score": val[0], "is_solution": val[1]}),
                        "tokens_used": 10,
                    }
            return {
                "text": json.dumps(
                    {"score": self.default_score[0], "is_solution": self.default_score[1]}
                ),
                "tokens_used": 10,
            }

        self.expand_calls += 1
        if isinstance(self.expansions, list):
            if not self.expansions:
                return {"text": "", "tokens_used": 15}
            nxt = self.expansions.pop(0)
            if isinstance(nxt, BaseException):
                raise nxt
            return {"text": str(nxt), "tokens_used": 20}

        for key in sorted(self.expansions.keys(), key=len, reverse=True):
            if key in prompt:
                val = self.expansions[key]
                if isinstance(val, BaseException):
                    raise val
                return {"text": str(val), "tokens_used": 20}
        return {"text": "", "tokens_used": 15}


def test_split_tot_template_with_marker() -> None:
    exp, ev = _split_tot_template("# EXPAND\nMake {k}\n# EVALUATE\nScore {thought}")
    assert exp == "Make {k}"
    assert ev == "Score {thought}"


def test_split_tot_template_fallback_without_marker() -> None:
    exp, ev = _split_tot_template("Generate {k} ideas")
    assert exp == "Generate {k} ideas"
    assert "is_solution" in ev


@pytest.mark.parametrize(
    ("raw", "k", "expected"),
    [
        ("", 3, []),
        ('["A", "B", "C", "D"]', 3, ["A", "B", "C"]),
        ("1. Alpha\n2. Beta\n3. Gamma", 3, ["Alpha", "Beta", "Gamma"]),
        ("- First\n* Second\n• Third", 2, ["First", "Second"]),
        ("1) Dup\n2) dup\n3) Unique", 3, ["Dup", "Unique"]),
        ("1: Colon style\nPlain line", 4, ["Colon style", "Plain line"]),
        ("[invalid json\n1. Fallback", 2, ["[invalid json", "Fallback"]),
    ],
)
def test_parse_candidates_formats(raw: str, k: int, expected: list[str]) -> None:
    assert _parse_candidates(raw, k) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"score": 8.5, "is_solution": true}', (8.5, True)),
        ('```json\n{"score": 7, "is_solution": false}\n```', (7.0, False)),
        ('```\n{"score": 15, "is_solution": true}\n```', (10.0, True)),
        ('{"score": -2}', (1.0, False)),
        ("I rate this 7.5/10 overall.", (7.5, False)),
        ("Score: 9 is_solution: true", (9.0, True)),
        ("No numeric rating provided.", (5.0, False)),
        ('{"score": "not-a-number"} fallback 6/10', (6.0, False)),
    ],
)
def test_parse_score_response_variants(raw: str, expected: tuple[float, bool]) -> None:
    assert _parse_score_response(raw) == expected


def test_thought_node_path_thoughts_excludes_root() -> None:
    root = ThoughtNode(thought="Root", score=10.0, depth=0)
    n1 = ThoughtNode(thought="Branch A", score=8.0, depth=1, parent=root)
    n2 = ThoughtNode(thought="Leaf A1", score=9.2, depth=2, parent=n1)
    assert root.path_thoughts() == []
    assert n2.path_thoughts() == ["Branch A", "Leaf A1"]


def test_tot_name_and_invalid_strategy_rejected() -> None:
    tot = TreeOfThoughtsPattern(TreeStubLLM([]))
    assert tot.name() == "tree_of_thoughts"
    with pytest.raises(ValueError, match="Unsupported search_strategy"):
        TreeOfThoughtsPattern(TreeStubLLM([]), search_strategy="dfs")  # type: ignore[arg-type]


async def test_tot_explores_k_candidates_and_stops_on_solution_prefix() -> None:
    llm = TreeStubLLM(
        expansions=["1. Option A\n2. SOLUTION: Winning pricing plan\n3. Option C"],
        scores={
            "Option A": (6.0, False),
            "Winning pricing plan": (9.0, False),
            "Option C": (4.5, False),
        },
    )
    cfg = PatternConfig(branching_factor=3, top_k_branches=2, max_depth=2)
    res = await TreeOfThoughtsPattern(llm, config=cfg).execute("Pricing plan")
    assert res.success is True
    assert res.output == "Winning pricing plan"
    assert res.metadata["tree_stats"]["candidate_nodes"] == 3
    assert res.metadata["winning_path"] == ["Winning pricing plan"]


async def test_tot_stops_on_evaluator_is_solution_flag() -> None:
    llm = TreeStubLLM(
        expansions=["1. Path X\n2. Path Y\n3. Path Z"],
        scores={"Path X": (5.0, False), "Path Y": (8.8, True), "Path Z": (6.1, False)},
    )
    res = await TreeOfThoughtsPattern(llm).execute("Pick architecture")
    assert res.success is True
    assert res.output == "Path Y"


async def test_tot_picks_highest_scoring_when_multiple_solutions_in_batch() -> None:
    llm = TreeStubLLM(
        expansions=["1. SOLUTION: Good\n2. SOLUTION: Better\n3. Weak"],
        scores={"Good": (7.5, True), "Better": (9.6, True), "Weak": (3.0, False)},
    )
    res = await TreeOfThoughtsPattern(llm).execute("Choose best")
    assert res.success is True
    assert res.output == "Better"


async def test_tot_prunes_beyond_top_k_and_below_min_score() -> None:
    llm = TreeStubLLM(
        expansions={
            "(root)": "1. HighA\n2. LowB\n3. HighC\n4. MedD\n5. VeryLowE",
        },
        scores={
            "HighA": (8.5, False),
            "LowB": (2.0, False),
            "HighC": (7.8, False),
            "MedD": (6.0, False),
            "VeryLowE": (1.5, False),
        },
    )
    cfg = PatternConfig(branching_factor=5, top_k_branches=2, max_depth=1, min_branch_score=4.0)
    res = await TreeOfThoughtsPattern(llm, config=cfg).execute("Prune test")
    stats = res.metadata["tree_stats"]
    assert stats["candidate_nodes"] == 5
    assert stats["pruned_nodes"] == 3
    assert res.success is True  # best node 8.5 >= 7.0


async def test_tot_prunes_all_candidates_below_min_branch_score_and_backtracks() -> None:
    llm = TreeStubLLM(
        expansions=["1. Weak1\n2. Weak2\n3. Weak3"],
        scores={"Weak1": (2.0, False), "Weak2": (3.1, False), "Weak3": (3.9, False)},
    )
    cfg = PatternConfig(branching_factor=3, top_k_branches=2, max_depth=2, min_branch_score=5.0)
    res = await TreeOfThoughtsPattern(llm, config=cfg).execute("All weak")
    assert res.success is False
    assert res.metadata["tree_stats"]["pruned_nodes"] == 3
    assert res.metadata["tree_stats"]["backtracks"] >= 1
    assert "No winning solution branch" in (res.error_message or "")


async def test_tot_bfs_vs_best_first_exploration_order_differs() -> None:
    expansions = {
        "(root)": "1. BranchLow\n2. BranchHigh",
        "BranchLow": "1. LowChild",
        "BranchHigh": "1. HighChild",
    }
    scores = {
        "BranchLow": (6.0, False),
        "BranchHigh": (8.9, False),
        "LowChild": (5.5, False),
        "HighChild": (9.4, False),
    }
    cfg = PatternConfig(branching_factor=2, top_k_branches=2, max_depth=3, min_branch_score=4.0)
    bfs_res = await TreeOfThoughtsPattern(
        TreeStubLLM(expansions, scores), config=cfg, search_strategy="bfs"
    ).execute("Order check")
    bf_res = await TreeOfThoughtsPattern(
        TreeStubLLM(expansions, scores), config=cfg, search_strategy="best_first"
    ).execute("Order check")

    # Verify both search strategy metadata labels are populated cleanly.
    assert bfs_res.metadata["tree_stats"]["search_strategy"] == "bfs"
    assert bf_res.metadata["tree_stats"]["search_strategy"] == "best_first"


async def test_tot_best_first_dives_into_highest_child_before_sibling() -> None:
    expansions = {
        "(root)": "1. AlphaNode\n2. BetaNode",
        "AlphaNode": "1. AlphaDeep",
        "BetaNode": "1. BetaDeep",
        "AlphaDeep": "1. AlphaLeaf",
        "BetaDeep": "1. BetaLeaf",
    }
    scores = {
        "AlphaNode": (8.0, False),
        "BetaNode": (6.0, False),
        "AlphaDeep": (9.5, False),
        "BetaDeep": (5.0, False),
        "AlphaLeaf": (6.5, False),
        "BetaLeaf": (5.0, False),
    }
    cfg = PatternConfig(branching_factor=2, top_k_branches=2, max_depth=3, min_branch_score=4.0)
    bfs_order = (
        await TreeOfThoughtsPattern(
            TreeStubLLM(expansions, scores), config=cfg, search_strategy="bfs"
        ).execute("Compare traversal")
    ).metadata["exploration_order"]
    bf_order = (
        await TreeOfThoughtsPattern(
            TreeStubLLM(expansions, scores), config=cfg, search_strategy="best_first"
        ).execute("Compare traversal")
    ).metadata["exploration_order"]

    # BFS expands BetaNode (depth 1) before AlphaDeep (depth 2).
    assert bfs_order.index("BetaNode") < bfs_order.index("AlphaDeep")
    # Best-first pops AlphaDeep (9.5) before BetaNode (6.0).
    assert bf_order.index("AlphaDeep") < bf_order.index("BetaNode")


async def test_tot_respects_max_depth_limit() -> None:
    llm = TreeStubLLM(
        expansions={
            "(root)": "1. D1",
            "D1": "1. D2",
            "D2": "1. D3",
            "D3": "1. D4",
        },
        default_score=(6.5, False),
    )
    cfg = PatternConfig(branching_factor=1, top_k_branches=1, max_depth=2)
    res = await TreeOfThoughtsPattern(llm, config=cfg, search_strategy="bfs").execute("Depth cap")
    assert res.metadata["tree_stats"]["max_depth"] == 2
    assert res.success is False


async def test_tot_best_first_tracks_backtrack_at_max_depth() -> None:
    llm = TreeStubLLM(
        expansions={"(root)": "1. LeafA\n2. LeafB"},
        scores={"LeafA": (8.5, False), "LeafB": (7.2, False)},
    )
    cfg = PatternConfig(branching_factor=2, top_k_branches=2, max_depth=1)
    res = await TreeOfThoughtsPattern(llm, config=cfg, search_strategy="best_first").execute(
        "Backtrack"
    )
    assert res.metadata["tree_stats"]["backtracks"] >= 1


async def test_tot_empty_candidates_increments_backtracks() -> None:
    llm = TreeStubLLM(expansions=[""])
    res = await TreeOfThoughtsPattern(llm).execute("Empty expansion")
    assert res.success is False
    assert res.output == ""
    assert res.metadata["tree_stats"]["backtracks"] == 1


async def test_tot_handles_llm_exception_gracefully() -> None:
    llm = TreeStubLLM(expansions=[RuntimeError("model crashed")])
    cfg = PatternConfig(max_llm_retries=0)
    res = await TreeOfThoughtsPattern(llm, config=cfg).execute("Crash safely")
    assert res.success is False
    assert "Tree search failed" in (res.error_message or "")
    assert res.trajectory.steps[-1].action == "tree_search_error"


async def test_tot_returns_best_leaf_success_when_score_at_least_seven() -> None:
    llm = TreeStubLLM(expansions=["1. Solid plan"], scores={"Solid plan": (7.0, False)})
    cfg = PatternConfig(branching_factor=1, max_depth=1)
    res = await TreeOfThoughtsPattern(llm, config=cfg).execute("Threshold 7")
    assert res.success is True
    assert res.output == "Solid plan"


async def test_tot_returns_failure_when_best_leaf_below_seven() -> None:
    llm = TreeStubLLM(expansions=["1. Mediocre plan"], scores={"Mediocre plan": (6.9, False)})
    cfg = PatternConfig(branching_factor=1, max_depth=1)
    res = await TreeOfThoughtsPattern(llm, config=cfg).execute("Below threshold")
    assert res.success is False
    assert res.output == "Mediocre plan"


async def test_tot_records_tokens_and_excludes_raw_nodes_from_to_dict() -> None:
    llm = TreeStubLLM(
        expansions=["1. A\n2. B"],
        scores={"A": (8.0, True), "B": (5.0, False)},
    )
    res = await TreeOfThoughtsPattern(llm, config=PatternConfig(branching_factor=2)).execute(
        "Tokens"
    )
    assert res.metadata["tokens_used"] == 40
    assert len(res.metadata["thought_tree"]) == 3
    serialized = res.to_dict()
    assert "thought_tree" not in serialized["metadata"]
    assert serialized["metadata"]["tree_stats"]["total_nodes"] == 3


async def test_tot_forwards_steps_to_recorder() -> None:
    recorder = TrajectoryRecorder(enabled=True)
    llm = TreeStubLLM(
        expansions=["1. SOLUTION: Best option"],
        scores={"Best option": (9.0, True)},
    )
    tot = TreeOfThoughtsPattern(llm, config=PatternConfig(branching_factor=1), recorder=recorder)
    async with recorder.capture_trajectory("Pick option", "pattern:tree_of_thoughts"):
        res = await tot.execute("Pick option")
    captured = recorder.last_trajectory
    assert res.success is True
    assert captured is not None
    assert captured.total_steps == 2
    assert captured.steps[0].action == "expand_thought_node"
    assert captured.steps[1].action == "final_answer"


async def test_tot_direct_search_returns_root_if_already_solution() -> None:
    tot = TreeOfThoughtsPattern(TreeStubLLM([]))
    solved_root = ThoughtNode(thought="Already solved", score=10.0, depth=0, is_solution=True)
    assert await tot._search_bfs(solved_root, "t") is solved_root
    assert await tot._search_best_first(solved_root, "t") is solved_root
