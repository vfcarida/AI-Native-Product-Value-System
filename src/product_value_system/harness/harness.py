"""
Main harness implementation.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from opentelemetry import trace

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.adapters.model_adapter import (
    Message as AdapterMessage,
)
from product_value_system.adapters.model_adapter import (
    ModelAdapter,
    ModelResponse,
    Role,
    Usage,
)
from product_value_system.adapters.model_adapter import (
    Tool as AdapterTool,
)
from product_value_system.harness.budget import (
    Budget,
    BudgetExceededError,
    BudgetExhausted,
    EmergencyStopTriggered,
)
from product_value_system.harness.checkpoint import Checkpoint, CheckpointManager
from product_value_system.harness.context import ExecutionContext
from product_value_system.harness.guardrails import Guardrails, GuardrailViolation
from product_value_system.harness.memory import Memory
from product_value_system.harness.tools import ToolRegistry
from product_value_system.observability.tracing import traced
from product_value_system.policy.engine import PolicyEngine
from product_value_system.security.agentic_guardrails import ToolOutputSanitizer
from product_value_system.security.input_validator import (
    InputValidator as PromptInputValidator,
)
from product_value_system.security.input_validator import (
    SecurityError,
)

if TYPE_CHECKING:
    from product_value_system.evaluation.trajectory_capture import TrajectoryCapture
    from product_value_system.routing.advanced_router import AdvancedRouter
    from product_value_system.routing.fallback_handler import AdapterFactory
    from product_value_system.routing.model_router import ModelRouter, RoutingDecision
    from product_value_system.routing.quality_validator import QualityValidator
    from product_value_system.routing.types import AdvancedRoutingDecision

logger = logging.getLogger(__name__)


@dataclass
class HarnessResult:
    """Result of harness execution."""

    success: bool
    output: Any
    iterations: int
    cost_usd: float
    checkpoints: list[str]
    violations: list[str]
    error: str | None = None


class Harness:
    """
    Harness wrapping agent execution with controls.
    """

    def __init__(
        self,
        context: ExecutionContext | None = None,
        policy_engine: PolicyEngine | None = None,
        budget: Budget | None = None,
        guardrails: Guardrails | None = None,
        checkpoint_dir: Path | None = None,
        model_adapter: ModelAdapter | None = None,
        input_validator: PromptInputValidator | None = None,
        trajectory_capture: TrajectoryCapture | None = None,
        model_router: ModelRouter | None = None,
        adapter_factory: AdapterFactory | None = None,
        quality_validator: QualityValidator | None = None,
        advanced_router: AdvancedRouter | None = None,
        enable_advanced_routing: bool | None = None,
    ) -> None:
        """
        Initialize harness.

        Args:
            context: Execution context
            policy_engine: Policy engine for authorization
            budget: Resource budget
            guardrails: Safety constraints
            checkpoint_dir: Directory for checkpoints (optional)
            model_adapter: Model adapter for LLM invocations (optional)
            input_validator: Prompt injection input validator (optional)
            trajectory_capture: Optional trajectory capture collector (disabled by default)
        """
        self.context = context or ExecutionContext(run_id="default-run")
        self.budget = budget or Budget()
        self.guardrails = guardrails or Guardrails()
        self.model_adapter: ModelAdapter = model_adapter or MockModelAdapter()
        self.model_router: ModelRouter | None = model_router
        self.adapter_factory: AdapterFactory | None = adapter_factory
        self.quality_validator: QualityValidator | None = quality_validator
        self.last_routing_decision: RoutingDecision | None = None
        self.advanced_router: AdvancedRouter | None = advanced_router
        from product_value_system.routing.config_loader import is_advanced_routing_enabled

        self.enable_advanced_routing: bool = is_advanced_routing_enabled(enable_advanced_routing)
        self.last_advanced_routing_decision: AdvancedRoutingDecision | None = None
        self.input_validator: PromptInputValidator = (
            input_validator or PromptInputValidator()
        )
        self.tool_output_sanitizer = ToolOutputSanitizer(
            input_validator=self.input_validator,
        )
        if trajectory_capture is not None:
            self.trajectory_capture: TrajectoryCapture = trajectory_capture
        else:
            from product_value_system.evaluation.trajectory_capture import TrajectoryCapture

            self.trajectory_capture = TrajectoryCapture(enabled=False)

        resolved_policy_engine = policy_engine or PolicyEngine()
        self.tools = ToolRegistry(
            resolved_policy_engine,
            output_validator=self.input_validator,
        )
        self.memory = Memory()

        if checkpoint_dir:
            self.checkpoint_mgr: CheckpointManager | None = CheckpointManager(checkpoint_dir)
        else:
            self.checkpoint_mgr = None

        self.violations: list[str] = []
        self.killed = False

    def set_trajectory_capture(self, capture: TrajectoryCapture) -> None:
        """Attach or replace the active ``TrajectoryCapture`` collector."""
        self.trajectory_capture = capture

    def kill(self) -> None:
        """Kill switch: stop execution immediately."""
        self.killed = True

    def is_killed(self) -> bool:
        """Check if killed."""
        return self.killed

    @traced("harness.invoke_model")
    async def invoke_model(
        self,
        messages: list[AdapterMessage | dict[str, Any]],
        tools: list[AdapterTool] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """
        Invoke underlying model adapter within harness constraints.
        """
        self.budget.record_iteration()
        self.check_constraints(self.budget.current_iterations)
        capture_active = self.trajectory_capture.enabled
        step_start = time.perf_counter()

        from product_value_system.monitoring.metrics import get_metrics

        metrics = get_metrics()

        normalized: list[AdapterMessage] = []
        for msg in messages:
            if isinstance(msg, AdapterMessage):
                role_str = msg.role.value
                content_str = msg.content
                normalized.append(msg)
            else:
                role_str = str(msg.get("role", "user"))
                content_str = str(msg.get("content", ""))
                normalized.append(
                    AdapterMessage(
                        role=Role(role_str),
                        content=content_str,
                        name=msg.get("name"),
                        cache_control=bool(msg.get("cache_control", False)),
                    )
                )
                self.memory.add_message(role_str, content_str)

            if role_str == "tool":
                sanitized = self.tool_output_sanitizer.sanitize(content_str)
                if not sanitized.allowed:
                    reason = "; ".join(sanitized.findings)
                    self._log_security_event(
                        event_type="indirect_prompt_injection_detected",
                        risk_level=sanitized.risk_level,
                        patterns=sanitized.findings,
                        categories=["OWASP_ASI01", "OWASP_ASI04"],
                    )
                    self.violations.append(reason)
                    metrics.record_policy_violation(
                        agent=self.context.agent_name,
                        decision="DENY",
                    )
                    metrics.record_request(
                        agent=self.context.agent_name,
                        status="error",
                        latency_seconds=time.perf_counter() - step_start,
                        error_type="SecurityError",
                    )
                    if capture_active:
                        self.trajectory_capture.log_step(
                            thought=(
                                "OWASP ASI01/ASI04 guard blocked indirect injection / "
                                "tool poisoning in tool output"
                            ),
                            action=None,
                            observation=f"BLOCKED: {reason}",
                            latency_ms=(time.perf_counter() - step_start) * 1000.0,
                            policy_checked=True,
                            policy_decision="DENY",
                        )
                    raise SecurityError(
                        f"Tool output blocked (ASI01) [ASI04]: {reason}",
                        risk_level=sanitized.risk_level,
                        matched_patterns=sanitized.findings,
                    )
                if sanitized.findings and sanitized.sanitized_text != content_str:
                    last_msg = normalized[-1]
                    normalized[-1] = AdapterMessage(
                        role=last_msg.role,
                        content=sanitized.sanitized_text,
                        name=last_msg.name,
                        cache_control=last_msg.cache_control,
                    )
            elif role_str == "user":
                validation = self.input_validator.validate(content_str)
                if validation.risk_level in {"MEDIUM", "HIGH", "CRITICAL"}:
                    self._log_security_event(
                        event_type="prompt_injection_detected",
                        risk_level=validation.risk_level,
                        patterns=validation.matched_patterns,
                        categories=validation.categories,
                    )
                    if not validation.is_valid:
                        self.violations.append(validation.reason)
                        metrics.record_policy_violation(
                            agent=self.context.agent_name,
                            decision="DENY",
                        )
                        metrics.record_request(
                            agent=self.context.agent_name,
                            status="error",
                            latency_seconds=time.perf_counter() - step_start,
                            error_type="SecurityError",
                        )
                        if capture_active:
                            self.trajectory_capture.log_step(
                                thought="Input validation blocked suspicious user prompt",
                                action=None,
                                observation=f"BLOCKED: {validation.reason}",
                                latency_ms=(time.perf_counter() - step_start) * 1000.0,
                                policy_checked=True,
                                policy_decision="DENY",
                            )
                        raise SecurityError(
                            f"Input blocked: {validation.reason}",
                            risk_level=validation.risk_level,
                            matched_patterns=validation.matched_patterns,
                        )

        # Pre-flight emergency stop and cost budget guard (BEFORE calling LLM)
        estimated_cost, estimated_tokens = self._estimate_cost(
            normalized,
            max_tokens=max_tokens if max_tokens is not None else 2000,
        )
        try:
            self.budget.check_before_spend(
                estimated_cost_usd=estimated_cost,
                estimated_tokens=estimated_tokens,
            )
        except EmergencyStopTriggered as exc:
            logger.critical("Emergency stop triggered before model call: %s", exc)
            self.violations.append(str(exc))
            metrics.record_request(
                agent=self.context.agent_name,
                status="error",
                latency_seconds=time.perf_counter() - step_start,
                error_type="EmergencyStopTriggered",
            )
            raise
        except BudgetExhausted as exc:
            logger.error("Budget exhausted before model call: %s", exc)
            self.violations.append(str(exc))
            metrics.record_request(
                agent=self.context.agent_name,
                status="error",
                latency_seconds=time.perf_counter() - step_start,
                error_type="BudgetExhausted",
            )
            raise

        from product_value_system.observability.genai_tracer import GenAITracer

        task_type = kwargs.pop("task_type", None)
        user_override_model = kwargs.pop("user_override_model", None)
        msg_dicts = [{"role": m.role.value, "content": m.content} for m in normalized]

        active_adapter: ModelAdapter = self.model_adapter
        routing_decision: RoutingDecision | None = None
        use_fallback = False

        if self.model_router is not None and self.model_router.enabled:
            routing_decision = self.model_router.route(
                messages=msg_dicts,
                task_type=task_type,
                metadata={
                    "agent_name": self.context.agent_name,
                    "stage_name": self.context.stage_name,
                },
                user_override_model=user_override_model,
            )
            self.last_routing_decision = routing_decision
            if not routing_decision.is_shadow and self.adapter_factory is not None:
                if (
                    self.quality_validator is not None
                    and self.model_router.policy.quality_check_enabled
                ):
                    use_fallback = True
                else:
                    active_adapter = self.adapter_factory(
                        routing_decision.provider,
                        routing_decision.model,
                    )

        elif (
            self.advanced_router is not None
            and self.enable_advanced_routing
            and user_override_model is None
        ):
            prompt_text = "\n".join(m.content for m in normalized if m.content)
            try:
                adv_decision = await self.advanced_router.route(
                    prompt_text,
                    context={
                        "agent_name": self.context.agent_name,
                        "stage_name": self.context.stage_name,
                        "task_type": task_type,
                    },
                )
                self.last_advanced_routing_decision = adv_decision
                if self.adapter_factory is not None:
                    meta = self.advanced_router.model_registry.get_model(
                        adv_decision.selected_model
                    )
                    provider_name = meta.provider if meta is not None else "openai"
                    active_adapter = self.adapter_factory(
                        provider_name,
                        adv_decision.selected_model,
                    )
            except Exception as exc:  # NFR-3.1: graceful degradation to default model adapter
                logger.warning("harness.advanced_router.fallback error=%s", exc)

        adapter_model = (
            routing_decision.model
            if (routing_decision is not None and not routing_decision.is_shadow)
            else (
                self.last_advanced_routing_decision.selected_model
                if self.last_advanced_routing_decision is not None
                else str(getattr(active_adapter, "model", "unknown"))
            )
        )
        genai_tracer = GenAITracer(trace.get_tracer(__name__), sanitize_content=True)

        with genai_tracer.trace_chat_completion(
            operation_name=f"harness.invoke_model.{self.context.agent_name}",
            model=adapter_model,
            messages=msg_dicts,
            temperature=temperature,
            max_tokens=max_tokens,
            tool_call_count=len(tools) if tools else None,
        ) as genai_span:
            try:
                if (
                    use_fallback
                    and self.model_router is not None
                    and routing_decision is not None
                    and self.adapter_factory is not None
                ):
                    from product_value_system.routing.fallback_handler import FallbackHandler

                    handler = FallbackHandler(self.model_router, self.quality_validator)
                    response = await handler.execute_with_fallback(
                        messages=normalized,
                        routing_decision=routing_decision,
                        adapter_factory=self.adapter_factory,
                        tools=tools,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        **kwargs,
                    )
                else:
                    response = await active_adapter.invoke(
                        messages=normalized,
                        tools=tools,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        **kwargs,
                    )
                    if (
                        self.model_router is not None
                        and routing_decision is not None
                        and not routing_decision.is_shadow
                        and response.usage is not None
                    ):
                        self.model_router.record_execution(
                            model_id=response.model or routing_decision.model,
                            input_tokens=response.usage.input_tokens,
                            output_tokens=response.usage.output_tokens,
                            used_fallback=False,
                        )
            except Exception as exc:
                metrics.record_request(
                    agent=self.context.agent_name,
                    status="error",
                    latency_seconds=time.perf_counter() - step_start,
                    error_type=type(exc).__name__,
                )
                raise

            actual_cost = 0.0
            actual_tokens = 0
            prompt_tokens = 0
            completion_tokens = 0
            if response.usage is not None:
                actual_tokens = response.usage.total_tokens
                prompt_tokens = response.usage.prompt_tokens
                completion_tokens = response.usage.completion_tokens
                if hasattr(active_adapter, "calculate_cost"):
                    actual_cost = float(
                        active_adapter.calculate_cost(
                            response.usage,
                            response.model,
                        )
                    )
                elif self.model_router is not None:
                    found_spec = self.model_router.policy.find_model(
                        response.model or adapter_model
                    )
                    if found_spec is not None:
                        actual_cost = found_spec[1].estimate_cost(prompt_tokens, completion_tokens)
                self.budget.spend(Decimal(str(actual_cost)), tokens=actual_tokens)
                within_budget, error = self.budget.check_all()
                if not within_budget:
                    raise BudgetExceededError(error)

            if response.tool_calls:
                import json as _json

                for tc in response.tool_calls:
                    genai_span.record_tool_call(tc.name, _json.dumps(tc.arguments))

            genai_span.record_completion(
                response_id=str(getattr(response, "id", None) or f"resp-{self.context.run_id}"),
                completion=response.content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                finish_reason=response.finish_reason or "stop",
                response_model=response.model or adapter_model,
                cost_usd=actual_cost,
                tool_call_count=len(response.tool_calls) if response.tool_calls else None,
            )
            # Jaeger-compatible model.* cost attribution tags (PROD-007)
            current_span = trace.get_current_span()
            provider_name = (
                routing_decision.provider
                if routing_decision is not None
                else str(getattr(active_adapter, "provider", type(active_adapter).__name__))
            )
            current_span.set_attribute("model.name", response.model or adapter_model)
            current_span.set_attribute("model.provider", provider_name)
            current_span.set_attribute("model.tokens.prompt", prompt_tokens)
            current_span.set_attribute("model.tokens.completion", completion_tokens)
            current_span.set_attribute("model.tokens.total", actual_tokens)
            if response.usage is not None:
                if response.usage.cache_read_tokens:
                    current_span.set_attribute(
                        "model.tokens.cache_read", response.usage.cache_read_tokens
                    )
                if response.usage.cache_creation_tokens:
                    current_span.set_attribute(
                        "model.tokens.cache_creation", response.usage.cache_creation_tokens
                    )
            current_span.set_attribute("model.cost.usd", round(actual_cost, 6))

        elapsed_sec = time.perf_counter() - step_start
        metrics.record_request(
            agent=self.context.agent_name,
            status="success",
            latency_seconds=elapsed_sec,
            cost_usd=actual_cost,
            tokens=actual_tokens,
            model=response.model or "unknown",
        )

        from product_value_system.compliance.audit_logger import (
            AuditEventType,
            log_audit_event_safe,
        )

        await log_audit_event_safe(
            event_type=AuditEventType.MODEL_CALLED,
            action=f"Model {response.model or adapter_model} invoked by {self.context.agent_name}",
            resource_type="model",
            resource_id=response.model or adapter_model,
            result="success",
            user_id=getattr(self.context, "user_id", None),
            session_id=self.context.run_id,
            metadata={
                "agent": self.context.agent_name,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": actual_tokens,
                "cost_usd": round(actual_cost, 6),
                "latency_ms": round(elapsed_sec * 1000.0, 2),
            },
        )

        self.memory.add_message("assistant", response.content)

        if capture_active:
            latency_ms = elapsed_sec * 1000.0
            thought = self._extract_thought(normalized, response.content)
            action: dict[str, Any] | None = None
            if response.tool_calls:
                first_tc = response.tool_calls[0]
                action = {
                    "tool": first_tc.name,
                    "parameters": first_tc.arguments,
                }
            self.trajectory_capture.log_step(
                thought=thought,
                action=action,
                observation=None,
                latency_ms=latency_ms,
                tokens_used=actual_tokens,
                cost_usd=actual_cost,
                policy_checked=True,
                policy_decision="ALLOW",
            )

        # W4-01: opt-in ContextVar trajectory recorder hook (zero overhead when inactive)
        from product_value_system.orchestrator.trajectory_recorder import get_active_recorder

        active_recorder = get_active_recorder()
        if active_recorder is not None:
            try:
                obs_text = normalized[-1].content if normalized else ""
                thought_text = self._extract_thought(normalized, response.content)
                if response.tool_calls:
                    first_call = response.tool_calls[0]
                    act_name = first_call.name
                    act_input = dict(first_call.arguments)
                else:
                    act_name = "final_answer"
                    act_input = {}
                active_recorder.record_step_sync(
                    observation=obs_text,
                    thought=thought_text,
                    action=act_name,
                    action_input=act_input,
                    result=response.content,
                    duration_ms=elapsed_sec * 1000.0,
                )
            except Exception as rec_exc:
                logger.warning("TrajectoryRecorder hook error ignored: %s", rec_exc)

        return response

    async def execute_tool(
        self,
        tool_name: str,
        parameters: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> Any:
        """Execute a registered tool with policy check, tracing span, and observation logging."""
        capture_active = self.trajectory_capture.enabled
        start_time = time.perf_counter() if capture_active else 0.0
        tracer = trace.get_tracer(__name__)
        with tracer.start_as_current_span(f"agent.tool.{tool_name}") as tool_span:
            tool_span.set_attribute("tool.name", tool_name)
            tool_span.set_attribute("agent.name", self.context.agent_name)
            tool_call = await self.tools.execute(
                agent_name=self.context.agent_name,
                tool_name=tool_name,
                parameters=parameters,
                context=context or {},
            )
            tool_span.set_attribute("tool.authorized", bool(tool_call.authorized))
            tool_span.set_attribute("tool.has_error", tool_call.error is not None)
        if capture_active:
            latency_ms = (time.perf_counter() - start_time) * 1000.0
            obs = (
                f"ERROR: {tool_call.error}"
                if tool_call.error is not None
                else str(tool_call.result)[:500]
            )
            self.trajectory_capture.attach_observation(
                observation=obs,
                tool_name=tool_name,
                parameters=parameters,
                policy_checked=True,
                policy_decision="ALLOW" if tool_call.authorized else "DENY",
                latency_ms=latency_ms,
            )
        return tool_call

    @staticmethod
    def _extract_thought(
        messages: list[AdapterMessage],
        response_content: str = "",
    ) -> str:
        """Extract ReAct ``Thought:`` reasoning from model output or latest prompt."""
        for candidate in (response_content, messages[-1].content if messages else ""):
            if "Thought:" in candidate:
                after = candidate.split("Thought:", 1)[1]
                for delimiter in ("Action:", "Final Answer:", "\n\n"):
                    if delimiter in after:
                        after = after.split(delimiter, 1)[0]
                cleaned = after.strip()
                if cleaned:
                    return cleaned[:300]
        if messages:
            return messages[-1].content.strip()[:200]
        return ""

    def _estimate_cost(
        self,
        messages: list[AdapterMessage],
        max_tokens: int = 2000,
    ) -> tuple[float, int]:
        """Estimate pre-flight USD cost and token count before calling model."""
        est_input_tokens = max(
            1, int(sum(len(m.content.split()) * 1.3 for m in messages))
        )
        est_output_tokens = max(0, max_tokens)
        est_total_tokens = est_input_tokens + est_output_tokens

        if hasattr(self.model_adapter, "calculate_cost"):
            est_usage = Usage(
                input_tokens=est_input_tokens,
                output_tokens=est_output_tokens,
                total_tokens=est_total_tokens,
            )
            est_cost = float(self.model_adapter.calculate_cost(est_usage))
        else:
            # Conservative GPT-4 worst-case estimate ($30/1M input, $60/1M output)
            est_cost = (est_input_tokens / 1000.0) * 0.03 + (est_output_tokens / 1000.0) * 0.06

        return est_cost, est_total_tokens

    def _log_security_event(
        self,
        event_type: str,
        risk_level: str,
        patterns: list[str],
        categories: list[str],
    ) -> None:
        """Log adversarial input security event to OpenTelemetry and logger.

        Note: Only logs attack metadata (event type, risk level, categories,
        and matched rule descriptions) — never logs full raw prompt content.
        """
        span = trace.get_current_span()
        span.add_event(
            name="security.prompt_injection",
            attributes={
                "security.event_type": event_type,
                "security.risk_level": risk_level,
                "security.categories": ",".join(categories),
                "security.patterns_matched": ",".join(patterns),
                "security.pattern_count": len(patterns),
            },
        )
        logger.warning(
            "Security event: %s (risk=%s, categories=%s, matched=%d)",
            event_type,
            risk_level,
            ",".join(categories),
            len(patterns),
        )

    @traced("harness.check_constraints")
    def check_constraints(self, iteration: int) -> None:
        """
        Check all constraints (budget, guardrails, kill switch).

        Raises:
            BudgetExceededError: If budget exceeded
            GuardrailViolation: If guardrail violated
            RuntimeError: If killed
        """
        if self.killed:
            raise RuntimeError("Execution killed by kill switch")

        within_budget, error = self.budget.check_all()
        if not within_budget:
            raise BudgetExceededError(error)

        passed, error = self.guardrails.check_iteration_limit(iteration)
        if not passed:
            assert error is not None
            self.violations.append(error)
            raise GuardrailViolation(error)

    def save_checkpoint(self, iteration: int, state: dict[str, Any]) -> Path | None:
        """
        Save checkpoint.

        Args:
            iteration: Current iteration
            state: State dictionary

        Returns:
            Path to checkpoint if manager configured
        """
        if not self.checkpoint_mgr:
            return None

        checkpoint = Checkpoint(
            run_id=self.context.run_id,
            stage_name=self.context.stage_name,
            agent_name=self.context.agent_name,
            iteration=iteration,
            timestamp=datetime.now(UTC),
            state=state,
            memory_snapshot=self.memory.to_dict(),
        )

        return self.checkpoint_mgr.save(checkpoint)

    def load_checkpoint(self) -> Checkpoint | None:
        """
        Load checkpoint for resumption.

        Returns:
            Checkpoint if exists
        """
        if not self.checkpoint_mgr:
            return None

        return self.checkpoint_mgr.load(
            self.context.run_id,
            self.context.stage_name,
        )

    @traced("harness.invoke_structured")
    async def invoke_structured(
        self,
        messages: list[AdapterMessage | dict[str, Any]],
        response_schema: type[Any],
        *,
        max_validation_retries: int = 2,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> tuple[Any, ModelResponse]:
        """
        Invoke model with native Structured Outputs and self-healing Pydantic validation.

        If the model returns malformed JSON or violates the Pydantic schema, the
        validation error is fed back to the model for up to ``max_validation_retries``
        repair attempts before raising ``StructuredOutputError``.
        """
        from product_value_system.adapters.model_adapter import (
            StructuredOutputError,
            parse_structured_output,
        )

        conversation: list[AdapterMessage | dict[str, Any]] = list(messages)
        last_error: Exception | None = None
        last_content = ""
        attempts = max(1, int(max_validation_retries) + 1)

        for attempt in range(1, attempts + 1):
            response = await self.invoke_model(
                messages=conversation,
                temperature=temperature,
                max_tokens=max_tokens,
                response_schema=response_schema,
                **kwargs,
            )
            last_content = response.content
            try:
                parsed = parse_structured_output(response.content, response_schema)
                return parsed, response
            except Exception as exc:
                last_error = exc
                if attempt >= attempts:
                    break
                conversation.append(
                    AdapterMessage(role=Role.ASSISTANT, content=response.content)
                )
                conversation.append(
                    AdapterMessage(
                        role=Role.USER,
                        content=(
                            f"Your previous JSON output failed schema validation ({exc}). "
                            "Respond ONLY with corrected valid JSON matching the required schema."
                        ),
                    )
                )

        raise StructuredOutputError(
            f"Structured output validation failed after {attempts} attempt(s): {last_error}",
            raw_output=last_content,
            attempts=attempts,
        )
