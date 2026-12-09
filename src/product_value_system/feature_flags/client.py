"""
LaunchDarkly-compatible Python SDK client for self-hosted feature flags (W3-03).

Features:
- Sub-millisecond synchronous & asynchronous local evaluation backed by ``FlagCache``
- Thread-safe sync fallback via ``httpx.Client`` (never calls ``asyncio.run()`` inside
  an active event loop)
- Stale-cache fallback followed by fail-safe default values when the API is unreachable
- Optional auto-reconnecting WebSocket listener for instant cache invalidation
- Shared ``resolve_adapter_flags`` helper used by Bedrock, Gemini, and OpenAI adapters
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx

from product_value_system.feature_flags.analytics import FlagAnalyticsTracker
from product_value_system.feature_flags.cache import CacheStats, FlagCache
from product_value_system.feature_flags.evaluator import (
    ClientFlagEvaluation,
    FlagContext,
    FlagEvaluator,
)

logger = logging.getLogger(__name__)

FlagEvaluation = ClientFlagEvaluation

DEFAULT_PROMPT_VARIANT_PREFIXES: dict[str, str] = {
    "treatment_a": "[Concise Mode] Provide a direct, evidence-backed response.\n\n",
    "treatment_b": (
        "[Structured Mode] Organize reasoning into Assumptions, Analysis, and Output.\n\n"
    ),
}


def _derive_ws_url(api_url: str) -> str:
    parsed = urlparse(api_url.rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return urlunparse((scheme, parsed.netloc, "/ws/flags", "", "", ""))


class FeatureFlagClient:
    """Client SDK evaluating feature flags locally with TTL caching and fail-safe defaults."""

    def __init__(
        self,
        api_url: str | None = None,
        api_key: str | None = None,
        *,
        cache_ttl: float = 10.0,
        max_cache_size: int = 10_000,
        default_enabled: bool = False,
        timeout: float = 5.0,
        ws_url: str | None = None,
        reconnect_delay_sec: float = 5.0,
        analytics: FlagAnalyticsTracker | None = None,
        local_flags: Iterable[Mapping[str, Any]] | None = None,
        sync_http_client: httpx.Client | None = None,
        async_http_client: httpx.AsyncClient | None = None,
        sync_transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved_url = api_url or os.getenv("FEATURE_FLAG_API_URL") or "http://localhost:8000"
        self.api_url = resolved_url.rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("FEATURE_FLAG_API_KEY", "")
        self.cache_ttl = float(cache_ttl)
        self.default_enabled = bool(default_enabled)
        self.timeout = float(timeout)
        self.ws_url = ws_url or _derive_ws_url(self.api_url)
        self.reconnect_delay_sec = max(0.05, float(reconnect_delay_sec))
        self._cache = FlagCache(ttl=self.cache_ttl, max_size=max_cache_size)
        self._evaluator = FlagEvaluator()
        self.analytics = analytics if analytics is not None else FlagAnalyticsTracker()
        self._client_lock = threading.Lock()
        self._sync_client = sync_http_client
        self._owns_sync_client = sync_http_client is None
        self._sync_transport = sync_transport
        self._async_client = async_http_client
        self._owns_async_client = async_http_client is None
        self._async_transport = async_transport
        if local_flags is not None:
            self._cache.set_flags(local_flags)

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _get_sync_client(self) -> httpx.Client:
        with self._client_lock:
            if self._sync_client is None:
                kwargs: dict[str, Any] = {
                    "base_url": self.api_url,
                    "headers": self._headers(),
                    "timeout": httpx.Timeout(self.timeout),
                }
                if self._sync_transport is not None:
                    kwargs["transport"] = self._sync_transport
                self._sync_client = httpx.Client(**kwargs)
            return self._sync_client

    def _get_async_client(self) -> httpx.AsyncClient:
        if self._async_client is None:
            kwargs: dict[str, Any] = {
                "base_url": self.api_url,
                "headers": self._headers(),
                "timeout": httpx.Timeout(self.timeout),
            }
            if self._async_transport is not None:
                kwargs["transport"] = self._async_transport
            self._async_client = httpx.AsyncClient(**kwargs)
        return self._async_client

    async def initialize(self) -> int:
        """Prefetch all feature flags into the local cache; returns loaded count."""
        flags = await self._fetch_all_flags()
        return self._cache.set_flags(flags)

    async def refresh(self) -> int:
        """Refresh the full local cache from the upstream feature flag API."""
        return await self.initialize()

    def set_local_flag(self, flag: Mapping[str, Any]) -> None:
        """Insert or replace a single flag directly in the local cache."""
        self._cache.set_flag(flag)

    def invalidate_flag(self, flag_key: str) -> bool:
        """Invalidate a cached flag entry (e.g., on real-time push event)."""
        return self._cache.invalidate(flag_key)

    def handle_ws_message(self, message: Mapping[str, Any]) -> str | None:
        """Process a server WebSocket protocol message and invalidate changed flag keys."""
        msg_type = str(message.get("type", ""))
        flag_key = message.get("flag_key")
        if msg_type in {"flag_updated", "flag_created", "flag_deleted"} and isinstance(
            flag_key, str
        ):
            self._cache.invalidate(flag_key)
            return flag_key
        return None

    async def listen_websocket(
        self,
        *,
        stop_event: asyncio.Event | None = None,
        max_reconnects: int | None = None,
    ) -> None:
        """Subscribe to ``/ws/flags`` for instant cache invalidation with auto-reconnect."""
        import websockets

        attempts = 0
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else None
        while stop_event is None or not stop_event.is_set():
            try:
                async with websockets.connect(self.ws_url, additional_headers=headers) as ws:
                    attempts = 0
                    async for raw in ws:
                        if stop_event is not None and stop_event.is_set():
                            break
                        data = json.loads(raw)
                        if not isinstance(data, Mapping):
                            continue
                        if data.get("type") == "ping":
                            await ws.send(json.dumps({"type": "pong"}))
                            continue
                        updated_key = self.handle_ws_message(data)
                        if updated_key and data.get("type") != "flag_deleted":
                            try:
                                fresh = await self._fetch_flag(updated_key)
                                self._cache.set_flag(fresh, flag_key=updated_key)
                            except Exception as exc:
                                logger.warning(
                                    "Failed refreshing flag %s after WebSocket event: %s",
                                    updated_key,
                                    exc,
                                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                attempts += 1
                logger.warning(
                    "Feature flag WebSocket disconnected (attempt %d): %s", attempts, exc
                )
                if max_reconnects is not None and attempts >= max_reconnects:
                    break
                if stop_event is not None:
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=self.reconnect_delay_sec)
                    except TimeoutError:
                        continue
                else:
                    await asyncio.sleep(self.reconnect_delay_sec)

    def _fallback_evaluate(
        self,
        flag_key: str,
        context: FlagContext,
        default: bool | None,
        exc: Exception,
    ) -> ClientFlagEvaluation:
        stale = self._cache.get_stale_flag(flag_key)
        if stale is not None:
            evaluation = self._evaluator.evaluate(stale, context)
            evaluation = replace(evaluation, reason=f"stale_cache_fallback:{evaluation.reason}")
            self._track_evaluation(evaluation, context)
            return evaluation
        logger.warning("Feature flag fetch failed for %s; using default: %s", flag_key, exc)
        fallback = ClientFlagEvaluation(
            flag_key=flag_key,
            enabled=self.default_enabled if default is None else bool(default),
            variant=None,
            reason=f"fallback_on_error: {type(exc).__name__}",
        )
        self._track_evaluation(fallback, context)
        return fallback

    def evaluate(
        self,
        flag_key: str,
        context: FlagContext,
        default: bool | None = None,
    ) -> ClientFlagEvaluation:
        """Evaluate ``flag_key`` synchronously using local cache with HTTP fallback."""
        flag = self._cache.get_flag(flag_key)
        if flag is None:
            try:
                flag = self._fetch_flag_sync(flag_key)
                self._cache.set_flag(flag, flag_key=flag_key)
            except Exception as exc:
                return self._fallback_evaluate(flag_key, context, default, exc)
        evaluation = self._evaluator.evaluate(flag, context)
        self._track_evaluation(evaluation, context)
        return evaluation

    async def aevaluate(
        self,
        flag_key: str,
        context: FlagContext,
        default: bool | None = None,
    ) -> ClientFlagEvaluation:
        """Evaluate ``flag_key`` asynchronously without blocking the event loop on misses."""
        flag = self._cache.get_flag(flag_key)
        if flag is None:
            try:
                flag = await self._fetch_flag(flag_key)
                self._cache.set_flag(flag, flag_key=flag_key)
            except Exception as exc:
                return self._fallback_evaluate(flag_key, context, default, exc)
        evaluation = self._evaluator.evaluate(flag, context)
        self._track_evaluation(evaluation, context)
        return evaluation

    def is_enabled(
        self,
        flag_key: str,
        context: FlagContext,
        default: bool | None = None,
    ) -> bool:
        """Return ``True`` if ``flag_key`` is enabled for ``context``."""
        return self.evaluate(flag_key, context, default=default).enabled

    async def ais_enabled(
        self,
        flag_key: str,
        context: FlagContext,
        default: bool | None = None,
    ) -> bool:
        """Async variant of ``is_enabled``."""
        return (await self.aevaluate(flag_key, context, default=default)).enabled

    def get_variant(
        self,
        flag_key: str,
        context: FlagContext,
        default: str = "control",
    ) -> str:
        """Return the assigned A/B test variant key, or ``default`` when disabled/absent."""
        evaluation = self.evaluate(flag_key, context)
        return evaluation.variant if evaluation.enabled and evaluation.variant else default

    async def aget_variant(
        self,
        flag_key: str,
        context: FlagContext,
        default: str = "control",
    ) -> str:
        """Async variant of ``get_variant``."""
        evaluation = await self.aevaluate(flag_key, context)
        return evaluation.variant if evaluation.enabled and evaluation.variant else default

    # LaunchDarkly-style naming aliases
    def bool_variation(
        self,
        flag_key: str,
        context: FlagContext,
        default: bool = False,
    ) -> bool:
        """LaunchDarkly-compatible alias for ``is_enabled``."""
        return self.is_enabled(flag_key, context, default=default)

    def string_variation(
        self,
        flag_key: str,
        context: FlagContext,
        default: str = "control",
    ) -> str:
        """LaunchDarkly-compatible alias for ``get_variant``."""
        return self.get_variant(flag_key, context, default=default)

    def _fetch_flag_sync(self, flag_key: str) -> dict[str, Any]:
        response = self._get_sync_client().get(f"/api/flags/{flag_key}", headers=self._headers())
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object for flag '{flag_key}'")
        return data

    async def _fetch_all_flags(self) -> list[dict[str, Any]]:
        response = await self._get_async_client().get("/api/flags", headers=self._headers())
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list):
            raise ValueError("Expected JSON array from GET /api/flags")
        return [item for item in data if isinstance(item, dict)]

    async def _fetch_flag(self, flag_key: str) -> dict[str, Any]:
        response = await self._get_async_client().get(
            f"/api/flags/{flag_key}", headers=self._headers()
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object for flag '{flag_key}'")
        return data

    def _track_evaluation(self, evaluation: ClientFlagEvaluation, context: FlagContext) -> None:
        self.analytics.record_evaluation(evaluation, context)

    async def flush_analytics(self) -> int:
        """POST buffered evaluation events grouped by ``flag_key`` to the backend API."""

        async def _send(batch: list[dict[str, Any]]) -> None:
            grouped: dict[str, list[dict[str, Any]]] = {}
            for event in batch:
                grouped.setdefault(str(event["flag_key"]), []).append(event)
            client = self._get_async_client()
            for fk, events in grouped.items():
                resp = await client.post(
                    f"/api/flags/{fk}/evaluations",
                    headers=self._headers(),
                    json={"evaluations": events},
                )
                resp.raise_for_status()

        return await self.analytics.flush(_send)

    def cache_stats(self) -> CacheStats:
        """Return local cache hit/miss/eviction metrics."""
        return self._cache.stats()

    def close(self) -> None:
        """Close the internally managed synchronous HTTP client, if created."""
        with self._client_lock:
            if self._sync_client is not None and self._owns_sync_client:
                self._sync_client.close()
                self._sync_client = None

    async def aclose(self) -> None:
        """Close both internally managed async and sync HTTP clients."""
        if self._async_client is not None and self._owns_async_client:
            await self._async_client.aclose()
            self._async_client = None
        self.close()

    def __enter__(self) -> FeatureFlagClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    async def __aenter__(self) -> FeatureFlagClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()


@dataclass(frozen=True)
class AdapterFlagResolution:
    """Resolved model identifier, prompt messages, and runtime toggles for an LLM call."""

    model: str
    messages: list[Any]
    prompt_variant: str
    enable_caching: bool
    enable_retry_logic: bool


def _apply_prompt_prefix(messages: list[Any], prefix: str) -> list[Any]:
    """Return a shallow-copied message list with ``prefix`` prepended to the first user turn."""
    updated = [copy.copy(m) for m in messages]
    for idx, item in enumerate(updated):
        if isinstance(item, dict):
            if str(item.get("role", "user")).lower() == "user":
                cloned = dict(item)
                cloned["content"] = f"{prefix}{cloned.get('content', '')}"
                updated[idx] = cloned
                return updated
        elif hasattr(item, "role") and hasattr(item, "content"):
            role_val = item.role.value if hasattr(item.role, "value") else str(item.role)
            if str(role_val).lower() == "user":
                item.content = f"{prefix}{item.content}"
                return updated
    return updated


def resolve_adapter_flags(
    feature_flag_client: FeatureFlagClient | None,
    *,
    default_model: str,
    explicit_model: str | None,
    messages: list[Any],
    model_flag_key: str,
    flag_model_override: str,
    kwargs: dict[str, Any],
    prompt_variant_flag: str = "prompt_variant_test",
    prompt_variant_prefixes: Mapping[str, str] | None = None,
) -> AdapterFlagResolution:
    """
    Evaluate optional model-selection, prompt A/B variant, caching, and retry flags
    for an LLM adapter invocation while popping flag kwargs before provider dispatch.
    """
    raw_ctx = kwargs.pop("flag_context", None)
    raw_attrs = kwargs.pop("flag_attributes", None)
    raw_user_id = kwargs.pop("flag_user_id", None)
    if feature_flag_client is not None and raw_user_id is None and "user_id" in kwargs:
        raw_user_id = kwargs.pop("user_id")

    resolved_model = str(explicit_model or default_model)
    if feature_flag_client is None:
        return AdapterFlagResolution(
            model=resolved_model,
            messages=messages,
            prompt_variant="control",
            enable_caching=True,
            enable_retry_logic=True,
        )

    if isinstance(raw_ctx, FlagContext):
        context = raw_ctx
    elif raw_user_id is not None:
        attrs = dict(raw_attrs) if isinstance(raw_attrs, Mapping) else {}
        if "region" in kwargs and "region" not in attrs:
            attrs["region"] = kwargs.pop("region")
        context = FlagContext(user_id=str(raw_user_id), attributes=attrs)
    else:
        return AdapterFlagResolution(
            model=resolved_model,
            messages=messages,
            prompt_variant="control",
            enable_caching=True,
            enable_retry_logic=True,
        )

    if explicit_model is None and feature_flag_client.is_enabled(model_flag_key, context):
        resolved_model = flag_model_override

    variant = feature_flag_client.get_variant(prompt_variant_flag, context, default="control")
    prefixes = prompt_variant_prefixes or DEFAULT_PROMPT_VARIANT_PREFIXES
    resolved_messages = (
        _apply_prompt_prefix(messages, prefixes[variant]) if variant in prefixes else messages
    )
    enable_caching = feature_flag_client.is_enabled("enable_caching", context, default=True)
    enable_retry = feature_flag_client.is_enabled("enable_retry_logic", context, default=True)
    return AdapterFlagResolution(
        model=resolved_model,
        messages=resolved_messages,
        prompt_variant=variant,
        enable_caching=enable_caching,
        enable_retry_logic=enable_retry,
    )


__all__ = [
    "AdapterFlagResolution",
    "ClientFlagEvaluation",
    "DEFAULT_PROMPT_VARIANT_PREFIXES",
    "FeatureFlagClient",
    "FlagContext",
    "FlagEvaluation",
    "resolve_adapter_flags",
]
