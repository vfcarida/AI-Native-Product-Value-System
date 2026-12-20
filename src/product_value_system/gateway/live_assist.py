"""Governed Live LLM helper backed by ``ModelGateway`` with offline fallback (Wave 13).

Enables live LLM reasoning in the AG-UI Co-Pilot, 4-Agent Spec Review, Discovery
Synthesizer, and AI Dashboard Widget Builder whenever a real provider key/endpoint is
configured (or an explicit ``ModelGateway`` is injected), while preserving 100%
deterministic offline behavior and Slim ASGI Boot compatibility.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.adapters.provider_resolution import (
    auto_detect_provider,
    is_provider_configured,
)

logger = logging.getLogger(__name__)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Parse a JSON object from raw or markdown-fenced LLM output."""
    cleaned = text.strip()
    if not cleaned:
        return None
    match = _JSON_FENCE_RE.search(cleaned)
    candidate = match.group(1) if match else cleaned
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end > start:
            try:
                parsed2 = json.loads(candidate[start : end + 1])
                return parsed2 if isinstance(parsed2, dict) else None
            except json.JSONDecodeError:
                return None
        return None


class LiveModelAssist:
    """Lazy, fail-safe ``ModelGateway`` facade for Product Platform & IDP endpoints."""

    def __init__(
        self,
        *,
        provider: str = "auto",
        model_gateway: Any | None = None,
        finops_budget: Any | None = None,
        enabled: bool | None = None,
    ) -> None:
        self._provider = (provider or "auto").strip().lower()
        self._gateway = model_gateway
        self._finops = finops_budget
        if enabled is None:
            raw_env = os.environ.get("PVS_LIVE_LLM_ENABLED", "true").strip().lower()
            self._enabled = raw_env in {"1", "true", "yes", "on"}
        else:
            self._enabled = bool(enabled)

    def is_live_available(self) -> bool:
        """Return ``True`` when an injected gateway or configured real LLM provider exists."""
        if not self._enabled:
            return False
        if self._gateway is not None:
            return True
        if self._provider == "mock":
            return False
        if self._provider == "auto":
            detected = auto_detect_provider()
            return detected != "mock"
        return is_provider_configured(self._provider)

    def _get_gateway(self) -> Any | None:
        if self._gateway is not None:
            return self._gateway
        if not self.is_live_available():
            return None
        from product_value_system.gateway.model_gateway import GatewayConfig, ModelGateway

        resolved = (
            (auto_detect_provider() or "mock") if self._provider == "auto" else self._provider
        )
        self._gateway = ModelGateway(
            config=GatewayConfig(
                default_provider=resolved,
                enable_routing=True,
                enable_caching=True,
                enable_secret_redaction=True,
                enable_owasp_guard=True,
                enable_ml_secrets=False,
            ),
            finops_budget=self._finops,
        )
        return self._gateway

    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tenant_id: str = "default",
        user_id: str = "system",
        task_type: str = "copilot",
        temperature: float = 0.2,
        max_tokens: int = 600,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Run a governed live LLM text completion via ``ModelGateway`` (or ``(None, None)``)."""
        gw = self._get_gateway()
        if gw is None:
            return None, None
        from product_value_system.gateway.model_gateway import GatewayRequest

        try:
            res = await gw.execute(
                GatewayRequest(
                    messages=[
                        Message(role=Role.SYSTEM, content=system_prompt),
                        Message(role=Role.USER, content=user_prompt),
                    ],
                    temperature=temperature,
                    max_tokens=max_tokens,
                    task_type=task_type,
                    tenant_id=tenant_id,
                    user_id=user_id,
                )
            )
            text = str(res.response.content or "").strip()
            meta = {
                "provider": res.routed_provider,
                "model": res.routed_model,
                "cost_usd": round(float(res.cost_usd), 6),
                "cache_hit": bool(res.cache_hit),
                "latency_ms": round(float(res.latency_ms), 1),
            }
            return (text or None), meta
        except Exception as exc:
            logger.warning("LiveModelAssist text call fell back to deterministic mode: %s", exc)
            return None, None

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tenant_id: str = "default",
        user_id: str = "system",
        task_type: str = "structured_review",
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Run a governed live LLM completion and parse a structured JSON object response."""
        text, meta = await self.complete_text(
            system_prompt=system_prompt + "\nReturn ONLY valid JSON with no prose.",
            user_prompt=user_prompt,
            tenant_id=tenant_id,
            user_id=user_id,
            task_type=task_type,
            temperature=0.1,
            max_tokens=700,
        )
        if not text:
            return None, None
        parsed = _extract_json_object(text)
        return (parsed, meta) if parsed is not None else (None, None)


__all__ = ["LiveModelAssist"]
