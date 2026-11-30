"""Sprint 5 (v4.0.0) packaging, OpenAPI sync, web portal & EKS production Helm profile tests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest
import yaml

from product_value_system.security.secret_detector import HybridSecretDetector

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = REPO_ROOT / "web"
CHART_DIR = REPO_ROOT / "deploy" / "helm" / "product-value-system"


@pytest.mark.unit
def test_openapi_exporter_covers_all_internal_platform_routes(tmp_path: Path) -> None:
    """scripts/export-openapi.py exports a valid OpenAPI 3.x spec with all Sprint 1-5 routes."""
    out_file = tmp_path / "openapi.json"
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "export-openapi.py"), "--out", str(out_file)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"OpenAPI export failed:\n{proc.stdout}\n{proc.stderr}"
    schema = json.loads(out_file.read_text(encoding="utf-8"))
    assert str(schema.get("openapi", "")).startswith("3.")
    paths = set(schema.get("paths", {}).keys())
    required_paths = {
        "/health",
        "/devx",
        "/api/v1/squads",
        "/api/v1/repositories",
        "/api/v1/runs",
        "/api/v1/runs/{run_id}",
        "/api/v1/runs/{run_id}/events",
        "/api/v1/runs/{run_id}/approve",
        "/api/v1/runs/{run_id}/reject",
        "/api/v1/finops/summary",
        "/api/v1/finops/squads/{squad_id}/overrides",
        "/api/v1/webhooks/jira",
        "/api/v1/webhooks/github/pr-triage",
        "/api/v1/webhooks/slack/interactions",
        "/api/v1/audit/search",
    }
    missing = required_paths - paths
    assert not missing, f"Missing expected OpenAPI paths: {sorted(missing)}"

    # Committed web/openapi.json must stay strictly in sync with live FastAPI app
    check_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "export-openapi.py"),
            "--out",
            str(WEB_DIR / "openapi.json"),
            "--check",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert check_proc.returncode == 0, (
        f"web/openapi.json is out of sync:\n{check_proc.stdout}\n{check_proc.stderr}"
    )


@pytest.mark.unit
def test_web_portal_structure_dockerfile_and_ci_job() -> None:
    """Verify web/ Next.js pages, BFF routes, non-root UID 10001 Dockerfile, and CI job."""
    required_web_files = [
        "package.json",
        "tsconfig.json",
        "next.config.ts",
        "Dockerfile",
        "openapi.json",
        "src/lib/auth/session.ts",
        "src/lib/auth/csrf.ts",
        "src/lib/auth/proxy-allowlist.ts",
        "src/middleware.ts",
        "src/lib/api/types.ts",
        "src/lib/api/client.ts",
        "src/app/api/auth/login/route.ts",
        "src/app/api/auth/callback/route.ts",
        "src/app/api/auth/session/route.ts",
        "src/app/api/auth/logout/route.ts",
        "src/app/api/proxy/[...path]/route.ts",
        "src/app/page.tsx",
        "src/app/catalog/page.tsx",
        "src/app/runs/new/page.tsx",
        "src/app/runs/[id]/page.tsx",
        "src/app/approvals/page.tsx",
        "src/app/finops/page.tsx",
        "src/app/governance/page.tsx",
        "src/components/PortalShell.tsx",
        "src/components/ToastProvider.tsx",
        "src/components/Skeleton.tsx",
        "src/components/FinOpsMeter.tsx",
        "src/components/StageTimeline.tsx",
        "src/components/ApprovalCard.tsx",
    ]
    for rel in required_web_files:
        assert (WEB_DIR / rel).is_file(), f"Missing web portal file: web/{rel}"

    assert (WEB_DIR / ".dockerignore").is_file()
    assert (REPO_ROOT / "docker-compose.yml").is_file()
    assert (REPO_ROOT / "docs" / "README.md").is_file()

    dockerfile = (WEB_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "USER 10001:10001" in dockerfile
    assert ".next/standalone" in dockerfile
    assert "EXPOSE 3000" in dockerfile

    ci_cfg = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    assert "web-frontend" in ci_cfg["jobs"]
    web_job_text = json.dumps(ci_cfg["jobs"]["web-frontend"])
    assert "npm run typecheck" in web_job_text
    assert "npm run lint" in web_job_text
    assert "npm test" in web_job_text
    assert "npm run build" in web_job_text


@pytest.mark.unit
def test_helm_eks_production_profile_schema_security_and_zero_secrets() -> None:
    """values-eks-production.yaml validates against values.schema.json with hardened EKS posture."""
    schema = json.loads((CHART_DIR / "values.schema.json").read_text(encoding="utf-8"))
    eks_values_path = CHART_DIR / "values-eks-production.yaml"
    assert eks_values_path.is_file()
    eks_values = yaml.safe_load(eks_values_path.read_text(encoding="utf-8"))

    jsonschema.validate(instance=eks_values, schema=schema)

    assert eks_values["config"]["enableWorker"] == "false"
    assert eks_values["config"]["workerExecutor"] == "orchestrated"
    assert eks_values["config"]["allowAnonymousDev"] == "false"
    assert eks_values["worker"]["enabled"] is True
    assert eks_values["temporal"]["enabled"] is True
    assert eks_values["sandboxPool"]["enabled"] is True
    assert eks_values["sandboxPool"]["runtimeClassName"] == "gvisor"
    assert eks_values["web"]["enabled"] is True
    assert eks_values["web"]["allowDevLogin"] == "false"
    assert eks_values["config"]["modelProvider"] == "bedrock"
    assert eks_values["config"]["bedrock"]["enabled"] is True
    assert eks_values["secrets"]["create"] is False
    assert bool(eks_values["secrets"]["existingSecret"])

    service_tmpl = (CHART_DIR / "templates" / "service.yaml").read_text(encoding="utf-8")
    assert "app.kubernetes.io/component: api" in service_tmpl
    netpol_tmpl = (CHART_DIR / "templates" / "networkpolicy.yaml").read_text(encoding="utf-8")
    assert "port: 5432" in netpol_tmpl
    assert "port: 7233" in netpol_tmpl

    web_tmpl = (CHART_DIR / "templates" / "web-deployment.yaml").read_text(encoding="utf-8")
    assert "PVS_API_BASE_URL" in web_tmpl
    assert "kind: Deployment" in web_tmpl
    assert "kind: Service" in web_tmpl

    ingress_tmpl = (CHART_DIR / "templates" / "ingress.yaml").read_text(encoding="utf-8")
    assert "-web" in ingress_tmpl
    assert "/api/v1" in ingress_tmpl

    detector = HybridSecretDetector()
    findings = detector.detect(eks_values_path.read_text(encoding="utf-8"))
    assert findings == [], f"Unexpected secret finding in values-eks-production.yaml: {findings}"


@pytest.mark.unit
def test_slim_asgi_boot_invariant_preserved_at_v4() -> None:
    """Production ASGI import remains clean without optional temporal/bedrock/scientific extras."""
    code = (
        "import sys; "
        "sys.modules['temporalio']=None; "
        "sys.modules['boto3']=None; "
        "sys.modules['numpy']=None; "
        "sys.modules['scipy']=None; "
        "import product_value_system.api.app_factory as f; "
        "assert hasattr(f, 'create_production_app')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, f"Slim ASGI boot failed:\n{proc.stdout}\n{proc.stderr}"
