"""Real-time task complexity analyzer for W6-04 Advanced Model Routing (FR-1)."""

from __future__ import annotations

import inspect
import json
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from product_value_system.routing.types import ComplexityAnalysis, ComplexityTier

logger = logging.getLogger(__name__)

_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+(?:\s+|$)|\n+")
_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")
_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```")
_CODE_SNIPPET_RE = re.compile(
    r"\b(?:def\s+\w+\s*\(|class\s+\w+|async\s+def|import\s+\w+|from\s+\w+\s+import|"
    r"function\s+\w+\s*\(|const\s+\w+\s*=|SELECT\s+.+\s+FROM|CREATE\s+TABLE)\b",
    re.IGNORECASE,
)
_STRUCTURED_RE = re.compile(
    r"(\{[\s\S]*\"[\w-]+\"\s*:[\s\S]*\}|\|\s*---+\s*\||^\s*-\s+\w+:\s+\S+|"
    r"<\w+>[\s\S]*?</\w+>|\b(?:json|yaml|csv|schema|table|sql)\b)",
    re.IGNORECASE | re.MULTILINE,
)

DEFAULT_COMPLEXITY_CONFIG: dict[str, Any] = {
    "thresholds": {
        "simple": [0, 33],
        "medium": [34, 66],
        "complex": [67, 100],
    },
    "features": {
        "prompt_length": {"weight": 0.30, "short": 100, "long": 1000},
        "sentence_count": {"weight": 0.20, "few": 3, "many": 15},
        "has_code": {"weight": 0.20, "bonus": 20.0},
        "has_structured_data": {"weight": 0.15, "bonus": 15.0},
        "keyword_complexity": {
            "weight": 0.15,
            "keywords": {
                "simple": [
                    "summarize",
                    "extract",
                    "classify",
                    "list",
                    "translate",
                    "format",
                    "count",
                    "label",
                    "what is",
                    "define",
                    "convert",
                ],
                "medium": [
                    "compare",
                    "explain",
                    "refactor",
                    "debug",
                    "evaluate",
                    "recommend",
                    "plan",
                    "review",
                    "outline",
                    "troubleshoot",
                ],
                "complex": [
                    "analyze",
                    "reason",
                    "prove",
                    "design",
                    "optimize",
                    "architect",
                    "architecture",
                    "distributed",
                    "consensus",
                    "theorem",
                    "scalability",
                    "multi-step",
                    "tradeoff",
                    "formal",
                    "synthesize",
                ],
            },
        },
    },
    "domains": {
        "coding": [
            "function",
            "class",
            "code",
            "bug",
            "implement",
            "python",
            "typescript",
            "sql",
            "api",
            "algorithm",
            "refactor",
            "optimize",
            "compiler",
        ],
        "math": [
            "calculate",
            "equation",
            "proof",
            "theorem",
            "integral",
            "derivative",
            "matrix",
            "probability",
            "bayesian",
            "statistical",
            "prove",
        ],
        "reasoning": [
            "analyze",
            "explain",
            "why",
            "cause",
            "infer",
            "architecture",
            "distributed",
            "consensus",
            "strategy",
            "tradeoff",
            "evaluate",
            "design",
            "scalability",
        ],
        "creative": [
            "write",
            "story",
            "poem",
            "creative",
            "narrative",
            "slogan",
            "blog",
            "essay",
            "brainstorm",
        ],
        "extraction": [
            "extract",
            "find",
            "get",
            "retrieve",
            "summarize",
            "classify",
            "list",
            "parse",
            "entities",
            "email",
            "json",
        ],
    },
}


class TaskComplexityAnalyzer:
    """
    Fast (<5ms p95) heuristic task complexity classifier with optional LLM fallback.

    Maps prompts to a 0-100 complexity score, ``ComplexityTier`` (SIMPLE / MEDIUM / COMPLEX),
    feature dictionary, domain tag, and confidence estimate.
    """

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        *,
        llm_classifier: Callable[[str], Awaitable[str] | str] | None = None,
    ) -> None:
        cfg = dict(DEFAULT_COMPLEXITY_CONFIG)
        if config:
            root = config.get("complexity", config)
            if isinstance(root, Mapping):
                if "thresholds" in root and isinstance(root["thresholds"], Mapping):
                    cfg["thresholds"] = dict(root["thresholds"])
                if "features" in root and isinstance(root["features"], Mapping):
                    merged_features = dict(cfg["features"])
                    for k, v in root["features"].items():
                        merged_features[k] = v
                    cfg["features"] = merged_features
                if "domains" in root and isinstance(root["domains"], Mapping):
                    parsed_domains: dict[str, list[str]] = {}
                    for dom, spec in root["domains"].items():
                        if isinstance(spec, Mapping) and "keywords" in spec:
                            parsed_domains[str(dom)] = [str(w).lower() for w in spec["keywords"]]
                        elif isinstance(spec, list):
                            parsed_domains[str(dom)] = [str(w).lower() for w in spec]
                    if parsed_domains:
                        cfg["domains"] = parsed_domains

        self._config = cfg
        self._llm_classifier = llm_classifier

        thresholds = cfg["thresholds"]
        self.simple_max = float(thresholds.get("simple", [0, 33])[1])
        self.medium_max = float(thresholds.get("medium", [34, 66])[1])

        features = cfg["features"]
        pl = features.get("prompt_length", {})
        self._w_length = float(pl.get("weight", 0.30))
        self._len_short = max(1.0, float(pl.get("short", 100)))
        self._len_long = max(self._len_short + 1.0, float(pl.get("long", 1000)))

        sc = features.get("sentence_count", {})
        self._w_sentences = float(sc.get("weight", 0.20))
        self._sent_few = max(1.0, float(sc.get("few", 3)))
        self._sent_many = max(self._sent_few + 1.0, float(sc.get("many", 15)))

        hc = features.get("has_code", {})
        self._w_code = float(hc.get("weight", 0.20))
        self._code_bonus = float(hc.get("bonus", 20.0))

        hs = features.get("has_structured_data", {})
        self._w_structured = float(hs.get("weight", 0.15))
        self._structured_bonus = float(hs.get("bonus", 15.0))

        kw = features.get("keyword_complexity", {})
        self._w_keywords = float(kw.get("weight", 0.15))
        kw_map = kw.get("keywords", {})
        default_kw = DEFAULT_COMPLEXITY_CONFIG["features"]["keyword_complexity"]["keywords"]
        self._simple_kw: tuple[str, ...] = tuple(
            str(w).lower() for w in kw_map.get("simple", default_kw["simple"])
        )
        self._medium_kw: tuple[str, ...] = tuple(
            str(w).lower() for w in kw_map.get("medium", default_kw["medium"])
        )
        self._complex_kw: tuple[str, ...] = tuple(
            str(w).lower() for w in kw_map.get("complex", default_kw["complex"])
        )

        self._domains: dict[str, tuple[str, ...]] = {
            dom: tuple(str(w).lower() for w in words) for dom, words in cfg["domains"].items()
        }

    def _detect_domain(self, lowered: str, words: set[str], has_code: bool) -> str:
        scores: dict[str, float] = {}
        for domain, keywords in self._domains.items():
            hits = 0.0
            for kw in keywords:
                if " " in kw:
                    if kw in lowered:
                        hits += 1.5
                elif kw in words:
                    hits += 1.0
            if hits > 0.0:
                scores[domain] = hits

        if has_code:
            scores["coding"] = scores.get("coding", 0.0) + 2.5

        if not scores:
            return "general"

        # Deterministic tie-breaking: coding > math > reasoning > extraction > creative
        priority = {"coding": 5, "math": 4, "reasoning": 3, "extraction": 2, "creative": 1}
        return max(scores.keys(), key=lambda d: (scores[d], priority.get(d, 0)))

    def _score_to_tier(self, score: float) -> ComplexityTier:
        if score <= self.simple_max:
            return ComplexityTier.SIMPLE
        if score <= self.medium_max:
            return ComplexityTier.MEDIUM
        return ComplexityTier.COMPLEX

    def analyze(
        self,
        prompt: str,
        context: Mapping[str, Any] | None = None,
    ) -> ComplexityAnalysis:
        """Analyze prompt complexity using fast deterministic heuristics (<5ms p95)."""
        text = (prompt or "").strip()
        if not text:
            return ComplexityAnalysis(
                score=5.0,
                tier=ComplexityTier.SIMPLE,
                features={
                    "prompt_length": 0.0,
                    "sentence_count": 0.0,
                    "has_code": 0.0,
                    "has_structured_data": 0.0,
                    "keyword_complexity": 0.0,
                },
                domain="general",
                confidence=0.95,
            )

        lowered = text.lower()
        words_list = _WORD_RE.findall(lowered)
        words_set = set(words_list)

        # 1. Normalized prompt length [0, 1]
        char_len = float(len(text))
        if char_len <= self._len_short:
            length_feat = (char_len / self._len_short) * 0.30
        elif char_len >= self._len_long:
            length_feat = 1.0
        else:
            length_feat = 0.30 + 0.70 * (
                (char_len - self._len_short) / (self._len_long - self._len_short)
            )

        # 2. Normalized sentence count [0, 1]
        sentences = [s for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
        n_sentences = float(max(1, len(sentences)))
        if n_sentences <= self._sent_few:
            sentence_feat = (n_sentences / self._sent_few) * 0.30
        elif n_sentences >= self._sent_many:
            sentence_feat = 1.0
        else:
            sentence_feat = 0.30 + 0.70 * (
                (n_sentences - self._sent_few) / (self._sent_many - self._sent_few)
            )

        # 3. Structural markers: code & structured data
        has_code = bool(_CODE_FENCE_RE.search(text) or _CODE_SNIPPET_RE.search(text))
        has_structured = bool(_STRUCTURED_RE.search(text))
        code_feat = 1.0 if has_code else 0.0
        structured_feat = 1.0 if has_structured else 0.0

        # 4. Keyword complexity signal [0, 1]
        simple_hits = sum(
            1 for kw in self._simple_kw if (kw in lowered if " " in kw else kw in words_set)
        )
        medium_hits = sum(
            1 for kw in self._medium_kw if (kw in lowered if " " in kw else kw in words_set)
        )
        complex_hits = sum(
            1 for kw in self._complex_kw if (kw in lowered if " " in kw else kw in words_set)
        )

        if complex_hits > 0:
            keyword_feat = min(1.0, 0.70 + 0.10 * (complex_hits - 1))
        elif medium_hits > 0:
            keyword_feat = min(0.75, 0.45 + 0.10 * (medium_hits - 1))
        elif simple_hits > 0:
            keyword_feat = 0.05
        else:
            keyword_feat = 0.25

        # Weighted baseline score [0, 100]
        base_score = 100.0 * (
            self._w_length * length_feat
            + self._w_sentences * sentence_feat
            + self._w_code * code_feat
            + self._w_structured * structured_feat
            + self._w_keywords * keyword_feat
        )

        # Explicit complexity bonuses & domain-aware adjustments
        bonus = 0.0
        if has_code:
            bonus += self._code_bonus
        if has_structured:
            bonus += self._structured_bonus
        if complex_hits >= 2:
            bonus += min(45.0, 22.0 + 11.0 * (complex_hits - 1))
        elif complex_hits == 1:
            bonus += 18.0
        elif medium_hits >= 1 and simple_hits == 0:
            bonus += 18.0 + min(10.0, 5.0 * (medium_hits - 1))
        elif simple_hits > 0 and not has_code:
            bonus -= 10.0

        # Multi-constraint / multi-step technical depth indicator
        constraint_markers = sum(
            1
            for tok in (
                "latency",
                "concurrent",
                "scalability",
                "diagram",
                "conflict",
                "operational",
                "algorithm",
                "theorem",
                "proof",
                "tradeoff",
                "fault",
                "byzantine",
                "raft",
                "paxos",
            )
            if tok in words_set
        )
        if constraint_markers >= 2:
            bonus += min(28.0, 9.0 * constraint_markers)
        elif constraint_markers == 1 and complex_hits >= 1:
            bonus += 12.0

        # Optional caller context override/hints
        if context:
            if context.get("multi_step"):
                bonus += 15.0
            if isinstance(context.get("complexity_hint"), (int, float)):
                hint = float(context["complexity_hint"])
                base_score = 0.5 * base_score + 0.5 * max(0.0, min(100.0, hint))

        score = max(0.0, min(100.0, base_score + bonus))
        tier = self._score_to_tier(score)

        domain = self._detect_domain(lowered, words_set, has_code)
        if context and isinstance(context.get("domain"), str) and context["domain"].strip():
            domain = context["domain"].strip().lower()

        # Confidence higher when far from tier boundaries (33 and 66)
        dist_boundary = min(abs(score - self.simple_max), abs(score - self.medium_max))
        confidence = max(0.55, min(0.99, 0.65 + (dist_boundary / 33.0) * 0.34))

        features = {
            "prompt_length": round(length_feat, 4),
            "sentence_count": round(sentence_feat, 4),
            "has_code": code_feat,
            "has_structured_data": structured_feat,
            "keyword_complexity": round(keyword_feat, 4),
            "simple_keyword_hits": float(simple_hits),
            "medium_keyword_hits": float(medium_hits),
            "complex_keyword_hits": float(complex_hits),
        }

        return ComplexityAnalysis(
            score=round(score, 2),
            tier=tier,
            features=features,
            domain=domain,
            confidence=round(confidence, 4),
        )

    async def analyze_with_llm(
        self,
        prompt: str,
        context: Mapping[str, Any] | None = None,
    ) -> ComplexityAnalysis:
        """
        Optional LLM-based classification for ambiguous cases (FR-1.5).

        Falls back safely to deterministic heuristic ``analyze()`` when no LLM classifier
        is configured or if the LLM call returns unparseable output.
        """
        heuristic = self.analyze(prompt, context=context)
        if self._llm_classifier is None:
            return heuristic

        classification_prompt = (
            "Classify the following task's complexity as JSON with keys "
            "'tier' (simple|medium|complex), 'score' (0-100), and 'domain' "
            "(coding|math|reasoning|creative|extraction|general).\n\n"
            f"Task:\n{prompt[:1500]}"
        )
        try:
            raw = self._llm_classifier(classification_prompt)
            text = str(await raw if inspect.isawaitable(raw) else raw).strip()
            # Extract JSON block if wrapped in markdown
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                data = json.loads(text[start : end + 1])
                raw_tier = str(data.get("tier", heuristic.tier.value)).strip().lower()
                tier = (
                    ComplexityTier(raw_tier)
                    if raw_tier in {t.value for t in ComplexityTier}
                    else heuristic.tier
                )
                score = float(data.get("score", heuristic.score))
                score = max(0.0, min(100.0, score))
                raw_dom = str(data.get("domain", heuristic.domain)).strip().lower()
                domain = raw_dom or heuristic.domain
                features = dict(heuristic.features)
                features["llm_assisted"] = 1.0
                return ComplexityAnalysis(
                    score=round(score, 2),
                    tier=tier,
                    features=features,
                    domain=domain,
                    confidence=0.92,
                )
        except Exception as exc:  # EH-1.1 safe degradation
            logger.warning("routing.complexity.llm_fallback_failed error=%s", exc)
        return heuristic


__all__ = [
    "DEFAULT_COMPLEXITY_CONFIG",
    "TaskComplexityAnalyzer",
]
