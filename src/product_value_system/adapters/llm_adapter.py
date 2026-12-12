"""Transparent multi-tier caching LLM adapter wrapper (W6-03 / PERF-001)."""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from typing import Any

from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.caching.models import CacheMetrics
from product_value_system.caching.optimized_cache import OptimizedCache


class CachedLLMAdapter:
    """
    Transparent caching middleware wrapping any PVS ``ModelAdapter`` (``invoke``),
    ``ILLMAdapter`` (``chat`` / ``generate``), or callable LLM client with
    :class:`OptimizedCache` (L1 -> L2 -> L3 -> L4 -> LLM).
    """

    def __init__(
        self,
        client: Any | None = None,
        *,
        cache: OptimizedCache | None = None,
        metrics_sink: Any | None = None,
    ) -> None:
        self.client = client
        self.cache = cache or OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=False,
            l4_enabled=False,
            metrics_sink=metrics_sink,
        )
        self.last_cache_metrics: CacheMetrics | None = None

    async def _call_llm_direct(self, prompt: str, **kwargs: Any) -> str:
        """Invoke the wrapped LLM client directly without consulting the cache."""
        if self.client is None:
            raise RuntimeError("CachedLLMAdapter requires a 'client' to execute uncached LLM calls")

        if hasattr(self.client, "invoke") and callable(self.client.invoke):
            msgs = [Message(role=Role.USER, content=prompt)]
            raw = self.client.invoke(msgs, **kwargs)
            res = await raw if inspect.isawaitable(raw) else raw
        elif hasattr(self.client, "generate") and callable(self.client.generate):
            raw = self.client.generate(prompt, **kwargs)
            res = await raw if inspect.isawaitable(raw) else raw
        elif hasattr(self.client, "chat") and callable(self.client.chat):
            raw = self.client.chat([{"role": "user", "content": prompt}], **kwargs)
            res = await raw if inspect.isawaitable(raw) else raw
        elif callable(self.client):
            raw = self.client(prompt, **kwargs) if kwargs else self.client(prompt)
            res = await raw if inspect.isawaitable(raw) else raw
        else:
            raise TypeError(f"Unsupported LLM client type: {type(self.client).__name__}")

        if isinstance(res, str):
            return res
        if isinstance(res, Mapping):
            return str(res.get("content") or res.get("text") or res)
        content = getattr(res, "content", None) or getattr(res, "text", None)
        return str(content if content is not None else res)

    async def call_llm(
        self,
        prompt: str,
        *,
        bypass: bool = False,
        **kwargs: Any,
    ) -> str:
        """Call LLM through multi-tier ``OptimizedCache``, honoring ``bypass=True``."""
        bypass_flag = bool(bypass or kwargs.pop("bypass_cache", False))
        response, metrics = await self.cache.get_or_call_llm(
            prompt,
            self._call_llm_direct,
            bypass_cache=bypass_flag,
            **kwargs,
        )
        self.last_cache_metrics = metrics
        return response


# Alias matching W6-03 specification naming without colliding with existing adapters
LLMAdapter = CachedLLMAdapter

__all__ = [
    "CachedLLMAdapter",
    "LLMAdapter",
]
