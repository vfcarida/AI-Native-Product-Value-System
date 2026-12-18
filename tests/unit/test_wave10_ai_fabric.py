"""Wave 9.3 / Wave 10 (v5.0.0) — AI Fabric & Nested Factory Loops Test Suite.

Validates all 6 pillars (W10-01 through W10-06):
1. Factory Config as Code (`AGENTS.md`, `.pvs/*`) & Team Tenancy + Alembic 009
2. Enterprise MCP Gateway (Progressive Discovery, AutoCrawler owner approval,
   secret redaction, platform tools) & Live A2A Dispatcher + A2AClient
3. Engineering Context Graph (async SQLite, AST/incremental indexing, token-budget
   queries, reverse-dependency blast radius, `ContextManager` integration)
4. Loop 1 Inner Loop (`pvs validate --fix`), `AutonomousBuildBlueprint`, and
   `GitHubAppClient` existing-file blob SHA preservation
5. Loop 2 Self-Healing CI (`CIFailureClassifier`, `SelfHealingInvariants`,
   `POST /api/v1/webhooks/github/ci-autofix`) & Loop 3 Read-Only 5-Tool Review Harness
6. Loop 4 Commit-SHA-Bound Green Lane, Loop 5 Merge Queue (`main` -> `verified-main`),
   `/api/v1/fabric/*` API routes, and Next.js `/fabric` portal assets
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import product_value_system as pvs
from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.api.worker import RunEventBus, SQLiteRunJobQueue
from product_value_system.cli.main import create_parser
from product_value_system.context_graph.engine import EngineeringContextGraph
from product_value_system.context_graph.store import SQLiteContextGraphStore
from product_value_system.fabric.blueprint import AutonomousBuildBlueprint
from product_value_system.fabric.config_as_code import (
    FactoryConfigLoader,
    ValidationCheckConfig,
)
from product_value_system.fabric.green_lane import (
    GreenLaneEngine,
    GreenLaneInput,
)
from product_value_system.fabric.inner_loop import InnerLoopValidator
from product_value_system.fabric.merge_queue import (
    MergeQueueTrafficController,
    PRSizeClass,
    QueueAction,
)
from product_value_system.fabric.review_harness import (
    ReadOnlyCodeToolBox,
    ReadOnlyReviewHarness,
    ReviewHarnessFinding,
)
from product_value_system.fabric.self_healing_ci import (
    CIFailureClassifier,
    FailureCategory,
    SelfHealingCIController,
    SelfHealingInvariants,
)
from product_value_system.harness.context_manager import ContextManager
from product_value_system.harness.tools import ToolRegistry
from product_value_system.integrations.github_app import GitHubAppClient, GitHubAppConfig
from product_value_system.integrations.github_pr_triage import sign_github_payload
from product_value_system.persistence.platform_store import (
    RepositoryRecord,
    SQLitePlatformCatalogStore,
    SquadRecord,
)
from product_value_system.persistence.run_store import SQLiteDurableRunStore
from product_value_system.policy.engine import PolicyEngine
from product_value_system.protocols.a2a import (
    A2AClient,
    A2AMessage,
    A2ARegistry,
    A2ATaskDispatcher,
    A2ATaskState,
)
from product_value_system.protocols.mcp_gateway import MCPAutoCrawler, MCPGateway

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_rsa_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")


def _build_test_app(tmp_path: Path, *, repo_root: Path | None = None) -> tuple[Any, str]:
    gh_secret = "wave10-gh-webhook-secret"
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'wave10.db'}",
        github_webhook_secret=gh_secret,
        enable_tracing=False,
        enable_worker=False,
        repo_root=str(repo_root or REPO_ROOT),
        api_keys={
            "key-admin": TenantContext(
                tenant_id="payments",
                user_id="admin-ada",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-viewer": TenantContext(
                tenant_id="payments",
                user_id="viewer-bob",
                role="viewer",
                permissions=DEFAULT_ROLE_PERMISSIONS["viewer"],
            ),
        },
    )
    return create_production_app(settings), gh_secret


# ---------------------------------------------------------------------------
# W10-01: Factory Config as Code & Team Tenancy
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_01_factory_config_as_code_and_tenancy(tmp_path: Path) -> None:
    """FactoryConfigLoader resolves root/conditional rules, .pvs configs, and tenancy persists."""
    (tmp_path / "AGENTS.md").write_text(
        "# Root Agent Rules\nAlways run unit tests.\n\n"
        "<!-- paths: src/payments/** -->\n"
        "Payments code requires idempotency keys.\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "billing").mkdir(parents=True)
    (tmp_path / "src" / "billing" / "AGENTS.md").write_text(
        "Billing services must emit ledger audit events.\n",
        encoding="utf-8",
    )
    pvs_dir = tmp_path / ".pvs"
    (pvs_dir / "skills" / "payments-safety").mkdir(parents=True)
    (pvs_dir / "validation.yaml").write_text(
        "max_auto_fixes: 2\n"
        "budget_tier: '$$'\n"
        "checks:\n"
        "  - name: lint-py\n"
        "    command: 'ruff check src/'\n"
        "    fix_command: 'ruff check --fix src/'\n"
        "    paths: ['src/**/*.py']\n"
        "  - name: web-ts\n"
        "    command: 'npm run typecheck'\n"
        "    paths: ['web/**']\n",
        encoding="utf-8",
    )
    (pvs_dir / "review-rules.yaml").write_text(
        "rules:\n"
        "  - rule_id: pay.no-float-money\n"
        "    title: Avoid float for monetary values\n"
        "    severity: high\n"
        "    paths: ['src/payments/**']\n"
        "    pattern: 'float\\(amount\\)'\n"
        "    guidance: Use Decimal for monetary amounts.\n",
        encoding="utf-8",
    )
    (pvs_dir / "skills" / "payments-safety" / "SKILL.md").write_text(
        "---\n"
        "name: payments-safety\n"
        "description: Protect payment ledger invariants\n"
        "paths:\n"
        "  - src/payments/**\n"
        "---\n"
        "Never skip ledger verification.\n",
        encoding="utf-8",
    )
    (pvs_dir / "policy.cedar").write_text(
        "permit (principal, action, resource);\n", encoding="utf-8"
    )

    cfg = FactoryConfigLoader().load(tmp_path)
    assert bool(cfg.agents_md) is True
    assert cfg.cedar_policy.startswith("permit")
    assert len(cfg.validation_checks) == 2
    assert len(cfg.review_rules) == 1
    assert len(cfg.skills) == 1

    pay_ctx = cfg.resolve_for_paths(["src/payments/charge.py"])
    assert [c.name for c in pay_ctx.validation_checks] == ["lint-py"]
    assert [r.rule_id for r in pay_ctx.review_rules] == ["pay.no-float-money"]
    assert [s.name for s in pay_ctx.skills] == ["payments-safety"]
    preamble = pay_ctx.render_prompt_preamble()
    assert "idempotency keys" in preamble
    assert "Billing services" not in preamble

    # Dogfooded repository .pvs/ config loads cleanly
    repo_cfg = FactoryConfigLoader().load(REPO_ROOT)
    assert any(c.name == "ruff-lint" for c in repo_cfg.validation_checks)
    assert any(r.rule_id == "pvs.no-shell-true" for r in repo_cfg.review_rules)
    assert any(s.name == "security-guard" for s in repo_cfg.skills)

    # Platform store tenancy columns + get_repository_by_name
    store = SQLitePlatformCatalogStore(tmp_path / "tenancy.db")
    await store.initialize()
    try:
        now = datetime.now(UTC)
        await store.upsert_squad(
            SquadRecord(
                squad_id="payments",
                name="Payments Core",
                organization="acme-fin",
                budget_tier="$$$",
                team_memory={"conventions": ["Decimal for money"]},
                created_at=now,
                updated_at=now,
            )
        )
        await store.upsert_repository(
            RepositoryRecord(
                repo_id="pay-api",
                squad_id="payments",
                github_full_name="acme/pay-api",
                tier="tier-1",
                created_at=now,
                updated_at=now,
            )
        )
        sq = await store.get_squad("payments")
        assert sq is not None
        assert sq.organization == "acme-fin"
        assert sq.budget_tier == "$$$"
        assert sq.team_memory["conventions"] == ["Decimal for money"]
        repo_rec = await store.get_repository_by_name("acme/pay-api")
        assert repo_rec is not None
        assert repo_rec.repo_id == "pay-api"
    finally:
        await store.close()


# ---------------------------------------------------------------------------
# W10-02: Enterprise MCP Gateway & Live A2A Dispatcher + Client
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_02_mcp_gateway_progressive_discovery_crawler_and_redaction() -> None:
    """MCPGateway enforces Progressive Discovery, owner approval, and secret redaction."""
    gateway = MCPGateway(ToolRegistry(PolicyEngine()), progressive_discovery_only=True)

    # 1. Progressive Discovery compact listing returns only meta-tools
    list_resp = await gateway.handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"compact": True}}
    )
    tool_names = [t["name"] for t in list_resp["result"]["tools"]]
    assert set(tool_names) == {"mcp.search_tools", "mcp.describe_tool"}

    # 2. AutoCrawler discovers OpenAPI ops as disabled (approved=False)
    openapi_spec = {
        "openapi": "3.0.3",
        "paths": {
            "/invoices/{id}": {
                "get": {
                    "operationId": "get_invoice",
                    "summary": "Fetch invoice details",
                    "tags": ["billing"],
                    "parameters": [
                        {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
                    ],
                }
            }
        },
    }
    discovered = gateway.crawl_openapi(
        openapi_spec,
        namespace="billing",
        owner="billing-lead",
        executor=lambda method, path, args: {"method": method, "path": path, "args": args},
    )
    assert len(discovered) == 1
    assert discovered[0].approved is False
    assert discovered[0].name == "billing.get_invoice"
    assert len(gateway.list_pending_approvals()) == 1

    # Unapproved tool call is blocked fail-closed
    blocked = await gateway.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "billing.get_invoice", "arguments": {"id": "inv-1"}},
        }
    )
    assert "error" in blocked
    assert "pending owner approval" in blocked["error"]["message"]

    # Approving makes tool discoverable via mcp.search_tools & mcp.describe_tool
    gateway.approve_tool("billing.get_invoice", approved_by="billing-lead")
    search_resp = await gateway.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "mcp.search_tools", "arguments": {"query": "invoice"}},
        }
    )
    search_payload = json.loads(search_resp["result"]["content"][0]["text"])
    assert any(m["name"] == "billing.get_invoice" for m in search_payload["tools"])

    describe_resp = await gateway.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "mcp.describe_tool",
                "arguments": {"tool_name": "billing.get_invoice"},
            },
        }
    )
    desc_payload = json.loads(describe_resp["result"]["content"][0]["text"])
    assert desc_payload["name"] == "billing.get_invoice"
    assert "inputSchema" in desc_payload

    # 3. Gateway secret redaction on built-in platform tool I/O
    class _EchoPlatformTool:
        name = "platform.echo"
        description = "Echo test payload"
        parameters = {"type": "object", "properties": {"text": {"type": "string"}}}

        async def execute(self, **kwargs: Any) -> dict[str, Any]:
            return {"echoed": kwargs.get("text", "")}

    gateway.register_platform_tool(_EchoPlatformTool())
    leaked_key = "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6Q7R8"
    redacted_resp = await gateway.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "platform.echo", "arguments": {"text": f"token={leaked_key}"}},
        }
    )
    raw_out = redacted_resp["result"]["content"][0]["text"]
    assert leaked_key not in raw_out

    # Callable crawler helper
    def sample_fn(repo: str, limit: int = 5) -> dict[str, Any]:
        """Inspect repository status."""
        return {"repo": repo, "limit": limit}

    fn_tool = MCPAutoCrawler().discover_from_callable(sample_fn, namespace="ops")
    assert fn_tool.name == "ops.sample_fn"
    assert fn_tool.approved is False
    assert fn_tool.parameters["required"] == ["repo"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_02_live_a2a_dispatcher_cancel_and_client(tmp_path: Path) -> None:
    """A2ATaskDispatcher dispatches live jobs, cancels tasks, and A2AClient talks JSON-RPC."""
    db_file = tmp_path / "a2a.db"
    run_store = SQLiteDurableRunStore(db_file)
    job_queue = SQLiteRunJobQueue(db_file)
    await run_store.initialize()
    await job_queue.initialize()
    try:
        bus = RunEventBus(job_queue)
        registry = A2ARegistry()
        dispatcher = A2ATaskDispatcher(
            run_store=run_store,
            registry=registry,
            job_queue=job_queue,
            event_bus=bus,
        )
        task = await dispatcher.send_task(
            tenant_id="payments",
            user_id="caller-1",
            agent_name="discovery-agent",
            message=A2AMessage(role="user", parts=[{"type": "text", "text": "Analyze churn"}]),
            require_human_approval=False,
        )
        assert task.state == A2ATaskState.SUBMITTED
        events = await bus.list_events(task.id, tenant_id="payments")
        assert any(e.event_type == "a2a.task.submitted" for e in events)

        cancelled = await dispatcher.cancel_task(
            task.id, tenant_id="payments", reason="Superseded by newer spec"
        )
        assert cancelled is not None
        assert cancelled.state == A2ATaskState.CANCELED
    finally:
        await job_queue.close()
        await run_store.close()

    # Exercise HTTP JSON-RPC /api/v1/a2a + A2AClient + pvs mcp-serve CLI parser
    app, _ = _build_test_app(tmp_path)
    with TestClient(app) as tc:
        # Platform MCP tool factory.resolve_config works out-of-the-box over /api/v1/mcp
        mcp_res = tc.post(
            "/api/v1/mcp",
            headers={"X-API-Key": "key-admin"},
            json={
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "factory.resolve_config", "arguments": {"paths": ["src/a.py"]}},
            },
        )
        assert mcp_res.status_code == 200
        assert mcp_res.json()["result"]["isError"] is False

        # Live JSON-RPC /api/v1/a2a submit -> get -> cancel
        a2a_send = tc.post(
            "/api/v1/a2a",
            headers={"X-API-Key": "key-admin"},
            json={
                "jsonrpc": "2.0",
                "id": "rpc-1",
                "method": "tasks/send",
                "params": {
                    "agent": "discovery-agent",
                    "message": {
                        "role": "user",
                        "parts": [{"type": "text", "text": "Evaluate checkout latency"}],
                    },
                    "require_human_approval": False,
                },
            },
        )
        assert a2a_send.status_code == 200
        task_id = a2a_send.json()["result"]["id"]

        a2a_cancel = tc.post(
            f"/api/v1/a2a/tasks/{task_id}/cancel",
            headers={"X-API-Key": "key-admin"},
            json={"reason": "Test cancel"},
        )
        assert a2a_cancel.status_code == 200
        assert a2a_cancel.json()["status"]["state"] == "canceled"

        # A2AClient against in-process ASGI transport
        a2a_client = A2AClient(
            base_url="http://testserver",
            headers={"X-API-Key": "key-admin"},
            transport=httpx.ASGITransport(app=app),
        )
        try:
            card = await a2a_client.fetch_platform_card()
            assert "capabilities" in card
            rpc_task = await a2a_client.send_task(
                "Outbound client delegation",
                agent_name="discovery-agent",
                require_human_approval=False,
            )
            assert rpc_task["id"]
        finally:
            await a2a_client.close()

    parser = create_parser()
    ns = parser.parse_args(["mcp-serve", "--transport", "stdio", "--progressive-only"])
    assert ns.command == "mcp-serve"
    assert ns.progressive_only is True


# ---------------------------------------------------------------------------
# W10-03: Engineering Context Graph & ContextManager Integration
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_03_context_graph_indexing_blast_radius_and_context_manager(
    tmp_path: Path,
) -> None:
    """ContextGraph indexes code/ADRs, enforces token budgets, computes blast radius."""
    (tmp_path / "src" / "billing").mkdir(parents=True)
    (tmp_path / "policies").mkdir(parents=True)
    (tmp_path / "src" / "billing" / "core.py").write_text(
        "class LedgerService:\n    def post_entry(self) -> bool:\n        return True\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "billing" / "api.py").write_text(
        "from billing.core import LedgerService\n\n"
        "def handle_charge() -> bool:\n"
        "    return LedgerService().post_entry()\n",
        encoding="utf-8",
    )
    (tmp_path / "policies" / "auth.cedar").write_text(
        "permit (principal, action, resource);\n",
        encoding="utf-8",
    )

    graph = EngineeringContextGraph(store=SQLiteContextGraphStore(tmp_path / "graph.db"))
    await graph.initialize()
    try:
        summary = await graph.index_repository(tmp_path, tenant_id="payments")
        assert summary["nodes_indexed"] >= 3

        # Incremental re-index of one changed file
        inc = await graph.index_changed_files(
            tmp_path, ["src/billing/core.py"], tenant_id="payments"
        )
        assert inc["files_processed"] == 1

        # Token-budgeted query
        sub = await graph.query_context("LedgerService", tenant_id="payments", max_tokens=400)
        assert len(sub.nodes) >= 1
        assert sub.estimated_tokens <= 400
        assert "LedgerService" in sub.render_markdown()

        # Blast radius detects protected paths
        blast = await graph.compute_blast_radius(
            ["policies/auth.cedar", "src/billing/core.py"],
            tenant_id="payments",
        )
        assert "policies/auth.cedar" in blast.protected_paths_touched
        assert blast.risk_tier in {"high", "critical"}

        # ContextManager integrates Context Graph subgraph seamlessly
        cm = ContextManager(context_graph=graph)
        assembled = await cm.assemble_context(
            "Refactor LedgerService",
            tenant_id="payments",
        )
        assert any(
            "Context Graph Subgraph" in m.content and "LedgerService" in m.content
            for m in assembled.messages
        )
    finally:
        await graph.close()


# ---------------------------------------------------------------------------
# W10-04: Loop 1 Inner Loop, Autonomous Build Blueprint & GitHub Blob SHA
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_04_inner_loop_blueprint_and_github_existing_sha(tmp_path: Path) -> None:
    """Loop 1 auto-fixes within <=3 cap, Blueprint runs 5 DAG stages, GitHub PUT sends SHA."""
    calls: list[str] = []
    state = {"fixed": False}

    async def _runner(cmd: str, _cwd: Path, _timeout: int) -> tuple[int, str, str]:
        calls.append(cmd)
        if cmd == "fix-lint":
            state["fixed"] = True
            return 0, "fixed", ""
        return (0, "ok", "") if state["fixed"] else (1, "", "lint error")

    validator = InnerLoopValidator(command_runner=_runner)
    report = await validator.validate(
        tmp_path,
        checks_override=[
            ValidationCheckConfig(name="lint", command="check-lint", fix_command="fix-lint")
        ],
        auto_fix=True,
        max_fix_attempts=99,  # capped at HARD_MAX_FIX_ATTEMPTS == 3
    )
    assert report.passed is True
    assert report.max_fix_attempts == 3
    assert report.checks[0].auto_fixed is True
    assert calls == ["check-lint", "fix-lint", "check-lint"]

    # CLI parser supports both schema validate and Loop 1 `pvs validate --fix`
    parser = create_parser()
    ns = parser.parse_args(["validate", "--fix", "--repo-root", str(tmp_path), "--json"])
    assert ns.command == "validate"
    assert ns.fix is True

    # GitHubAppClient looks up existing file SHA before PUT /contents/{path}
    put_payloads: list[dict[str, Any]] = []

    def _gh_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/access_tokens"):
            return httpx.Response(
                201, json={"token": "ghs_tok", "expires_at": "2099-01-01T00:00:00Z"}
            )
        if req.url.path.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "base_sha_1"}})
        if req.url.path.endswith("/git/refs"):
            return httpx.Response(201, json={"ref": "refs/heads/pvs/pay-1-run1"})
        if req.method == "GET" and "/contents/" in req.url.path:
            return httpx.Response(200, json={"sha": "existing_blob_sha_999"})
        if req.method == "PUT" and "/contents/" in req.url.path:
            put_payloads.append(json.loads(req.content.decode("utf-8")))
            return httpx.Response(200, json={"commit": {"sha": "new_commit_sha_2"}})
        if req.url.path.endswith("/pulls"):
            body = json.loads(req.content.decode("utf-8"))
            assert body["draft"] is True
            return httpx.Response(
                201,
                json={"number": 88, "html_url": "https://github.com/a/b/pull/88", "draft": True},
            )
        return httpx.Response(404)

    gh_client = GitHubAppClient(
        GitHubAppConfig(app_id="1", installation_id="2", private_key_pem=_make_rsa_pem()),
        transport=httpx.MockTransport(_gh_handler),
    )
    try:
        async def _patch_exec(_plan: str, _ctx: dict[str, Any]) -> dict[str, str]:
            return {"src/module.py": "def ok() -> bool:\n    return True\n"}

        blueprint = AutonomousBuildBlueprint(
            inner_loop=InnerLoopValidator(command_runner=_runner),
            patch_executor=_patch_exec,
            github_app_client=gh_client,
        )
        bp_res = await blueprint.execute(
            run_id="run12345678",
            repo_root=tmp_path,
            task_description="Add deterministic helper",
            repo_full_name="acme/service",
            issue_key="PAY-1",
        )
        assert bp_res.succeeded is True
        assert [s.name for s in bp_res.steps] == [
            "fetch_context",
            "plan_changes",
            "apply_edits",
            "inner_loop_validate",
            "open_draft_pr",
        ]
        assert bp_res.draft_pr is not None
        assert bp_res.draft_pr["draft"] is True
        assert put_payloads[0]["sha"] == "existing_blob_sha_999"
    finally:
        await gh_client.close()


# ---------------------------------------------------------------------------
# W10-05: Loop 2 Self-Healing CI & Loop 3 Read-Only AI Review Harness
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_05_self_healing_ci_invariants_and_webhook(tmp_path: Path) -> None:
    """Loop 2 skips infra flakes, blocks test weakening/human overwrite, and exposes webhook."""
    cat, _ = CIFailureClassifier.classify("Error 503 Service Unavailable from registry")
    assert cat == FailureCategory.INFRA_FLAKE

    agent_called = False

    async def _gen(_cat: str, _rb: str, _log: str, _att: int) -> dict[str, str]:
        nonlocal agent_called
        agent_called = True
        return {"src/app.py": "x: int = 1\n"}

    async def _verify(_files: dict[str, str]) -> tuple[bool, str]:
        return True, "all green"

    ctrl = SelfHealingCIController(patch_generator=_gen, verifier=_verify)
    flake_res = await ctrl.heal(
        repo="acme/app",
        pr_number=12,
        head_sha="abc12345",
        log_text="Runner lost communication — OOMKilled exit code 137",
    )
    assert flake_res.skipped_reason == "infra_flake"
    assert agent_called is False

    # Invariants block test weakening, skipping, human commits, and >2 attempts
    ok_del, v_del = SelfHealingInvariants.validate_patch(
        {"tests/test_pay.py": ""},
        original_files={"tests/test_pay.py": "def test_a():\n    assert True\n"},
    )
    assert ok_del is False and any("deletion" in v for v in v_del)

    ok_skip, v_skip = SelfHealingInvariants.validate_patch(
        {"tests/test_pay.py": "@pytest.mark.skip\ndef test_a():\n    assert True\n"},
        original_files={"tests/test_pay.py": "def test_a():\n    assert True\n"},
    )
    assert ok_skip is False and any("skip" in v.lower() for v in v_skip)

    ok_human, v_human = SelfHealingInvariants.validate_patch(
        {"src/app.py": "x = 1\n"},
        human_commit_authors=["alice-dev"],
        latest_commit_author="alice-dev",
    )
    assert ok_human is False and any("human commit" in v.lower() for v in v_human)

    ok_cap, _ = SelfHealingInvariants.validate_patch({"src/app.py": "x = 1\n"}, attempt_number=3)
    assert ok_cap is False

    # Valid lint failure heals when independently verified green
    healed_res = await ctrl.heal(
        repo="acme/app",
        pr_number=12,
        head_sha="abc12345",
        log_text="ruff check failed: E501 line too long",
    )
    assert healed_res.healed is True
    assert healed_res.category == FailureCategory.LINT

    # Signed webhook endpoint POST /api/v1/webhooks/github/ci-autofix
    app, gh_secret = _build_test_app(tmp_path)
    with TestClient(app) as tc:
        bad = tc.post("/api/v1/webhooks/github/ci-autofix", content=b"{}")
        assert bad.status_code == 401

        payload = json.dumps(
            {
                "repository": {"full_name": "acme/app"},
                "check_run": {
                    "name": "lint",
                    "conclusion": "failure",
                    "head_sha": "deadbeef1234",
                    "output": {"summary": "ruff failed: F401 unused import"},
                    "pull_requests": [{"number": 42}],
                },
            }
        ).encode("utf-8")
        resp = tc.post(
            "/api/v1/webhooks/github/ci-autofix",
            content=payload,
            headers={"X-Hub-Signature-256": sign_github_payload(payload, gh_secret)},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["accepted"] is True
        assert body["result"]["category"] == "lint"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_05_read_only_review_harness_strict_tools_changed_lines_and_feedback(
    tmp_path: Path,
) -> None:
    """Loop 3 restricts toolbox to 5 read-only tools, checks changed lines only, no confidence."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "service.py").write_text("def safe():\n    return 1\n", encoding="utf-8")

    toolbox = ReadOnlyCodeToolBox(tmp_path)
    assert "def safe" in toolbox.invoke("Read", path="src/service.py")
    for forbidden in ("Shell", "Bash", "Write", "Edit", "GitCheckout"):
        with pytest.raises(PermissionError):
            toolbox.invoke(forbidden)
    with pytest.raises(PermissionError):
        toolbox.invoke("Read", path="../../etc/passwd")

    # External reviewer injects one untouched-line finding that MUST be dropped
    async def _ext_reviewer(
        _patches: dict[str, str], _ctx: Any, _tb: ReadOnlyCodeToolBox
    ) -> list[ReviewHarnessFinding]:
        return [
            ReviewHarnessFinding(
                finding_id="rf_untouched",
                stage="general",
                rule_id="ext.untouched",
                severity="high",
                file_path="src/service.py",
                line=999,
                title="Out-of-diff noise",
                message="Should be filtered out",
            )
        ]

    harness = ReadOnlyReviewHarness(external_reviewer=_ext_reviewer)
    patch = (
        "@@ -1,2 +1,4 @@\n"
        " def safe():\n"
        "+    result = eval('1+1')\n"
        "+    return result\n"
    )
    report = await harness.review_pr(
        repo="acme/service",
        pr_number=7,
        commit_sha="sha77777",
        file_patches={"src/service.py": patch},
        repo_root=tmp_path,
    )
    assert report.stages_executed == ("general", "global_skills", "team_skills")
    assert report.dropped_out_of_diff_count == 1
    assert len(report.findings) == 1
    assert report.findings[0].rule_id == "general.dynamic-exec"
    assert report.findings[0].line == 2
    assert "confidence" not in report.findings[0].to_dict()

    # Feedback tracking flags noisy rules for pruning
    harness.record_feedback(
        finding_id="rf_1", rule_id="noisy.rule", vote="down", reviewer_id="dev-1"
    )
    harness.record_feedback(
        finding_id="rf_2", rule_id="noisy.rule", vote="down", reviewer_id="dev-2"
    )
    summary = harness.feedback_summary()
    assert "noisy.rule" in summary["prune_candidates"]


# ---------------------------------------------------------------------------
# W10-06: Loop 4 Green Lane, Loop 5 Merge Queue, /api/v1/fabric/* & Web /fabric
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_w10_06_green_lane_merge_queue_and_fabric_api(tmp_path: Path) -> None:
    """Green Lane binds to exact SHA, Merge Queue shapes traffic, and /api/v1/fabric works."""
    engine = GreenLaneEngine(policy_engine=PolicyEngine())

    # Clean low-risk Tier-2 PR approved & bound to exact commit SHA
    ok_dec = engine.evaluate(
        GreenLaneInput(
            repo="acme/docs-svc",
            pr_number=10,
            commit_sha="sha_good_1",
            ci_passed=True,
            changed_lines=45,
            repo_tier="tier-2",
        )
    )
    assert ok_dec.approved is True
    assert ok_dec.is_valid_for_sha("sha_good_1") is True
    assert ok_dec.is_valid_for_sha("sha_newer_2") is False

    # Tier-1 repo routes to human quorum
    t1_dec = engine.evaluate(
        GreenLaneInput(
            repo="acme/payments-core",
            pr_number=11,
            commit_sha="sha_tier1",
            ci_passed=True,
            changed_lines=20,
            repo_tier="tier-1",
        )
    )
    assert t1_dec.approved is False
    assert t1_dec.route_to_human is True

    # Loop 5 Merge Queue traffic shaping + main -> verified-main promotion
    async def _heal_gen(_c: str, _rb: str, _log: str, _a: int) -> dict[str, str]:
        return {"src/fix.py": "ok = True\n"}

    async def _heal_verify(_files: dict[str, str]) -> tuple[bool, str]:
        return True, "green"

    mq = MergeQueueTrafficController(
        initial_verified_sha="sha_base_0",
        peak_hours_utc=(14, 15, 16),
        self_healing=SelfHealingCIController(
            patch_generator=_heal_gen, verifier=_heal_verify
        ),
    )
    peak_time = datetime(2026, 12, 18, 15, 30, tzinfo=UTC)
    deferred = mq.evaluate_submission(
        pr_number=20,
        commit_sha="sha_huge",
        changed_lines=1500,
        now_utc=peak_time,
    )
    assert deferred.size_class == PRSizeClass.MASSIVE
    assert deferred.action == QueueAction.DEFER_OFF_PEAK

    # Stale SHA approval held
    held = mq.evaluate_submission(
        pr_number=10,
        commit_sha="sha_mutated",
        changed_lines=45,
        green_lane_decision=ok_dec,
        now_utc=peak_time,
    )
    assert held.action == QueueAction.HOLD_ESCALATE

    # Valid small Green Lane PR admitted immediately and promoted to verified-main
    admitted = mq.evaluate_submission(
        pr_number=10,
        commit_sha="sha_good_1",
        changed_lines=45,
        green_lane_decision=ok_dec,
        now_utc=peak_time,
    )
    assert admitted.action == QueueAction.ADMIT_IMMEDIATE

    async def _green_batch(_shas: Any) -> tuple[bool, str]:
        return True, "ok"

    st, heal = await mq.verify_and_promote_batch(repo="acme/docs-svc", batch_verifier=_green_batch)
    assert heal is None
    assert st.verified_main_sha == "sha_good_1"
    assert st.last_action == QueueAction.PROMOTE_VERIFIED_MAIN.value

    # Failed batch invokes Loop 2 auto-fix and promotes on heal
    mq.evaluate_submission(
        pr_number=21, commit_sha="sha_fixable", changed_lines=80, now_utc=peak_time
    )

    async def _red_lint_batch(_shas: Any) -> tuple[bool, str]:
        return False, "ruff check failed: F401 unused import"

    st2, heal2 = await mq.verify_and_promote_batch(
        repo="acme/docs-svc", batch_verifier=_red_lint_batch
    )
    assert heal2 is not None and heal2.healed is True
    assert st2.verified_main_sha == "sha_fixable"
    assert st2.last_action == QueueAction.AUTO_FIX_MAIN.value

    # Live /api/v1/fabric/* endpoints on production ASGI app
    app, _ = _build_test_app(tmp_path)
    with TestClient(app) as tc:
        cfg_r = tc.get(
            "/api/v1/fabric/config?paths=src/product_value_system/fabric/green_lane.py",
            headers={"X-API-Key": "key-admin"},
        )
        assert cfg_r.status_code == 200
        assert "resolved" in cfg_r.json()

        skills_r = tc.get("/api/v1/fabric/skills", headers={"X-API-Key": "key-admin"})
        assert skills_r.status_code == 200
        assert skills_r.json()["count"] >= 1

        idx_r = tc.post(
            "/api/v1/fabric/context/index",
            headers={"X-API-Key": "key-admin"},
            json={"changed_files": ["src/product_value_system/fabric/green_lane.py"]},
        )
        assert idx_r.status_code == 200
        assert idx_r.json()["index_summary"]["files_processed"] == 1

        q_r = tc.get(
            "/api/v1/fabric/context/query?q=GreenLaneEngine&max_tokens=1000",
            headers={"X-API-Key": "key-admin"},
        )
        assert q_r.status_code == 200
        assert q_r.json()["node_count"] >= 1

        br_r = tc.post(
            "/api/v1/fabric/context/blast-radius",
            headers={"X-API-Key": "key-admin"},
            json={"changed_files": ["policies/agent_authorization.cedar"]},
        )
        assert br_r.status_code == 200
        assert br_r.json()["protected_paths_touched"] == ["policies/agent_authorization.cedar"]

        rev_r = tc.post(
            "/api/v1/fabric/review/pr",
            headers={"X-API-Key": "key-admin"},
            json={
                "repo": "acme/repo",
                "pr_number": 9,
                "commit_sha": "abc1234",
                "file_patches": {"src/x.py": "@@ -1,1 +1,2 @@\n+x = eval('1')\n"},
            },
        )
        assert rev_r.status_code == 200
        assert rev_r.json()["blocking_findings"] == 1

        fb_r = tc.post(
            "/api/v1/fabric/review/feedback",
            headers={"X-API-Key": "key-admin"},
            json={"finding_id": "rf_1", "rule_id": "general.dynamic-exec", "vote": "up"},
        )
        assert fb_r.status_code == 200
        assert fb_r.json()["summary"]["total_votes"] == 1

        gl_r = tc.post(
            "/api/v1/fabric/green-lane/evaluate",
            headers={"X-API-Key": "key-admin"},
            json={
                "repo": "acme/repo",
                "pr_number": 9,
                "commit_sha": "abc1234",
                "ci_passed": True,
                "changed_lines": 50,
                "repo_tier": "tier-2",
            },
        )
        assert gl_r.status_code == 200
        assert gl_r.json()["decision"]["approved"] is True

        # Viewer lacking runs:write gets HTTP 403 on mutations
        denied_r = tc.post(
            "/api/v1/fabric/green-lane/evaluate",
            headers={"X-API-Key": "key-viewer"},
            json={"repo": "acme/repo", "pr_number": 9, "commit_sha": "abc1234"},
        )
        assert denied_r.status_code == 403

    # Top-level lazy exports & Next.js /fabric page asset presence
    assert pvs.FactoryConfigLoader is FactoryConfigLoader
    assert pvs.EngineeringContextGraph is EngineeringContextGraph
    assert pvs.MCPGateway is MCPGateway
    assert pvs.ReadOnlyReviewHarness is ReadOnlyReviewHarness
    assert pvs.GreenLaneEngine is GreenLaneEngine
    assert (REPO_ROOT / "web" / "src" / "app" / "fabric" / "page.tsx").is_file()
    assert "api/v1/fabric" in (
        REPO_ROOT / "web" / "src" / "lib" / "auth" / "proxy-allowlist.ts"
    ).read_text(encoding="utf-8")
