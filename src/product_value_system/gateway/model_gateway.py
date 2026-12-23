"""Unified ModelGateway fusing routing, caching, security guardrails, and FinOps.

Replaces disconnected island stacks (``AdvancedRouter``, ``ModelRouter``,
``OptimizedCache``, ``PromptCache``, ``HybridSecretDetector``,
``OWASPCompleteController``, ``DistributedFinOpsBudget``) with one governed
``ModelAdapter``-compatible gateway modeled on Uber PortCon 2026 Slide 13.

All heavy optional subsystems are lazy-loaded so slim ASGI containers remain
dependency-light and fast to boot.
"""

from __future__ import annotations

import enum
import inspect
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from product_value_system.adapters.model_adapter import (
    Message,
    ModelAdapter,
    ModelChunk,
    ModelError,
    ModelResponse,
    Role,
    Tool,
    Usage,
)
from product_value_system.adapters.provider_resolution import (
    auto_detect_provider,
    infer_provider_from_model,
    is_provider_configured,
)

logger = logging.getLogger(__name__)

AdapterFactoryFn = Callable[[str, str], ModelAdapter]


class BudgetTier(str, enum.Enum):
    """Coarse cost/quality budget tier matching Uber's $/$$/$$$ Model Gateway tiers."""

    LOW = "$"
    MEDIUM = "$$"
    HIGH = "$$$"


_TIER_CONSTRAINTS: dict[BudgetTier, tuple[float | None, float]] = {
    BudgetTier.LOW: (0.005, 0.72),
    BudgetTier.MEDIUM: (0.05, 0.85),
    BudgetTier.HIGH: (None, 0.92),
}


class GatewaySecurityBlockedError(ModelError):
    """Raised when input or output fails OWASP / prompt-injection security checks."""

    def __init__(self, message: str, *, reasons: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.reasons: tuple[str, ...] = tuple(reasons)


class GatewayCircuitOpenError(ModelError):
    """Raised when the runaway spend or consecutive failure circuit breaker is open."""


@dataclass(frozen=True)
class GatewayConfig:
    """Configuration knobs for :class:`ModelGateway`."""

    default_provider: str = "auto"
    default_model: str = "gpt-4o-mini"
    budget_tier: BudgetTier = BudgetTier.MEDIUM
    enable_routing: bool = True
    enable_caching: bool = True
    enable_secret_redaction: bool = True
    enable_owasp_guard: bool = True
    block_on_security_violation: bool = True
    enable_ml_secrets: bool = False
    max_session_cost_usd: float = 25.0
    max_consecutive_errors: int = 5
    circuit_reset_seconds: float = 60.0
    fallback_to_default_adapter: bool = True


@dataclass
class GatewayRequest:
    """Structured invocation request passed to :meth:`ModelGateway.execute`."""

    messages: list[Message]
    tools: list[Tool] | None = None
    temperature: float = 0.2
    max_tokens: int | None = None
    task_type: str = "general"
    tenant_id: str = "default"
    user_id: str = "system"
    run_id: str = ""
    stage_name: str = ""
    prompt_version: str = "v1"
    model_override: str | None = None
    provider_override: str | None = None
    budget_tier: BudgetTier | None = None
    bypass_cache: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class GatewayResponse:
    """Structured response returned by :meth:`ModelGateway.execute`."""

    response: ModelResponse
    routed_provider: str
    routed_model: str
    routed_tier: str
    budget_tier: str
    cache_hit: bool
    cost_usd: float
    latency_ms: float
    redacted_input_count: int = 0
    redacted_output_count: int = 0
    owasp_passed: bool = True
    security_warnings: list[str] = field(default_factory=list)
    fallback_used: bool = False

    def to_stage_dict(self, *, prompt_version: str = "v1") -> dict[str, Any]:
        """Serialize into the flat dict shape consumed by ``OrchestratedStageRunner``."""
        usage = self.response.usage
        return {
            "content": str(self.response.content or "").strip(),
            "model": self.response.model or self.routed_model,
            "provider": self.routed_provider,
            "routed_tier": self.routed_tier,
            "budget_tier": self.budget_tier,
            "cache_hit": self.cache_hit,
            "prompt_version": prompt_version,
            "cost_usd": round(self.cost_usd, 6),
            "prompt_tokens": int(usage.input_tokens) if usage else 0,
            "completion_tokens": int(usage.output_tokens) if usage else 0,
            "cache_read_tokens": int(usage.cache_read_tokens) if usage else 0,
            "redacted_input_count": self.redacted_input_count,
            "redacted_output_count": self.redacted_output_count,
            "owasp_passed": self.owasp_passed,
            "latency_ms": round(self.latency_ms, 2),
        }


@dataclass
class _RouteSelection:
    """Internal normalized routing decision shared across router backends."""

    provider: str
    model: str
    tier: str
    estimated_cost_usd: float = 0.0


def _coerce_messages(messages: Sequence[Message | Mapping[str, Any]]) -> list[Message]:
    """Normalize mixed ``Message`` objects and role/content mappings into ``Message`` list."""
    normalized: list[Message] = []
    for item in messages:
        if isinstance(item, Message):
            normalized.append(item)
            continue
        role_raw = str(item.get("role", "user")).strip().lower()
        try:
            role = Role(role_raw)
        except ValueError:
            role = Role.USER
        normalized.append(
            Message(
                role=role,
                content=str(item.get("content", "")),
                name=item.get("name"),
                cache_control=bool(item.get("cache_control", False)),
            )
        )
    return normalized


def _extract_prompt_text(messages: Sequence[Message]) -> str:
    """Extract concatenated user-facing prompt text for routing and security analysis."""
    user_parts = [m.content for m in messages if m.role == Role.USER and m.content]
    if user_parts:
        return "\n".join(user_parts)
    return "\n".join(m.content for m in messages if m.content)


class ModelGateway:
    """Single canonical Model Gateway unifying routing, caching, guardrails, and FinOps.

    Implements the ``ModelAdapter`` protocol (``invoke`` and ``stream``) alongside
    high-level ``execute(GatewayRequest)`` and string-prompt ``generate(prompt)``
    APIs so CLI, ``Harness``, ``OrchestratedStageRunner``, and API services share
    one governed execution path.
    """

    def __init__(
        self,
        *,
        config: GatewayConfig | None = None,
        default_adapter: ModelAdapter | None = None,
        adapter_factory: AdapterFactoryFn | None = None,
        advanced_router: Any | None = None,
        legacy_router: Any | None = None,
        optimized_cache: Any | None = None,
        prompt_cache: Any | None = None,
        secret_detector: Any | None = None,
        owasp_controller: Any | None = None,
        finops_budget: Any | None = None,
        cost_tracker: Any | None = None,
    ) -> None:
        self.config = config or GatewayConfig()
        self._default_adapter = default_adapter
        self._adapter_factory = adapter_factory
        self._advanced_router = advanced_router
        self._legacy_router = legacy_router
        self._optimized_cache = optimized_cache
        self._prompt_cache = prompt_cache
        self._secret_detector = secret_detector
        self._owasp_controller = owasp_controller
        self._finops_budget = finops_budget
        self._cost_tracker = cost_tracker
        self._adapter_cache: dict[tuple[str, str], ModelAdapter] = {}
        self._session_cost_usd: float = 0.0
        self._consecutive_errors: int = 0
        self._circuit_opened_at: float | None = None
        self._total_requests: int = 0
        self._cache_hits: int = 0
        self._blocked_requests: int = 0
        self.last_response: GatewayResponse | None = None

    def _get_secret_detector(self) -> Any:
        """Lazy-load canonical ``HybridSecretDetector``."""
        if self._secret_detector is None:
            from product_value_system.security.hybrid_detector import HybridSecretDetector

            self._secret_detector = HybridSecretDetector(use_ml=self.config.enable_ml_secrets)
        return self._secret_detector

    def _get_owasp_controller(self) -> Any:
        """Lazy-load canonical ``OWASPCompleteController``."""
        if self._owasp_controller is None:
            from product_value_system.security.owasp_complete import OWASPCompleteController

            self._owasp_controller = OWASPCompleteController(
                enable_ml_secrets=self.config.enable_ml_secrets
            )
        return self._owasp_controller

    def _get_cost_tracker(self) -> Any:
        """Lazy-load ``CostTracker`` for token-to-USD cost computation."""
        if self._cost_tracker is None:
            from product_value_system.observability.cost_tracker import CostTracker

            self._cost_tracker = CostTracker()
        return self._cost_tracker

    def _get_advanced_router(self) -> Any:
        """Lazy-load W6-04 ``AdvancedRouter`` when no router was explicitly injected."""
        if self._advanced_router is None and self._legacy_router is None:
            from product_value_system.routing.advanced_router import AdvancedRouter

            self._advanced_router = AdvancedRouter()
        return self._advanced_router

    def _get_prompt_cache(self) -> Any:
        """Lazy-load message-oriented ``PromptCache`` when no cache was injected."""
        if self._prompt_cache is None and self._optimized_cache is None:
            from product_value_system.caching.prompt_cache import PromptCache

            self._prompt_cache = PromptCache(enable_semantic_matching=False)
        return self._prompt_cache

    def _check_circuit_breaker(self) -> None:
        """Reject requests when runaway spend or error-streak breaker is tripped."""
        if self._session_cost_usd >= self.config.max_session_cost_usd:
            raise GatewayCircuitOpenError(
                f"Gateway runaway cost ceiling reached "
                f"(${self._session_cost_usd:.4f} >= ${self.config.max_session_cost_usd:.2f})"
            )
        if self._circuit_opened_at is None:
            return
        elapsed = time.monotonic() - self._circuit_opened_at
        if elapsed < self.config.circuit_reset_seconds:
            raise GatewayCircuitOpenError(
                f"Gateway circuit breaker open after {self._consecutive_errors} consecutive errors"
            )
        self._circuit_opened_at = None
        self._consecutive_errors = 0

    def _record_failure(self) -> None:
        """Increment error counter and open the circuit breaker at threshold."""
        self._consecutive_errors += 1
        if self._consecutive_errors >= self.config.max_consecutive_errors:
            self._circuit_opened_at = time.monotonic()

    def _record_success(self, cost_usd: float) -> None:
        """Reset error streak and accumulate session spend."""
        self._consecutive_errors = 0
        self._circuit_opened_at = None
        self._session_cost_usd += max(0.0, cost_usd)

    def _redact_messages(self, messages: Sequence[Message]) -> tuple[list[Message], int]:
        """Redact secrets and PII across input messages before outbound provider calls."""
        if not self.config.enable_secret_redaction:
            return list(messages), 0
        detector = self._get_secret_detector()
        sanitized: list[Message] = []
        redacted_count = 0
        for msg in messages:
            if not msg.content:
                sanitized.append(msg)
                continue
            findings = detector.find_secrets(msg.content)
            if findings:
                redacted_count += len(findings)
                clean = detector.redact(msg.content)
                sanitized.append(
                    Message(
                        role=msg.role,
                        content=clean,
                        name=msg.name,
                        cache_control=msg.cache_control,
                    )
                )
            else:
                sanitized.append(msg)
        return sanitized, redacted_count

    def _check_input_owasp(self, req: GatewayRequest, prompt_text: str) -> list[str]:
        """Run pre-flight OWASP LLM01 (injection) and LLM04 (rate limit) checks."""
        if not self.config.enable_owasp_guard or not prompt_text.strip():
            return []
        controller = self._get_owasp_controller()
        warnings_list: list[str] = []
        validation = controller.input_validator.validate(prompt_text)
        if not validation.is_valid:
            warnings_list.append("owasp_llm01_prompt_injection")
        rate_res = controller.rate_limiter.check(req.user_id, prompt_text)
        if not rate_res.get("allowed", True):
            warnings_list.append("owasp_llm04_rate_limit")
        if warnings_list and self.config.block_on_security_violation:
            self._blocked_requests += 1
            raise GatewaySecurityBlockedError(
                f"Gateway blocked request due to security violations: {', '.join(warnings_list)}",
                reasons=warnings_list,
            )
        return warnings_list

    def _sanitize_output(self, req: GatewayRequest, text: str) -> tuple[str, int, bool, list[str]]:
        """Apply secret redaction and OWASP LLM02/LLM06 checks to model output."""
        cleaned = text
        redacted_count = 0
        warnings_list: list[str] = []
        owasp_passed = True

        if self.config.enable_secret_redaction and cleaned:
            detector = self._get_secret_detector()
            findings = detector.find_secrets(cleaned)
            if findings:
                redacted_count = len(findings)
                cleaned = detector.redact(cleaned)

        if self.config.enable_owasp_guard and cleaned:
            controller = self._get_owasp_controller()
            out_check = controller.output_sanitizer.sanitize(cleaned)
            cleaned = str(out_check.get("sanitized", cleaned))
            if not out_check.get("safe", True):
                owasp_passed = False
                warnings_list.append("owasp_llm02_output_sanitized")
            data_check = controller.data_protection.scan(cleaned)
            if not data_check.get("safe", True):
                owasp_passed = False
                warnings_list.append("owasp_llm06_sensitive_disclosure")

        return cleaned, redacted_count, owasp_passed, warnings_list

    async def _select_route(self, req: GatewayRequest, prompt_text: str) -> _RouteSelection:
        """Select provider and model using override, ``AdvancedRouter``, or ``ModelRouter``."""
        if req.model_override:
            provider = (
                req.provider_override
                or infer_provider_from_model(req.model_override)
                or self._resolved_default_provider()
            )
            return _RouteSelection(provider=provider, model=req.model_override, tier="override")

        if not self.config.enable_routing:
            return _RouteSelection(
                provider=req.provider_override or self._resolved_default_provider(),
                model=self.config.default_model,
                tier="static",
            )

        if self._legacy_router is not None and self._advanced_router is None:
            decision = self._legacy_router.route(
                req.messages, task_type=req.task_type, metadata=req.metadata
            )
            return _RouteSelection(
                provider=req.provider_override or decision.provider,
                model=decision.model,
                tier=decision.complexity_level.value,
                estimated_cost_usd=float(decision.estimated_cost_per_1k_tokens),
            )

        return await self._select_via_advanced_router(req, prompt_text)

    async def _select_via_advanced_router(
        self, req: GatewayRequest, prompt_text: str
    ) -> _RouteSelection:
        """Route through W6-04 ``AdvancedRouter`` honoring the active ``BudgetTier``."""
        router = self._get_advanced_router()
        tier = req.budget_tier or self.config.budget_tier
        max_cost, min_quality = _TIER_CONSTRAINTS[tier]
        try:
            decision = await router.route(
                prompt_text or "general task",
                min_quality=min_quality,
                max_cost=max_cost,
                context={"task_type": req.task_type, **req.metadata},
            )
            model_id = decision.selected_model
            meta = router.model_registry.get_model(model_id)
            provider = (
                req.provider_override
                or (meta.provider if meta is not None else None)
                or infer_provider_from_model(model_id)
                or self._resolved_default_provider()
            )
            return _RouteSelection(
                provider=provider,
                model=model_id,
                tier=decision.complexity.tier.value,
                estimated_cost_usd=float(getattr(decision.cost_estimate, "estimated_cost", 0.0)),
            )
        except Exception as exc:
            logger.warning("gateway.routing.fallback error=%s", exc)
            return _RouteSelection(
                provider=req.provider_override or self._resolved_default_provider(),
                model=self.config.default_model,
                tier="fallback",
            )

    def _resolved_default_provider(self) -> str:
        """Resolve configured default provider or auto-detect from environment."""
        if self.config.default_provider != "auto":
            return self.config.default_provider
        return auto_detect_provider() or "mock"

    def _resolve_adapter(self, route: _RouteSelection) -> tuple[ModelAdapter, bool]:
        """Resolve a concrete ``ModelAdapter`` for ``route``, returning ``(adapter, fallback)``."""
        cache_key = (route.provider, route.model)
        if cache_key in self._adapter_cache:
            return self._adapter_cache[cache_key], False

        if self._adapter_factory is not None:
            adapter = self._adapter_factory(route.provider, route.model)
            self._adapter_cache[cache_key] = adapter
            return adapter, False

        if self._default_adapter is not None and not is_provider_configured(route.provider):
            return self._default_adapter, True

        if is_provider_configured(route.provider):
            from product_value_system.adapters import create_adapter

            adapter = create_adapter(route.provider, model=route.model)
            self._adapter_cache[cache_key] = adapter
            return adapter, False

        if self._default_adapter is not None and self.config.fallback_to_default_adapter:
            return self._default_adapter, True

        from product_value_system.adapters import create_adapter

        fallback_provider = self._resolved_default_provider()
        adapter = create_adapter(fallback_provider, model=route.model)
        return adapter, fallback_provider != route.provider

    async def _check_cache(
        self, req: GatewayRequest, messages: list[Message], route: _RouteSelection
    ) -> ModelResponse | None:
        """Look up cached response across ``PromptCache`` or ``OptimizedCache``."""
        if not self.config.enable_caching or req.bypass_cache:
            return None
        if self._optimized_cache is not None:
            prompt_key = self._optimized_cache.make_key(
                _extract_prompt_text(messages),
                model=route.model,
                temperature=req.temperature,
                prompt_version=req.prompt_version,
                tenant_id=req.tenant_id,
            )
            cached = await self._lookup_optimized_cache(prompt_key)
            if cached is not None:
                return ModelResponse(content=cached, model=route.model, finish_reason="cache_hit")
            return None

        cache = self._get_prompt_cache()
        raw = await cache.get(
            messages,
            model=route.model,
            temperature=req.temperature,
            max_tokens=req.max_tokens or 1024,
            tools=req.tools,
            prompt_version=req.prompt_version,
            tenant_id=req.tenant_id,
        )
        if raw is None:
            return None
        from product_value_system.caching.prompt_cache import deserialize_model_response

        return deserialize_model_response(raw)

    async def _lookup_optimized_cache(self, key: str) -> str | None:
        """Read through L1/L2 tiers of an attached ``OptimizedCache`` without calling an LLM."""
        for tier_attr in ("l1_cache", "l2_cache", "l3_cache"):
            tier = getattr(self._optimized_cache, tier_attr, None)
            if tier is None:
                continue
            entry = await tier.get(key)
            if entry is not None:
                return str(getattr(entry, "value", entry))
        return None

    async def _store_cache(
        self,
        req: GatewayRequest,
        messages: list[Message],
        route: _RouteSelection,
        response: ModelResponse,
    ) -> None:
        """Persist response into the configured cache tier."""
        if not self.config.enable_caching or req.bypass_cache:
            return
        if self._optimized_cache is not None:
            prompt_key = self._optimized_cache.make_key(
                _extract_prompt_text(messages),
                model=route.model,
                temperature=req.temperature,
                prompt_version=req.prompt_version,
                tenant_id=req.tenant_id,
            )
            await self._write_optimized_cache(prompt_key, str(response.content or ""))
            return

        from product_value_system.caching.prompt_cache import serialize_model_response

        cache = self._get_prompt_cache()
        await cache.set(
            messages,
            model=route.model,
            temperature=req.temperature,
            max_tokens=req.max_tokens or 1024,
            response=serialize_model_response(response),
            tools=req.tools,
            prompt_version=req.prompt_version,
            tenant_id=req.tenant_id,
        )

    async def _write_optimized_cache(self, key: str, value: str) -> None:
        """Write an entry to enabled L1/L2 tiers of an attached ``OptimizedCache``."""
        from product_value_system.caching.models import CacheEntry

        now = datetime.now(UTC)
        entry = CacheEntry(
            prompt_hash=key,
            response=value,
            tokens_input=0,
            tokens_output=0,
            ttl=3600,
            created_at=now,
            last_accessed=now,
            access_count=0,
            cache_tier="L1",
        )
        for tier_attr in ("l1_cache", "l2_cache"):
            tier = getattr(self._optimized_cache, tier_attr, None)
            if tier is not None:
                await tier.set(key, entry)

    def _compute_cost_usd(self, model: str, usage: Usage | None) -> float:
        """Estimate USD spend from token usage via ``CostTracker`` with safe fallback."""
        if usage is None or model.lower().startswith("mock"):
            return 0.0
        tracker = self._get_cost_tracker()
        try:
            breakdown = tracker.compute_cost(model, usage.input_tokens, usage.output_tokens)
            return float(breakdown.total_cost)
        except (ValueError, KeyError):
            total_tokens = max(0, int(usage.input_tokens) + int(usage.output_tokens))
            if self._advanced_router is not None:
                meta = self._advanced_router.model_registry.get_model(model)
                if meta is not None:
                    return (total_tokens / 1000.0) * float(meta.cost_per_1k_tokens)
            return (total_tokens / 1000.0) * 0.001

    async def _invoke_adapter(
        self,
        adapter: ModelAdapter,
        messages: list[Message],
        req: GatewayRequest,
        route: _RouteSelection,
    ) -> ModelResponse:
        """Invoke the resolved adapter inside an OTel GenAI ``chat`` span."""
        from opentelemetry import trace as otel_trace

        from product_value_system.observability.genai_conventions import infer_genai_system
        from product_value_system.observability.genai_tracer import GenAITracer

        kwargs: dict[str, Any] = {
            "tools": req.tools,
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
        }
        sig = inspect.signature(adapter.invoke)
        accepts_kwargs = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if accepts_kwargs or "model" in sig.parameters:
            kwargs["model"] = route.model

        genai_tracer = GenAITracer(otel_trace.get_tracer("product_value_system.gateway"))
        inferred = infer_genai_system(route.model)
        provider_name = inferred if inferred != "unknown" else route.provider
        msg_dicts = [{"role": m.role.value, "content": m.content} for m in messages]
        with genai_tracer.trace_chat_completion(
            operation_name=f"gateway.chat.{req.task_type}",
            model=route.model,
            messages=msg_dicts,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            system=provider_name,
        ) as span:
            response = await adapter.invoke(messages, **kwargs)
            if not response.model:
                response.model = route.model
            usage = response.usage
            in_tok = int(usage.input_tokens) if usage else 0
            out_tok = int(usage.output_tokens) if usage else 0
            est_cost = self._compute_cost_usd(response.model or route.model, usage)
            span.record_completion(
                response_id=f"gw_{req.run_id or 'call'}",
                completion=str(response.content or ""),
                prompt_tokens=in_tok,
                completion_tokens=out_tok,
                finish_reason=str(response.finish_reason or "stop"),
                response_model=response.model,
                cost_usd=est_cost,
            )
            return response

    async def _record_finops(
        self, req: GatewayRequest, route: _RouteSelection, response: ModelResponse, cost_usd: float
    ) -> None:
        """Charge ``DistributedFinOpsBudget`` when configured."""
        if self._finops_budget is None:
            return
        usage = response.usage
        await self._finops_budget.record_spend(
            squad_id=req.tenant_id,
            cost_usd=cost_usd,
            run_id=req.run_id,
            stage_name=req.stage_name,
            provider=route.provider,
            model=response.model or route.model,
            prompt_tokens=int(usage.input_tokens) if usage else 0,
            completion_tokens=int(usage.output_tokens) if usage else 0,
            cache_read_tokens=int(usage.cache_read_tokens) if usage else 0,
        )

    async def execute(self, request: GatewayRequest) -> GatewayResponse:
        """Execute a governed request (breaker, guard, route, cache, invoke, FinOps)."""
        t0 = time.perf_counter()
        self._total_requests += 1
        self._check_circuit_breaker()

        sanitized_messages, redacted_in = self._redact_messages(request.messages)
        prompt_text = _extract_prompt_text(sanitized_messages)
        warnings_list = self._check_input_owasp(request, prompt_text)

        tier = request.budget_tier or self.config.budget_tier
        route = await self._select_route(request, prompt_text)

        if self._finops_budget is not None:
            await self._finops_budget.check_can_start(
                request.tenant_id, estimated_cost_usd=route.estimated_cost_usd
            )

        cached = await self._check_cache(request, sanitized_messages, route)
        if cached is not None:
            self._cache_hits += 1
            result = GatewayResponse(
                response=cached,
                routed_provider=route.provider,
                routed_model=cached.model or route.model,
                routed_tier=route.tier,
                budget_tier=tier.value,
                cache_hit=True,
                cost_usd=0.0,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                redacted_input_count=redacted_in,
                owasp_passed=not warnings_list,
                security_warnings=warnings_list,
            )
            self.last_response = result
            return result

        adapter, fallback_used = self._resolve_adapter(route)
        try:
            raw_resp = await self._invoke_adapter(adapter, sanitized_messages, request, route)
        except Exception:
            self._record_failure()
            raise

        cleaned, redacted_out, owasp_ok, out_warnings = self._sanitize_output(
            request, str(raw_resp.content or "")
        )
        raw_resp.content = cleaned
        cost_usd = self._compute_cost_usd(raw_resp.model or route.model, raw_resp.usage)
        self._record_success(cost_usd)

        await self._store_cache(request, sanitized_messages, route, raw_resp)
        await self._record_finops(request, route, raw_resp, cost_usd)

        all_warnings = warnings_list + out_warnings
        result = GatewayResponse(
            response=raw_resp,
            routed_provider=str(getattr(adapter, "provider", route.provider)),
            routed_model=raw_resp.model or route.model,
            routed_tier=route.tier,
            budget_tier=tier.value,
            cache_hit=False,
            cost_usd=cost_usd,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            redacted_input_count=redacted_in,
            redacted_output_count=redacted_out,
            owasp_passed=owasp_ok and not warnings_list,
            security_warnings=all_warnings,
            fallback_used=fallback_used,
        )
        self.last_response = result
        return result

    async def invoke(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """``ModelAdapter.invoke`` compatible entry point backed by :meth:`execute`."""
        tier_raw = kwargs.pop("budget_tier", None)
        budget_tier = (
            tier_raw
            if isinstance(tier_raw, BudgetTier)
            else (BudgetTier(tier_raw) if isinstance(tier_raw, str) else None)
        )
        req = GatewayRequest(
            messages=_coerce_messages(messages),
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            task_type=str(kwargs.pop("task_type", "general")),
            tenant_id=str(kwargs.pop("tenant_id", "default")),
            user_id=str(kwargs.pop("user_id", "system")),
            run_id=str(kwargs.pop("run_id", "")),
            stage_name=str(kwargs.pop("stage_name", "")),
            prompt_version=str(kwargs.pop("prompt_version", "v1")),
            model_override=kwargs.pop("model", None),
            provider_override=kwargs.pop("provider", None),
            budget_tier=budget_tier,
            bypass_cache=bool(kwargs.pop("bypass_cache", False)),
            metadata=dict(kwargs.pop("routing_metadata", None) or {}),
        )
        gw_resp = await self.execute(req)
        return gw_resp.response

    async def stream(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ModelChunk]:
        """``ModelAdapter.stream`` compatible entry point with routing and input redaction."""
        self._check_circuit_breaker()
        coerced = _coerce_messages(messages)
        sanitized_messages, _ = self._redact_messages(coerced)
        req = GatewayRequest(
            messages=sanitized_messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            task_type=str(kwargs.pop("task_type", "general")),
            model_override=kwargs.pop("model", None),
            provider_override=kwargs.pop("provider", None),
        )
        prompt_text = _extract_prompt_text(sanitized_messages)
        self._check_input_owasp(req, prompt_text)
        route = await self._select_route(req, prompt_text)
        adapter, _ = self._resolve_adapter(route)
        async for chunk in adapter.stream(
            sanitized_messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        ):
            yield chunk

    async def generate(
        self,
        prompt: str,
        *,
        model: str | None = None,
        task_type: str = "general",
        tenant_id: str = "default",
        budget_tier: BudgetTier | None = None,
        bypass_cache: bool = False,
        **kwargs: Any,
    ) -> str:
        """High-level string prompt convenience API replacing ``CachedLLMAdapter.generate``."""
        req = GatewayRequest(
            messages=[Message(role=Role.USER, content=prompt)],
            model_override=model,
            task_type=task_type,
            tenant_id=tenant_id,
            budget_tier=budget_tier,
            bypass_cache=bypass_cache,
            temperature=float(kwargs.get("temperature", 0.2)),
            max_tokens=kwargs.get("max_tokens"),
        )
        res = await self.execute(req)
        return str(res.response.content or "")

    def get_metrics(self) -> dict[str, Any]:
        """Return runtime gateway telemetry for health checks and dashboards."""
        hit_rate = (self._cache_hits / self._total_requests) if self._total_requests else 0.0
        return {
            "total_requests": self._total_requests,
            "cache_hits": self._cache_hits,
            "cache_hit_rate": round(hit_rate, 4),
            "blocked_requests": self._blocked_requests,
            "session_cost_usd": round(self._session_cost_usd, 6),
            "consecutive_errors": self._consecutive_errors,
            "circuit_open": self._circuit_opened_at is not None,
            "budget_tier": self.config.budget_tier.value,
        }


__all__ = [
    "BudgetTier",
    "GatewayCircuitOpenError",
    "GatewayConfig",
    "GatewayRequest",
    "GatewayResponse",
    "GatewaySecurityBlockedError",
    "ModelGateway",
]
