"""Unit tests for TaskComplexityAnalyzer (W6-04 / FR-1 / AC-1 / 25+ tests)."""

from __future__ import annotations

import pytest

from product_value_system.routing.complexity_analyzer import TaskComplexityAnalyzer
from product_value_system.routing.types import ComplexityTier


class TestTaskComplexityAnalyzer:
    def test_complexity_simple_task(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        result = analyzer.analyze("Summarize this article in 3 sentences.")
        assert result.tier == ComplexityTier.SIMPLE
        assert result.score < 33
        assert result.domain == "extraction"
        assert 0.55 <= result.confidence <= 1.0

    def test_complexity_complex_task(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        prompt = (
            "Design a distributed system architecture for a real-time collaborative code editor "
            "with operational transformation, conflict resolution, and sub-100ms latency at 10K "
            "concurrent users. Provide detailed component diagrams and scalability analysis."
        )
        result = analyzer.analyze(prompt)
        assert result.tier == ComplexityTier.COMPLEX
        assert result.score > 67
        assert result.domain in {"reasoning", "coding"}

    def test_complexity_code_detection(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        prompt = (
            "Here's my Python code:\n"
            "```python\n"
            "def fibonacci(n):\n"
            "    if n <= 1: return n\n"
            "    return fibonacci(n-1) + fibonacci(n-2)\n"
            "```\n"
            "Optimize this function."
        )
        result = analyzer.analyze(prompt)
        assert result.features["has_code"] == 1.0
        assert result.score > 50
        assert result.domain == "coding"

    def test_complexity_feature_weights(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        result = analyzer.analyze("Simple short task.")
        assert "prompt_length" in result.features
        assert "sentence_count" in result.features
        assert "has_code" in result.features
        assert "has_structured_data" in result.features
        assert "keyword_complexity" in result.features
        assert result.features["prompt_length"] < 0.5

    def test_empty_and_whitespace_prompts_are_simple(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        r_empty = analyzer.analyze("")
        r_ws = analyzer.analyze("    \n\t  ")
        assert r_empty.tier == ComplexityTier.SIMPLE
        assert r_ws.tier == ComplexityTier.SIMPLE
        assert r_empty.domain == "general"

    def test_structured_data_json_increases_score(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        plain = analyzer.analyze("Check this user record.")
        structured = analyzer.analyze(
            'Compare and explain this JSON payload: '
            '{"user_id": 42, "plan": "enterprise", "seats": 100}'
        )
        assert structured.features["has_structured_data"] == 1.0
        assert structured.score > plain.score

    @pytest.mark.parametrize(
        "prompt,expected_domain",
        [
            ("Implement a Python function to parse CSV rows without bugs.", "coding"),
            ("Calculate the derivative and solve this probability equation.", "math"),
            ("Explain why distributed consensus requires quorum intersection.", "reasoning"),
            ("Write a creative short story and poem about autumn.", "creative"),
            ("Extract email addresses and retrieve invoice numbers.", "extraction"),
            ("Hello there.", "general"),
        ],
    )
    def test_domain_detection_all_categories(self, prompt: str, expected_domain: str) -> None:
        analyzer = TaskComplexityAnalyzer()
        res = analyzer.analyze(prompt)
        assert res.domain == expected_domain

    @pytest.mark.parametrize(
        "prompt,expected_tier",
        [
            ("Summarize this.", ComplexityTier.SIMPLE),
            ("List 5 fruits.", ComplexityTier.SIMPLE),
            ("Classify this ticket as urgent or normal.", ComplexityTier.SIMPLE),
            ("Extract phone numbers from this memo.", ComplexityTier.SIMPLE),
            (
                "Compare blue-green and canary deployment strategies for our API "
                "and outline rollback checks.",
                ComplexityTier.MEDIUM,
            ),
            (
                "Explain how to troubleshoot memory leaks in a worker service "
                "and recommend monitoring.",
                ComplexityTier.MEDIUM,
            ),
            (
                "Design a distributed consensus algorithm.",
                ComplexityTier.COMPLEX,
            ),
            (
                "Prove the convergence theorem for contextual bandits "
                "and analyze formal regret bounds.",
                ComplexityTier.COMPLEX,
            ),
        ],
    )
    def test_tier_classification_across_representative_tasks(
        self,
        prompt: str,
        expected_tier: ComplexityTier,
    ) -> None:
        analyzer = TaskComplexityAnalyzer()
        res = analyzer.analyze(prompt)
        assert res.tier == expected_tier

    def test_long_multi_sentence_prompt_saturates_length_and_sentence_features(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        long_prompt = " ".join(
            f"Sentence {i} explains a detailed operational constraint for system evaluation."
            for i in range(25)
        )
        res = analyzer.analyze(long_prompt)
        assert res.features["prompt_length"] == 1.0
        assert res.features["sentence_count"] == 1.0
        assert res.score > 45.0

    def test_context_hints_and_domain_override(self) -> None:
        analyzer = TaskComplexityAnalyzer()
        res = analyzer.analyze(
            "Short prompt.",
            context={"multi_step": True, "complexity_hint": 90, "domain": "math"},
        )
        assert res.domain == "math"
        assert res.score > 50.0

    def test_custom_yaml_style_config_overrides_thresholds_and_domains(self) -> None:
        cfg = {
            "complexity": {
                "thresholds": {"simple": [0, 10], "medium": [11, 20], "complex": [21, 100]},
                "domains": {"finance": {"keywords": ["ledger", "ebitda"]}},
            }
        }
        analyzer = TaskComplexityAnalyzer(config=cfg)
        res = analyzer.analyze("Explain EBITDA impact on the ledger in detail.")
        assert res.domain == "finance"
        assert res.tier == ComplexityTier.COMPLEX

    @pytest.mark.asyncio
    async def test_analyze_with_llm_success_and_fallback_paths(self) -> None:
        # 1. No LLM classifier -> returns heuristic
        no_llm = TaskComplexityAnalyzer()
        h = await no_llm.analyze_with_llm("Summarize this text.")
        assert h.tier == ComplexityTier.SIMPLE

        # 2. Async LLM classifier returning wrapped JSON
        async def _good_llm(prompt: str) -> str:
            return '```json\n{"tier": "complex", "score": 88, "domain": "math"}\n```'

        with_llm = TaskComplexityAnalyzer(llm_classifier=_good_llm)
        r = await with_llm.analyze_with_llm("Ambiguous prompt")
        assert r.tier == ComplexityTier.COMPLEX
        assert r.score == 88.0
        assert r.domain == "math"
        assert r.features["llm_assisted"] == 1.0

        # 3. Failing LLM classifier degrades gracefully to heuristic
        async def _broken_llm(prompt: str) -> str:
            raise RuntimeError("LLM unavailable")

        broken = TaskComplexityAnalyzer(llm_classifier=_broken_llm)
        r_fb = await broken.analyze_with_llm("Summarize this memo.")
        assert r_fb.tier == ComplexityTier.SIMPLE

    def test_to_dict_serializable(self) -> None:
        res = TaskComplexityAnalyzer().analyze("Extract names from text.")
        d = res.to_dict()
        assert set(d.keys()) == {"score", "tier", "features", "domain", "confidence"}
