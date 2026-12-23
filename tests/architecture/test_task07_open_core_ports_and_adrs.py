"""Task 07 TDD tests: Open-Core protocol ports, app_factory seams, secret dedup & MADRs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_edition_config_and_open_core_capabilities_manifest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PVS_EDITION=open_core returns explicit Apache-2.0 Open Core vs Enterprise manifest."""
    from product_value_system.core.ports import EditionConfig, get_edition_capabilities

    monkeypatch.setenv("PVS_EDITION", "open_core")
    cfg = EditionConfig.from_env()
    assert cfg.edition == "open_core"

    caps = get_edition_capabilities(cfg)
    assert caps["edition"] == "open_core"
    assert caps["license"] == "Apache-2.0"
    assert "open_core_capabilities" in caps
    assert "enterprise_seam_capabilities" in caps
    assert "deterministic_value_stream" in caps["open_core_capabilities"]
    assert "oidc_jwks_sso" in caps["enterprise_seam_capabilities"]


def test_app_factory_delegates_to_injected_auth_policy_and_audit_ports(
    tmp_path: Path,
) -> None:
    """create_production_app accepts custom AuthPort, PolicyPort & AuditPort seams."""
    from product_value_system.api.app_factory import ProductionSettings, create_production_app
    from product_value_system.api.auth import TenantContext
    from product_value_system.core.ports import AuditPort, AuthPort, EditionConfig, PolicyPort

    auth_calls: list[str] = []
    audit_calls: list[Any] = []
    policy_calls: list[tuple[Any, Any, Any]] = []

    class _CustomAuthPort:
        def authenticate(self, request: Any) -> TenantContext:
            auth_calls.append(str(request.url.path))
            return TenantContext(
                tenant_id="port-tenant",
                user_id="port-user",
                role="platform_admin",
                permissions=frozenset({"runs:read", "*"}),
                auth_method="custom_port",
            )

    class _CustomPolicyPort:
        def authorize(
            self,
            principal: dict[str, Any],
            action: dict[str, Any],
            resource: dict[str, Any],
            context: dict[str, Any] | None = None,
        ) -> Any:
            policy_calls.append((principal, action, resource))
            from product_value_system.policy.engine import AuthorizationDecision, Decision

            return AuthorizationDecision(decision=Decision.ALLOW, reason="custom_port")

    class _CustomAuditPort:
        async def log(self, event: Any) -> Any:
            audit_calls.append(event)
            return event

    auth_port = _CustomAuthPort()
    policy_port = _CustomPolicyPort()
    audit_port = _CustomAuditPort()

    assert isinstance(auth_port, AuthPort)
    assert isinstance(policy_port, PolicyPort)
    assert isinstance(audit_port, AuditPort)

    settings = ProductionSettings(
        database_url=f"sqlite:///{(tmp_path / 'ports.db').as_posix()}",
        enable_worker=False,
        enable_tracing=False,
        enable_idp_scheduler=False,
    )
    app = create_production_app(
        settings=settings,
        auth_port=auth_port,
        policy_port=policy_port,
        audit_port=audit_port,
        edition_config=EditionConfig(edition="open_core"),
    )
    assert app.state.authenticator is auth_port
    assert app.state.policy_port is policy_port
    assert app.state.audit_logger is audit_port
    assert app.state.edition_config.edition == "open_core"

    with TestClient(app) as client:
        resp = client.get("/api/v1/runs")
        assert resp.status_code == 200
        assert "/api/v1/runs" in auth_calls


def test_sequential_madrs_0007_to_0009_have_valid_yaml_frontmatter_and_index() -> None:
    """ADR-0007..0009 start at line 1 with valid MADR YAML frontmatter & README index entries."""
    adr_dir = REPO_ROOT / "docs" / "adr"
    expected = (
        "ADR-0007-unified-asyncpg-and-force-rls.md",
        "ADR-0008-zero-trust-bff-aead-and-least-agency.md",
        "ADR-0009-open-core-protocol-seams.md",
    )
    readme = (adr_dir / "README.md").read_text(encoding="utf-8")
    assert "ADR-008-anthropic-caching.md" in readme

    for filename in expected:
        path = adr_dir / filename
        assert path.is_file(), f"Missing MADR: {filename}"
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\n"), f"{filename} must start at line 1 with YAML frontmatter"
        _, fm_raw, body = text.split("---\n", 2)
        fm = yaml.safe_load(fm_raw)
        assert isinstance(fm, dict)
        for key in ("status", "date", "decision-makers"):
            assert key in fm and fm[key], f"{filename} missing YAML frontmatter key: {key}"
        assert "## Context" in body and "## Decision" in body
        assert filename in readme
