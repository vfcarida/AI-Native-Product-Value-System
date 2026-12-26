"""Reference Enterprise ``PolicyPort`` wrapping Cedar with quarantine overrides (v7.2.0)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from product_value_system.policy.engine import AuthorizationDecision, Decision, PolicyEngine


class EnterprisePolicyAdapter:
    """Reference ``PolicyPort`` wrapping Cedar with tenant quarantine & deny overrides."""

    def __init__(
        self,
        *,
        base_engine: PolicyEngine | None = None,
        quarantined_tenants: set[str] | None = None,
        denied_actions: set[str] | None = None,
    ) -> None:
        self.base_engine = base_engine or PolicyEngine()
        self.quarantined_tenants: set[str] = set(quarantined_tenants or ())
        self.denied_actions: set[str] = set(denied_actions or ())

    def authorize(
        self,
        principal: dict[str, Any],
        action: dict[str, Any],
        resource: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> AuthorizationDecision:
        """Evaluate enterprise quarantine/deny overrides before delegating to Cedar."""
        ctx = context or {}
        tenant_id = str(ctx.get("tenant_id") or principal.get("tenant_id") or "").strip()
        action_id = str(action.get("id") or "").strip()
        now = datetime.now(UTC)

        if tenant_id and tenant_id in self.quarantined_tenants:
            return AuthorizationDecision(
                decision=Decision.DENY,
                reason=f"Enterprise tenant quarantine active for tenant={tenant_id}",
                policies_matched=["enterprise:tenant_quarantine"],
                timestamp=now,
            )
        if action_id and action_id in self.denied_actions:
            return AuthorizationDecision(
                decision=Decision.DENY,
                reason=f"Enterprise policy deny-override blocked action={action_id}",
                policies_matched=["enterprise:action_deny_override"],
                timestamp=now,
            )

        return self.base_engine.authorize(
            principal=principal,
            action=action,
            resource=resource,
            context=ctx,
        )


__all__ = ["EnterprisePolicyAdapter"]
