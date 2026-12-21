"""Wave 16 (v5.7.0) unit, ASGI API & CLI tests:
- Repository Agent Readiness Grader (7 pillars, L1-L4, evidence, gaps & remediation actions)
- Zero-FDE Factory Initializer (`pvs init --factory`, Open Factory Spec `factory.yaml`,
  ReactFlow Blueprint DAG synthesis & 5 AI Playbooks)
- Context X-Ray Manifest & Transparent Real-USD Cost-per-PR Metering
- Control Plane `/api/v1/fabric/{blueprint,init,readiness/scan,xray}` routes + IDP
  `agent-readiness` Scorecard & Delivery Board remediation sync
- CLI `pvs readiness` & `pvs init --factory --dry-run --json`
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.cli.main import main as cli_main
from product_value_system.fabric.context_xray import (
    ContextXRayBuilder,
    compute_cost_per_pr,
)
from product_value_system.fabric.initializer import (
    AI_PLAYBOOKS_CATALOG,
    FactoryInitializer,
    build_factory_yaml_dict,
    detect_repo_profile,
    factory_yaml_to_blueprint_graph,
    load_or_synthesize_factory_blueprint,
)
from product_value_system.fabric.readiness import RepositoryReadinessGrader
from product_value_system.persistence.run_store import DurableRunRecord

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_app_and_headers() -> tuple[Any, dict[str, str]]:
    api_key = "w16-test-key"
    settings = ProductionSettings(
        database_url=":memory:",
        enable_tracing=False,
        enable_worker=False,
        allow_anonymous_dev=False,
        api_keys={
            api_key: TenantContext(
                tenant_id="tenant-w16",
                user_id="w16-admin",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            )
        },
    )
    app = create_production_app(settings)
    return app, {"X-API-Key": api_key}


def test_readiness_grader_scores_empty_repo_l1_and_real_repo_l4(tmp_path: Path) -> None:
    """Empty repo grades as L1_UNSTRUCTURED with remediations; PVS repo grades L4_AUTONOMOUS."""
    grader = RepositoryReadinessGrader()

    empty_report = grader.grade(tmp_path)
    assert empty_report.maturity_level == "L1_UNSTRUCTURED"
    assert empty_report.overall_score < 40
    assert len(empty_report.pillars) == 7
    assert len(empty_report.remediation_actions) >= 5
    pillar_ids = {p.pillar_id for p in empty_report.pillars}
    assert pillar_ids == {
        "style_linting",
        "testing_infrastructure",
        "docs_and_context",
        "dev_environment",
        "ci_cd_pipelines",
        "code_health_modularity",
        "security_and_secrets",
    }

    pvs_report = grader.grade(REPO_ROOT)
    assert pvs_report.maturity_level == "L4_AUTONOMOUS"
    assert pvs_report.overall_score >= 85
    assert len(pvs_report.pillars) == 7
    assert all(p.score >= 80 for p in pvs_report.pillars)


def test_factory_initializer_dry_run_write_skip_and_blueprint_graph(tmp_path: Path) -> None:
    """Zero-FDE FactoryInitializer detects stack, previews, writes once, and synthesizes DAG."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")

    profile = detect_repo_profile(tmp_path)
    assert "python" in profile.stacks
    assert "docker" in profile.stacks
    assert "ruff" in profile.lint_command

    init = FactoryInitializer()
    dry = init.run(tmp_path, dry_run=True, force=False)
    assert dry.dry_run is True
    assert set(dry.files_planned) == {
        "factory.yaml",
        "AGENTS.md",
        ".pvs/validation.yaml",
        ".pvs/review-rules.yaml",
    }
    assert dry.files_written == ()
    assert not (tmp_path / "factory.yaml").exists()

    written = init.run(tmp_path, dry_run=False, force=False)
    assert len(written.files_written) == 4
    assert (tmp_path / "factory.yaml").exists()
    assert (tmp_path / "AGENTS.md").exists()
    assert (tmp_path / ".pvs" / "validation.yaml").exists()
    assert (tmp_path / ".pvs" / "review-rules.yaml").exists()

    # Second run without force preserves existing files cleanly
    second = init.run(tmp_path, dry_run=False, force=False)
    assert second.files_written == ()
    assert len(second.files_skipped) == 4

    # Blueprint graph conversion & playbooks catalog
    spec = build_factory_yaml_dict(profile)
    graph = factory_yaml_to_blueprint_graph(spec)
    assert len(graph["nodes"]) == 5
    assert len(graph["edges"]) == 4
    assert len(AI_PLAYBOOKS_CATALOG) == 5

    bp_payload = load_or_synthesize_factory_blueprint(tmp_path)
    assert bp_payload["source"] == "factory.yaml"
    assert "apiVersion: pvs.io/v1alpha1" in bp_payload["factory_yaml"]


@pytest.mark.asyncio
async def test_context_xray_builder_and_real_usd_cost_per_pr() -> None:
    """ContextXRayBuilder exposes AGENTS.md tokens, subdirectory rules, skills & real USD cost."""
    builder = ContextXRayBuilder()
    now = datetime.now(UTC)
    sample_run = DurableRunRecord(
        run_id="run_w16_xray_01",
        tenant_id="tenant-w16",
        problem_id="prob_w16_01",
        problem_payload={"target_paths": ["src/product_value_system/api/routes/fabric.py"]},
        status="completed",
        current_stage="build",
        created_by="w16-admin",
        created_at=now,
        updated_at=now,
        stages={
            "intake": {
                "cost_usd": 0.012,
                "input_tokens": 1200,
                "output_tokens": 450,
                "retries": 1,
                "duration_seconds": 8.0,
            },
            "build": {
                "cost_usd": 0.025,
                "input_tokens": 2800,
                "output_tokens": 1100,
                "retries": 0,
                "duration_seconds": 22.0,
            },
        },
        total_cost_usd=0.037,
    )
    cost = compute_cost_per_pr(sample_run)
    assert cost.transparency_mode == "real_usd_no_multipliers"
    assert cost.inference_usd == pytest.approx(0.037, rel=1e-4)
    assert cost.compute_sandbox_usd > 0.0
    assert cost.retry_overhead_usd > 0.0
    assert cost.input_tokens == 4000
    assert cost.output_tokens == 1550
    assert len(cost.stage_breakdown) == 2

    class _DummyMCP:
        def list_tool_names(self) -> list[str]:
            return ["pvs.context.query", "pvs.readiness.scan"]

    report = await builder.build(
        repo_root=REPO_ROOT,
        tenant_id="tenant-w16",
        paths=["src/product_value_system/api/routes/fabric.py", "web/src/app/fabric/page.tsx"],
        query="readiness",
        mcp_server=_DummyMCP(),
        run_record=sample_run,
    )
    assert report.has_agents_md is True
    assert report.agents_md_tokens > 50
    assert len(report.subdirectory_rules) >= 2
    assert report.mcp_tools_available == ("pvs.context.query", "pvs.readiness.scan")
    assert report.total_context_tokens >= report.agents_md_tokens
    assert 0.0 < report.budget_utilization_pct < 100.0
    assert report.cost_per_pr.total_usd > 0.0


def test_wave16_fabric_api_routes_scorecard_and_board_sync() -> None:
    """All 4 Wave 16 endpoints work end-to-end and integrate with IDP Scorecard & Board."""
    app, headers = _make_app_and_headers()

    with TestClient(app) as client:
        # 1. GET /api/v1/fabric/blueprint
        bp_resp = client.get("/api/v1/fabric/blueprint", headers=headers)
        assert bp_resp.status_code == 200
        bp = bp_resp.json()
        assert bp["source"] == "factory.yaml"
        assert bp["spec"]["kind"] == "SoftwareFactory"
        assert len(bp["blueprint_graph"]["nodes"]) == 5
        assert len(bp["playbooks"]) == 5

        # 2. POST /api/v1/fabric/init (dry_run=True safe preview)
        init_resp = client.post(
            "/api/v1/fabric/init",
            headers=headers,
            json={"dry_run": True, "force": False},
        )
        assert init_resp.status_code == 200
        init_data = init_resp.json()
        assert init_data["dry_run"] is True
        assert "python" in init_data["profile"]["stacks"]
        assert "factory.yaml" in init_data["files_skipped"]

        # 3. POST /api/v1/fabric/readiness/scan + Catalog & IDP Scorecard verification
        scan_resp = client.post(
            "/api/v1/fabric/readiness/scan",
            headers=headers,
            json={
                "sync_catalog": True,
                "entity_identifier": "pvs-core-repo",
                "create_board_items": False,
            },
        )
        assert scan_resp.status_code == 200
        scan = scan_resp.json()
        assert scan["maturity_level"] == "L4_AUTONOMOUS"
        assert scan["overall_score"] >= 85
        assert scan["catalog_synced"] is True
        assert len(scan["pillars"]) == 7

        # Verify seeded IDP 'agent-readiness' scorecard evaluates pvs-core-repo to Gold
        sc_resp = client.get("/api/v1/idp/scorecards", headers=headers)
        assert sc_resp.status_code == 200
        scorecards = sc_resp.json()["scorecards"]
        ar_sc = next(
            s for s in scorecards if s["scorecard"]["scorecard_id"] == "agent-readiness"
        )
        pvs_eval = next(e for e in ar_sc["entities"] if e["identifier"] == "pvs-core-repo")
        assert pvs_eval["level"] == "Gold"

        # 4. GET /api/v1/fabric/xray (path-based + missing run_id -> 404)
        sample_paths = (
            "src/product_value_system/api/routes/fabric.py,"
            "web/src/app/fabric/page.tsx"
        )
        xray_resp = client.get(
            "/api/v1/fabric/xray",
            headers=headers,
            params={"paths": sample_paths, "q": "readiness"},
        )
        assert xray_resp.status_code == 200
        xray = xray_resp.json()
        assert xray["has_agents_md"] is True
        assert xray["agents_md_tokens"] > 50
        assert xray["cost_per_pr"]["transparency_mode"] == "real_usd_no_multipliers"

        missing_run = client.get(
            "/api/v1/fabric/xray",
            headers=headers,
            params={"run_id": "run_does_not_exist"},
        )
        assert missing_run.status_code == 404


def test_wave16_cli_readiness_and_init_factory_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI `pvs readiness --json` and `pvs init --factory --dry-run --json` return valid JSON."""
    rc_readiness = cli_main(["readiness", "--path", str(REPO_ROOT), "--json"])
    assert rc_readiness == 0
    readiness_payload: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert readiness_payload["maturity_level"] == "L4_AUTONOMOUS"
    assert len(readiness_payload["pillars"]) == 7

    (tmp_path / "package.json").write_text('{"name":"demo-web"}\n', encoding="utf-8")
    rc_init = cli_main(["init", "--factory", "--path", str(tmp_path), "--dry-run", "--json"])
    assert rc_init == 0
    init_payload: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert init_payload["dry_run"] is True
    assert "typescript-node" in init_payload["profile"]["stacks"]
    assert "factory.yaml" in init_payload["files_planned"]
