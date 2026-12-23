"""Pure-stdlib Open-Core Protocol Seams & Edition Capability Manifest (Wave 24 / v7.0.0).

Defines minimal, dependency-free ``typing.Protocol`` boundaries (``AuthPort``,
``PolicyPort``, ``AuditPort``) and ``EditionConfig`` separating the Apache-2.0
Open Core control plane from optional Enterprise adapter implementations.

Invariant: This module MUST import Python standard library modules ONLY.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

EditionType = Literal["open_core", "enterprise"]

OPEN_CORE_CAPABILITIES: tuple[str, ...] = (
    "deterministic_value_stream",
    "local_sqlite_and_postgres_asyncpg",
    "cedar_policy_evaluation",
    "model_gateway_routing_and_caching",
    "owasp_llm_and_camel_taint_guardrails",
    "otel_genai_observability",
    "binary_judges_and_rag_ir_evals",
    "web_portal_zero_token_bff",
)

ENTERPRISE_SEAM_CAPABILITIES: tuple[str, ...] = (
    "oidc_jwks_sso",
    "entra_okta_group_rbac_sync",
    "postgresql_51_table_force_rls",
    "hashicorp_vault_eso_secrets",
    "multi_pod_redis_ha_coordination",
    "gvisor_zero_trust_sandboxes",
    "eu_ai_act_signed_governance_packs",
    "chatops_dual_approval_hitl_quorum",
)


@runtime_checkable
class AuthPort(Protocol):
    """Protocol seam for authenticating inbound control-plane HTTP requests."""

    def authenticate(self, request: Any) -> Any:
        """Authenticate an inbound request and return a tenant-scoped principal context."""
        ...


@runtime_checkable
class PolicyPort(Protocol):
    """Protocol seam for deterministic authorization policy evaluation."""

    def authorize(
        self,
        principal: dict[str, Any],
        action: dict[str, Any],
        resource: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> Any:
        """Evaluate whether ``principal`` may perform ``action`` on ``resource``."""
        ...


@runtime_checkable
class AuditPort(Protocol):
    """Protocol seam for tamper-evident security and governance audit logging."""

    async def log(self, event: Any) -> Any:
        """Persist a structured audit event asynchronously."""
        ...


@dataclass(frozen=True)
class EditionConfig:
    """Runtime edition configuration distinguishing Open Core from Enterprise deployments."""

    edition: EditionType = "open_core"

    @classmethod
    def from_env(cls) -> EditionConfig:
        """Resolve edition from ``PVS_EDITION`` (defaults to ``open_core``)."""
        raw = os.environ.get("PVS_EDITION", "open_core").strip().lower()
        if raw in {"enterprise", "ent", "commercial"}:
            return cls(edition="enterprise")
        return cls(edition="open_core")


def get_edition_capabilities(config: EditionConfig | None = None) -> dict[str, Any]:
    """Return a machine-readable manifest of Open Core vs Enterprise seam capabilities."""
    active = config or EditionConfig.from_env()
    return {
        "edition": active.edition,
        "license": "Apache-2.0",
        "open_core_capabilities": list(OPEN_CORE_CAPABILITIES),
        "enterprise_seam_capabilities": list(ENTERPRISE_SEAM_CAPABILITIES),
        "enterprise_seams_enabled": active.edition == "enterprise",
    }


__all__ = [
    "ENTERPRISE_SEAM_CAPABILITIES",
    "OPEN_CORE_CAPABILITIES",
    "AuditPort",
    "AuthPort",
    "EditionConfig",
    "EditionType",
    "PolicyPort",
    "get_edition_capabilities",
]
