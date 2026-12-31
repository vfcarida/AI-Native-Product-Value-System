---
status: accepted
date: 2026-12-31
decision-makers:
  - "@platform-architecture"
  - "@security-engineering"
  - "@model-risk-management"
---

# ADR-0010: Banking-Scale Asymmetric PR Governance, 4-Role Separation of Duties, and Runtime Containment Shields

**Status**: Accepted  
**Date**: 2026-12-31  
**Authors**: @platform-architecture, @security-engineering, @model-risk-management  
**Related Requirements**: REQ-GOV-010, CMN-4893-2021, CMN-5274-2025, BCB-538-2025  
**Related Code**: `src/product_value_system/fabric/remediation_funnel.py`, `src/product_value_system/fabric/risk_tier_engine.py`, `src/product_value_system/fabric/sod_enforcer.py`, `src/product_value_system/fabric/runtime_shield_manifests.py`, `src/product_value_system/compliance/pr_attestation.py`  

## Context

Frontier security scanners and autonomous remediation agents can generate thousands of pull
requests across large multi-repository engineering fleets. Empirical industry evidence shows that
naive "clean rescan + green build" auto-merge pipelines fail silently, weaken regression tests to
turn CI green, miss cross-repository blast radius, and create correlated fleet-wide regressions.
Conversely, forcing manual line-by-line human review on every low-risk PR turns engineering teams
into an unsustainable bottleneck while exploitation windows have compressed below 24 hours.

Regulated financial-services environments additionally require strict cryptographic auditability,
mandatory Separation of Duties (SoD), non-bypassable controls over payment/crypto/auth/LGPD paths,
and 5-year WORM-ready change attestations compliant with BACEN CMN 4.893/2021, CMN 5.274/2025,
BCB 538/2025, SOX ITGC, PCI-DSS 6.4, ISO 27001, and EU DORA.

## Decision

1. **6-Gate Pre-PR to Fleet Rollout Funnel**: Treat a pull request as the *output* of pre-PR
   reachability filtering (`PrePRReachabilityFunnel`, SARIF 2.1.0 + CycloneDX VEX + CISA KEV/EPSS,
   `unanalyzed` queue for COBOL/reflection, and `CampaignThrottler`) rather than dumping raw
   scanner alerts into Git.
2. **Parallel Runtime Containment Shields (`RuntimeShieldController` & GitOps Compiler)**:
   Decouple exploit urgency from code-merge speed by staging signed virtual-patching manifests for
   Cilium Tetragon (`TracingPolicy`), Falco, Istio/Envoy (`AuthorizationPolicy`), and AWS WAFv2
   along a safe `draft -> log_and_pass -> enforce -> retired_after_patch` lifecycle.
3. **Fail-Closed Verification & Multi-Language Test Lock**: Enforce 3-gate Proof-of-Vulnerability
   (`PoVVerificationContract`), fail-closed `PRReadinessGate` (rejecting skipped checks,
   `collected == 0`, `|| true` maskers, empty diffs, and stale SHAs), `ReadOnlyTestLockGuard`
   across Python/TypeScript/Java/Go/Rust, and a 7-layer `NonShadowVerificationStack` with
   DLP-enforced record-and-replay.
4. **Asymmetric Risk Classifier (`Tiers 0–3`), Incremental Trust Ladder & 4-Role SoD**:
   Allow AI risk assessors to escalate risk *upward only*, enforce immutable **Tier 3** floors on
   regulated paths and input-validation CWEs, default every repository to **Mode 0
   (`observe_only`)** with instant Circuit Breaker demotion on regressions, and enforce 4-Role SoD
   (`Requester`, `Implementer`, `Independent Approver(s)` with mandatory Four-Eyes on Tier 3,
   `Deployer`).
5. **Statistical Fleet Canary Waves & 5-Link `in-toto` Attestations**: Roll out fleet campaigns
   in waves evaluated by pure-stdlib Mann-Whitney U, Welch's t-test, and Cohen's d against live
   SSRF-hardened PromQL queries (`PrometheusCanaryCollector`), issuing signed 5-link `in-toto`
   Statement v1 / SLSA bundles verifiable offline via `pvs pr-gov verify-attestation`.

## Alternatives Considered

### 1. Additive 0–100 Heuristic Triage Score with Direct LLM Auto-Approval

**Pros**:
- Simple single-score threshold and minimal workflow states

**Cons**:
- Allows an LLM reviewer to silently downgrade a high-risk authentication, cryptography, or
  payment diff below the auto-merge threshold
- Fails regulatory Separation of Duties and produces no cryptographic provenance chain

**Verdict**: Rejected — replaced by deterministic upward-only `AsymmetricRiskClassifier`, 4-Role
SoD, and signed 5-link attestations.

### 2. Full Production Traffic Shadowing for Every Automated PR

**Pros**:
- Directly replays live production requests against candidate binaries

**Cons**:
- Prohibitive infrastructure cost, PII/LGPD data-residency exposure, and dangerous side-effect
  amplification across downstream payment rails and core banking ledgers

**Verdict**: Rejected — replaced by the 7-layer `NonShadowVerificationStack` (offline differential
oracle, characterization tests, mutation-guided JiTTests, security PBT, Pact `can-i-deploy`, and
DLP-scrubbed replay) combined with progressive canary waves.

## Consequences

### Positive

- Eliminates 70–95% of non-reachable PR noise before opening pull requests while preserving
  auditable Tier-0 deferral records and COBOL/legacy `unanalyzed` coverage
- Closes active zero-day exposure in minutes via GitOps runtime shields without rushing code
  merges
- Provides bank-grade, offline-verifiable 5-link compliance evidence across PostgreSQL 16
  `FORCE ROW LEVEL SECURITY` (`60/60` tenant-isolated tables) and least-privilege OIDC RBAC

### Negative

- Repositories adopting automated remediation must progress deliberately from `Mode 0`
  (`observe_only`) through verified incident-free windows before unlocking Tier-1 auto-merge

### Neutral

- Weekly stratified samples of merged automated PRs feed directly into `/calibration` (Wave 25) to
  continuously audit human-vs-AI governance agreement

## Implementation Plan

1. Implement Waves 26A–26E core governance engines, Alembic migration `019` (5 `FORCE RLS`
   tables), FastAPI router `/api/v1/pr-governance/*`, and `/pr-governance` web console.
2. Implement Waves 27A–27D live production connectors: SARIF 2.1.0 + CycloneDX VEX ingestor,
   live GitHub webhook (`pvs/pr-governance` Check Runs), GitOps shield manifest compiler,
   SSRF-hardened PromQL ACA collector, 4 curated read-only MCP governance tools, `pvs pr-gov` CLI,
   and reusable GitHub Action.
3. Cover end-to-end flows in real Chromium Playwright E2E (local dev + Dex OIDC RS256 RBAC).

## Validation

- [x] Unit, integration, and security suites verify all 6 gates, upward-only Tier-3 floors, 4-Role
  SoD, GitOps manifests, live PromQL ACA, MCP tools, and offline `pvs pr-gov verify-attestation`
- [x] Playwright E2E Test `19` and `OIDC-02` verify `/pr-governance` end-to-end workflows and
  fail-closed `HTTP 403` enforcement for `viewer` personas
- [x] PostgreSQL 16 live RLS suite verifies all 60 tenant-isolated tables including Alembic `019`

## References

- [How-To: Operate Banking-Scale Agentic PR Governance](../how-to/banking-pr-governance.md)
- [in-toto Attestation Framework v1](https://github.com/in-toto/attestation)
- [SLSA Supply-Chain Levels for Software Artifacts](https://slsa.dev/)

## Metadata

```yaml
id: ADR-0010
status: accepted
date: '2026-12-31'
authors:
- platform-architecture
- security-engineering
- model-risk-management
supersedes: []
related_requirements:
- REQ-GOV-010
- CMN-4893-2021
- CMN-5274-2025
- BCB-538-2025
related_code:
- src/product_value_system/fabric/remediation_funnel.py
- src/product_value_system/fabric/risk_tier_engine.py
- src/product_value_system/fabric/sod_enforcer.py
- src/product_value_system/fabric/runtime_shield_manifests.py
- src/product_value_system/compliance/pr_attestation.py
tags:
- governance
- pr-remediation
- sod
- runtime-shield
- compliance
```
