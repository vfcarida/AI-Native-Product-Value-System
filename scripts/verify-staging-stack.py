"""Live Staging Environment End-to-End Verification Harness (Passo 3 / v7.2.0).

Validates a running ``docker compose --profile staging`` stack end-to-end:
1. PostgreSQL 16 + Alembic head ``cd3456789012`` + ``60/60`` tables ``FORCE ROW LEVEL SECURITY``.
2. Enterprise Dex OIDC PKCE + RS256 JWKS login through the Next.js Zero-Token AEAD BFF
   (proving fail-closed 401 before login, encrypted ``v2.`` HttpOnly cookie, and live API access).
3. OpenTelemetry OTLP/HTTP trace ingestion + Prometheus live target scraping (``pvs-api`` &
   ``otel-collector`` UP) + Grafana provisioned Prometheus datasource & PVS dashboards.
4. Human-in-the-Loop ChatOps webhook fail-closed HMAC signature enforcement.
5. Encrypted AES-256-GCM Disaster Recovery backup, tamper rejection, and verified restore drill.
6. ModelGateway inference verification (live external LLM when key is set, else deterministic).

Usage:
    python scripts/verify-staging-stack.py --dex-password "$STAGING_DEX_PASSWORD" \
        --grafana-password "$GF_SECURITY_ADMIN_PASSWORD" \
        --chatops-secret "$PVS_CHATOPS_SECRET"
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import html
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

import httpx


@dataclass
class CheckResult:
    """Structured outcome for a single live staging verification check."""

    name: str
    passed: bool
    detail: str
    duration_ms: float


def _wait_http(url: str, *, timeout_s: float = 90.0, expected: tuple[int, ...] = (200,)) -> None:
    """Poll an HTTP endpoint until it returns one of ``expected`` status codes."""
    deadline = time.monotonic() + timeout_s
    last_err = ""
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(url, timeout=5.0, follow_redirects=False)
            if resp.status_code in expected:
                return
            last_err = f"HTTP {resp.status_code}"
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
        time.sleep(2.0)
    raise RuntimeError(f"Timed out waiting for {url} (last error: {last_err})")


def check_postgres_rls() -> CheckResult:
    """Verify Alembic head and >=60 FORCE ROW LEVEL SECURITY tables in live PostgreSQL 16."""
    t0 = time.perf_counter()
    head_sql = "SELECT version_num FROM alembic_version;"
    rls_sql = (
        "SELECT count(*) FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind = 'r' "
        "AND c.relrowsecurity = true AND c.relforcerowsecurity = true;"
    )
    head = subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "pvs", "-d", "pvs_platform",
         "-tAc", head_sql],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    rls_count = int(
        subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "pvs", "-d",
             "pvs_platform", "-tAc", rls_sql],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    )
    ok = head == "cd3456789012" and rls_count >= 60
    return CheckResult(
        name="PostgreSQL 16 + Alembic 019 FORCE RLS",
        passed=ok,
        detail=f"alembic_head={head}, force_rls_tables={rls_count}",
        duration_ms=(time.perf_counter() - t0) * 1000,
    )


def _perform_dex_pkce_login(
    client: httpx.Client,
    *,
    web_url: str,
    email: str,
    password: str,
) -> tuple[str, dict[str, Any]]:
    """Complete a real Dex OIDC Authorization Code + PKCE login through Next.js BFF."""
    login_resp = client.get(f"{web_url}/api/auth/login?returnTo=/")
    if login_resp.status_code not in (302, 303, 307):
        raise RuntimeError(f"Expected redirect from /api/auth/login, got {login_resp.status_code}")

    next_url = login_resp.headers["location"]
    page_resp = client.get(next_url, follow_redirects=True)
    if page_resp.status_code != 200:
        raise RuntimeError(f"Dex auth page failed with HTTP {page_resp.status_code}")

    form_match = re.search(r'<form[^>]+action="([^"]+)"', page_resp.text)
    if not form_match:
        raise RuntimeError("Could not find Dex login <form action=...> in HTML response")
    action_url = urljoin(str(page_resp.url), html.unescape(form_match.group(1)))

    submit_resp = client.post(
        action_url,
        data={"login": email, "password": password},
        follow_redirects=False,
    )
    # Follow redirect chain manually so localhost cookies are captured cleanly
    hops = 0
    curr = submit_resp
    while curr.status_code in (301, 302, 303, 307, 308) and hops < 10:
        loc = urljoin(str(curr.url), curr.headers["location"])
        curr = client.get(loc, follow_redirects=False)
        hops += 1

    cookie_val = client.cookies.get("pvs_session") or ""
    session_resp = client.get(f"{web_url}/api/auth/session")
    session_json = session_resp.json()
    return cookie_val, session_json


def check_dex_oidc_bff(*, web_url: str, dex_url: str, email: str, password: str) -> CheckResult:
    """Verify real Dex RS256 JWKS, fail-closed 401 proxy, AEAD v2 cookie, and live API access."""
    t0 = time.perf_counter()
    discovery = httpx.get(f"{dex_url}/.well-known/openid-configuration", timeout=10.0).json()
    jwks = httpx.get(discovery["jwks_uri"], timeout=10.0).json()
    key_count = len(jwks.get("keys", []))

    # 1. Fail-closed anonymous check on Next.js proxy
    unauth = httpx.get(f"{web_url}/api/proxy/api/v1/runs", timeout=10.0)
    if unauth.status_code != 401:
        return CheckResult(
            name="Enterprise Dex OIDC PKCE + Zero-Token AEAD BFF",
            passed=False,
            detail=f"Expected fail-closed 401 on unauthenticated proxy, got {unauth.status_code}",
            duration_ms=(time.perf_counter() - t0) * 1000,
        )

    # 2. Full PKCE login via Dex -> Next.js callback -> authenticated API call
    with httpx.Client(timeout=15.0) as client:
        cookie_val, session = _perform_dex_pkce_login(
            client, web_url=web_url, email=email, password=password
        )
        proxy_resp = client.get(f"{web_url}/api/proxy/api/v1/runs")
        edition_resp = client.get(f"{web_url}/api/proxy/health/ready")
        cal_resp = client.get(f"{web_url}/api/proxy/api/v1/calibration/metrics")
        prgov_resp = client.get(f"{web_url}/api/proxy/api/v1/pr-governance/overview")

    is_aead = cookie_val.startswith("v2.")
    authed = bool(session.get("authenticated"))
    ok = (
        key_count >= 1
        and is_aead
        and authed
        and proxy_resp.status_code == 200
        and edition_resp.status_code == 200
        and cal_resp.status_code == 200
        and prgov_resp.status_code == 200
    )
    return CheckResult(
        name="Enterprise Dex OIDC PKCE + Zero-Token AEAD BFF",
        passed=ok,
        detail=(
            f"jwks_keys={key_count}, unauth_status=401, aead_v2={is_aead}, "
            f"authenticated={authed}, user={session.get('user', {}).get('email')}, "
            f"proxy_runs={proxy_resp.status_code}, "
            f"cal={cal_resp.status_code}, prgov={prgov_resp.status_code}"
        ),
        duration_ms=(time.perf_counter() - t0) * 1000,
    )


def check_observability_stack(
    *,
    api_url: str,
    otel_http_url: str,
    prom_url: str,
    grafana_url: str,
    grafana_password: str,
) -> CheckResult:
    """Verify live OTLP trace ingest, Prometheus target scraping, and Grafana dashboards."""
    t0 = time.perf_counter()
    # 1. Send synthetic OTel GenAI OTLP/HTTP trace payload to collector
    now_ns = str(int(time.time() * 1e9))
    otlp_payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "pvs-staging-verify"}},
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "product_value_system.observability"},
                        "spans": [
                            {
                                "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
                                "spanId": "00f067aa0ba902b7",
                                "name": "invoke_agent staging_probe",
                                "kind": 1,
                                "startTimeUnixNano": now_ns,
                                "endTimeUnixNano": str(int(now_ns) + 1_000_000),
                                "attributes": [
                                    {
                                        "key": "gen_ai.provider.name",
                                        "value": {"stringValue": "deterministic"},
                                    },
                                    {
                                        "key": "gen_ai.operation.name",
                                        "value": {"stringValue": "invoke_agent"},
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }
    otlp_resp = httpx.post(f"{otel_http_url}/v1/traces", json=otlp_payload, timeout=10.0)
    otel_health = httpx.get("http://localhost:13133/", timeout=10.0).status_code
    api_metrics = httpx.get(f"{api_url}/metrics", timeout=10.0)

    # 2. Wait briefly for Prometheus scrape cycle (scrape_interval=10s)
    up_jobs: set[str] = set()
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        targets = httpx.get(f"{prom_url}/api/v1/targets", timeout=10.0).json()
        active = targets.get("data", {}).get("activeTargets", [])
        up_jobs = {t["labels"].get("job", "") for t in active if t.get("health") == "up"}
        if {"pvs-api", "otel-collector", "prometheus"} <= up_jobs:
            break
        time.sleep(3.0)

    # 3. Verify Grafana datasources & provisioned dashboards
    g_auth = ("admin", grafana_password)
    datasources = httpx.get(f"{grafana_url}/api/datasources", auth=g_auth, timeout=10.0).json()
    dashboards = httpx.get(
        f"{grafana_url}/api/search?type=dash-db", auth=g_auth, timeout=10.0
    ).json()
    ds_names = [d.get("name") for d in datasources if isinstance(d, dict)]
    dash_count = len(dashboards) if isinstance(dashboards, list) else 0

    ok = (
        otlp_resp.status_code == 200
        and otel_health == 200
        and api_metrics.status_code == 200
        and {"pvs-api", "otel-collector", "prometheus"} <= up_jobs
        and "Prometheus" in ds_names
        and dash_count >= 3
    )
    return CheckResult(
        name="Live OTel Collector + Prometheus + Grafana Provisioning",
        passed=ok,
        detail=(
            f"otlp_ingest={otlp_resp.status_code}, otel_health={otel_health}, "
            f"api_metrics={api_metrics.status_code}, prom_up={sorted(up_jobs)}, "
            f"grafana_ds={ds_names}, grafana_dashboards={dash_count}"
        ),
        duration_ms=(time.perf_counter() - t0) * 1000,
    )


def check_chatops_hitl_hmac(*, api_url: str, chatops_secret: str) -> CheckResult:
    """Verify fail-closed HMAC signature verification on live ChatOps HITL webhook."""
    t0 = time.perf_counter()
    url = f"{api_url}/api/v1/fabric/chatops/webhook"
    payload = json.dumps(
        {
            "provider": "slack",
            "tenant_id": "default",
            "actor": "reviewer-2@internal.corp",
            "command": "/pvs reject run-staging-smoke",
            "reason": "Staging HMAC verification probe",
        }
    ).encode("utf-8")

    # 1. Invalid signature MUST fail closed (401 or 403)
    bad_resp = httpx.post(
        url,
        content=payload,
        headers={
            "Content-Type": "application/json",
            "X-Slack-Request-Timestamp": str(int(time.time())),
            "X-Slack-Signature": "v0=deadbeef",
        },
        timeout=10.0,
    )

    # 2. Valid Slack v0 HMAC signature passes signature check (404 on non-existent run is OK)
    ts = str(int(time.time()))
    basestring = f"v0:{ts}:{payload.decode('utf-8')}".encode()
    sig = "v0=" + hmac.new(chatops_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    good_resp = httpx.post(
        url,
        content=payload,
        headers={
            "Content-Type": "application/json",
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": sig,
        },
        timeout=10.0,
    )

    ok = bad_resp.status_code in (401, 403) and good_resp.status_code not in (401, 403, 500)
    return CheckResult(
        name="Live ChatOps HITL HMAC Signature Guard",
        passed=ok,
        detail=f"bad_sig_status={bad_resp.status_code}, valid_sig_status={good_resp.status_code}",
        duration_ms=(time.perf_counter() - t0) * 1000,
    )


def check_live_dr_backup_restore() -> CheckResult:
    """Execute a live AES-256-GCM encrypted DR backup, tamper rejection & restore inside pvs-api."""
    t0 = time.perf_counter()
    drill_code = (
        "import asyncio, secrets, sqlite3, tempfile\n"
        "from pathlib import Path\n"
        "from product_value_system.persistence.disaster_recovery import DisasterRecoveryManager\n"
        "async def run():\n"
        "    d = Path(tempfile.mkdtemp(prefix='pvs-dr-'))\n"
        "    db = d / 'staging.db'\n"
        "    c = sqlite3.connect(db)\n"
        "    c.execute('CREATE TABLE items (id INT, val TEXT)')\n"
        "    c.execute(\"INSERT INTO items VALUES (1, 'staging-dr-ok')\")\n"
        "    c.commit(); c.close()\n"
        "    key = secrets.token_bytes(32)\n"
        "    mgr = DisasterRecoveryManager(backup_dir=d / 'backups', encryption_key=key)\n"
        "    meta = await mgr.create_backup(db)\n"
        "    art = Path(meta.artifact_path)\n"
        "    orig = art.read_bytes()\n"
        "    tampered = bytearray(orig); tampered[-1] ^= 0xFF\n"
        "    art.write_bytes(bytes(tampered))\n"
        "    rejected = False\n"
        "    try:\n"
        "        await mgr.restore_backup(d / 'bad.db', backup_id=meta.backup_id)\n"
        "    except Exception:\n"
        "        rejected = True\n"
        "    art.write_bytes(orig)\n"
        "    restored = d / 'restored.db'\n"
        "    await mgr.restore_backup(restored, backup_id=meta.backup_id)\n"
        "    q = 'SELECT val FROM items WHERE id=1'\n"
        "    rc = sqlite3.connect(restored).execute(q).fetchone()[0]\n"
        "    assert rejected and rc == 'staging-dr-ok'\n"
        "    sha = meta.ciphertext_sha256[:16]\n"
        "    print(f'DR_OK id={meta.backup_id} sha256={sha} '\n"
        "          f'tampered_rejected={rejected} row={rc}')\n"
        "asyncio.run(run())"
    )
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "pvs-api", "python", "-c", drill_code],
        capture_output=True,
        text=True,
    )
    out = (proc.stdout or proc.stderr).strip()
    ok = proc.returncode == 0 and "DR_OK" in out
    return CheckResult(
        name="Live AES-256-GCM DR Backup, Tamper & Restore Drill",
        passed=ok,
        detail=out[:180],
        duration_ms=(time.perf_counter() - t0) * 1000,
    )


def check_model_gateway_mode() -> CheckResult:
    """Verify ModelGateway readiness in live pvs-api (live external LLM if keyed, else mock)."""
    t0 = time.perf_counter()
    live_keys = [
        k for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY") if os.getenv(k)
    ]
    probe = (
        "import asyncio; "
        "from product_value_system.adapters.model_adapter import Message, Role; "
        "from product_value_system.gateway.model_gateway import GatewayRequest, ModelGateway; "
        "gw = ModelGateway(); "
        "msg = Message(role=Role.USER, content='Return OK for staging readiness probe.'); "
        "req = GatewayRequest(messages=[msg], task_type='health_check'); "
        "res = asyncio.run(gw.execute(req)); "
        "n = len(res.response.content or ''); "
        "print(f'GW_OK provider={res.routed_provider} model={res.routed_model} len={n}')"
    )
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "pvs-api", "python", "-c", probe],
        capture_output=True,
        text=True,
    )
    out = (proc.stdout or proc.stderr).strip()
    mode = f"live({','.join(live_keys)})" if live_keys else "deterministic_fallback"
    ok = proc.returncode == 0 and "GW_OK" in out
    return CheckResult(
        name="Live ModelGateway Inference Readiness",
        passed=ok,
        detail=f"mode={mode} | {out[:140]}",
        duration_ms=(time.perf_counter() - t0) * 1000,
    )


def main(argv: list[str] | None = None) -> int:
    """Run all live staging checks against the running Docker Compose stack."""
    parser = argparse.ArgumentParser(description="Verify live PVS Docker Compose staging stack")
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--web-url", default="http://localhost:3000")
    parser.add_argument("--dex-url", default="http://localhost:5556/dex")
    parser.add_argument("--otel-http-url", default="http://localhost:4318")
    parser.add_argument("--prom-url", default="http://localhost:9090")
    parser.add_argument("--grafana-url", default="http://localhost:3001")
    parser.add_argument("--dex-email", default="tech-lead-1@internal.corp")
    parser.add_argument("--dex-password", required=True)
    parser.add_argument("--grafana-password", required=True)
    parser.add_argument("--chatops-secret", required=True)
    args = parser.parse_args(argv)

    print("Waiting for staging services to report healthy...")
    _wait_http(f"{args.api_url}/health/ready")
    _wait_http(f"{args.web_url}/api/auth/session", expected=(200, 401))
    _wait_http(f"{args.dex_url}/healthz")
    _wait_http("http://localhost:13133/")
    _wait_http(f"{args.prom_url}/-/ready")
    _wait_http(f"{args.grafana_url}/api/health")

    checks = [
        check_postgres_rls(),
        check_dex_oidc_bff(
            web_url=args.web_url,
            dex_url=args.dex_url,
            email=args.dex_email,
            password=args.dex_password,
        ),
        check_observability_stack(
            api_url=args.api_url,
            otel_http_url=args.otel_http_url,
            prom_url=args.prom_url,
            grafana_url=args.grafana_url,
            grafana_password=args.grafana_password,
        ),
        check_chatops_hitl_hmac(api_url=args.api_url, chatops_secret=args.chatops_secret),
        check_live_dr_backup_restore(),
        check_model_gateway_mode(),
    ]

    passed_count = sum(1 for c in checks if c.passed)
    print("\n" + "=" * 72)
    print(f"STAGING E2E VERIFICATION REPORT: {passed_count}/{len(checks)} PASSED")
    print("=" * 72)
    for c in checks:
        status = "PASS" if c.passed else "FAIL"
        print(f"[{status}] {c.name} ({c.duration_ms:.0f}ms)\n       {c.detail}")
    return 0 if passed_count == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
