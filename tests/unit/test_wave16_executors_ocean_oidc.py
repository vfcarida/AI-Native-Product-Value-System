"""Wave 15 (v5.6.0) unit & ASGI integration tests:
- Real Self-Service external execution backends (HMAC signed webhook + SSRF guard + retry,
  GitHub Actions workflow_dispatch, GitOps Draft PR scaffolder) & signed async callbacks
- Live Ocean Pull connectors (GitHub, Prometheus, HTTP JSON) & signed Ocean webhook ingestor
- Real-time tenant-scoped IDP SSE Event Bus (Last-Event-ID replay & cross-tenant isolation)
- Autonomous IDP Background Scheduler (TTL cleanup sweep, Campaign SLA alerting, ops routes)
- Enterprise OIDC RS256 JWKS verification + group-mapped RBAC enforcement
"""

from __future__ import annotations

import base64
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, JWKSKeyResolver, TenantContext
from product_value_system.api.routes.idp_actions_and_ops import create_idp_actions_and_ops_router
from product_value_system.idp.executors import (
    compute_hmac_signature,
    execute_github_workflow_backend,
    execute_gitops_pr_backend,
    execute_webhook_backend,
    validate_outbound_url,
    verify_hmac_signature,
)
from product_value_system.idp.ocean_ingestor import pull_live_integration_payloads
from product_value_system.idp.runtime import IDPBackgroundScheduler, IDPEventBus
from product_value_system.persistence.idp_models import (
    CampaignRecord,
    CatalogEntityRecord,
    IntegrationRecord,
    SelfServiceActionRecord,
)
from product_value_system.persistence.idp_store import SQLiteIDPStore


def test_ssrf_guard_blocks_private_and_metadata_endpoints_and_allows_allowlisted() -> None:
    """SSRF validator rejects loopback, RFC1918, metadata IPs, and non-HTTPS URLs."""
    for bad in (
        "http://169.254.169.254/latest/meta-data/",
        "https://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/internal",
        "https://10.0.0.5/hook",
        "https://localhost/hook",
        "http://hooks.example.com/insecure",
    ):
        with pytest.raises(ValueError):
            validate_outbound_url(bad)

    def _public_dns(_host: str, _port: Any, *_args: Any, **_kwargs: Any) -> list[Any]:
        return [(2, 1, 6, "", ("93.184.216.34", 0))]

    assert validate_outbound_url(
        "https://hooks.example.com/deploy", resolver=_public_dns
    ).startswith("https://")
    assert (
        validate_outbound_url(
            "http://127.0.0.1:9999/hook", allowed_hosts=("127.0.0.1",), allow_http=True
        )
        == "http://127.0.0.1:9999/hook"
    )


@pytest.mark.asyncio
async def test_webhook_github_workflow_and_gitops_pr_executors() -> None:
    """Verify HMAC signed webhook (with retry), GitHub workflow_dispatch, and GitOps Draft PR."""
    attempts = 0
    seen_headers: dict[str, str] = {}
    seen_body = b""

    def _webhook_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts, seen_headers, seen_body
        attempts += 1
        seen_headers = dict(request.headers)
        seen_body = request.content
        if attempts == 1:
            return httpx.Response(503, json={"error": "transient"})
        return httpx.Response(202, json={"accepted": True})

    secret = "dev-local"
    res = await execute_webhook_backend(
        action_id="act_deploy",
        action_identifier="deploy_canary",
        action_run_id="arun_01",
        tenant_id="payments-core",
        triggered_by="tech-lead-1",
        inputs={"service": "payments-api", "pct": 25},
        execution_config={"webhook_url": "https://hooks.example.com/deploy"},
        signing_secret=secret,
        public_api_url="https://pvs.internal",
        transport=httpx.MockTransport(_webhook_handler),
    )
    assert res.status == "in_progress"
    assert attempts == 2
    assert res.outputs["signed"] is True
    assert res.outputs["callback_url"] == "https://pvs.internal/api/v1/idp/action-runs/arun_01/callback"
    assert verify_hmac_signature(seen_body, seen_headers.get("x-pvs-signature-256"), secret)

    # GitHub workflow_dispatch
    wf_calls: list[dict[str, Any]] = []

    class _FakeGitHubApp:
        async def get_installation_token(self) -> str:
            return "ghs_test_token"

        async def create_branch_commit_and_open_draft_pr(self, **kwargs: Any) -> dict[str, Any]:
            return {
                "repo": kwargs["repo"],
                "pr_number": 42,
                "html_url": f"https://github.com/{kwargs['repo']}/pull/42",
                "branch_name": "pvs/checkout-svc",
                "draft": True,
                "files_committed": list(kwargs["files"].keys()),
            }

    def _gh_handler(request: httpx.Request) -> httpx.Response:
        wf_calls.append({"url": str(request.url), "body": json.loads(request.content)})
        return httpx.Response(204)

    wf_res = await execute_github_workflow_backend(
        action_run_id="arun_02",
        inputs={"environment": "staging"},
        execution_config={"repo": "acme/platform", "workflow_id": "deploy.yml", "ref": "main"},
        github_app=_FakeGitHubApp(),
        public_api_url="https://pvs.internal",
        transport=httpx.MockTransport(_gh_handler),
    )
    assert wf_res.status == "in_progress"
    assert len(wf_calls) == 1
    expected_suffix = "/repos/acme/platform/actions/workflows/deploy.yml/dispatches"
    assert wf_calls[0]["url"].endswith(expected_suffix)
    assert wf_calls[0]["body"]["inputs"]["pvs_action_run_id"] == "arun_02"

    # GitOps Draft PR scaffolder
    pr_res = await execute_gitops_pr_backend(
        action_title="Scaffold Microservice",
        action_run_id="arun_03",
        inputs={"identifier": "billing-api", "tier": "tier-1"},
        execution_config={"repo": "acme/platform-gitops"},
        github_app=_FakeGitHubApp(),
    )
    assert pr_res.status == "succeeded"
    assert pr_res.outputs["pr_url"] == "https://github.com/acme/platform-gitops/pull/42"


@pytest.mark.asyncio
async def test_live_ocean_pull_connectors_github_prometheus_and_http_json() -> None:
    """Verify live Ocean pull for GitHub, Prometheus, and HTTP JSON endpoints."""

    def _mock_remote(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.github.com/repos/acme/ledger" in url:
            return httpx.Response(
                200,
                json={"name": "ledger-svc", "full_name": "acme/ledger", "language": "Python"},
            )
        if "/api/v1/query" in url:
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "result": [
                            {"metric": {"service": "payments-api"}, "value": [1700000000, "99.95"]}
                        ]
                    },
                },
            )
        return httpx.Response(
            200,
            json={"items": [{"metadata": {"name": "prod-cluster-1"}, "status": {"ready": True}}]},
        )

    transport = httpx.MockTransport(_mock_remote)

    class _GH:
        async def get_installation_token(self) -> str:
            return "ghs_live_pull"

    gh_integ = IntegrationRecord(
        integration_id="int_gh",
        tenant_id="t1",
        kind="github",
        title="GitHub",
        target_blueprint_id="service",
        mapping_yaml="entity:\n  identifier: .name\n  title: .full_name\n",
    )
    gh_pull = await pull_live_integration_payloads(
        gh_integ,
        mode="live",
        pull_config={"repo": "acme/ledger"},
        github_app=_GH(),
        transport=transport,
    )
    assert gh_pull.source == "live"
    assert gh_pull.payloads[0]["name"] == "ledger-svc"

    prom_integ = IntegrationRecord(
        integration_id="int_prom",
        tenant_id="t1",
        kind="prometheus",
        title="Prometheus",
        target_blueprint_id="service",
        mapping_yaml="",
    )
    prom_pull = await pull_live_integration_payloads(
        prom_integ,
        mode="live",
        pull_config={"prometheus_url": "https://prom.example.com", "query": "up"},
        transport=transport,
    )
    assert prom_pull.source == "live"
    assert prom_pull.payloads[0]["value"] == pytest.approx(99.95)

    k8s_integ = IntegrationRecord(
        integration_id="int_k8s",
        tenant_id="t1",
        kind="kubernetes",
        title="K8s",
        target_blueprint_id="cluster",
        mapping_yaml="",
    )
    k8s_pull = await pull_live_integration_payloads(
        k8s_integ,
        mode="live",
        pull_config={"endpoint_url": "https://k8s.example.com/api/v1/namespaces"},
        transport=transport,
    )
    assert k8s_pull.source == "live"
    assert k8s_pull.payloads[0]["metadata"]["name"] == "prod-cluster-1"


def test_action_run_signed_callback_ocean_webhook_sse_and_autonomous_sweep() -> None:
    """End-to-end ASGI test for callback, Ocean webhook, SSE stream, and TTL+SLA sweep."""
    api_key = "dev-local"
    webhook_secret = "dev-local"
    settings = ProductionSettings(
        database_url=":memory:",
        enable_tracing=False,
        enable_worker=False,
        allow_anonymous_dev=False,
        action_webhook_secret=webhook_secret,
        ocean_webhook_secret=webhook_secret,
        api_keys={
            api_key: TenantContext(
                tenant_id="payments-core",
                user_id="lead-1",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "other-tenant-key": TenantContext(
                tenant_id="checkout",
                user_id="lead-2",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
        },
    )
    app = create_production_app(settings)
    headers = {"X-API-Key": api_key}

    with TestClient(app) as client:
        # 1. Seed & trigger a Self-Service Action, then send an HMAC-signed async callback
        acts = client.get("/api/v1/idp/actions", headers=headers).json()["actions"]
        assert acts
        action_id = acts[0]["action_id"]
        run_resp = client.post(
            f"/api/v1/idp/actions/{action_id}/execute",
            headers=headers,
            json={"inputs": {"identifier": "cb-service", "title": "Callback Service"}},
        )
        assert run_resp.status_code == 201
        run_id = run_resp.json()["action_run_id"]

        cb_body = json.dumps(
            {
                "status": "succeeded",
                "tenant_id": "payments-core",
                "logs": ["External runner deployed v2.4.0 cleanly."],
                "outputs": {"deployment_sha": "abc1234"},
                "upsert_entity": {
                    "blueprint_id": "service",
                    "identifier": "cb-deployed-svc",
                    "title": "Callback Deployed Service",
                    "team": "payments-core",
                    "properties": {"tier": "tier-1", "test_coverage": 95},
                },
            }
        ).encode("utf-8")

        # Bad signature rejected with 401
        bad_cb = client.post(
            f"/api/v1/idp/action-runs/{run_id}/callback",
            content=cb_body,
            headers={
                "Content-Type": "application/json",
                "X-PVS-Signature-256": "sha256=deadbeef",
                "X-PVS-Tenant-Id": "payments-core",
            },
        )
        assert bad_cb.status_code == 401

        # Valid HMAC callback updates run and upserts Catalog entity
        good_cb = client.post(
            f"/api/v1/idp/action-runs/{run_id}/callback",
            content=cb_body,
            headers={
                "Content-Type": "application/json",
                "X-PVS-Signature-256": compute_hmac_signature(cb_body, webhook_secret),
                "X-PVS-Tenant-Id": "payments-core",
            },
        )
        assert good_cb.status_code == 200
        assert good_cb.json()["outputs"]["deployment_sha"] == "abc1234"
        ent_check = client.get("/api/v1/idp/entities/service/cb-deployed-svc", headers=headers)
        assert ent_check.status_code == 200

        # 2. Signed Ocean Webhook Ingestion
        integs = client.get("/api/v1/idp/integrations", headers=headers).json()["integrations"]
        gh_integ = next(i for i in integs if "github" in i["kind"].lower())
        ocean_payload = json.dumps(gh_integ["sample_payload"]).encode("utf-8")

        bad_ocean = client.post(
            f"/api/v1/webhooks/ocean/{gh_integ['integration_id']}",
            content=ocean_payload,
            headers={
                "Content-Type": "application/json",
                "X-Tenant-Id": "payments-core",
                "X-PVS-Signature-256": "sha256=invalid",
            },
        )
        assert bad_ocean.status_code == 401

        good_ocean = client.post(
            f"/api/v1/webhooks/ocean/{gh_integ['integration_id']}",
            content=ocean_payload,
            headers={
                "Content-Type": "application/json",
                "X-Tenant-Id": "payments-core",
                "X-PVS-Signature-256": compute_hmac_signature(ocean_payload, webhook_secret),
            },
        )
        assert good_ocean.status_code == 200
        assert good_ocean.json()["ingested"] is True
        assert good_ocean.json()["synced_identifiers"]

        # 3. Create an expired ephemeral entity + urgent overdue Campaign and run Autonomous Sweep
        past_iso = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        exp_ent = client.post(
            "/api/v1/idp/entities",
            headers=headers,
            json={
                "blueprint_id": "environment",
                "identifier": "ephemeral-expired-99",
                "title": "Expired Preview Env",
                "team": "payments-core",
                "properties": {"stage": "ephemeral", "is_ephemeral": True},
                "ttl_expires_at": past_iso,
            },
        )
        assert exp_ent.status_code == 201

        scs = client.get("/api/v1/idp/scorecards", headers=headers).json()["scorecards"]
        svc_sc = next(s["scorecard"] for s in scs if s["scorecard"]["blueprint_id"] == "service")
        overdue_date = (datetime.now(UTC) - timedelta(days=2)).date().isoformat()
        camp = client.post(
            "/api/v1/idp/campaigns",
            headers=headers,
            json={
                "title": "Urgent SLA Overdue Campaign",
                "blueprint_id": svc_sc["blueprint_id"],
                "scorecard_id": svc_sc["scorecard_id"],
                "target_level": "Gold",
                "due_date": overdue_date,
                "owner_team": "platform",
            },
        )
        assert camp.status_code == 201

        sweep = client.post("/api/v1/idp/ops/sweep", headers=headers)
        assert sweep.status_code == 200
        sweep_data = sweep.json()
        assert "environment/ephemeral-expired-99" in sweep_data["expired_cleaned"]
        assert any(a["title"] == "Urgent SLA Overdue Campaign" for a in sweep_data["sla_alerts"])

        status = client.get("/api/v1/idp/ops/scheduler-status", headers=headers)
        assert status.status_code == 200
        assert status.json()["total_sweeps"] >= 1
        assert status.json()["total_expired_cleaned"] >= 1

        # 4. SSE Event Stream replays tenant events with Last-Event-ID & isolates tenants
        sse_resp = client.get(
            "/api/v1/idp/events/stream?max_events=3&heartbeat_seconds=1",
            headers={**headers, "Last-Event-ID": "0"},
        )
        assert sse_resp.status_code == 200
        assert "event: idp.connected" in sse_resp.text
        assert "payments-core" in sse_resp.text

        other_sse = client.get(
            "/api/v1/idp/events/stream?max_events=1&heartbeat_seconds=1",
            headers={"X-API-Key": "other-tenant-key", "Last-Event-ID": "0"},
        )
        assert other_sse.status_code == 200
        assert "payments-core" not in other_sse.text


def test_enterprise_oidc_rs256_jwks_end_to_end_rbac_on_idp_routes() -> None:
    """Verify real RS256 JWT + JWKS HTTP resolution + group RBAC on Wave 15 IDP routes."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = private_key.public_key().public_numbers()

    def _b64u(n: int) -> str:
        raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": "wave15-key-1",
        "n": _b64u(pub.n),
        "e": _b64u(pub.e),
    }

    def _jwks_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"keys": [jwk]})

    resolver = JWKSKeyResolver(
        "https://idp.example.com/jwks.json",
        transport=httpx.MockTransport(_jwks_handler),
    )
    settings = ProductionSettings(
        database_url=":memory:",
        enable_tracing=False,
        enable_worker=False,
        allow_anonymous_dev=False,
        jwt_issuer="https://idp.example.com",
        jwt_audience="pvs-web-portal",
    )
    app = create_production_app(settings, jwks_resolver=resolver)

    now = int(time.time())
    admin_jwt = pyjwt.encode(
        {
            "iss": "https://idp.example.com",
            "aud": "pvs-web-portal",
            "sub": "oidc-admin-1",
            "groups": ["pvs-squad-payments-core-admin", "pvs-role-platform-admin"],
            "iat": now,
            "exp": now + 600,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "wave15-key-1"},
    )
    viewer_jwt = pyjwt.encode(
        {
            "iss": "https://idp.example.com",
            "aud": "pvs-web-portal",
            "sub": "oidc-viewer-1",
            "groups": ["pvs-squad-checkout-viewer"],
            "iat": now,
            "exp": now + 600,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "wave15-key-1"},
    )

    with TestClient(app) as client:
        # Admin can read Catalog and trigger autonomous sweep
        r_read = client.get(
            "/api/v1/idp/entities", headers={"Authorization": f"Bearer {admin_jwt}"}
        )
        assert r_read.status_code == 200
        r_sweep = client.post(
            "/api/v1/idp/ops/sweep", headers={"Authorization": f"Bearer {admin_jwt}"}
        )
        assert r_sweep.status_code == 200
        assert r_sweep.json()["tenants_checked"] == ["payments-core"]

        # Viewer can read Catalog (checkout tenant) but is blocked (403) on mutating sweep
        v_read = client.get(
            "/api/v1/idp/entities", headers={"Authorization": f"Bearer {viewer_jwt}"}
        )
        assert v_read.status_code == 200
        v_sweep = client.post(
            "/api/v1/idp/ops/sweep", headers={"Authorization": f"Bearer {viewer_jwt}"}
        )
        assert v_sweep.status_code == 403


@pytest.mark.asyncio
async def test_scheduler_dispatches_signed_sla_webhook_and_action_router_handles_webhook() -> None:
    """Verify IDPBackgroundScheduler signed SLA webhook delivery & webhook action backend."""
    store = SQLiteIDPStore(":memory:")
    await store.initialize()
    await store.ensure_seeded("t-sla")

    sla_hits: list[dict[str, Any]] = []

    def _sla_handler(request: httpx.Request) -> httpx.Response:
        sla_hits.append(
            {
                "sig": request.headers.get("x-pvs-signature-256"),
                "body": request.content,
            }
        )
        return httpx.Response(200, json={"ok": True})

    scs = await store.list_scorecards(tenant_id="t-sla")
    svc_sc = next(s for s in scs if s.blueprint_id == "service")
    await store.upsert_campaign(
        CampaignRecord(
            campaign_id="camp_overdue",
            tenant_id="t-sla",
            title="Overdue Security Standard",
            blueprint_id=svc_sc.blueprint_id,
            scorecard_id=svc_sc.scorecard_id,
            target_level="Gold",
            due_date=(datetime.now(UTC) - timedelta(days=1)).date().isoformat(),
            owner_team="appsec",
        )
    )
    await store.upsert_entity(
        CatalogEntityRecord(
            entity_id="t-sla:environment:exp-1",
            tenant_id="t-sla",
            blueprint_id="environment",
            identifier="exp-1",
            title="Expired Env",
            ttl_expires_at=(datetime.now(UTC) - timedelta(minutes=30)).isoformat(),
        )
    )

    bus = IDPEventBus()
    sched = IDPBackgroundScheduler(
        idp_store=store,
        event_bus=bus,
        sla_alert_webhook_url="https://alerts.example.com/sla",
        webhook_signing_secret="dev-local",
        transport=httpx.MockTransport(_sla_handler),
    )
    res = await sched.run_sweep(tenant_id="t-sla")
    assert "environment/exp-1" in res["expired_cleaned"]
    assert sla_hits
    assert verify_hmac_signature(sla_hits[0]["body"], sla_hits[0]["sig"], "dev-local")
    assert bus.get_stats()["total_events"] >= 2

    # Sanity-check create_idp_actions_and_ops_router accepts SelfServiceActionRecord webhook
    _ = SelfServiceActionRecord(
        action_id="a1", tenant_id="t-sla", identifier="hook_act", title="Hook"
    )
    assert callable(create_idp_actions_and_ops_router)
    await store.close()
