"""
Tree-of-Thoughts cognitive reasoning pattern: deliberate BFS and best-first search (W4-02).

Reference: Yao et al. (2023), "Tree of Thoughts: Deliberate Problem Solving with Large Language
Models".
"""

from __future__ import annotations

import heapq
import json
import re
import time
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from product_value_system.agents.patterns.base_pattern import (
    BasePattern,
    PatternConfig,
    PatternResult,
    load_prompt_template,
)
from product_value_system.evaluation.trajectory import Trajectory, TrajectoryStep

_NUMBERED_LINE_RE = re.compile(r"^\s*(?:\d+[\.\):]|[-*•])\s*(.+)$")
_SCORE_RE = re.compile(r"(?<!\d)(10(?:\.0+)?|[0-9](?:\.\d+)?)\s*(?:/\s*10)?(?!\d)")
_SOLUTION_PREFIX_RE = re.compile(r"(?i)^(?:solution|final\s+answer)\s*:\s*(.+)$")


def _split_tot_template(raw: str) -> tuple[str, str]:
    if "# EVALUATE" in raw:
        expand_part, eval_part = raw.split("# EVALUATE", 1)
        expand_part = expand_part.replace("# EXPAND", "").strip()
        return expand_part, eval_part.strip()
    return raw.strip(), (
        "Score candidate thought 1-10 for task {task}: {thought}. "
        'Return JSON: {{"score": 7, "is_solution": false}}'
    )


def _parse_candidates(raw_text: str, k: int) -> list[str]:
    stripped = raw_text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        try:
            loaded = json.loads(stripped)
            if isinstance(loaded, list):
                return [str(item).strip() for item in loaded if str(item).strip()][:k]
        except json.JSONDecodeError:
            pass
    candidates: list[str] = []
    seen: set[str] = set()
    for line in stripped.splitlines():
        clean = line.strip()
        if not clean:
            continue
        match = _NUMBERED_LINE_RE.match(clean)
        item = match.group(1).strip() if match else clean
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            candidates.append(item)
        if len(candidates) >= k:
            break
    return candidates


def _parse_score_response(raw_text: str) -> tuple[float, bool]:
    stripped = raw_text.strip()
    if "```json" in stripped:
        stripped = stripped.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in stripped:
        stripped = stripped.split("```", 1)[1].split("```", 1)[0].strip()
    if "{" in stripped and "}" in stripped:
        blob = stripped[stripped.index("{") : stripped.rindex("}") + 1]
        try:
            parsed = json.loads(blob)
            if isinstance(parsed, dict) and "score" in parsed:
                val = max(1.0, min(10.0, float(parsed["score"])))
                return round(val, 3), bool(parsed.get("is_solution", False))
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    match = _SCORE_RE.search(stripped)
    if match:
        val = max(1.0, min(10.0, float(match.group(1))))
        return round(val, 3), "is_solution: true" in stripped.lower()
    return 5.0, False


@dataclass
class ThoughtNode:
    """Single reasoning state node within a Tree-of-Thoughts exploration tree."""

    thought: str
    score: float
    depth: int
    parent: ThoughtNode | None = None
    children: list[ThoughtNode] = field(default_factory=list)
    is_solution: bool = False
    node_id: int = 0
    answer: str | None = None
    pruned: bool = False

    def path_thoughts(self) -> list[str]:
        """Return ordered thoughts from depth-1 ancestor down to this node."""
        chain: list[str] = []
        cursor: ThoughtNode | None = self
        while cursor is not None and cursor.depth > 0:
            chain.append(cursor.thought)
            cursor = cursor.parent
        chain.reverse()
        return chain


@dataclass
class _ToTRunState:
    """Task-local mutable state isolating concurrent Tree-of-Thoughts executions."""

    all_nodes: list[ThoughtNode] = field(default_factory=list)
    exploration_order: list[str] = field(default_factory=list)
    steps: list[TrajectoryStep] = field(default_factory=list)
    total_tokens: int = 0
    expanded_nodes: int = 0
    pruned_nodes: int = 0
    backtracks: int = 0
    next_node_id: int = 0
    best_node: ThoughtNode | None = None
    last_eval_is_solution: bool = False


class TreeOfThoughtsPattern(BasePattern):
    """Explores K candidate branches per node with LLM promise scoring, pruning, and search."""

    DEFAULT_TEMPLATE = "tot_template.txt"

    def __init__(
        self,
        llm_adapter: Any,
        tool_adapter: Any | None = None,
        config: PatternConfig | None = None,
        *,
        search_strategy: Literal["bfs", "best_first"] | None = None,
        recorder: Any | None = None,
    ) -> None:
        super().__init__(llm_adapter, tool_adapter, config, recorder=recorder)
        strategy = search_strategy or self.config.search_strategy
        if strategy not in {"bfs", "best_first"}:
            raise ValueError(f"Unsupported search_strategy: {strategy!r}")
        self.search_strategy: Literal["bfs", "best_first"] = strategy
        template_ref = self.config.prompt_template or self.DEFAULT_TEMPLATE
        self._expand_template, self._eval_template = _split_tot_template(
            load_prompt_template(template_ref)
        )
        self._state_var: ContextVar[_ToTRunState | None] = ContextVar(
            f"tot_run_state_{id(self)}", default=None
        )
        self._reset_run_state()

    def _get_state(self) -> _ToTRunState:
        state = self._state_var.get()
        if state is None:
            state = _ToTRunState()
            self._state_var.set(state)
        return state

    def _reset_run_state(self) -> None:
        self._state_var.set(_ToTRunState())

    @property
    def _all_nodes(self) -> list[ThoughtNode]:
        return self._get_state().all_nodes

    @property
    def _exploration_order(self) -> list[str]:
        return self._get_state().exploration_order

    @property
    def _steps(self) -> list[TrajectoryStep]:
        return self._get_state().steps

    @property
    def _total_tokens(self) -> int:
        return self._get_state().total_tokens

    @_total_tokens.setter
    def _total_tokens(self, value: int) -> None:
        self._get_state().total_tokens = value

    @property
    def _expanded_nodes(self) -> int:
        return self._get_state().expanded_nodes

    @_expanded_nodes.setter
    def _expanded_nodes(self, value: int) -> None:
        self._get_state().expanded_nodes = value

    @property
    def _pruned_nodes(self) -> int:
        return self._get_state().pruned_nodes

    @_pruned_nodes.setter
    def _pruned_nodes(self, value: int) -> None:
        self._get_state().pruned_nodes = value

    @property
    def _backtracks(self) -> int:
        return self._get_state().backtracks

    @_backtracks.setter
    def _backtracks(self, value: int) -> None:
        self._get_state().backtracks = value

    @property
    def _next_node_id(self) -> int:
        return self._get_state().next_node_id

    @_next_node_id.setter
    def _next_node_id(self, value: int) -> None:
        self._get_state().next_node_id = value

    @property
    def _best_node(self) -> ThoughtNode | None:
        return self._get_state().best_node

    @_best_node.setter
    def _best_node(self, value: ThoughtNode | None) -> None:
        self._get_state().best_node = value

    @property
    def _last_eval_is_solution(self) -> bool:
        return self._get_state().last_eval_is_solution

    @_last_eval_is_solution.setter
    def _last_eval_is_solution(self, value: bool) -> None:
        self._get_state().last_eval_is_solution = value

    def name(self) -> str:
        """Execute name for ``TreeOfThoughtsPattern``.

        Returns:
            str: Computed result of ``name``.
        """
        return "tree_of_thoughts"

    def _new_node(
        self,
        *,
        thought: str,
        score: float,
        depth: int,
        parent: ThoughtNode | None,
        is_solution: bool = False,
        answer: str | None = None,
    ) -> ThoughtNode:
        node = ThoughtNode(
            thought=thought,
            score=score,
            depth=depth,
            parent=parent,
            is_solution=is_solution,
            node_id=self._next_node_id,
            answer=answer,
        )
        self._next_node_id += 1
        self._all_nodes.append(node)
        if depth > 0 and (self._best_node is None or node.score > self._best_node.score):
            self._best_node = node
        return node

    def _record_trace(
        self,
        *,
        observation: str,
        thought: str,
        action: str,
        action_input: dict[str, Any],
        result: Any,
        duration_ms: float = 0.0,
        error: str | None = None,
    ) -> None:
        step = TrajectoryStep(
            timestamp=datetime.now(UTC),
            step_number=len(self._steps) + 1,
            observation=observation,
            thought=thought,
            action=action,
            action_input=action_input,
            result=result,
            duration_ms=duration_ms,
            error=error,
            is_tool_call=action not in {"final_answer", "prune_branch"},
        )
        self._steps.append(step)
        recorder = self._get_recorder()
        if recorder is not None:
            recorder.record_step_sync(
                step.observation,
                step.thought,
                step.action,
                step.action_input,
                step.result,
                duration_ms=duration_ms,
                error=error,
            )

    async def _generate_candidate_thoughts(
        self,
        node: ThoughtNode,
        task: str,
        k: int,
    ) -> list[str]:
        """Ask the LLM for ``k`` distinct candidate continuations from ``node``."""
        path_items = node.path_thoughts()
        path_text = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(path_items)) or "(root)"
        prompt = self._expand_template.format(
            task=task,
            depth=node.depth,
            max_depth=self.config.max_depth,
            path=path_text,
            k=k,
        )
        res = await self._call_llm(prompt, temperature=self.config.temperature)
        self._total_tokens += res.tokens_used
        return _parse_candidates(res.text, k)

    async def _evaluate_thought(
        self,
        thought: str,
        task: str,
        *,
        path_text: str = "(root)",
    ) -> float:
        """Score a candidate thought's promise on the ``[1.0, 10.0]`` scale."""
        prompt = self._eval_template.format(task=task, path=path_text, thought=thought)
        res = await self._call_llm(prompt, temperature=self.config.evaluation_temperature)
        self._total_tokens += res.tokens_used
        score, is_sol = _parse_score_response(res.text)
        self._last_eval_is_solution = is_sol
        return score

    async def _expand_node(
        self, node: ThoughtNode, task: str
    ) -> tuple[list[ThoughtNode], ThoughtNode | None]:
        """Generate, evaluate, and prune children of ``node``; return ``(kept, solution)``."""
        t0 = time.perf_counter()
        self._expanded_nodes += 1
        self._exploration_order.append(node.thought)
        candidates = await self._generate_candidate_thoughts(
            node, task, self.config.branching_factor
        )
        if not candidates:
            self._backtracks += 1
            return [], None

        path_text = "\n".join(node.path_thoughts()) or "(root)"
        children: list[ThoughtNode] = []
        solution_node: ThoughtNode | None = None

        for raw_candidate in candidates:
            sol_match = _SOLUTION_PREFIX_RE.match(raw_candidate)
            marked_sol = sol_match is not None
            clean_thought = sol_match.group(1).strip() if sol_match else raw_candidate
            self._last_eval_is_solution = False
            score = await self._evaluate_thought(clean_thought, task, path_text=path_text)
            is_solution = marked_sol or self._last_eval_is_solution
            child = self._new_node(
                thought=clean_thought,
                score=score,
                depth=node.depth + 1,
                parent=node,
                is_solution=is_solution,
                answer=clean_thought if is_solution else None,
            )
            node.children.append(child)
            children.append(child)
            if is_solution and (solution_node is None or child.score > solution_node.score):
                solution_node = child

        ranked = sorted(children, key=lambda n: n.score, reverse=True)
        keep_limit = min(self.config.top_k_branches, len(ranked))
        kept: list[ThoughtNode] = []
        for idx, child in enumerate(ranked):
            if idx < keep_limit and child.score >= self.config.min_branch_score:
                kept.append(child)
            else:
                child.pruned = True
                self._pruned_nodes += 1

        if not kept and solution_node is None:
            self._backtracks += 1

        self._record_trace(
            observation=f"Depth {node.depth} node '{node.thought[:60]}' (score={node.score:.1f}).",
            thought=(
                f"Expanded {len(children)} candidate thought(s); kept {len(kept)} top branch(es) "
                f"and pruned {len(children) - len(kept)}."
            ),
            action="expand_thought_node",
            action_input={"depth": node.depth, "k": self.config.branching_factor},
            result=[
                {"thought": c.thought[:80], "score": c.score, "pruned": c.pruned} for c in ranked
            ],
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return kept, solution_node

    async def _search_bfs(self, root: ThoughtNode, task: str) -> ThoughtNode | None:
        """Breadth-first exploration across levels up to ``config.max_depth``."""
        queue: deque[ThoughtNode] = deque([root])
        while queue:
            current = queue.popleft()
            if current.is_solution:
                return current
            if current.depth >= self.config.max_depth:
                continue
            kept, solution = await self._expand_node(current, task)
            if solution is not None:
                self._exploration_order.append(solution.thought)
                return solution
            queue.extend(kept)
        return None

    async def _search_best_first(self, root: ThoughtNode, task: str) -> ThoughtNode | None:
        """Greedy best-first exploration ordered by highest candidate promise score."""
        counter = 0
        heap: list[tuple[float, int, ThoughtNode]] = [(-root.score, counter, root)]
        while heap:
            _neg_score, _seq, current = heapq.heappop(heap)
            if current.is_solution:
                return current
            if current.depth >= self.config.max_depth:
                if heap:
                    self._backtracks += 1
                continue
            kept, solution = await self._expand_node(current, task)
            if solution is not None:
                self._exploration_order.append(solution.thought)
                return solution
            for child in kept:
                counter += 1
                heapq.heappush(heap, (-child.score, counter, child))
        return None

    async def execute(
        self,
        task: str,
        context: dict[str, Any] | None = None,  # noqa: ARG002
    ) -> PatternResult:
        """Search reasoning branches using BFS or best-first search with pruning."""
        self._reset_run_state()
        started_at = datetime.now(UTC)
        started_mono = time.perf_counter()
        root = self._new_node(thought=f"Root: {task}", score=10.0, depth=0, parent=None)
        error_message: str | None = None
        solution: ThoughtNode | None = None

        try:
            if self.search_strategy == "best_first":
                solution = await self._search_best_first(root, task)
            else:
                solution = await self._search_bfs(root, task)
        except Exception as exc:
            error_message = f"Tree search failed ({type(exc).__name__}): {exc}"
            self._record_trace(
                observation=f"Search interrupted at strategy={self.search_strategy}.",
                thought="Encountered error while expanding thought tree.",
                action="tree_search_error",
                action_input={},
                result=None,
                error=error_message,
            )

        chosen = solution or self._best_node
        if solution is not None:
            success = True
            output = solution.answer or solution.thought
        elif error_message is None and chosen is not None and chosen.score >= 7.0:
            success = True
            output = chosen.thought
        else:
            success = False
            output = chosen.thought if chosen is not None else ""
            if error_message is None:
                error_message = (
                    f"No winning solution branch reached within max_depth={self.config.max_depth}."
                )

        if chosen is not None and success:
            self._record_trace(
                observation=f"Selected branch score={chosen.score:.1f} at depth {chosen.depth}.",
                thought="Concluding Tree-of-Thoughts search with highest-scoring solution path.",
                action="final_answer",
                action_input={},
                result=output,
            )

        elapsed_ms = (time.perf_counter() - started_mono) * 1000.0
        max_depth_reached = max((n.depth for n in self._all_nodes), default=0)
        tree_stats = {
            "total_nodes": len(self._all_nodes),
            "candidate_nodes": max(0, len(self._all_nodes) - 1),
            "expanded_nodes": self._expanded_nodes,
            "pruned_nodes": self._pruned_nodes,
            "max_depth": max_depth_reached,
            "backtracks": self._backtracks,
            "search_strategy": self.search_strategy,
            "best_score": chosen.score if chosen is not None else 0.0,
        }
        trajectory = Trajectory(
            steps=list(self._steps),
            metadata={
                "task": task,
                "agent_type": f"pattern:{self.name()}",
                "pattern_name": self.name(),
                "start_time": started_at,
                "end_time": datetime.now(UTC),
                "total_duration": round(elapsed_ms, 3),
                "success": success,
                "error_message": error_message,
                "tokens_used": self._total_tokens,
                "tree_stats": tree_stats,
            },
        )
        self._log_completion(
            success=success,
            steps=len(self._steps),
            tokens=self._total_tokens,
            latency_ms=elapsed_ms,
        )
        return PatternResult(
            output=output,
            success=success,
            trajectory=trajectory,
            metadata={
                "steps_taken": len(self._steps),
                "tokens_used": self._total_tokens,
                "latency_ms": round(elapsed_ms, 3),
                "tree_stats": tree_stats,
                "thought_tree": list(self._all_nodes),
                "exploration_order": list(self._exploration_order),
                "winning_path": chosen.path_thoughts() if chosen is not None else [],
                "pattern_name": self.name(),
            },
            pattern_name=self.name(),
            error_message=error_message,
        )


__all__ = ["ThoughtNode", "TreeOfThoughtsPattern"]
