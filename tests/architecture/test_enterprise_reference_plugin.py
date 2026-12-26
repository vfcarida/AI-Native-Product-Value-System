"""Integration tests for the Reference Enterprise Plugin (AuthPort, PolicyPort, AuditPort)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.core.ports import (
    AuditPort,
    AuthPort,
    PolicyPort,
    get_edition_capabilities,
)
from product_value_system.plugins import (
    EnterpriseAuditEntry,
    EnterpriseGroupMapping,
    build_enterprise_reference_bundle,
)
from product_value_system.policy.engine import Decision


def test_enterprise_reference_bundle_end_to_end_control_plane(tmp_path: Path) -> None:
    """Wire EnterprisePluginBundle into create_production_app and verify auth, policy & audit."""
    siem_received: list[EnterpriseAuditEntry] = []
    bundle = build_enterprise_reference_bundle(
        signing_secret="enterprise-test-signing-key-32bytes!",
        group_mappings={
            "entra-pvs-platform-admins": EnterpriseGroupMapping(
                tenant_id="squad-enterprise-alpha",
                role="platform_admin",
            ),
            "entra-pvs-quarantined": EnterpriseGroupMapping(
                tenant_id="squad-quarantined",
                role="developer",
            ),
        },
        quarantined_tenants={"squad-quarantined"},
        denied_actions={"deploy_prod"},
        siem_sink=siem_received.append,
    )

    assert bundle.verify_port_conformance() is True
    assert isinstance(bundle.auth_port, AuthPort)
    assert isinstance(bundle.policy_port, PolicyPort)
    assert isinstance(bundle.audit_port, AuditPort)
    assert get_edition_capabilities(bundle.edition_config)["enterprise_seams_enabled"] is True

    settings = ProductionSettings(
        database_url=f"sqlite:///{(tmp_path / 'enterprise_plugin.db').as_posix()}",
        enable_worker=False,
        enable_tracing=False,
        enable_idp_scheduler=False,
    )
    app = create_production_app(settings=settings, **bundle.as_app_factory_kwargs())
    assert app.state.edition_config.edition == "enterprise"

    with TestClient(app) as client:
        # Fail-closed when enterprise assertion header is missing
        assert client.get("/api/v1/runs").status_code == 401

        # Fail-closed when signature is forged
        valid_token = bundle.auth_port.issue_assertion(
            user_id="alice@enterprise.internal",
            groups=["entra-pvs-platform-admins"],
        )
        forged_token = valid_token[:-4] + "0000"
        assert (
            client.get(
                "/api/v1/runs",
                headers={"X-PVS-Enterprise-Assertion": forged_token},
            ).status_code
            == 401
        )

        # Fail-closed when expired
        expired_token = bundle.auth_port.issue_assertion(
            user_id="alice@enterprise.internal",
            groups=["entra-pvs-platform-admins"],
            ttl_seconds=10,
            now=1_000_000.0,
        )
        assert (
            client.get(
                "/api/v1/runs",
                headers={"X-PVS-Enterprise-Assertion": expired_token},
            ).status_code
            == 401
        )

        # Fail-closed 403 when authenticated user belongs to unmapped group
        unmapped_token = bundle.auth_port.issue_assertion(
            user_id="bob@enterprise.internal",
            groups=["entra-unknown-group"],
        )
        assert (
            client.get(
                "/api/v1/runs",
                headers={"X-PVS-Enterprise-Assertion": unmapped_token},
            ).status_code
            == 403
        )

        # Valid signed enterprise assertion succeeds with mapped tenant context
        ok = client.get(
            "/api/v1/runs",
            headers={"X-PVS-Enterprise-Assertion": valid_token},
        )
        assert ok.status_code == 200
        assert ok.json()["runs"] == []


@pytest.mark.asyncio
async def test_enterprise_policy_overrides_and_hash_chained_audit() -> None:
    """Verify tenant quarantine, action deny overrides, and tamper-evident SHA-256 audit chain."""
    siem_entries: list[EnterpriseAuditEntry] = []

    async def _async_siem_sink(entry: EnterpriseAuditEntry) -> None:
        siem_entries.append(entry)

    bundle = build_enterprise_reference_bundle(
        signing_secret="enterprise-test-signing-key-32bytes!",
        group_mappings={
            "entra-devs": EnterpriseGroupMapping(tenant_id="squad-a", role="developer")
        },
        quarantined_tenants={"squad-frozen"},
        denied_actions={"production_delete"},
        siem_sink=_async_siem_sink,
    )

    quarantine_decision = bundle.policy_port.authorize(
        principal={"type": "Agent", "id": "build-agent"},
        action={"type": "Action", "id": "read_file"},
        resource={"type": "Tool", "id": "repo"},
        context={"tenant_id": "squad-frozen"},
    )
    assert quarantine_decision.decision == Decision.DENY
    assert "enterprise:tenant_quarantine" in quarantine_decision.policies_matched

    deny_override = bundle.policy_port.authorize(
        principal={"type": "Agent", "id": "build-agent"},
        action={"type": "Action", "id": "production_delete"},
        resource={"type": "Tool", "id": "k8s"},
        context={"tenant_id": "squad-a"},
    )
    assert deny_override.decision == Decision.DENY
    assert "enterprise:action_deny_override" in deny_override.policies_matched

    e1 = await bundle.audit_port.log({"action": "run.created", "tenant_id": "squad-a"})
    e2 = await bundle.audit_port.log({"action": "run.approved", "tenant_id": "squad-a"})
    assert e1.sequence == 1
    assert e2.sequence == 2
    assert e2.prev_hash == e1.entry_hash
    assert len(siem_entries) == 2
    assert bundle.audit_port.verify_chain() is True

    # Simulate tampering with stored audit entry and confirm verification catches it
    tampered = EnterpriseAuditEntry(
        sequence=e1.sequence,
        timestamp=e1.timestamp,
        payload={"action": "tampered", "tenant_id": "squad-a"},
        prev_hash=e1.prev_hash,
        entry_hash=e1.entry_hash,
    )
    bundle.audit_port._entries[0] = tampered
    assert bundle.audit_port.verify_chain() is False
