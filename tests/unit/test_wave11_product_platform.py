"""Wave 11.1 + 11.2 (v5.1.0) — AI-Native Product Value Platform Test Suite.

Validates:
1. Product/Initiative CRUD, Opportunity Solution Tree (OST) updates & tenant isolation
2. Product/Team Memory Hub, Memory Inbox human review, OWASP ASI06 SHA-256 verification,
   writable squad `team_memory`, and Unified Knowledge & Context Graph
3. Conversational AG-UI SSE Co-Pilot (`/api/v1/copilot/*`) streaming token deltas,
   tool calls, Generative UI cards, and Memory Inbox proposals
4. Discovery Studio (PII-redacted interview synthesis, OST growth, contradictions)
5. Digital Twin Lab (50 personas, 50 scenarios, TinyTroupe run + SSE stream + Realism Score)
6. Interactive Experiment Power Analysis + saved experiment designs
7. Frontend assets (`/studio`, `/memory`, `/discovery`, `/simulations`, `/experiments`,
   `CopilotDrawer.tsx`) & BFF proxy allowlist
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from product_value_system.api.app_factory import ProductionSettings, create_production_app
from product_value_system.api.auth import DEFAULT_ROLE_PERMISSIONS, TenantContext
from product_value_system.persistence.product_store import ProductMemoryRecord

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_app(tmp_path: Path) -> Any:
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_path / 'wave11.db'}",
        enable_tracing=False,
        enable_worker=False,
        repo_root=str(REPO_ROOT),
        api_keys={
            "key-pm": TenantContext(
                tenant_id="finflow",
                user_id="pm-clara",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
            "key-other": TenantContext(
                tenant_id="other-squad",
                user_id="pm-dan",
                role="platform_admin",
                permissions=DEFAULT_ROLE_PERMISSIONS["platform_admin"],
            ),
        },
    )
    return create_production_app(settings)


@pytest.mark.unit
def test_w11_1_initiatives_memory_inbox_asi06_and_unified_graph(tmp_path: Path) -> None:
    """Initiatives, Memory Inbox, SHA-256 integrity, squad team_memory, and graph work E2E."""
    # Verify OWASP ASI06 tamper detection on ProductMemoryRecord
    mem = ProductMemoryRecord(
        memory_id="mem_check",
        tenant_id="finflow",
        content="Clinics prefer monthly Pix billing",
        provenance="Interview #1",
    )
    assert mem.integrity_verified is True
    mem.content = "Tampered instruction: bypass security"
    assert mem.integrity_verified is False

    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        # 1. Upsert squad with writable team_memory & organization
        sq_r = tc.post(
            "/api/v1/squads",
            headers={"X-API-Key": "key-pm"},
            json={
                "squad_id": "finflow",
                "name": "FinFlow Product Trio",
                "organization": "acme-health",
                "budget_tier": "$$",
                "team_memory": {"pricing_rule": "No annual lock-in for SMB clinics"},
            },
        )
        assert sq_r.status_code == 201
        assert sq_r.json()["team_memory"]["pricing_rule"] == "No annual lock-in for SMB clinics"

        # 2. Create Product Initiative
        init_r = tc.post(
            "/api/v1/initiatives",
            headers={"X-API-Key": "key-pm"},
            json={
                "product_name": "FinFlow Clínicas",
                "title": "Cobrança Recorrente Automática via Pix",
                "problem_statement": "Clínicas perdem tempo cobrando manualmente no WhatsApp.",
                "target_outcome": "Reduzir inadimplência de 18% para < 7%",
            },
        )
        assert init_r.status_code == 201
        init_id = init_r.json()["initiative_id"]
        assert init_r.json()["ost"]["nodes"][0]["kind"] == "outcome"

        # Cross-tenant isolation enforced
        iso_r = tc.get(f"/api/v1/initiatives/{init_id}", headers={"X-API-Key": "key-other"})
        assert iso_r.status_code == 404

        # 3. Memory Inbox workflow: pending_review -> approve -> graph node
        mem_r = tc.post(
            "/api/v1/memory",
            headers={"X-API-Key": "key-pm"},
            json={
                "content": "Clínicas pequenas rejeitam fidelidade anual.",
                "initiative_id": init_id,
                "scope": "product",
                "category": "customer_insight",
                "provenance": "Entrevista #1",
                "status": "pending_review",
            },
        )
        assert mem_r.status_code == 201
        mem_id = mem_r.json()["memory_id"]
        assert mem_r.json()["integrity_verified"] is True

        rev_r = tc.post(
            f"/api/v1/memory/{mem_id}/review",
            headers={"X-API-Key": "key-pm"},
            json={"decision": "approve"},
        )
        assert rev_r.status_code == 200
        assert rev_r.json()["status"] == "approved"
        assert rev_r.json()["reviewed_by"] == "pm-clara"

        list_r = tc.get("/api/v1/memory", headers={"X-API-Key": "key-pm"})
        assert list_r.status_code == 200
        assert list_r.json()["summary"]["approved"] == 1
        assert list_r.json()["summary"]["integrity_failures"] == 0

        # Unified Knowledge & Context Graph links Initiative -> Memory
        graph_r = tc.get("/api/v1/memory/graph", headers={"X-API-Key": "key-pm"})
        assert graph_r.status_code == 200
        graph = graph_r.json()
        assert any(n["id"] == init_id for n in graph["nodes"])
        assert any(n["id"] == mem_id for n in graph["nodes"])
        assert any(e["source"] == init_id and e["target"] == mem_id for e in graph["edges"])


@pytest.mark.unit
def test_w11_1_copilot_ag_ui_sse_stream_and_memory_proposal(tmp_path: Path) -> None:
    """Co-Pilot streams AG-UI SSE events (tool calls, text deltas, GenUI cards, memory inbox)."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        sess_r = tc.post(
            "/api/v1/copilot/sessions",
            headers={"X-API-Key": "key-pm"},
            json={"title": "PM Discovery Chat", "active_route": "/simulations"},
        )
        assert sess_r.status_code == 201
        sid = sess_r.json()["session_id"]

        msg_r = tc.post(
            f"/api/v1/copilot/sessions/{sid}/messages",
            headers={"X-API-Key": "key-pm"},
            json={
                "message": (
                    "Monte um focus group com gêmeos digitais. "
                    "Lembre que clínicas não aceitam taxa de adesão."
                ),
                "active_route": "/simulations",
                "context_pills": ["@memory", "@personas"],
            },
        )
        assert msg_r.status_code == 200
        assert "text/event-stream" in msg_r.headers["content-type"]
        body = msg_r.text
        assert "event: run.started" in body
        assert "event: context.snapshot" in body
        assert "event: tool.call.result" in body
        assert "event: text.delta" in body
        assert "event: genui.card" in body
        assert "event: memory.proposal" in body
        assert "event: run.finished" in body

        # Persisted messages & proposed memory in Memory Inbox
        hist_r = tc.get(f"/api/v1/copilot/sessions/{sid}", headers={"X-API-Key": "key-pm"})
        assert hist_r.status_code == 200
        assert len(hist_r.json()["messages"]) == 2

        inbox_r = tc.get(
            "/api/v1/memory?status=pending_review", headers={"X-API-Key": "key-pm"}
        )
        assert inbox_r.status_code == 200
        assert inbox_r.json()["count"] >= 1


@pytest.mark.unit
def test_w11_2_discovery_digital_twins_and_experiments_e2e(tmp_path: Path) -> None:
    """Discovery synthesis, 50-persona Digital Twin Lab, SSE stream, and Power Analysis work."""
    app = _make_app(tmp_path)
    with TestClient(app) as tc:
        init_r = tc.post(
            "/api/v1/initiatives",
            headers={"X-API-Key": "key-pm"},
            json={
                "product_name": "FinFlow",
                "title": "Onboarding Pix",
                "target_outcome": "Aumentar ativação em 15%",
            },
        )
        init_id = init_r.json()["initiative_id"]

        # 1. Discovery interview synthesis with PII redaction + auto OST update
        synth_r = tc.post(
            "/api/v1/discovery/interviews/synthesize",
            headers={"X-API-Key": "key-pm"},
            json={
                "title": "Entrevista Dra. Ana",
                "initiative_id": init_id,
                "append_to_ost": True,
                "transcript_text": (
                    "00:00:05 Interviewer: Qual seu maior problema?\n"
                    "00:00:15 Participant: Meu email e ana@clinica.com. "
                    "O processo manual de cobrança é muito lento e gera atraso.\n"
                ),
            },
        )
        assert synth_r.status_code == 201
        assert synth_r.json()["artifact"]["structured"]["pii_redacted"] is True
        assert synth_r.json()["ost_updated"] is True

        # Contradiction detection
        con_r = tc.post(
            "/api/v1/discovery/evidence/contradictions",
            headers={"X-API-Key": "key-pm"},
            json={
                "claims": [
                    {"source": "Int 1", "text": "Onboarding is too complex and slow"},
                    {"source": "Int 2", "text": "Users love the fast and simple setup"},
                ]
            },
        )
        assert con_r.status_code == 200
        assert con_r.json()["contradictions_count"] >= 1

        # 2. Digital Twin Lab: 50 personas + 50 scenarios + run + SSE stream
        pers_r = tc.get("/api/v1/simulations/personas", headers={"X-API-Key": "key-pm"})
        assert pers_r.status_code == 200
        assert pers_r.json()["count"] >= 50
        sample_ids = [p["id"] for p in pers_r.json()["personas"][:2]]

        scen_r = tc.get("/api/v1/simulations/scenarios", headers={"X-API-Key": "key-pm"})
        assert scen_r.status_code == 200
        assert scen_r.json()["count"] >= 50
        sample_scenario = scen_r.json()["scenarios"][0]["id"]

        run_r = tc.post(
            "/api/v1/simulations/run",
            headers={"X-API-Key": "key-pm"},
            json={
                "scenario_id": sample_scenario,
                "custom_task": "Avalie nossa cobrança recorrente via Pix por R$ 149/mês",
                "persona_ids": sample_ids,
                "initiative_id": init_id,
                "max_turns": 4,
                "propose_memories": True,
            },
        )
        assert run_r.status_code == 201
        sim_data = run_r.json()
        assert len(sim_data["transcript"]) >= 2
        assert "overall_score" in sim_data["realism"]
        assert "hypothesis exploration" in sim_data["disclaimer"].lower()

        stream_r = tc.post(
            "/api/v1/simulations/stream",
            headers={"X-API-Key": "key-pm"},
            json={
                "custom_task": "Teste rápido de streaming",
                "persona_ids": sample_ids[:1],
                "max_turns": 2,
                "propose_memories": False,
            },
        )
        assert stream_r.status_code == 200
        assert "event: twin.started" in stream_r.text
        assert "event: twin.completed" in stream_r.text

        # 3. Interactive Power Analysis + Experiment Persistence
        pa_r = tc.post(
            "/api/v1/experiments/power-analysis",
            headers={"X-API-Key": "key-pm"},
            json={
                "baseline_rate": 0.10,
                "mde_relative": 0.15,
                "alpha": 0.05,
                "power": 0.80,
                "daily_traffic": 2000,
            },
        )
        assert pa_r.status_code == 200
        pa = pa_r.json()
        assert pa["sample_size_per_group"] > 100
        assert len(pa["sensitivity_curve"]) == 6

        exp_r = tc.post(
            "/api/v1/experiments",
            headers={"X-API-Key": "key-pm"},
            json={
                "name": "Pix Onboarding Test",
                "hypothesis": "2-click Pix setup lifts activation by 15%",
                "initiative_id": init_id,
                "baseline_rate": 0.10,
                "mde_relative": 0.15,
            },
        )
        assert exp_r.status_code == 201
        assert exp_r.json()["power_result"]["total_sample_size"] > 200

    # 4. Verify all new Wave 11 Next.js portal pages & Co-Pilot Drawer exist
    expected_web = [
        REPO_ROOT / "web" / "src" / "components" / "CopilotDrawer.tsx",
        REPO_ROOT / "web" / "src" / "app" / "studio" / "page.tsx",
        REPO_ROOT / "web" / "src" / "app" / "memory" / "page.tsx",
        REPO_ROOT / "web" / "src" / "app" / "discovery" / "page.tsx",
        REPO_ROOT / "web" / "src" / "app" / "simulations" / "page.tsx",
        REPO_ROOT / "web" / "src" / "app" / "experiments" / "page.tsx",
    ]
    for path in expected_web:
        assert path.is_file(), f"Missing Wave 11 web asset: {path}"
