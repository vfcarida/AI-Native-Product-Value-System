"""Transparent multi-tier caching and optional W6-04 routed LLM adapter wrapper.

.. deprecated:: 4.35.0
    Prefer :class:`product_value_system.gateway.ModelGateway`, which unifies
    ``AdvancedRouter``, ``OptimizedCache``, OWASP/secret guardrails, and FinOps
    under the canonical ``ModelAdapter`` protocol.
"""

from __future__ import annotations

import inspect
import logging
import warnings
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.caching.models import CacheMetrics
from product_value_system.caching.optimized_cache import OptimizedCache
from product_value_system.routing.config_loader import is_advanced_routing_enabled

if TYPE_CHECKING:
    from product_value_system.routing.advanced_router import AdvancedRouter
    from product_value_system.routing.types import AdvancedRoutingDecision

logger = logging.getLogger(__name__)


class CachedLLMAdapter:
    """
    Transparent middleware wrapping any PVS ``ModelAdapter`` (``invoke``),
    ``ILLMAdapter`` (``chat`` / ``generate``), or callable LLM client with:
    - W6-03 :class:`OptimizedCache` (``L1 -> L2 -> L3 -> L4 -> LLM``)
    - W6-04 opt-in :class:`AdvancedRouter` gated by ``ENABLE_ADVANCED_ROUTING`` (default OFF)
    """

    def __init__(
        self,
        client: Any | None = None,
        *,
        cache: OptimizedCache | None = None,
        metrics_sink: Any | None = None,
        router: AdvancedRouter | None = None,
        enable_routing: bool | None = None,
        provider_clients: Mapping[str, Any] | None = None,
        default_model: str = "gpt-4-turbo",
    ) -> None:
        warnings.warn(
            "CachedLLMAdapter is deprecated in favor of product_value_system.gateway.ModelGateway.",
            PendingDeprecationWarning,
            stacklevel=2,
        )
        self.client = client
        self.provider_clients: dict[str, Any] = dict(provider_clients or {})
        self.default_model = default_model
        self.cache = cache or OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=False,
            l4_enabled=False,
            metrics_sink=metrics_sink,
        )
        self.router: AdvancedRouter | None = router
        self.enable_routing: bool = is_advanced_routing_enabled(enable_routing)
        self.last_cache_metrics: CacheMetrics | None = None
        self.last_routing_decision: AdvancedRoutingDecision | None = None

    def _resolve_client(self, model: str | None = None) -> Any:
        if model and model in self.provider_clients:
            return self.provider_clients[model]
        if model and self.router is not None:
            meta = self.router.model_registry.get_model(model)
            if meta is not None and meta.provider in self.provider_clients:
                return self.provider_clients[meta.provider]
        return self.client

    async def _dispatch_client_call(
        self, active_client: Any, prompt: str, kwargs: dict[str, Any]
    ) -> Any:
        """Dispatch a prompt call to ``invoke``, ``generate``, ``chat``, or a callable."""
        if hasattr(active_client, "invoke") and callable(active_client.invoke):
            msgs = [Message(role=Role.USER, content=prompt)]
            invoke_kwargs = {k: v for k, v in kwargs.items() if k != "model"}
            raw = active_client.invoke(msgs, **invoke_kwargs)
        elif hasattr(active_client, "generate") and callable(active_client.generate):
            raw = active_client.generate(prompt, **kwargs)
        elif hasattr(active_client, "chat") and callable(active_client.chat):
            raw = active_client.chat([{"role": "user", "content": prompt}], **kwargs)
        elif callable(active_client):
            raw = active_client(prompt, **kwargs) if kwargs else active_client(prompt)
        else:
            raise TypeError(f"Unsupported LLM client type: {type(active_client).__name__}")
        return await raw if inspect.isawaitable(raw) else raw

    @staticmethod
    def _extract_response_text(res: Any) -> str:
        """Extract plain text content from heterogeneous adapter responses."""
        if isinstance(res, str):
            return res
        if isinstance(res, Mapping):
            return str(res.get("content") or res.get("text") or res)
        content = getattr(res, "content", None) or getattr(res, "text", None)
        return str(content if content is not None else res)

    async def _call_llm_direct(self, prompt: str, **kwargs: Any) -> str:
        """Invoke the wrapped LLM client directly without consulting the cache."""
        selected_model = kwargs.get("model")
        active_client = self._resolve_client(str(selected_model) if selected_model else None)
        if active_client is None:
            raise RuntimeError("CachedLLMAdapter requires a 'client' to execute uncached LLM calls")
        res = await self._dispatch_client_call(active_client, prompt, kwargs)
        return self._extract_response_text(res)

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
        return str(response)

    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        *,
        min_quality: float | None = None,
        max_cost: float | None = None,
        max_latency: float | None = None,
        context: Mapping[str, Any] | None = None,
        bypass_cache: bool = False,
        **kwargs: Any,
    ) -> str:
        """
        Generate an LLM completion with optional W6-04 intelligent routing (AC-21/22).

        When ``model`` is omitted and ``router`` is attached with ``enable_routing=True``
        (or ``ENABLE_ADVANCED_ROUTING=true``), selects the optimal model automatically.
        Falls back safely to ``default_model`` if routing raises an unexpected error.
        """
        chosen_model = model
        self.last_routing_decision = None

        if chosen_model is None and self.router is not None and self.enable_routing:
            try:
                decision = await self.router.route(
                    prompt,
                    min_quality=min_quality,
                    max_cost=max_cost,
                    max_latency=max_latency,
                    context=context,
                )
                self.last_routing_decision = decision
                chosen_model = decision.selected_model
            except Exception as exc:  # NFR-3.1: never block LLM request on routing failure
                logger.warning("adapter.routing.fallback_to_default error=%s", exc)
                chosen_model = self.default_model
        elif chosen_model is None:
            chosen_model = self.default_model

        call_kwargs = dict(kwargs)
        if chosen_model is not None:
            call_kwargs["model"] = chosen_model
        return await self.call_llm(prompt, bypass=bypass_cache, **call_kwargs)


# Alias matching W6-03 & W6-04 specification naming without colliding with existing adapters
LLMAdapter = CachedLLMAdapter

__all__ = [
    "CachedLLMAdapter",
    "LLMAdapter",
]
