"""Reference Enterprise Plugin Bundle implementing Open-Core Protocol Seams (v7.2.0)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from product_value_system.core.ports import AuditPort, AuthPort, EditionConfig, PolicyPort
from product_value_system.plugins.enterprise_audit import (
    EnterpriseAuditEntry,
    EnterpriseHashChainedAuditAdapter,
)
from product_value_system.plugins.enterprise_auth import (
    ENTERPRISE_ASSERTION_HEADER,
    EnterpriseGroupMapping,
    EnterpriseSignedHeaderAuthAdapter,
)
from product_value_system.plugins.enterprise_policy import EnterprisePolicyAdapter


@dataclass(frozen=True)
class EnterprisePluginBundle:
    """Bundled Enterprise adapters conforming to all Open-Core protocol ports."""

    auth_port: EnterpriseSignedHeaderAuthAdapter
    policy_port: EnterprisePolicyAdapter
    audit_port: EnterpriseHashChainedAuditAdapter
    edition_config: EditionConfig = field(
        default_factory=lambda: EditionConfig(edition="enterprise")
    )

    def verify_port_conformance(self) -> bool:
        """Assert at runtime that all bundled adapters satisfy ``core.ports`` protocols."""
        return (
            isinstance(self.auth_port, AuthPort)
            and isinstance(self.policy_port, PolicyPort)
            and isinstance(self.audit_port, AuditPort)
        )

    def as_app_factory_kwargs(self) -> dict[str, Any]:
        """Return keyword arguments ready to unpack into ``create_production_app``."""
        return {
            "auth_port": self.auth_port,
            "policy_port": self.policy_port,
            "audit_port": self.audit_port,
            "edition_config": self.edition_config,
        }


def build_enterprise_reference_bundle(
    *,
    signing_secret: str,
    group_mappings: Mapping[str, EnterpriseGroupMapping],
    issuer: str = "https://idp.enterprise.internal",
    quarantined_tenants: set[str] | None = None,
    denied_actions: set[str] | None = None,
    siem_sink: Callable[[EnterpriseAuditEntry], Any] | None = None,
) -> EnterprisePluginBundle:
    """Build a ready-to-wire reference Enterprise plugin bundle."""
    return EnterprisePluginBundle(
        auth_port=EnterpriseSignedHeaderAuthAdapter(
            signing_secret=signing_secret,
            issuer=issuer,
            group_mappings=group_mappings,
        ),
        policy_port=EnterprisePolicyAdapter(
            quarantined_tenants=quarantined_tenants,
            denied_actions=denied_actions,
        ),
        audit_port=EnterpriseHashChainedAuditAdapter(siem_sink=siem_sink),
        edition_config=EditionConfig(edition="enterprise"),
    )


__all__ = [
    "ENTERPRISE_ASSERTION_HEADER",
    "EnterpriseAuditEntry",
    "EnterpriseGroupMapping",
    "EnterpriseHashChainedAuditAdapter",
    "EnterprisePluginBundle",
    "EnterprisePolicyAdapter",
    "EnterpriseSignedHeaderAuthAdapter",
    "build_enterprise_reference_bundle",
]
