"""
Base abstractions, configuration, result containers, and LLM/tool bridges (W4-02).

Adapts seamlessly to existing repository interfaces without changing port layers:
- LLM: ``ModelAdapter.invoke(messages, ...)`` or ``.generate(prompt, ...)``
- Tools: ``ToolRegistry.execute(agent_name, tool_name, params, ctx)``,
  duck-typed ``.execute(tool_name, params)`` adapters, or ``Mapping[str, Callable]``
- Trajectories: W4-01 ``Trajectory`` / ``TrajectoryStep`` models
"""

from __future__ import annotations

import asyncio
import difflib
import inspect
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from product_value_system.adapters.model_adapter import Message, RateLimitError, Role
from product_value_system.evaluation.trajectory import Trajectory

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


def load_prompt_template(template_ref: str) -> str:
    """Load a pattern prompt template from the built-in ``prompts/`` folder or path."""
    candidate = Path(template_ref)
    if candidate.is_file():
        return candidate.read_text(encoding="utf-8")
    relative = PROMPTS_DIR / candidate.name
    if relative.is_file():
        return relative.read_text(encoding="utf-8")
    raise FileNotFoundError(f"Pattern prompt template not found: {template_ref}")


def _estimate_tokens(prompt: str, completion: str) -> int:
    return max(1, (len(prompt) + len(completion)) // 4)


def _is_rate_limit_error(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError):
        return True
    name = type(exc).__name__.lower()
    if "ratelimit" in name or "throttl" in name:
        return True
    return "rate limit" in str(exc).lower() or "429" in str(exc)


@dataclass(frozen=True)
class LLMCallResult:
    """Normalized output and telemetry returned by ``BasePattern._call_llm``."""

    text: str
    tokens_used: int
    latency_ms: float


@dataclass
class PatternConfig:
    """Tunable parameters governing execution of cognitive reasoning patterns."""

    max_iterations: int = 15
    temperature: float = 0.7
    stop_sequences: list[str] = field(default_factory=list)
    timeout_seconds: float = 300.0
    stop_on_no_progress_steps: int = 3
    max_reflections: int = 3
    branching_factor: int = 3
    top_k_branches: int = 2
    max_depth: int = 3
    search_strategy: Literal["bfs", "best_first"] = "bfs"
    evaluation_temperature: float = 0.3
    min_branch_score: float = 4.0
    max_tokens: int = 1024
    max_llm_retries: int = 3
    retry_base_delay_seconds: float = 0.05
    tool_timeout_seconds: float = 30.0
    enable_trajectory_recording: bool = True
    prompt_template: str | None = None
    agent_name: str = "pattern-agent"

    def __post_init__(self) -> None:
        if self.stop_sequences is None:
            self.stop_sequences = []
        if self.max_iterations < 1:
            raise ValueError(f"max_iterations must be >= 1, got {self.max_iterations}")
        if self.max_reflections < 0:
            raise ValueError(f"max_reflections must be >= 0, got {self.max_reflections}")
        if self.branching_factor < 1:
            raise ValueError(f"branching_factor must be >= 1, got {self.branching_factor}")
        if self.top_k_branches < 1:
            raise ValueError(f"top_k_branches must be >= 1, got {self.top_k_branches}")
        if self.max_depth < 1:
            raise ValueError(f"max_depth must be >= 1, got {self.max_depth}")
        if self.timeout_seconds <= 0:
            raise ValueError(f"timeout_seconds must be > 0, got {self.timeout_seconds}")
        if self.search_strategy not in {"bfs", "best_first"}:
            raise ValueError(f"Unsupported search_strategy: {self.search_strategy!r}")


@dataclass
class PatternResult:
    """Structured outcome emitted by every ``BasePattern.execute`` invocation."""

    output: str
    success: bool
    trajectory: Trajectory
    metadata: dict[str, Any] = field(default_factory=dict)
    pattern_name: str = ""
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize result cleanly for logging, reports, and JSON APIs."""
        safe_meta = {
            k: v
            for k, v in self.metadata.items()
            if k not in {"thought_tree", "attempt_trajectories"}
        }
        payload: dict[str, Any] = {
            "pattern_name": self.pattern_name,
            "output": self.output,
            "success": self.success,
            "metadata": safe_meta,
            "trajectory": self.trajectory.to_dict(),
        }
        if self.error_message is not None:
            payload["error_message"] = self.error_message
        return payload


class BasePattern(ABC):
    """Abstract base class shared by ReAct, Reflexion, and Tree-of-Thoughts patterns."""

    def __init__(
        self,
        llm_adapter: Any,
        tool_adapter: Any | None = None,
        config: PatternConfig | None = None,
        *,
        recorder: Any | None = None,
    ) -> None:
        self.llm_adapter = llm_adapter
        self.tool_adapter = tool_adapter
        self.config = config or PatternConfig()
        self.recorder = recorder

    @abstractmethod
    async def execute(
        self,
        task: str,
        context: dict[str, Any] | None = None,
    ) -> PatternResult:
        """Execute this cognitive reasoning pattern on ``task``."""

    @abstractmethod
    def name(self) -> str:
        """Return canonical snake_case pattern name (e.g., ``'react'``)."""

    async def _call_llm(
        self,
        prompt: str,
        *,
        system_prompt: str = "",
        temperature: float | None = None,
    ) -> LLMCallResult:
        """Invoke ``llm_adapter`` with exponential-backoff retry on rate-limit errors."""
        temp = self.config.temperature if temperature is None else float(temperature)
        attempts = max(1, int(self.config.max_llm_retries))
        last_exc: Exception | None = None

        for attempt in range(attempts):
            t0 = time.perf_counter()
            try:
                raw = await self._dispatch_llm(
                    prompt, system_prompt=system_prompt, temperature=temp
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                text, tokens = self._unwrap_llm_response(raw, prompt)
                return LLMCallResult(text=text, tokens_used=tokens, latency_ms=elapsed_ms)
            except Exception as exc:
                last_exc = exc
                if _is_rate_limit_error(exc) and attempt + 1 < attempts:
                    delay = self.config.retry_base_delay_seconds * (2**attempt)
                    logger.warning(
                        "Pattern '%s' hit rate limit (attempt %d/%d); backing off %.3fs",
                        self.name(),
                        attempt + 1,
                        attempts,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise

        assert last_exc is not None
        raise last_exc

    async def _dispatch_llm(
        self,
        prompt: str,
        *,
        system_prompt: str,
        temperature: float,
    ) -> Any:
        invoke_fn = getattr(self.llm_adapter, "invoke", None)
        if callable(invoke_fn):
            messages: list[Message] = []
            if system_prompt:
                messages.append(Message(role=Role.SYSTEM, content=system_prompt))
            messages.append(Message(role=Role.USER, content=prompt))
            sig = inspect.signature(invoke_fn)
            kwargs: dict[str, Any] = {}
            params = sig.parameters
            accepts_var = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            if "temperature" in params or accepts_var:
                kwargs["temperature"] = temperature
            if "max_tokens" in params or accepts_var:
                kwargs["max_tokens"] = self.config.max_tokens
            if "stop" in params and self.config.stop_sequences:
                kwargs["stop"] = list(self.config.stop_sequences)
            res = invoke_fn(messages, **kwargs)
            return await res if inspect.isawaitable(res) else res

        generate_fn = getattr(self.llm_adapter, "generate", None)
        if callable(generate_fn):
            full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
            sig = inspect.signature(generate_fn)
            kwargs = {}
            params = sig.parameters
            accepts_var = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            if "temperature" in params or accepts_var:
                kwargs["temperature"] = temperature
            res = generate_fn(full_prompt, **kwargs)
            return await res if inspect.isawaitable(res) else res

        raise TypeError("llm_adapter must expose an async or sync 'invoke' or 'generate' method")

    @staticmethod
    def _unwrap_llm_response(raw: Any, prompt: str) -> tuple[str, int]:
        if isinstance(raw, str):
            return raw, _estimate_tokens(prompt, raw)
        if isinstance(raw, Mapping):
            raw_text = raw.get("content") if "content" in raw else raw.get("text", "")
            text = str(raw_text)
            tokens = int(raw.get("tokens_used") or 0)
            usage = raw.get("usage")
            if tokens <= 0 and isinstance(usage, Mapping):
                tokens = int(usage.get("total_tokens") or 0)
                if tokens <= 0:
                    tokens = int(usage.get("input_tokens") or 0) + int(
                        usage.get("output_tokens") or 0
                    )
            if tokens <= 0:
                tokens = _estimate_tokens(prompt, text)
            return text, tokens
        text = str(getattr(raw, "content", raw))
        usage = getattr(raw, "usage", None)
        tokens = 0
        if usage is not None:
            tokens = int(getattr(usage, "total_tokens", 0) or 0)
            if tokens <= 0:
                tokens = int(getattr(usage, "input_tokens", 0) or 0) + int(
                    getattr(usage, "output_tokens", 0) or 0
                )
        if tokens <= 0:
            tokens = _estimate_tokens(prompt, text)
        return text, tokens

    def _list_tools(self) -> list[str]:
        adapter = self.tool_adapter
        if adapter is None:
            return []
        if isinstance(adapter, Mapping):
            return sorted(str(k) for k in adapter)
        list_fn = getattr(adapter, "list_tools", None)
        if callable(list_fn):
            return [str(name) for name in list_fn()]
        tools_attr = getattr(adapter, "tools", None)
        if isinstance(tools_attr, Mapping):
            return sorted(str(k) for k in tools_attr)
        return []

    def _format_missing_tool_error(self, tool_name: str) -> str:
        available = self._list_tools()
        if not available:
            return f"Tool '{tool_name}' is not available (no tools registered)."
        suggestions = difflib.get_close_matches(tool_name, available, n=3, cutoff=0.4)
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
        return f"Tool '{tool_name}' not found.{hint} Available tools: {', '.join(available)}."

    async def _call_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        context: dict[str, Any] | None = None,
    ) -> tuple[Any, str | None]:
        """Execute a tool with missing-tool hints, policy compatibility, and timeout protection."""
        adapter = self.tool_adapter
        if adapter is None:
            return None, self._format_missing_tool_error(tool_name)

        available = self._list_tools()
        if available and tool_name not in available:
            return None, self._format_missing_tool_error(tool_name)

        async def _invoke() -> Any:
            if isinstance(adapter, Mapping):
                fn: Callable[..., Any] | None = adapter.get(tool_name)
                if fn is None:
                    raise KeyError(tool_name)
                out = fn(**args)
                return await out if inspect.isawaitable(out) else out

            execute_fn = getattr(adapter, "execute", None)
            if callable(execute_fn):
                sig = inspect.signature(execute_fn)
                param_names = list(sig.parameters.keys())
                # Detect repository ToolRegistry.execute(agent_name, tool_name, parameters, context)
                if len(param_names) >= 4 and param_names[0] == "agent_name":
                    out = execute_fn(self.config.agent_name, tool_name, args, dict(context or {}))
                else:
                    out = execute_fn(tool_name, args)
                return await out if inspect.isawaitable(out) else out

            run_fn = getattr(adapter, "run", None)
            if callable(run_fn):
                out = run_fn(tool_name, **args)
                return await out if inspect.isawaitable(out) else out

            raise TypeError("tool_adapter must be a mapping or provide an 'execute'/'run' method")

        try:
            raw_result = await asyncio.wait_for(_invoke(), timeout=self.config.tool_timeout_seconds)
        except TimeoutError:
            return None, (
                f"ToolTimeoutError: tool '{tool_name}' exceeded "
                f"{self.config.tool_timeout_seconds}s timeout."
            )
        except KeyError:
            return None, self._format_missing_tool_error(tool_name)
        except Exception as exc:
            return None, f"{type(exc).__name__}: {exc}"

        # Unwrap harness ToolCall records cleanly
        if hasattr(raw_result, "authorized") and hasattr(raw_result, "error"):
            if not raw_result.authorized:
                return None, f"AuthorizationError: {raw_result.error or 'tool call denied'}"
            if raw_result.error:
                return None, str(raw_result.error)
            return raw_result.result, None
        return raw_result, None

    def _get_recorder(self) -> Any | None:
        if not self.config.enable_trajectory_recording:
            return None
        if self.recorder is not None:
            return self.recorder if getattr(self.recorder, "enabled", True) else None
        from product_value_system.orchestrator.trajectory_recorder import get_active_recorder

        active = get_active_recorder()
        return active if (active is not None and getattr(active, "enabled", True)) else None

    def _log_completion(self, *, success: bool, steps: int, tokens: int, latency_ms: float) -> None:
        logger.info(
            "Pattern completed",
            extra={
                "pattern.name": self.name(),
                "pattern.success": success,
                "pattern.steps": steps,
                "pattern.tokens": tokens,
                "pattern.latency_ms": round(latency_ms, 2),
            },
        )


__all__ = [
    "PROMPTS_DIR",
    "BasePattern",
    "LLMCallResult",
    "PatternConfig",
    "PatternResult",
    "load_prompt_template",
]
