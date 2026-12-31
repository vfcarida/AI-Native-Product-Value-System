# How-To: Operate Banking-Scale Agentic PR Governance

This task-oriented guide explains how to deploy, connect, and audit the **6-Gate Banking-Scale
Agentic PR Governance Control Plane** (Waves 26–27) for the **AI-Native Product Value System**.

The control plane turns high-volume AI security remediation and automated PR generation into a
deterministic, fail-closed pipeline with **Asymmetric Risk Tiers (0–3)**, **4-Role Separation of
Duties (SoD)**, **Runtime Containment Shields**, **Statistical Canary Analysis (ACA)**, and
cryptographically signed **5-link `in-toto` / SLSA attestations** aligned with BACEN CMN
4.893/2021, CMN 5.274/2025, BCB 538/2025, SOX ITGC, PCI-DSS 6.4, ISO 27001, and EU DORA.

---

## 1. Connect Scanner Output via SARIF 2.1.0 & CycloneDX VEX (Gate 1)

Filter 70–95% of non-reachable scanner noise *before* opening any pull request by feeding CodeQL,
Semgrep, Trivy, Snyk, or frontier scanner SARIF 2.1.0 reports into the Pre-PR Reachability Funnel.

### Via HTTP API

```bash
curl -X POST "https://pvs.corp.internal/api/v1/pr-governance/intake/sarif" \
  -H "Authorization: Bearer ${PVS_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "repo": "bank/payments-core",
    "sarif_payload": { "version": "2.1.0", "runs": [] },
    "vex_payload": { "bomFormat": "CycloneDX", "vulnerabilities": [] },
    "active_open_prs": 2,
    "review_capacity_cap": 10
  }'
```

### Via Standalone CLI (`pvs pr-gov`)

```bash
pvs pr-gov triage-sarif findings.sarif \
  --vex sbom.cdx.json \
  --repo bank/payments-core \
  --json
```

Key Gate 1 invariants:

- Findings marked `not_affected` in CycloneDX VEX or proven unreachable are deferred to **Tier 0**
  with auditable re-evaluation triggers (zero PRs opened).
- Legacy languages without deterministic call-graph analysis (for example, COBOL or heavy
  reflection) are automatically routed to the **`unanalyzed` inspection queue** rather than
  silently dropped.
- `CampaignThrottler` caps concurrent automated PR creation to real engineering review capacity.

---

## 2. Export GitOps Runtime Containment Shields (Gate 2)

Decouple vulnerability urgency from code-merge pressure by staging signed `RuntimeShieldPolicy`
rules in `log_and_pass` mode first, promoting to `enforce` under operator control, and retiring
cleanly (`retired_after_patch`) once the permanent fix ships.

### Export from the Control Plane API or Web Portal

```bash
curl -H "Authorization: Bearer ${PVS_API_TOKEN}" \
  "https://pvs.corp.internal/api/v1/pr-governance/runtime-shields/<shield_id>/manifest?format=tetragon"
```

Supported `--format` targets (also available via one-click **Export GitOps Manifest** in
`/pr-governance` or via CLI):

| Format | Target Platform | `log_and_pass` Action | `enforce` Action |
|---|---|---|---|
| `tetragon` | Cilium Tetragon (`cilium.io/v1alpha1` `TracingPolicy`) | Audit-only (`NoPost` / log) | `Sigkill` / `Override` |
| `falco` | Falco Runtime Rules YAML | Warning / alert rule | Critical / alert rule |
| `envoy` | Istio / Envoy (`security.istio.io/v1` `AuthorizationPolicy`) | `AUDIT` | `DENY` |
| `wafv2` | AWS WAFv2 Rule JSON | `Count` | `Block` |

```bash
pvs pr-gov export-shield shield-policy.json --format envoy --output envoy-shield.yaml
```

---

## 3. Wire the Live GitHub Webhook & Reusable CI Gate (Gates 3–5)

### Configure GitHub App Webhook

Point repository or organization webhooks (`pull_request` and `pull_request_review` events) to:

```text
POST https://pvs.corp.internal/api/v1/webhooks/github/pr-governance
```

The webhook handler (`src/product_value_system/integrations/github_pr_governance.py`) enforces:

1. Bounded 1 MiB body parsing and HMAC-SHA256 verification (`X-Hub-Signature-256`).
2. **Read-Only Test Lock Guard** (`ReadOnlyTestLockGuard`) rejecting weakened or skipped assertions
   across Python (`pytest.mark.skip`), TypeScript (`test.skip`), Java (`@Disabled`/`@Ignore`), Go
   (`t.Skip`), and Rust (`#[ignore]`).
3. **Fail-Closed PR Readiness Gate** (`PRReadinessGate`) rejecting missing/skipped checks,
   `collected == 0`, `|| true` exit-code maskers, empty diffs, and stale commit SHAs.
4. **Asymmetric Risk Classification (`Tiers 0–3`)**: AI reviewers may only escalate risk upward;
   regulated paths (auth, crypto, Pix/STR/RSFN/payments, LGPD, migrations, high-fanout shared
   libraries, CI/CD, `AGENTS.md`, input-validation CWEs) enforce immutable **Tier 3** floors.
5. **GitHub Check Run (`pvs/pr-governance`)** and a structured Markdown evidence-dossier PR comment.

### Adopt the Reusable GitHub Actions Workflow (Safe `Mode 0` Default)

Add the following workflow to any consumer repository to start in **Mode 0 (`observe_only`)**
before advancing along the Incremental Trust Ladder (`Mode 0 -> Mode 1 -> Mode 2 -> Mode 3`):

```yaml
name: PVS PR Governance
on:
  pull_request:
    types: [opened, synchronize, reopened]

jobs:
  pr-governance:
    uses: vfcarida/AI-Native-Product-Value-System/.github/workflows/pvs-pr-governance-reusable.yml@v7.6.0
    with:
      mode: observe_only
      risk_tier: "2"
```

You can also run readiness checks locally or in any CI system:

```bash
pvs pr-gov check-readiness --diff pr.patch --checks checks.json --tier 2 --json
```

---

## 4. Expose Curated Read-Only MCP Tools to Coding Agents

External coding agents (Claude Code, Cursor, Codex, Warp, Copilot) can query governance
constraints *before* opening a PR via `MCPGateway` Progressive Discovery under Cedar authorization
and secret/PII redaction:

| MCP Tool Name | Purpose |
|---|---|
| `pvs.context.cross_repo_blast_radius` | Inspect cross-repo dependents (`proven` vs `inferred`), `shared_lib_fanout`, and required `CODEOWNERS` |
| `pvs.pr_governance.evaluate_readiness` | Pre-check diff and CI evidence against `PRReadinessGate`, `ReadOnlyTestLockGuard`, and `AsymmetricRiskClassifier` |
| `pvs.pr_governance.trust_mode` | Retrieve repository `Mode 0..3`, Circuit Breaker state, and 4-Role SoD quorum rules |
| `pvs.eval.open_outcome_verify` | Validate deliverables against explicit/implicit/trap criteria and anti-overclaim grounding |

---

## 5. Run Live PromQL Canary Waves & Verify 5-Link Attestations (Gate 6)

### Trigger Live Statistical Canary Analysis (ACA)

Query live Prometheus / OpenTelemetry `baseline` vs. `canary` latency (`p99`) and `5xx` error
series through the SSRF-hardened PromQL collector (`validate_outbound_url`):

```bash
curl -X POST "https://pvs.corp.internal/api/v1/pr-governance/waves/<wave_id>/aca/live" \
  -H "Authorization: Bearer ${PVS_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "prometheus_url": "https://prometheus.corp.internal",
    "baseline_latency_query": "histogram_quantile(0.99, sum(rate(http_request_duration_seconds_bucket{track=\"baseline\"}[5m])) by (le))",
    "canary_latency_query": "histogram_quantile(0.99, sum(rate(http_request_duration_seconds_bucket{track=\"canary\"}[5m])) by (le))",
    "baseline_error_query": "sum(rate(http_requests_total{track=\"baseline\",code=~\"5..\"}[5m]))",
    "canary_error_query": "sum(rate(http_requests_total{track=\"canary\",code=~\"5..\"}[5m]))"
  }'
```

If Mann-Whitney U, Welch's t-test, or Cohen's d signals statistically significant degradation,
`FleetWaveRolloutOrchestrator` halts downstream fleet waves, emits an optional HMAC-SHA256
Flagger / Argo Rollouts rollback webhook, and trips the repository's `TrustLadderController`
Circuit Breaker.

### Verify 5-Link BACEN / SOX Attestations Offline (Auditor Workflow)

Internal auditors and Model Risk Management (MRM) teams can independently verify signed 5-link
`in-toto` Statement v1 / SLSA attestation bundles offline without network access:

```bash
export PVS_AUDIT_SIGNING_KEY="<hmac-verification-secret>"
pvs pr-gov verify-attestation attestation-bundle.json \
  --secret-env PVS_AUDIT_SIGNING_KEY \
  --json
```

### Weekly Stratified Blind Audit Bridge

From `/pr-governance` (or `POST /api/v1/pr-governance/audit/sample-to-calibration`), push a
stratified weekly sample of merged automated PRs directly into the Wave 25 blind human review
queue (`/calibration`) to measure ongoing human-vs-AI governance agreement (Weighted κ).

See [ADR-0010](../adr/ADR-0010-asymmetric-pr-governance-and-four-role-sod.md) for the full
architectural rationale and security trade-offs.
