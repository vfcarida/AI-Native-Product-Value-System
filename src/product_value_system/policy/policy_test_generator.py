"""Hypothesis property-based test generator and schema strategies for Cedar policies (W5-03)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from hypothesis import given, settings
from hypothesis import strategies as st

from product_value_system.policy.cedar_parser import AuthorizationRequest, EntityRef

_ENTITY_NAME_RE = re.compile(r"\bentity\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_ACTION_ENUM_RE = re.compile(r"\bentity\s+Action\s*=\s*\{([^}]*)\}", re.DOTALL)
_CONTEXT_BLOCK_RE = re.compile(r"\btype\s+Context\s*=\s*\{([^}]*)\}", re.DOTALL)
_FIELD_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([A-Za-z0-9_<>]+)")
_QUOTED_RE = re.compile(r'"([^"]+)"')

DEFAULT_ROLES: tuple[str, ...] = (
    "discovery",
    "specification",
    "build",
    "architecture_review",
    "security_review",
    "analyst",
    "anonymous",
)
DEFAULT_ACTIONS: tuple[str, ...] = (
    "read",
    "write",
    "execute",
    "deploy",
    "query",
    "call",
    "approve",
)
DEFAULT_RESOURCES: tuple[str, ...] = (
    "knowledge_base",
    "spec_editor",
    "sandbox",
    "external_api",
    "production",
    "staging",
    "artifact_store",
)
DEFAULT_ENVIRONMENTS: tuple[str, ...] = ("sandbox", "staging", "production")
DEFAULT_STAGES: tuple[str, ...] = ("discovery", "specification", "build", "review", "release")
DEFAULT_TRUST_LEVELS: tuple[str, ...] = ("low", "medium", "high")


@dataclass(frozen=True)
class CedarSchema:
    """Lightweight schema metadata parsed from a ``.cedarschema`` file for fuzz strategies."""

    entity_types: tuple[str, ...] = ("AgentRole", "Agent", "Tool", "Action", "Environment")
    actions: tuple[str, ...] = DEFAULT_ACTIONS
    context_fields: dict[str, str] = field(
        default_factory=lambda: {
            "environment": "String",
            "has_human_approval": "Bool",
            "cost_so_far": "Decimal",
            "iteration_count": "Long",
            "stage": "String",
        }
    )
    roles: tuple[str, ...] = DEFAULT_ROLES
    resources: tuple[str, ...] = DEFAULT_RESOURCES

    @classmethod
    def from_text(cls, text: str) -> CedarSchema:
        """Parse entity names, actions, and context field types from Cedar schema text."""
        entities = tuple(dict.fromkeys(_ENTITY_NAME_RE.findall(text))) or cls().entity_types
        action_match = _ACTION_ENUM_RE.search(text)
        actions = (
            tuple(dict.fromkeys(_QUOTED_RE.findall(action_match.group(1))))
            if action_match
            else DEFAULT_ACTIONS
        )
        ctx_match = _CONTEXT_BLOCK_RE.search(text)
        ctx_fields = (
            {m.group(1): m.group(2) for m in _FIELD_RE.finditer(ctx_match.group(1))}
            if ctx_match
            else cls().context_fields
        )
        return cls(entity_types=entities, actions=actions, context_fields=ctx_fields)

    @classmethod
    def from_file(cls, path: Path | str) -> CedarSchema:
        """Load and parse a ``.cedarschema`` definition from disk."""
        return cls.from_text(Path(path).read_text(encoding="utf-8"))


class PolicyTestGenerator:
    """Builds composable Hypothesis strategies reflecting a :class:`CedarSchema`."""

    def __init__(self, schema: CedarSchema | None = None, *, seed: int = 42) -> None:
        self.schema = schema or CedarSchema()
        self.seed = int(seed)

    def principal_strategy(
        self,
        *,
        roles: Sequence[str] | None = None,
        trust_levels: Sequence[str] | None = None,
        min_budget: float = 0.01,
        max_budget: float = 500.0,
    ) -> st.SearchStrategy[EntityRef]:
        """Generate synthetic ``ProductValueSystem::Agent`` principals with role and budget."""
        role_pool = list(roles) if roles is not None else list(self.schema.roles)
        trust_pool = list(trust_levels) if trust_levels is not None else list(DEFAULT_TRUST_LEVELS)

        def _build(draw: st.DrawFn) -> EntityRef:
            role = draw(st.sampled_from(role_pool))
            trust = draw(st.sampled_from(trust_pool))
            budget = round(
                draw(
                    st.floats(
                        min_value=min_budget,
                        max_value=max_budget,
                        allow_nan=False,
                        allow_infinity=False,
                    )
                ),
                2,
            )
            suffix = draw(st.integers(min_value=1, max_value=999))
            return EntityRef(
                type="ProductValueSystem::Agent",
                id=f"{role}-agent-{suffix}",
                attributes={
                    "role": role,
                    "trustLevel": trust,
                    "costBudget": budget,
                },
                parents=(role,),
            )

        return st.composite(_build)()

    def action_strategy(
        self,
        *,
        actions: Sequence[str] | None = None,
    ) -> st.SearchStrategy[str]:
        """Generate action identifiers drawn from the parsed Cedar schema."""
        pool = list(actions) if actions is not None else list(self.schema.actions)
        return st.sampled_from(pool)

    def resource_strategy(
        self,
        *,
        resource_ids: Sequence[str] | None = None,
    ) -> st.SearchStrategy[EntityRef]:
        """Generate tool/environment resource entities with risk metadata."""
        pool = list(resource_ids) if resource_ids is not None else list(self.schema.resources)

        def _build(draw: st.DrawFn) -> EntityRef:
            rid = draw(st.sampled_from(pool))
            rtype = (
                "ProductValueSystem::Environment"
                if rid in {"production", "staging"}
                else "ProductValueSystem::Tool"
            )
            risk = "high" if rid in {"production", "external_api"} else "low"
            return EntityRef(
                type=rtype,
                id=rid,
                attributes={"riskLevel": risk, "requiresApproval": risk == "high"},
            )

        return st.composite(_build)()

    def context_strategy(
        self,
        *,
        environments: Sequence[str] | None = None,
        stages: Sequence[str] | None = None,
        min_cost: float = 0.0,
        max_cost: float = 600.0,
        min_iteration: int = 0,
        max_iteration: int = 20,
        has_approval: bool | None = None,
    ) -> st.SearchStrategy[dict[str, Any]]:
        """Generate realistic Cedar authorization context dictionaries."""
        env_pool = list(environments) if environments is not None else list(DEFAULT_ENVIRONMENTS)
        stage_pool = list(stages) if stages is not None else list(DEFAULT_STAGES)
        approval_strat = st.just(has_approval) if has_approval is not None else st.booleans()
        return st.fixed_dictionaries(
            {
                "environment": st.sampled_from(env_pool),
                "has_human_approval": approval_strat,
                "cost_so_far": st.floats(
                    min_value=min_cost,
                    max_value=max_cost,
                    allow_nan=False,
                    allow_infinity=False,
                ).map(lambda v: round(v, 2)),
                "iteration_count": st.integers(min_value=min_iteration, max_value=max_iteration),
                "stage": st.sampled_from(stage_pool),
            }
        )

    def authorization_request_strategy(
        self,
        *,
        roles: Sequence[str] | None = None,
        trust_levels: Sequence[str] | None = None,
        actions: Sequence[str] | None = None,
        resource_ids: Sequence[str] | None = None,
        environments: Sequence[str] | None = None,
        stages: Sequence[str] | None = None,
        has_approval: bool | None = None,
    ) -> st.SearchStrategy[AuthorizationRequest]:
        """Compose a complete :class:`AuthorizationRequest` strategy."""
        return st.builds(
            AuthorizationRequest,
            principal=self.principal_strategy(roles=roles, trust_levels=trust_levels),
            action=self.action_strategy(actions=actions),
            resource=self.resource_strategy(resource_ids=resource_ids),
            context=self.context_strategy(
                environments=environments,
                stages=stages,
                has_approval=has_approval,
            ),
        )

    def edge_case_request_strategy(self) -> st.SearchStrategy[AuthorizationRequest]:
        """Focus sampling on numeric boundaries (NaN/Inf/negatives/limit edges) and role edges."""
        weird_costs = st.sampled_from([-1.0, 0.0, 9.99, 10.0, 10.01, float("inf"), float("nan")])
        weird_budgets = st.sampled_from([-5.0, 0.0, 10.0, 100.0, float("inf")])
        weird_iters = st.sampled_from([-1, 0, 8, 9, 10, 11, 100])

        def _build(draw: st.DrawFn) -> AuthorizationRequest:
            role = draw(st.sampled_from((*self.schema.roles, "", "unknown_role")))
            trust = draw(st.sampled_from((*DEFAULT_TRUST_LEVELS, "none")))
            budget = draw(weird_budgets)
            action = draw(st.sampled_from((*self.schema.actions, "delete")))
            rid = draw(st.sampled_from((*self.schema.resources, "production-canary", "")))
            env = draw(st.sampled_from((*DEFAULT_ENVIRONMENTS, "dev")))
            stage = draw(st.sampled_from((*DEFAULT_STAGES, "unknown")))
            return AuthorizationRequest(
                principal=EntityRef(
                    type="ProductValueSystem::Agent",
                    id=f"{role or 'empty'}-edge",
                    attributes={"role": role, "trustLevel": trust, "costBudget": budget},
                ),
                action=action,
                resource=EntityRef(type="ProductValueSystem::Tool", id=rid),
                context={
                    "environment": env,
                    "has_human_approval": draw(st.booleans()),
                    "cost_so_far": draw(weird_costs),
                    "iteration_count": draw(weird_iters),
                    "stage": stage,
                },
            )

        return st.composite(_build)()

    @staticmethod
    def invariant(
        description: str,
        *,
        max_examples: int = 1000,
        schema: CedarSchema | None = None,
    ) -> Callable[[Callable[[AuthorizationRequest], None]], Callable[..., None]]:
        """Decorate a function taking ``AuthorizationRequest`` as a derandomized check."""
        generator = PolicyTestGenerator(schema=schema)

        def _decorator(func: Callable[[AuthorizationRequest], None]) -> Callable[..., None]:
            wrapped = settings(max_examples=max_examples, deadline=None, derandomize=True)(
                given(generator.authorization_request_strategy())(func)
            )
            setattr(wrapped, "__policy_invariant__", description)
            return cast(Callable[..., None], wrapped)

        return _decorator


def append_edge_cases_to_golden(
    golden_path: Path | str,
    cases: Sequence[dict[str, Any]],
    *,
    policy_version: str = "1.0.0",
) -> int:
    """Append deduplicated edge-case authorization records to a JSONL golden dataset (FR-3.9)."""
    target = Path(golden_path)
    existing_ids: set[str] = set()
    lines: list[str] = []
    if target.is_file():
        for raw in target.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            parsed = json.loads(raw)
            existing_ids.add(str(parsed.get("id", "")))
            lines.append(raw)

    added = 0
    for item in cases:
        case_id = str(item["id"])
        if case_id in existing_ids:
            continue
        record = dict(item)
        record.setdefault("policy_version", policy_version)
        lines.append(json.dumps(record, separators=(",", ":")))
        existing_ids.add(case_id)
        added += 1

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return added


__all__ = [
    "CedarSchema",
    "DEFAULT_ACTIONS",
    "DEFAULT_ENVIRONMENTS",
    "DEFAULT_RESOURCES",
    "DEFAULT_ROLES",
    "DEFAULT_STAGES",
    "DEFAULT_TRUST_LEVELS",
    "PolicyTestGenerator",
    "append_edge_cases_to_golden",
]
