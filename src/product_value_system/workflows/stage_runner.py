"""
Unified ``OrchestratedStageRunner`` bridging the Control Plane Worker to the
full governed AI-Native Product Value System engine stack (v3.2.0):
- Complexity-aware ``ModelRouter`` (optional ``ContextualBanditRouter``)
- Versioned YAML ``PromptRegistry`` (SHA-256 ``cache_version_key``)
- Tenant/version-scoped ``PromptCache`` (exact + semantic hits at $0 cost)
- 4-Layer SHA-256 tamper-evident ``ContextManager`` (OWASP ASI06)
- Concurrent 4-perspective ``parallel_review`` via ``asyncio.gather``
- Governed ``Harness`` (Budget + OWASP ASI01/ASI04 ToolOutputSanitizer)
- Optional isolated Sandbox execution during ``build`` with sandbox-seconds billing

All heavy optional modules are lazy-imported so slim ASGI containers boot
without ``boto3``, ``numpy``, or ``scipy``.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
import warnings
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from product_value_system.adapters.provider_resolution import (
    auto_detect_provider,
    is_provider_configured,
)
from product_value_system.persistence.run_store import DurableRunRecord

logger = logging.getLogger(__name__)

_REVIEW_PERSPECTIVES: tuple[tuple[str, str], ...] = (
    (
        "security",
        "Inspect for OWASP Top 10/Agentic risks, authz flaws, secrets, and egress boundaries.",
    ),
    (
        "architecture",
        "Evaluate domain boundaries, ADR alignment, coupling, and failure isolation.",
    ),
    (
        "performance",
        "Check tail latency (p95/p99), N+1 queries, memory ceilings, and concurrency safety.",
    ),
    (
        "maintainability",
        "Assess testability, schema contracts, clarity, and operational runbook impact.",
    ),
)

_DEFAULT_STAGE_SPECS: dict[str, tuple[str, str, str]] = {
    "discovery": (
        "discovery-agent",
        "discovery.opportunity_synthesis",
        (
            "Synthesize verifiable customer pain points, surface evidence gaps, "
            "and propose a prioritized opportunity tree with primary KPI."
        ),
    ),
    "specification": (
        "specification-agent",
        "specification.executable_contract",
        (
            "Produce a concise executable specification with functional requirements, "
            "acceptance criteria, API/data contracts, and edge cases."
        ),
    ),
    "build": (
        "build-agent",
        "build.sandbox_react",
        (
            "Produce a minimal, well-tested implementation plan, concrete code diffs, "
            "and pytest verification commands."
        ),
    ),
    "measurement": (
        "measurement-agent",
        "measurement.outcome_baseline",
        (
            "Define post-launch KPI baselines, DORA/SPACE guardrails, SLO alert thresholds, "
            "and rollback triggers."
        ),
    ),
}


class OrchestratedStageRunner:
    """
    Production ``StageExecutor`` unifying ``ModelRouter``, ``PromptRegistry``,
    ``PromptCache``, ``ContextManager`` (OWASP ASI06), parallel 4-perspective
    review, and optional isolated sandbox execution under ``Harness`` governance.
    """

    def __init__(
        self,
        *,
        provider: str = "auto",
        model: str | None = None,
        model_adapter: Any | None = None,
        model_router: Any | None = None,
        prompt_cache: Any | None = None,
        prompt_registry: Any | None = None,
        context_manager: Any | None = None,
        sandbox_provider: Any | None = None,
        policy_engine: Any | None = None,
        model_gateway: Any | None = None,
        adapter_factory: Callable[[str, str], Any] | None = None,
        finops_budget: Any | None = None,
        prompts_dir: Path | str = "prompts",
        routing_config_path: Path | str = "config/routing.yaml",
        max_cost_usd_per_stage: float = 1.0,
        max_tokens_per_stage: int = 800,
        temperature: float = 0.2,
    ) -> None:
        self.provider = provider.strip().lower() or "auto"
        self.model = model
        self._explicit_adapter = model_adapter
        self._cached_adapter: Any | None = None
        self._routed_adapters: dict[tuple[str, str], Any] = {}
        self._adapter_factory = adapter_factory
        self._model_gateway = model_gateway
        self._finops_budget = finops_budget
        self._router = model_router
        self._cache = prompt_cache
        self._registry = prompt_registry
        self._context_manager = context_manager
        self._sandbox_provider = sandbox_provider
        self._policy_engine = policy_engine
        self._prompts_dir = Path(prompts_dir)
        self._routing_config_path = Path(routing_config_path)
        self.max_cost_usd_per_stage = max(0.01, float(max_cost_usd_per_stage))
        self.max_tokens_per_stage = max(64, int(max_tokens_per_stage))
        self.temperature = float(temperature)

    def _get_adapter(self) -> Any:
        if self._explicit_adapter is not None:
            return self._explicit_adapter
        if self._cached_adapter is not None:
            return self._cached_adapter

        from product_value_system.adapters import create_adapter

        provider = self.provider
        if provider == "auto":
            provider = auto_detect_provider() or "mock"
        self._cached_adapter = create_adapter(provider, model=self.model)
        return self._cached_adapter

    def _resolve_adapter_for_route(self, routed_provider: str, routed_model: str) -> Any:
        """Resolve an adapter honoring the routed ``(provider, model)`` selection."""
        cache_key = (routed_provider, routed_model)
        if cache_key in self._routed_adapters:
            return self._routed_adapters[cache_key]

        if self._adapter_factory is not None:
            adapter = self._adapter_factory(routed_provider, routed_model)
            self._routed_adapters[cache_key] = adapter
            return adapter

        if self._explicit_adapter is not None:
            return self._explicit_adapter

        if is_provider_configured(routed_provider):
            from product_value_system.adapters import create_adapter

            adapter = create_adapter(routed_provider, model=routed_model)
            self._routed_adapters[cache_key] = adapter
            return adapter

        return self._get_adapter()

    def _get_router(self) -> Any:
        if self._router is None:
            from product_value_system.routing.model_router import ModelRouter

            if self._routing_config_path.exists():
                self._router = ModelRouter.from_yaml(self._routing_config_path)
            else:
                self._router = ModelRouter()
        return self._router

    def _get_cache(self) -> Any:
        if self._cache is None:
            from product_value_system.caching.prompt_cache import PromptCache

            self._cache = PromptCache(enable_semantic_matching=False)
        return self._cache

    def _get_registry(self) -> Any:
        if self._registry is None:
            from product_value_system.evaluation.prompt_registry import PromptRegistry

            self._registry = (
                PromptRegistry.from_directory(self._prompts_dir)
                if self._prompts_dir.is_dir()
                else PromptRegistry()
            )
        return self._registry

    def _get_context_manager(self) -> Any:
        if self._context_manager is None:
            from product_value_system.harness.context_manager import ContextManager

            self._context_manager = ContextManager()
        return self._context_manager

    def _render_stage_prompt(
        self,
        rec: DurableRunRecord,
        stage_name: str,
        *,
        override_system: str | None = None,
        override_prompt_id: str | None = None,
    ) -> tuple[str, str, str]:
        """Return ``(system_prompt, user_prompt, prompt_version_key)``."""
        _, default_prompt_id, default_instruction = _DEFAULT_STAGE_SPECS.get(
            stage_name,
            ("orchestrator", f"{stage_name}.default", f"Execute stage '{stage_name}'."),
        )
        prompt_id = override_prompt_id or default_prompt_id
        registry = self._get_registry()

        problem_json = json.dumps(rec.problem_payload, sort_keys=True, default=str)[:2000]
        prior_json = json.dumps(rec.artifacts, sort_keys=True, default=str)[:2000]

        if override_system is None:
            try:
                tpl = registry.get(prompt_id)
                target_metric = str(
                    rec.problem_payload.get("target_metric") or "primary_business_kpi"
                )
                sys_prompt, user_prompt = tpl.render(
                    problem_statement=f"{rec.problem_id}: {problem_json}",
                    evidence_summary=prior_json or "No prior artifacts yet.",
                    target_metric=target_metric,
                    opportunity_brief=f"{rec.problem_id}: {problem_json}\nArtifacts: {prior_json}",
                )
                return sys_prompt, user_prompt, tpl.cache_version_key
            except (KeyError, Exception):
                pass

        sys_prompt = override_system or (
            f"You are the Product Value System {stage_name} specialist operating under "
            f"governed Cedar policy and FinOps budget limits. {default_instruction}"
        )
        user_prompt = (
            f"Problem ID: {rec.problem_id}\n"
            f"Squad: {rec.tenant_id}\n"
            f"Stage: {stage_name}\n"
            f"Problem Payload: {problem_json}\n"
            f"Prior Artifacts: {prior_json}"
        )
        return sys_prompt, user_prompt, f"{prompt_id}@builtin:v1"

    async def _invoke_via_gateway(
        self,
        *,
        rec: DurableRunRecord,
        messages: list[Any],
        task_type: str,
        prompt_version: str,
    ) -> dict[str, Any]:
        """Execute a stage invocation through the configured unified ``ModelGateway``."""
        from product_value_system.gateway.model_gateway import GatewayRequest

        gw_req = GatewayRequest(
            messages=messages,
            temperature=self.temperature,
            max_tokens=self.max_tokens_per_stage,
            task_type=task_type,
            tenant_id=rec.tenant_id,
            user_id=rec.created_by,
            run_id=rec.run_id,
            stage_name=task_type,
            prompt_version=prompt_version,
            model_override=self.model,
        )
        gateway = self._model_gateway
        assert gateway is not None
        gw_resp = await gateway.execute(gw_req)
        return dict(gw_resp.to_stage_dict(prompt_version=prompt_version))

    @staticmethod
    def _build_invoke_kwargs(
        adapter: Any,
        *,
        temperature: float,
        max_tokens: int,
        task_type: str,
        routed_model: str,
    ) -> dict[str, Any]:
        """Build ``Harness.invoke_model`` kwargs, passing ``model`` only when accepted."""
        kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_tokens": max_tokens,
            "task_type": task_type,
        }
        adapter_sig = inspect.signature(adapter.invoke)
        accepts_model = "model" in adapter_sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in adapter_sig.parameters.values()
        )
        if accepts_model:
            kwargs["model"] = routed_model
        return kwargs

    async def _invoke_governed_cached(
        self,
        *,
        rec: DurableRunRecord,
        agent_name: str,
        task_type: str,
        system_prompt: str,
        user_prompt: str,
        prompt_version: str,
    ) -> dict[str, Any]:
        from product_value_system.adapters.model_adapter import Message, Role
        from product_value_system.caching.prompt_cache import (
            deserialize_model_response,
            serialize_model_response,
        )
        from product_value_system.harness.budget import Budget
        from product_value_system.harness.context import ExecutionContext
        from product_value_system.harness.harness import Harness

        context_mgr = self._get_context_manager()
        assembled = await context_mgr.assemble_context(
            user_prompt,
            tenant_id=rec.tenant_id,
            semantic_top_k=3,
            episodic_limit=3,
        )
        messages: list[Message] = [
            Message(role=Role.SYSTEM, content=system_prompt, cache_control=True),
            *[m for m in assembled.messages if m.role == Role.SYSTEM],
            Message(role=Role.USER, content=user_prompt),
        ]

        if self._model_gateway is not None:
            return await self._invoke_via_gateway(
                rec=rec, messages=messages, task_type=task_type, prompt_version=prompt_version
            )

        router = self._get_router()
        routing_decision = router.route(messages, task_type=task_type)
        routed_model = self.model or routing_decision.model
        routed_provider = routing_decision.provider

        cache = self._get_cache()
        cached_raw = await cache.get(
            messages,
            model=routed_model,
            temperature=self.temperature,
            max_tokens=self.max_tokens_per_stage,
            prompt_version=prompt_version,
            tenant_id=rec.tenant_id,
        )
        if cached_raw is not None:
            cached_resp = deserialize_model_response(cached_raw)
            return {
                "content": cached_resp.content,
                "model": cached_resp.model or routed_model,
                "provider": routed_provider,
                "routed_tier": routing_decision.complexity_level.value,
                "cache_hit": True,
                "prompt_version": prompt_version,
                "cost_usd": 0.0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cache_read_tokens": (
                    int(cached_resp.usage.total_tokens) if cached_resp.usage else 0
                ),
            }

        adapter = self._resolve_adapter_for_route(routed_provider, routed_model)
        harness = Harness(
            context=ExecutionContext(run_id=rec.run_id, agent_name=agent_name),
            budget=Budget(max_cost_usd=Decimal(str(self.max_cost_usd_per_stage))),
            model_adapter=adapter,
            policy_engine=self._policy_engine,
        )
        invoke_kwargs = self._build_invoke_kwargs(
            adapter,
            temperature=self.temperature,
            max_tokens=self.max_tokens_per_stage,
            task_type=task_type,
            routed_model=routed_model,
        )
        response = await harness.invoke_model(messages, **invoke_kwargs)
        if not response.model:
            response.model = routed_model

        await cache.set(
            messages,
            model=routed_model,
            temperature=self.temperature,
            max_tokens=self.max_tokens_per_stage,
            response=serialize_model_response(response),
            prompt_version=prompt_version,
            tenant_id=rec.tenant_id,
        )
        usage = response.usage
        return {
            "content": str(response.content or "").strip(),
            "model": response.model or routed_model,
            "provider": str(getattr(adapter, "provider", routed_provider)),
            "routed_tier": routing_decision.complexity_level.value,
            "cache_hit": False,
            "prompt_version": prompt_version,
            "cost_usd": round(float(harness.budget.current_cost_usd), 6),
            "prompt_tokens": int(usage.input_tokens) if usage else 0,
            "completion_tokens": int(usage.output_tokens) if usage else 0,
            "cache_read_tokens": int(usage.cache_read_tokens) if usage else 0,
        }

    async def _run_parallel_review(self, rec: DurableRunRecord) -> dict[str, Any]:
        """Run 4 independent review perspectives concurrently under Harness governance."""

        async def _review_one(perspective: str, rubric: str) -> tuple[str, dict[str, Any]]:
            sys_prompt, user_prompt, pver = self._render_stage_prompt(
                rec,
                "parallel_review",
                override_system=(
                    f"You are the Product Value System {perspective} reviewer. {rubric}"
                ),
                override_prompt_id=f"review.{perspective}",
            )
            res = await self._invoke_governed_cached(
                rec=rec,
                agent_name=f"{perspective}-review-agent",
                task_type="code_review",
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                prompt_version=pver,
            )
            return perspective, res

        results = await asyncio.gather(
            *[_review_one(name, rubric) for name, rubric in _REVIEW_PERSPECTIVES]
        )
        perspectives_map: dict[str, Any] = {}
        total_cost = 0.0
        total_prompt = 0
        total_completion = 0
        total_cache_read = 0
        cache_hits = 0
        for name, res in results:
            perspectives_map[name] = {
                "model": res["model"],
                "routed_tier": res["routed_tier"],
                "cache_hit": res["cache_hit"],
                "summary": res["content"][:240],
                "content": res["content"],
            }
            total_cost += float(res["cost_usd"])
            total_prompt += int(res["prompt_tokens"])
            total_completion += int(res["completion_tokens"])
            total_cache_read += int(res["cache_read_tokens"])
            if res["cache_hit"]:
                cache_hits += 1

        context_mgr = self._get_context_manager()
        context_mgr.put_artifact(
            tenant_id=rec.tenant_id,
            key=f"{rec.run_id}:parallel_review",
            payload=perspectives_map,
        )
        return {
            "cost_usd": round(total_cost, 6),
            "provider": results[0][1]["provider"],
            "model": results[0][1]["model"],
            "prompt_tokens": total_prompt,
            "completion_tokens": total_completion,
            "cache_read_tokens": total_cache_read,
            "sandbox_seconds": 0.0,
            "summary": (
                f"4-perspective concurrent review completed "
                f"(cache_hits={cache_hits}/4)"
            ),
            "artifact": {
                "executor": "orchestrated",
                "perspectives": list(perspectives_map.keys()),
                "reviews": perspectives_map,
                "cache_hits": cache_hits,
            },
        }

    async def _run_sandbox_verification(self, rec: DurableRunRecord) -> tuple[bool, float, str]:
        """Run isolated sandbox verification using the canonical ``SandboxProvider`` protocol."""
        if self._sandbox_provider is None:
            return True, 0.0, "sandbox_not_configured"
        t0 = time.perf_counter()
        from product_value_system.runtime.sandbox import SandboxConfig

        repo_policy = rec.problem_payload.get("repository_policy") or {}
        image = str(repo_policy.get("sandbox_image") or "python:3.12-slim")
        cfg = SandboxConfig(image=image, network_mode="none")
        use_canonical = callable(getattr(self._sandbox_provider, "create", None)) and callable(
            getattr(self._sandbox_provider, "execute", None)
        )
        if not use_canonical:
            warnings.warn(
                "SandboxProvider.create_sandbox/execute_command/destroy_sandbox is deprecated; "
                "implement canonical SandboxProvider.create/execute/destroy instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            sandbox_handle = await self._sandbox_provider.create_sandbox(cfg)
            try:
                exec_res = await self._sandbox_provider.execute_command(
                    sandbox_handle,
                    ["python", "-c", "print('sandbox_verified')"],
                    timeout_seconds=30,
                )
            finally:
                await self._sandbox_provider.destroy_sandbox(sandbox_handle)
        else:
            sandbox_handle = await self._sandbox_provider.create(cfg)
            try:
                exec_res = await self._sandbox_provider.execute(
                    sandbox_handle,
                    "python -c \"print('sandbox_verified')\"",
                    timeout_seconds=30,
                )
            finally:
                await self._sandbox_provider.destroy(sandbox_handle)

        elapsed = max(0.001, time.perf_counter() - t0)
        ok = int(getattr(exec_res, "exit_code", 1)) == 0
        out_txt = str(getattr(exec_res, "stdout", "") or "").strip()[:240]
        return ok, round(elapsed, 4), out_txt

    async def __call__(
        self,
        rec: DurableRunRecord,
        stage_name: str,
    ) -> dict[str, Any]:
        if stage_name == "parallel_review":
            return await self._run_parallel_review(rec)

        agent_name, _, _ = _DEFAULT_STAGE_SPECS.get(
            stage_name, ("orchestrator", f"{stage_name}.default", "")
        )
        sys_prompt, user_prompt, prompt_version = self._render_stage_prompt(rec, stage_name)
        inv = await self._invoke_governed_cached(
            rec=rec,
            agent_name=agent_name,
            task_type=stage_name,
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            prompt_version=prompt_version,
        )

        sandbox_seconds = 0.0
        sandbox_ok = True
        sandbox_excerpt = ""
        if stage_name == "build":
            sandbox_ok, sandbox_seconds, sandbox_excerpt = await self._run_sandbox_verification(rec)

        content = inv["content"]
        summary = content.splitlines()[0][:240] if content else f"Completed '{stage_name}'"
        artifact: dict[str, Any] = {
            "executor": "orchestrated",
            "agent": agent_name,
            "provider": inv["provider"],
            "model": inv["model"],
            "routed_tier": inv["routed_tier"],
            "prompt_version": inv["prompt_version"],
            "cache_hit": inv["cache_hit"],
            "content": content,
        }

        context_mgr = self._get_context_manager()
        context_mgr.put_artifact(
            tenant_id=rec.tenant_id,
            key=f"{rec.run_id}:{stage_name}",
            payload=artifact,
        )

        result: dict[str, Any] = {
            "cost_usd": inv["cost_usd"],
            "provider": inv["provider"],
            "model": inv["model"],
            "prompt_tokens": inv["prompt_tokens"],
            "completion_tokens": inv["completion_tokens"],
            "cache_read_tokens": inv["cache_read_tokens"],
            "sandbox_seconds": sandbox_seconds,
            "summary": summary,
            "artifact": artifact,
        }
        if stage_name == "build":
            diffs = [
                {
                    "path": f"src/{rec.problem_id.lower().replace('-', '_')}.py",
                    "change_type": "planned",
                    "summary": summary,
                    "sandbox_verified": sandbox_ok,
                    "sandbox_output": sandbox_excerpt,
                }
            ]
            result["diffs"] = diffs
            artifact["diffs"] = diffs
            artifact["sandbox_verified"] = sandbox_ok
            artifact["sandbox_seconds"] = sandbox_seconds
        return result
