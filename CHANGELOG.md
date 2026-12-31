# Changelog

All notable changes to the **AI-Native Product Value System** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [7.6.0] - 2026-12-31

### Added

- **Pure-Stdlib Core Contracts & Zero-Cycle Layered Architecture (Wave 28A)**:
  - Extracted pure-stdlib `src/product_value_system/core/review_models.py`, `src/product_value_system/core/workflow_context.py`, and DIP hook `src/product_value_system/core/saga_hook.py` while consolidating trajectory models and recorders canonically under `src/product_value_system/harness/` (`trajectory_capture.py`, `trajectory.py`, `trajectory_recorder.py`) with transparent `sys.modules` compatibility aliases in `review/`, `evaluation/`, and `orchestrator/`.
  - Tightened `tests/architecture/test_import_boundaries.py` (`MAX_BIDIRECTIONAL_PACKAGE_CYCLES = 0`), verifying **0 bidirectional package import cycles** (down from `17` in `v6.4.0` and `5` in `v7.5.0`) and **0 outgoing internal edges** from `core/`.
- **Diátaxis Documentation Portal Refresh & Dual-Format ADRs `0010`/`0011` (Wave 28C)**:
  - Added operational How-To guides `docs/how-to/banking-pr-governance.md` (Waves 26–27 6-gate funnel, SARIF 2.1.0 + CycloneDX VEX, Tetragon/Falco/Envoy/WAFv2 GitOps runtime shields, live PromQL ACA, curated MCP tools, `pvs pr-gov` CLI, and reusable GitHub Action) and `docs/how-to/everydaybench-measurement-science.md` (Wave 25 three-route open-outcome evaluation, anti-overclaim grounding, 11-class trace auditor, Weighted kappa, seeded-fault validation, Cost-Completion Pareto frontier, and server-side anti-anchoring `/calibration` workbench).
  - Added dual-format MADR + `ADRManager` records `docs/adr/ADR-0010-asymmetric-pr-governance-and-four-role-sod.md` and `docs/adr/ADR-0011-three-route-open-outcome-eval-and-blind-calibration.md`, updated `docs/adr/README.md`, `docs/index.rst`, `docs/how-to/enterprise-sso-rls.md` (`000 -> 019`, `60/60` RLS), `docs/explanation/architecture-and-open-core.md` (`0` cycles), and `docs/reference/cli/commands.md` (`pvs pr-gov`), validated with strict `sphinx -W` (`0` warnings) and `tests/architecture/test_wave28_zero_cycle_and_diataxis_docs.py`.

### Changed

- **Codebase-Wide Cyclomatic Complexity Ratchet (Wave 28B)**:
  - Refactored all 22 Grade-D (`CC > 20`) hotspots plus 8 `CC 19–20` functions across 26 modules (`orchestrator/conflict_resolver.py`, `agents/brownfield_agent.py`, `adapters/ollama_adapter.py`, `adapters/bedrock_adapter.py`, `evaluation/batch_poller.py`, `diagnostics/reports/console_reporter.py`, `diagnostics/reports/json_reporter.py`, `simulation/realism_evaluator.py`, `security/hybrid_detector.py`, `evidence/contradiction_detector.py`, `orchestrator/dynamic_stage_manager.py`, `orchestrator/pattern_orchestrator.py`, `evaluation/behavioral_regression_detector.py`, `evaluation/judges/error_recovery_judge.py`, `drift/comparator.py`, `drift/detector.py`, `agents/patterns/react_pattern.py`, `routing/config_loader.py`, `policy/cedar_parser.py`, `harness/resilience.py`, `feature_flags/store.py`, `feature_flags/service.py`, `adr/decision_integration.py`, `adr/manager.py`, `monitoring/slo_engine.py`, `compliance/retention_policy.py`, `caching/optimized_cache.py`).
  - Reduced repository-wide `max_complexity` from `25` to **`19`** (`0` Grade-D/E functions across `6,411` functions), cut `complex(>15)` functions by **43.2%** (`74 -> 42`), lowered estimated technical debt by **10.35 person-days** (`145.25d -> 134.9d`), and tightened the Day-2 Ops complexity ceiling in `scripts/day2-ops-verify.py` and `tests/unit/test_wave23_zero_grade_e_and_day2_ops.py` from `<= 25` to **`<= 20`**.

## [7.5.0] - 2026-12-31

### Added

- **Live Production Connectors for Banking PR Governance & Measurement Science (Wave 27A–27D)**:
  - **SARIF 2.1.0 & CycloneDX VEX/SBOM Ingestor (`src/product_value_system/integrations/sarif_ingestor.py`, `POST /api/v1/pr-governance/intake/sarif`)**: Added pure-stdlib SARIF 2.1.0 parser (CodeQL, Semgrep, Trivy, Snyk, Mythos) with CycloneDX VEX exploitability correlation, accepted-suppression filtering, CISA KEV / EPSS enrichment, automatic COBOL/legacy `unanalyzed` safeguard, and Gate 1 Pre-PR Reachability Funnel + runtime shield staging.
  - **Live GitHub PR Governance Webhook (`src/product_value_system/integrations/github_pr_governance.py`, `POST /api/v1/webhooks/github/pr-governance`)**: Wired HMAC-SHA256-verified GitHub `pull_request` (`opened`, `synchronize`, `reopened`) and `pull_request_review` (`submitted`) events directly into the Wave 26 6-gate control plane (Read-Only Test Lock, PoV 3-Gate, Fail-Closed PR Readiness, Non-Shadow Stack, Asymmetric Risk Classifier, Incremental Trust Ladder, 4-Role SoD Four-Eyes, and 5-link BACEN `in-toto`/SLSA attestations), publishing fail-closed `pvs/pr-governance` GitHub Check Runs and Markdown evidence-dossier PR comments via `GitHubAppClient`.
  - **GitOps Runtime Shield Manifest Compiler (`src/product_value_system/fabric/runtime_shield_manifests.py`, `GET /api/v1/pr-governance/runtime-shields/{shield_id}/manifest`)**: Compiles signed `RuntimeShieldPolicy` records into injection-safe deployable manifests for **Cilium Tetragon (`TracingPolicy` CRD)**, **Falco Rules YAML**, **Istio/Envoy (`AuthorizationPolicy`)**, and **AWS WAFv2 JSON**, enforcing audit/count-only actions in `draft`/`log_and_pass`, blocking only in `enforce`, and no-op retirement in `retired_after_patch`, paired with one-click export in `/pr-governance`.
  - **Live Prometheus / OTel PromQL Statistical ACA Collector (`src/product_value_system/fabric/prometheus_aca.py`, `POST /api/v1/pr-governance/waves/{wave_id}/aca/live`)**: Added SSRF-hardened (`validate_outbound_url`) PromQL range-query collector feeding live baseline vs. canary `p99` latency and `5xx` error series into `StatisticalCanaryAnalyzer` (Mann-Whitney U + Welch's t + Cohen's d) with HMAC-SHA256-signed Flagger / Argo Rollouts rollback webhook notifications.
  - **4 Curated Read-Only MCP Governance Tools (`src/product_value_system/api/mcp_governance_tools.py`)**: Registered `pvs.context.cross_repo_blast_radius`, `pvs.pr_governance.evaluate_readiness`, `pvs.pr_governance.trust_mode`, and `pvs.eval.open_outcome_verify` on `MCPGateway` under Progressive Discovery, Cedar authorization, and secret/PII redaction for external coding agents (Claude Code, Cursor, Codex, Warp, Copilot).
  - **CLI `pvs pr-gov` & Reusable GitHub Actions Gate (`src/product_value_system/cli/pr_gov_commands.py`, `.github/workflows/pvs-pr-governance-reusable.yml`)**: Added 4 CI/auditor subcommands (`triage-sarif`, `check-readiness`, offline `verify-attestation`, and `export-shield`) plus a SHA-pinned Node 24 `workflow_call` reusable workflow defaulting safely to `mode: observe_only`.
  - **Real Browser Playwright E2E Coverage for Waves 25–27 (`web/e2e/platform.spec.ts`, `web/e2e/oidc.spec.ts`)**: Added Chromium E2E Tests `18` (`/calibration` anti-anchoring blind review unlock & Measurement Science) and `19` (`/pr-governance` 4-tab console, GitOps Tetragon manifest export, Healthy ACA, and blind audit sync to `/calibration`), and extended `OIDC-02` to verify least-privilege `viewer` RBAC (`HTTP 403`) on `/pr-governance` and `/calibration` under live RS256 JWKS verification.

### Security

- **Least-Privilege RBAC Enforcement on Mutating PR Governance Routes (`src/product_value_system/api/routes/pr_governance.py`)**: Enforced explicit `runs:read` / `runs:write` permission checks across all PR governance endpoints so read-only OIDC `viewer` personas receive fail-closed `HTTP 403` on mutations.
- **Zero-Vulnerability Web Dependency Patch (`web/package-lock.json`)**: Resolved `GHSA-2xrw-5p2q-h55j` (`js-yaml` uncontrolled resource consumption via `@redocly/openapi-core`), restoring `npm audit` to `0 vulnerabilities`.

### Changed

- **OpenAPI 3.x & Staging Verifier Parity (`web/openapi.json`, `web/src/lib/api/openapi.generated.ts`, `scripts/verify-staging-stack.py`)**: Expanded OpenAPI schema from `183` to `187` paths, regenerated typed frontend contracts, and updated `verify-staging-stack.py` to report Alembic `019` (`60/60 FORCE RLS`) and verify live `/api/v1/calibration/metrics` and `/api/v1/pr-governance/overview` through the Dex OIDC AEAD BFF.

## [7.4.0] - 2026-12-30

### Added

- **Banking-Scale Agentic PR Remediation & Governance Control Plane (Wave 26A–26E)**:
  - **Pre-PR Reachability Funnel & Campaign Throttler (`src/product_value_system/fabric/remediation_funnel.py`)**: Added `PrePRReachabilityFunnel` and `CampaignThrottler` filtering 70–95% of scanner noise into auditable `Tier 0` deferrals (zero PRs opened) with re-evaluation triggers, segregating `unanalyzed` legacy findings (COBOL/reflection) into a dedicated inspection queue, and throttling PR creation to real engineering review capacity.
  - **Parallel Runtime Containment Shields (`src/product_value_system/fabric/runtime_shield.py`)**: Added `RuntimeShieldController` and HMAC-SHA256-signed `RuntimeShieldPolicy` (`ebpf_tetragon`, `ebpf_falco`, `waf_virtual_patch`, `api_gateway_rule`, `feature_flag_kill`) operating through `draft -> log_and_pass -> enforce -> retired_after_patch` with MTTD and Time-to-Contain tracking.
  - **PoV 3-Gate Contract, Fail-Closed PR Readiness & Multi-Language Read-Only Test Lock (`src/product_value_system/fabric/pov_and_readiness.py`, `src/product_value_system/fabric/verification_guards.py`)**: Added `PoVVerificationContract` (fail pre-patch -> pass post-patch -> suite green + differential fuzz in secretless isolated sandbox), `PRReadinessGate` (rejecting missing/skipped checks, `collected == 0`, `|| true` maskers, empty diffs, and stale SHAs), `ReadOnlyTestLockGuard` across Python, TypeScript, Java (`@Disabled`/`@Ignore`), Go (`t.Skip`), and Rust (`#[ignore]`), and `AntiOverEngineeringGuard`.
  - **Asymmetric 4-Tier Risk Classifier, Incremental Trust Ladder & 4-Role Cryptographic SoD (`src/product_value_system/fabric/risk_tier_engine.py`, `trust_ladder.py`, `sod_enforcer.py`)**: Added `AsymmetricRiskClassifier` (`Tiers 0–3`) enforcing upward-only AI escalation with immutable Tier-3 regulatory floors (auth, crypto, Pix/STR/RSFN/payments, LGPD, migrations, high-fanout shared libs, CI/CD, `AGENTS.md`, input-validation CWEs), pure-stdlib logistic `IncidentCalibratedRiskModel`, `TrustLadderController` (`Mode 0 Observe-Only` safe default -> `Mode 1 Advisory` -> `Mode 2 Guarded Tier-1 Auto-Merge` -> `Mode 3 Fleet Autonomy`) with instant Circuit Breaker demotion, and `SegregationOfDutiesEnforcer` across `Requester`, `Implementer`, `Independent Approver(s)` (mandatory Four-Eyes on Tier 3), and `Deployer`.
  - **Non-Shadow Behavioral Verification Stack & Cross-Repo Coordination Graph (`src/product_value_system/fabric/non_shadow_verifier.py`, `context_graph/models.py`, `context_graph/engine.py`)**: Added 7-layer `NonShadowVerificationStack` (Offline Differential Oracle, Legacy Characterization Gate, Mutation-Guided JiTTest + precision assessor, 4-Invariant Security PBT, Pact `can-i-deploy`, DLP-verified Record-and-Replay rejecting unmasked CPF/cards/secrets, and `FlakyTestQuarantineTracker`) plus cross-repo `proven` vs. `inferred` dependency edges and `shared_lib_fanout` analysis.
  - **Fleet Canary Wave Rollout, Pure-Stdlib Statistical ACA & 5-Link BACEN Attestations (`src/product_value_system/fabric/canary_wave_controller.py`, `src/product_value_system/compliance/pr_attestation.py`)**: Added pure-stdlib Mann-Whitney U, Welch's t-test, and Cohen's d `StatisticalCanaryAnalyzer`, `FleetWaveRolloutOrchestrator` halting downstream waves on correlated degradation with Loop 5 rule seeds, and `PRAttestationIssuer` generating signed 5-link `in-toto` Statement v1 / SLSA bundles with 5-year WORM retention metadata (`CMN-4893-2021`, `CMN-5274-2025`, `BCB-538-2025`, `SOX-ITGC`, `PCI-DSS-6.4`, `ISO-27001-A5.3-A8.32`, `EU-DORA`).
  - **Multi-Tenant Persistence & Alembic `019` FORCE RLS (`alembic/versions/019_wave26_pr_governance_rls.py`, `src/product_value_system/persistence/pr_governance_store.py`)**: Added 5 tenant-scoped tables (`pr_remediation_intake`, `pr_governance_decisions`, `repo_trust_maturity`, `pr_attestation_ledger`, `fleet_rollout_waves`) with fail-closed PostgreSQL 16 `FORCE ROW LEVEL SECURITY` (`60/60` RLS tables covered) and dual SQLite/PostgreSQL `asyncpg` parity.
  - **FastAPI PR Governance Router, Web Portal Console (`/pr-governance`) & Wave 25 Blind Audit Bridge (`src/product_value_system/api/routes/pr_governance.py`, `web/src/app/pr-governance/page.tsx`)**: Mounted 10 authenticated endpoints under `/api/v1/pr-governance/*` (`183` OpenAPI paths synced), added 4-tab `/pr-governance` console + `/approvals` summary link + automated weekly stratified PR audit sampling bridged directly into Wave 25 `/calibration` blind human review.

### Changed

- **Cross-Family Review Harness & Hybrid LST Blueprint (`review_harness.py`, `blueprint.py`, `green_lane.py`)**:
  - Upgraded `ReadOnlyReviewHarness` with cross-family model independence verification, adversarial pre-comment self-check, and Google Tricorder `<10%` effective false-positive (`down + ignored`) rule auto-disabling.
  - Upgraded `AutonomousBuildBlueprint` to execute deterministic LST transforms (OpenRewrite/GritQL/Piranha) before invoking LLM edits under a strict `max_ci_rounds <= 2` cap.
  - Updated live PostgreSQL 16 RLS parity registries from `55` to `60` tables (`scripts/day2-ops-verify.py`, `scripts/verify-staging-stack.py`, `.github/workflows/ci.yml`, `tests/integration/test_postgres_rls_live.py`, `tests/unit/test_wave23_zero_grade_e_and_day2_ops.py`, `tests/unit/test_wave9_p0_stabilization.py`).

### Fixed

- **In-Memory SQLite Connection Lifecycle in `CalibrationStore` (`src/product_value_system/persistence/calibration_store.py`)**:
  - Replaced 8 raw `conn.close()` calls in `finally:` blocks with `self._close_if_file(conn)` so `:memory:` SQLite calibration stores never close their shared in-memory database across sequential requests.

## [7.3.0] - 2026-12-29

### Added

- **EverydayBench Measurement Science & Open-Outcome Eval Engine (Wave 25 — inspired by Stanford `arXiv:2611.25146`)**:
  - **Anti-Overclaim Live Source Grounding (`src/product_value_system/security/misinformation/fact_checker.py`)**: Added `SourceGroundingVerifier`, `SourceDocument`, `ClaimWithCitation`, `GroundedClaimRecord`, `EvidenceDecayReport`, and `ORDINAL_GROUNDING_SCORE`, distinguishing `matched`, `partial_match` (`overclaim`), and `not_matched` (`contradicts`, `not_on_page`, `no_source`), handling `source_access_blocked` as explicitly non-veto, and measuring temporal evidence decay via `compare_grounding_freshness()`.
  - **Three-Route Open-Outcome Evaluator & Regulated PDLC Pack (`src/product_value_system/evaluation/open_outcome_evaluator.py`)**: Added `OpenOutcomeSpec`, `SuccessCriterion` (`explicit` / `implicit` / `trap`), `RubricComponentSpec` (`1/3/5` anchor rubric), `CrossArtifactConsistencyChecker`, `OpenOutcomeEvaluator` (zero score on format violation, strict completion gate `overall_score >= 0.85` AND `min_component_score >= 3`, pure-stdlib Spearman rank sensitivity sweep `run_sensitivity_sweep()`), and `build_regulated_pdlc_benchmark_pack()` (4 curated financial-services / regulated PDLC tasks covering Bacen/LGPD, ZDR data residency, small-denominator stats, and gVisor/Draft-PR safety traps).
  - **11-Class Failure-Mode Trace Auditor & Loop 5 HITL Proposals (`src/product_value_system/evaluation/failure_mode_auditor.py`)**: Added canonical 11-class `FailureModeType` taxonomy, `TraceRecord`, `TraceChannelSearchTool` (Step 3a + strict Step 3b re-reading rejecting generic disclaimers -> `IN_FILES` / `CONSIDERED` / `SEEN_ONLY` / `ABSENT`), `FailureModeTraceAuditor`, `summarize_deductions_per_100()`, and `compile_retrospective_rule_proposals()`.
  - **Judge Measurement Science Suite (`src/product_value_system/evaluation/judge_calibration.py`)**: Added `compute_linearly_weighted_kappa()` (Cohen 1968 ordinal weighted kappa), `SeededFaultCase` / `run_seeded_fault_validation()` (4 fault classes + unmodified control), and `measure_repetition_stability()` (within-trace SD across reruns).
  - **Cost-Completion Pareto Frontier & Two-Step Packaging (`src/product_value_system/routing/pareto_frontier.py`)**: Added `CostCompletionFrontierTracker` (Pareto-optimal harness/model/effort frontier, task-category recommendations, and `detect_non_monotonic_effort()` anomaly detection) and `package_outcome_two_step()` (`resume_trajectory`-style schema validation + targeted repair turns).
  - **Multi-Tenant Calibration Persistence & PostgreSQL 16 `FORCE RLS` (`alembic/versions/018_wave25_everydaybench_calibration_rls.py`, `src/product_value_system/persistence/calibration_store.py`)**: Added Alembic linear migration `018` (`ab1234567890 -> bc2345678901`) creating 4 tenant-scoped tables (`open_outcome_eval_runs`, `failure_mode_deductions`, `calibration_sessions`, `blind_human_annotations`) with fail-closed `FORCE ROW LEVEL SECURITY` (`55/55` PG16 RLS tables covered), dual SQLite (`asyncio.to_thread` + `RLock`) / PostgreSQL `asyncpg` store parity, and server-side anti-anchoring redaction locking AI verdicts until human review completes.
  - **FastAPI Calibration & Open-Outcome Routes (`src/product_value_system/api/routes/calibration.py`)**: Mounted 8 authenticated, rate-limited endpoints under `/api/v1/calibration/*` and `/api/v1/evals/open-outcome/*` in `app_factory.py`, allowlisted in `web/src/lib/auth/proxy-allowlist.ts`, and synced across `web/openapi.json` (`173` paths) and `web/src/lib/api/openapi.generated.ts`.
  - **Blind Human Calibration Workbench (`/calibration`) in Web Portal**: Added `web/src/app/calibration/page.tsx`, `BlindReviewWorkbench.tsx` (keyboard shortcuts `1–3` / `1–5`, `1/3/5` rubric anchors, `TRAP` badges, anti-anchoring locked AI verdict panel, live Weighted kappa reveal), `MeasurementScienceDashboard.tsx` (Weighted kappa KPIs, seeded-fault validation table, non-monotonic effort banner, 11-class failure-mode bars, Loop 5 HITL proposals, Cost-Completion Pareto frontier), and full unit/component test suites (`tests/evaluation/test_wave25_everydaybench.py`, `web/src/__tests__/calibration-workbench.test.tsx`).

### Changed

- **PostgreSQL 16 RLS Parity & Code Complexity Governance**:
  - Updated live RLS and Day-2 Ops verification parity registries from `51` to `55` tables (`scripts/day2-ops-verify.py`, `scripts/verify-staging-stack.py`, `.github/workflows/ci.yml`, `tests/integration/test_postgres_rls_live.py`, `tests/unit/test_wave23_zero_grade_e_and_day2_ops.py`, `tests/unit/test_wave9_p0_stabilization.py`).
  - Refactored `compute_cohens_kappa` (`CC 17 -> 9`) and kept all new/modified Wave 25 functions at `CC <= 15`, reducing repository-wide `complex(>15)` functions from `75` to `74` with zero Grade-E functions across `6,101` analyzed functions (`config/quality_baseline.json`).

## [7.2.0] - 2026-12-26

### Added

- **Live Staging Stack Verification Harness & Standalone Observability Configs**:
  - Added standalone staging configs `deploy/otel-collector-staging.yaml` (OTLP gRPC `:4317`, HTTP `:4318`, Prometheus `:8889`, health check `:13133`) and `config/prometheus/prometheus-staging.yml` (scraping `pvs-api:8000`, `otel-collector:8889`, and `prometheus:9090`).
  - Added end-to-end live staging verifier `scripts/verify-staging-stack.py` and contract suite `tests/operations/test_staging_stack.py` validating PostgreSQL 16 + Alembic `51/51 FORCE RLS`, Dex OIDC PKCE + Zero-Token AEAD BFF, live OTel/Prometheus/Grafana provisioning, ChatOps HMAC signature enforcement, AES-256-GCM DR backup/tamper/restore drill, and `ModelGateway` inference readiness.
- **Reference Enterprise Open-Core Plugin (`src/product_value_system/plugins/`)**:
  - Added `EnterpriseSignedHeaderAuthAdapter` (`AuthPort` with HMAC-SHA256 assertion verification and IdP group-to-tenant/role mapping), `EnterprisePolicyAdapter` (`PolicyPort` wrapping Cedar with tenant quarantine & action deny overrides), `EnterpriseHashChainedAuditAdapter` (`AuditPort` with tamper-evident SHA-256 hash chaining + SIEM sink), and `EnterprisePluginBundle` (`build_enterprise_reference_bundle`) with end-to-end `create_production_app` integration tests (`tests/architecture/test_enterprise_reference_plugin.py`).
- **OpenAPI Generated Typed Web Contract & Spec Studio Modularization (`OPP-09`)**:
  - Generated `web/src/lib/api/openapi.generated.ts` from `web/openapi.json` via `openapi-typescript` and added `web/src/lib/api/typed-contract.ts` (`ApiPaths`, `ApiJsonResponse`, `ApiJsonRequestBody`, `typedProxyGet`, `typedProxyPost`, `CORE_CONTRACT_PATHS`) with contract tests (`web/src/__tests__/openapi-contract-types.test.ts`).
  - Modularized `web/src/app/specs/page.tsx` by extracting `SpecHelpers.ts`, `FourAgentReviewPanel.tsx`, and `SpecInterviewAndEvalPanels.tsx` into `web/src/components/specs/`.
- **Google ML Test Score Invariant Suite (`OPP-10`)**:
  - Added `tests/ml/test_ml_test_score.py` verifying fixed-seed determinism, Thompson Sampling optimal-arm convergence & low regret, atomic state persistence & corrupt-JSON fallback, UCB1 reward monotonicity & `<10ms` p95 serving latency SLA, DBSCAN `ThemeClusterer` permutation invariance, and `CausalAttributionModel` DiD/PSM synthetic effect recovery.

### Changed

- **Architectural Cycle Reduction (`11 -> 5` Bidirectional Package Cycles)**:
  - Extracted pure model protocol & data types into `src/product_value_system/core/model_types.py` (breaking `adapters <-> caching` and `adapters <-> routing`) and canonical specialist agent descriptors into `src/product_value_system/core/agent_catalog.py` (breaking `compliance <-> protocols`).
  - Relocated canonical implementations of `skill_eval.py` (`fabric/`), `worker.py` (`workflows/`), and `iptables_manager.py` + `network_filter.py` (`runtime/`) with 100% backwards-compatible `sys.modules` module-alias facades (breaking `evaluation <-> fabric`, `api <-> workflows`, and `runtime <-> sandbox`), tightening `MAX_BIDIRECTIONAL_PACKAGE_CYCLES = 5` in `tests/architecture/test_import_boundaries.py`.
- **Hardened Staging Compose & Fail-Closed OIDC Default Squad (`docker-compose.yml`, `Dockerfile`, `app_factory.py`)**:
  - Wired `PVS_OIDC_DEFAULT_SQUAD` (default empty / fail-closed) into `OIDCGroupMappingConfig`, switched `pvs-api` OTLP export to gRPC (`http://otel-collector:4317`, `OTEL_EXPORTER_OTLP_INSECURE=true`), mounted Grafana datasource/dashboard provisioning, added `pvs-worker` process healthcheck, and included `LICENSE` in `Dockerfile` for clean PEP 639 wheel builds.
- **Raised CI Branch Coverage Floors (`.github/workflows/ci.yml`, `Makefile`)**:
  - Raised repo-wide branch coverage gate from `75%` to `80%` (observed `87.4%`) and critical security/auth/policy branch coverage gate from `85%` to `90%` (observed `95.5%`).
- **Web Portal Dependencies Zero-Vulnerability Upgrade (`web/package.json`, `web/package-lock.json`)**:
  - Upgraded `vitest` (`^5.1.2`), `jsdom` (`^31.3.0`), `vite` (`^7.0.0`), `@vitejs/plugin-react` (`^5.1.0`), and scoped `minimatch` overrides (`3.1.5` / `5.1.9` / `11.0.27`), resolving all 6 open Dependabot alerts (`npm audit`: `0 vulnerabilities`).

### Fixed

- **Regex-Only Secret Scanner Password False Positives (`src/product_value_system/security/hybrid_detector.py`)**:
  - Filtered non-secret code expressions (`password=password`, `self.password = password`, `cfg.get("password")`) and known placeholders in `_detect_regex`, eliminating all 5 pre-existing `--regex-only` false positives in `src/product_value_system/caching/` while preserving full detection of real credentials.

## [7.1.1] - 2026-12-26

### Fixed

- **Clean-Venv Wheel Packaging Completeness (`pyproject.toml`, `requirements.lock`)**:
  - Declared `prometheus-client>=0.20` (imported by `metrics/devx_tracker.py` via `orchestrator/controller.py`) and `cryptography>=42.0` (imported by `persistence/disaster_recovery.py` via `persistence/__init__.py`) in `[project].dependencies` and pinned `cryptography` in `requirements.lock`, ensuring minimal `pip install product-value-system` installs execute `pvs --version` and core imports with zero missing dependencies while preserving Slim ASGI Boot.

## [7.1.0] - 2026-12-26

### Added

- **Immutable Signed Release Supply-Chain Pipeline (`.github/workflows/release.yml`, `scripts/build-release-notes.py`)**:
  - Added automated tag-triggered (`v*`) release pipeline publishing all 5 Zero-CVE hardened container images (`product-value-system`, `pvs-web`, `pvs-sandbox-python`, `pvs-sandbox-typescript`, `pvs-agent-sandbox`) to **GitHub Container Registry (GHCR)** after a blocking Trivy `CRITICAL,HIGH` CVE gate.
  - Added **Sigstore Cosign keyless OIDC signing** (`cosign sign --yes` on every GHCR `@sha256:` image digest; `cosign sign-blob --yes --bundle *.sigstore.json` on Python sdist/wheel and `SHA256SUMS.txt`) and **SLSA Build Provenance attestations** (`actions/attest-build-provenance@v4.2.2`, including `push-to-registry: true` for GHCR images and `subject-checksums` for release artifacts).
  - Attached all Python distributions (`.whl`, `.tar.gz`), Cosign `.sigstore.json` bundles, 10 CycloneDX + SPDX SBOMs across all 5 images, `container-digests.txt`, and `SHA256SUMS.txt` to immutable GitHub Releases with copy-paste `cosign verify` and `gh attestation verify` instructions.
  - Added opt-in **PyPI / TestPyPI OIDC Trusted Publishing** (`pypa/gh-action-pypi-publish@v1.14.3` gated behind `vars.ENABLE_PYPI_PUBLISH` / `vars.ENABLE_TESTPYPI_PUBLISH`) with isolated `dist/` vs `signatures/` artifact paths.
  - Added contract test suite `tests/operations/test_release_supply_chain.py`.
- **GitHub Repository Governance & Live Diátaxis Docs Portal**:
  - Enabled **GitHub Pages** (`gh-pages` branch) serving the Sphinx+MyST documentation portal at `https://vfcarida.github.io/AI-Native-Product-Value-System/`.
  - Enabled **Dependabot Vulnerability Alerts** and **Automated Security Updates**, plus active GitHub Repository Rulesets protecting `main` (blocking force-push/deletion, requiring 6 CI/CodeQL/Trivy checks and PR review for non-admins) and immutable `v*` release tags.

### Changed

- **PEP 639 Modern Packaging Metadata (`pyproject.toml`)**:
  - Migrated `project.license` from the deprecated TOML table + license classifier to PEP 639 SPDX expression (`license = "Apache-2.0"`, `license-files = ["LICENSE"]`, `setuptools>=77.0`), achieving zero `SetuptoolsDeprecationWarning` and passing `twine check --strict`.
  - Updated `[project.urls]` with live GitHub Pages `Documentation`, `Homepage`, and `Changelog` links.
- **Least-Privilege SBOM Permissions (`.github/workflows/security-scan.yml`)**:
  - Tightened `sbom-generation` job permissions from `contents: write` to `contents: read` after migrating tag release attachment to `.github/workflows/release.yml`.

## [7.0.10] - 2026-12-25

### Fixed

- **Terraform EKS CD OIDC Guard (`.github/workflows/terraform-eks-cd.yml`)**:
  - Gated the Stage 2 `terraform-plan` job behind `(vars.AWS_TERRAFORM_PLAN_ROLE_ARN != '' && vars.TF_STATE_BUCKET != '') || github.event_name == 'workflow_dispatch'` (matching `.github/workflows/infrastructure.yml`), so pushes modifying workflow files without AWS OIDC bootstrap variables keep HCL/fmt/secret validation green while manual dispatches still fail fast with bootstrap instructions.
- **Web Portal Dependabot Grouping & Major Hold (`.github/dependabot.yml`)**:
  - Grouped `/web` npm `minor` and `patch` updates into a single `web-minor-and-patch` weekly PR and ignored routine `version-update:semver-major` jumps (Next.js 16, Vitest 4/5, TypeScript 7, ESLint 10, jsdom 27+, `@types/node` 26) until planned framework migrations, while keeping automated Dependabot security alerts active.

## [7.0.9] - 2026-12-25

### Fixed

- **Scheduled Pact Live Contract Gate & P0 Alert Deduplication (`.github/workflows/contract-tests.yml`)**:
  - Gated scheduled live provider verification (`provider-verification`) behind explicit repository variable opt-in (`vars.ENABLE_LIVE_CONTRACT_TESTS == 'true'`) and `workflow_dispatch` (`inputs.run_live == true`), eliminating daily false-positive `[P0] Live Pact contract verification failed` spam when external LLM credentials are not configured in CI.
  - Updated live verification installation to `pip install -e ".[dev,bedrock,anthropic]"` and deduplicated automated P0 issue reporting so repeat failures comment on the existing open provider issue instead of opening duplicates.
- **Dependabot Noise Control (`.github/dependabot.yml`)**:
  - Added targeted `ignore:` rules for intentional version holds (`mutmut >= 3.0.0` incompatible with v2 mutation CLI/cache, `jsdom` semver-major pending Vitest 4 migration, `node` semver-major standardized on Node.js 24 LTS across Dockerfiles, and `hashicorp/*` Terraform provider majors deferred to a dedicated EKS IaC migration).

### Changed

- **Repo-Wide GitHub Actions Migration to Node 24 (`node24`) SHA-Pinned Releases (`.github/workflows/*.yml`, `tests/deployment/test_canary_config.py`)**:
  - Upgraded 165 external GitHub Action references across 24 workflows to verified `node24` 40-char commit SHAs (`actions/checkout@v7.0.1`, `actions/setup-python@v7.1.0`, `actions/setup-node@v7.2.0`, `actions/upload-artifact@v7.0.2`, `actions/download-artifact@v8.0.2`, `actions/cache@v6.1.0`, `actions/github-script@v9.0.0`, `actions/stale@v11.0.0`, `actions/first-interaction@v3.1.0` with updated snake_case inputs, `azure/setup-helm@v5.1.0`, `azure/setup-kubectl@v5.2.0`, `azure/k8s-set-context@v5.0.2`, `docker/setup-buildx-action@v4.4.1`, `docker/login-action@v4.8.0`, `docker/build-push-action@v7.4.0`, `softprops/action-gh-release@v3.1.1`, `github/codeql-action@v4` `codeql-bundle-v2.27.7`, `hashicorp/setup-terraform@v4.0.1`, `anchore/sbom-action@v0.24.4`, `aws-actions/configure-aws-credentials@v6.3.3`, and `helm/kind-action@v1.15.2`), eliminating all `Node.js 20 is deprecated` runner warnings across CI.
  - Generalized the pinned `actions/checkout` SHA assertion in `tests/deployment/test_canary_config.py` to verify 40-char commit SHA pinning rather than a hardcoded historical commit hash.

## [7.0.8] - 2026-12-24

### Fixed

- **Reusable Workflow `workflow_call` Inputs, Secrets & Concurrency Isolation (`.github/workflows/eval-gate.yml`, `.github/workflows/security-scan.yml`, `.github/workflows/ci.yml`)**:
  - Declared `agent`, `fast`, and `live_provider` under `workflow_call.inputs` in `eval-gate.yml` (matching `workflow_dispatch.inputs` and all `${{ inputs.* }}` expressions) and passed `secrets: inherit` from `ci.yml`.
  - Scoped reusable workflow `concurrency.group` keys (`eval-gate-${{ github.workflow }}-${{ github.ref }}` and `security-scan-${{ github.workflow }}-${{ github.ref }}`) so nested `workflow_call` invocations never collide with their parent caller workflow concurrency group (`CI-refs/heads/main`).

## [7.0.7] - 2026-12-24

### Fixed

- **7x Faster Sandbox Egress Rule Generation & RFC 2308 Negative DNS Caching (`src/product_value_system/sandbox/network_filter.py`)**:
  - Added RFC 2308 negative DNS caching in `NetworkFilter._resolve_domain()` so unresolvable allowlist hosts no longer trigger repeated `ThreadPoolExecutor` spawns and warning log spam during steady-state rule generation.
  - Added fast-path token splitting in `_validate_iptables_command()` (preserving `shlex.split` for quoted/escaped arguments), early CIDR short-circuiting in `_is_ip_or_cidr()` (eliminating ~40 `ValueError` exceptions per invocation), and hoisted `DEBUG` logging check outside the container command loop, cutting steady-state setup p50 latency from `7.2ms` to `<1.0ms` even under `--cov-branch`.

## [7.0.6] - 2026-12-24

### Fixed

- **Portable `yaml.safe_load` Caching in Zero-Trust Sandbox Auditor (`src/product_value_system/sandbox/zero_trust.py`)**:
  - Replaced direct `yaml.CSafeLoader` instantiation (which triggered `ConstructorError: could not determine a constructor for the tag None` under `PyYAML 6.0.5` on Linux) with portable `yaml.safe_load()` backed by a file `(path, mtime_ns, size)` `functools.lru_cache` and fast `kind: DaemonSet` check (`~5ms` warm / `~35ms` cold, well under `<50ms` even under `--cov-branch`).

## [7.0.5] - 2026-12-24

### Fixed

- **Dual MADR + `ADRManager` Parity & Sphinx `-W` Link Hygiene (`docs/adr/ADR-0007..0009.md`)**:
  - Restored line-1 YAML frontmatter (`status`, `date`, `decision-makers`) on `ADR-0007`, `ADR-0008`, and `ADR-0009` while preserving full `ADRManager` sections (`Alternatives Considered`, `Consequences`, `Validation`, `Metadata`), and fixed the `ADR-0007` migration reference to `alembic/versions/017_wave24_force_rls_and_legacy_tenancy.py` so `Community Health`, `Documentation` (`sphinx -W`), `test_adr_manager.py`, and `test_task07_open_core_ports_and_adrs.py` all pass with zero warnings.
- **Diagnostics Minimal-Install Safety (`src/product_value_system/diagnostics/health_checks/integration_checks.py`, `.github/workflows/diagnostics.yml`)**:
  - Made `OutcomeTrackerService` lazy-imported inside `OutcomeTrackerIntegrationCheck.check()` (emitting an actionable warning instead of `ModuleNotFoundError: No module named 'pandas'` on minimal installs) and added `docs,eval` extras to `.github/workflows/diagnostics.yml`.
- **C-Accelerated Safe YAML Parsing (`src/product_value_system/sandbox/zero_trust.py`)**:
  - Instantiated `yaml.CSafeLoader` directly (without calling `yaml.load`) inside `_yaml_load()` / `_yaml_load_all()`, keeping `ZeroTrustSandboxAuditor.audit()` well under the `<50ms` latency budget even under `--cov-branch` instrumentation while maintaining 100% AST security posture compliance.

## [7.0.4] - 2026-12-24

### Fixed

- **Zero-CVE Container Hardening Across All 5 Images (`Dockerfile`, `web/Dockerfile`, `deploy/docker/Dockerfile.sandbox-python`, `deploy/docker/Dockerfile.sandbox-typescript`, `docker/agent-sandbox/Dockerfile`, `.github/workflows/security-scan.yml`)**:
  - Updated `security-scan.yml` Trivy and SBOM builds to target the production `--target runtime` stage instead of `ci-dev`.
  - Stripped package managers (`pip`, `ensurepip`, `npm`, `yarn`, `corepack`) from final production/sandbox runtime layers (CIS Docker 4.3), eliminating `pip._vendor` `setuptools==70.3.0` (`CVE-2025-47273`) and `npm`-bundled `node-tar` / `cross-spawn` / `glob` CVEs while keeping `--target ci-dev` intact via `COPY --from=builder-prod /opt/venv /opt/venv`.
  - Upgraded `deploy/docker/Dockerfile.sandbox-typescript` from EOL `node:20-slim` (Bookworm) to `node:24-slim` (Trixie) with `apt-get upgrade -y`, bumped `requests==2.32.5` in `Dockerfile.sandbox-python`, and added `apk upgrade --no-cache` to `web/Dockerfile` (`0` HIGH / `0` CRITICAL CVEs across all 5 images verified by Trivy).
- **Alembic In-Process Logging Preservation (`alembic/env.py`)**:
  - Passed `disable_existing_loggers=False` to `logging.config.fileConfig(...)`, preventing programmatic Alembic runs from permanently disabling already-imported `product_value_system.*` loggers in production and restoring `caplog` capture across all downstream security, policy, adapter, and budget tests.
- **Full Non-Live CI Suite & ADR / Diagnostics / Cache Parity (`.github/workflows/ci.yml`, `docs/adr/`, `src/product_value_system/diagnostics/`, `tests/`)**:
  - Added `devx,docs,vault,feature-flags` extras to `Full Non-Live Test Suite & Coverage` in `ci.yml` (`prompt_toolkit`, `sphinx`, `hvac`, `websockets`).
  - Upgraded `ADR-0007`, `ADR-0008`, and `ADR-0009` in `docs/adr/` to the full canonical `ADRManager` template (numbered alternatives, structured consequences, implementation plan, validation checklist, and YAML metadata block).
  - Updated `ZeroTrustNetworkPolicyCheck` in `diagnostics/health_checks/network_checks.py` to accept the hardened `169.254.0.0/16` link-local block (as well as `169.254.169.254/32`).
  - Aligned `tests/security/test_hybrid_secret_detector.py` (`"regex"` backend name) and `tests/unit/caching/test_redis_cache.py` (explicit `monkeypatch` of `REDIS_ASYNC_AVAILABLE=False` when testing missing-package fallback with `[caching]` installed).

## [7.0.3] - 2026-12-24

### Fixed

- **PostgreSQL 16 Context Graph Schema Parity (`src/product_value_system/persistence/postgres_idp_graph_stores.py`)**:
  - Aligned `upsert_nodes()` and `upsert_edges()` SQL column names (`metadata_json` -> `metadata`) with Alembic migration `009_ai_fabric_context_and_tenancy.py`, fixing the final failing test in live PostgreSQL 16 + `FORCE RLS` CI (`48/48` passing).
- **Container CVE Remediation (`Dockerfile`, `deploy/docker/Dockerfile.sandbox-python`, `docker/agent-sandbox/Dockerfile`)**:
  - Upgraded `setuptools>=78.1.1` across production and sandbox images, resolving Trivy HIGH `CVE-2025-47273` (`0` HIGH/CRITICAL container CVEs).
- **Helm v4 Strict Chart Rendering (`deploy/helm/product-value-system/`, `.github/workflows/ci.yml`)**:
  - Guarded optional `.Values.runtime` / `.Values.runtime.overhead` lookups in `templates/gvisor-runtime-class.yaml`, fixed Service selector indentation (`nindent 4`) in `templates/otel-collector.yaml`, and passed `--kube-version 1.30.0` to `helm template` under Helm v4.
- **Clean-Venv Extras, Workflow Permissions & Security Test Alignment (`pyproject.toml`, `.github/workflows/deploy-hardened.yml`, `src/product_value_system/sandbox/zero_trust.py`, `tests/`)**:
  - Added `python-multipart>=0.0.9` to `[api]` and `[dev]` (unblocking Playwright OIDC mock IdP server) and `jinja2>=3.1.0` + `msgpack>=1.0.0` to `[dev]` (unblocking `Community Health` and full 5,295-test collection).
  - Added `actions: read` to `deploy-hardened.yml`'s `security-gate` caller permissions for nested `sast-scan`.
  - Restored `yaml.safe_load` / `yaml.safe_load_all` in `sandbox/zero_trust.py` for zero AST security posture violations, and aligned Presidio optional-import, IMDS `/16`, least-privilege `security-scan.yml` permissions, and SHA-pinned CodeQL assertions across `tests/security/` and `tests/operations/`.

## [7.0.2] - 2026-12-24

### Fixed

- **GitHub Actions Workflow Startup & Action Resolution (`.github/workflows/`)**:
  - Restored missing step name in `ci.yml` (`Run pvs doctor`), eliminating duplicate `run:` YAML key.
  - Replaced invalid job-level `env.*` expressions inside `name:` / `environment:` / job `env:` across `backup.yml`, `deploy.yml`, and `progressive-deploy.yml` with `inputs.*` expressions, and added duplicate-key & job-level `env.*` invariants to `tests/security/test_supply_chain_hygiene.py`.
  - Granted `contents: write` on `deploy-hardened.yml`'s `security-gate` caller job to satisfy `security-scan.yml`'s `sbom-generation` permission contract.
  - Upgraded `aquasecurity/trivy-action` across `security-scan.yml` and `deploy.yml` from `v0.28.0` (broken upstream `setup-trivy@v0.2.1`) to SHA-pinned `v0.36.0`.
  - Removed empty-cache `cache: pip` from `contract-tests.yml`'s `can-i-deploy` job (`--no-cache-dir`), added `discovery` extra to `docs.yml` & `eval-gate.yml`, and ignored unfixed upstream `CVE-2026-137940` (`pillow 13.0.0`, transitive via optional `matplotlib`, unused `PIL.ImageMath`) in `pip-audit`.
- **Slim Imports, Golden Dataset Tracking, Terraform Formatting & Mutation Testing (`src/`, `tests/`, `.gitignore`, `.secretignore`, `infrastructure/terraform/`)**:
  - Made `scipy.stats` lazy with stdlib `math.erfc` fallback in `learning/outcome_tracker.py` and `sklearn.ensemble.IsolationForest` lazy with robust-z fallback in `security/data_poisoning/poison_detector.py`.
  - Added `!golden_datasets/build/` to `.gitignore` so `golden_datasets/build/dataset_v1.jsonl` is tracked alongside the other 4 stage datasets, and exempted Terraform provider hash lockfiles (`.terraform.lock.hcl`) in `.secretignore`.
  - Formatted `infrastructure/terraform/cloudwatch.tf` and `infrastructure/terraform/iam.tf` with canonical `terraform 1.9.8 fmt`.
  - Expanded `CapabilityGuard` assertions in `tests/security/test_task02_least_agency_and_taint.py` to kill surviving mutants (`>=75%` mutation gate).

## [7.0.1] - 2026-12-24

### Fixed

- **Clean-Venv Python Packaging & Slim Imports (`pyproject.toml`, `simulation/`, `routing/`, `security/`)**:
  - Moved `scipy.stats` import lazily inside `SimulationValidator.compare_distributions()` and added stdlib RNG fallbacks for `numpy` in `AdvancedRouter` and `ThompsonSamplingRouter`, ensuring `pvs doctor`, `docs.yml`, and `community-health.yml` run cleanly without optional scientific extras while preserving Slim ASGI Boot.
  - Added `prometheus-client>=0.20` to `[dev]` extras, guarded `boto3` via `pytest.importorskip("boto3")` in `tests/contracts/provider/test_verify_bedrock.py`, replaced `numpy.percentile` with pure Python in `tests/security/test_gvisor_performance.py`, and wrapped `yaml.safe_dump(...)` in `str(...)` in `fabric/initializer.py` for strict Linux `mypy` (`[no-any-return]`).
  - Updated `ZeroTrustSandboxAuditor` (`sandbox/zero_trust.py`) to accept both full link-local IMDS exclusion (`169.254.0.0/16`) and host-specific (`169.254.169.254/32`) policies and accelerated chart YAML loading with `CSafeLoader`.
- **PostgreSQL 16 Real-Infrastructure Test Parity (`persistence/postgres.py`, `tests/`)**:
  - Added `PostgresDatabase.initialize()` async alias delegating to `connect()`, aligned `tests/integration/test_postgres_rls_live.py`, and isolated `tests/platform/test_sprint1_foundation.py` from host `DATABASE_URL` / `PVS_DATABASE_URL` env vars during temporary SQLite Alembic verification.
- **Web Portal Lockfile Parity & Transitive Security Override (`web/package.json`, `web/package-lock.json`)**:
  - Fixed `jsdom` devDependency range (`^26.2.0` -> `^26.1.0`) to match `web/package-lock.json` (`26.1.0`) and npm registry availability, unblocking `Web Portal`, `Playwright E2E`, and `web/Dockerfile` builds.
  - Added npm `"overrides": { "postcss": "^8.5.35" }` to patch nested `next -> postcss <=8.5.22` advisories, bringing `npm audit --audit-level=high --omit=dev` to `0` vulnerabilities.
- **Helm, Terraform & GitHub Actions Workflows (`deploy/`, `.github/workflows/`)**:
  - Escaped Go template delimiters inside YAML comment in `deploy/helm/product-value-system/templates/slo/slo-canary-analysis.yaml`.
  - Removed unsupported `scheduling {}` block from `kubernetes_runtime_class_v1.gvisor` in `deploy/terraform/modules/eso-bootstrap/main.tf`.
  - Upgraded `ossf/scorecard-action` in `.github/workflows/scorecard.yml` from `v2.4.0` (`gcr.io`) to SHA-pinned `v2.6.0` (`ghcr.io`).
  - Eliminated invalid `secrets.*` references in job/step `if:` expressions across `backup.yml`, `rollback.yml`, `deploy.yml`, `progressive-deploy.yml`, `security-scan.yml`, and `deploy-hardened.yml`, fixed double-quoted `"prod"` expression syntax in `infrastructure.yml`, and locked both invariants in `tests/security/test_supply_chain_hygiene.py`.
  - Configured clean-venv extras in `ci.yml` (`test` & `security-and-governance`) and `docs.yml`, gated paid live `pvs eval` steps in `eval-gate.yml` behind explicit opt-in (`workflow_dispatch`, `mode == 'full'`, or `vars.ENABLE_LIVE_EVAL == 'true'`), and added `--clean-cache` isolation to `scripts/generate_mutation_report.py`.
- **Code Quality, Branch Coverage & Secret Scan Hygiene (`routing/`, `config/`, `scripts/`, `tests/security/`)**:
  - Refactored `AdvancedRouter._select_by_complexity`, `AdvancedRouter.route_with_fallback`, and `ContextualBanditRouter.select_model` to `CC <= 15` (reducing repo complex functions from `78` to `75` and SQALE debt from `136.96d` to `136.30d`).
  - Added `tests/security/test_auth_policy_edge_cases.py`, lifting critical auth/policy/capability branch coverage from `76.6%` to `>93%` (`>=85%` gate).
  - Updated `config/secret_detection_allowlist.yaml`, `config/quality_baseline.json`, and split synthetic benchmark probes in `scripts/run_benchmarks.py` for zero static secret-scan false positives.

## [7.0.0] - 2026-12-23

### Security

- **BREAKING — Zero-Trust Fail-Closed Web BFF & AEAD Session Cookies (`web/src/lib/auth/`, `web/src/app/api/proxy/`)**:
  - Replaced plaintext HMAC session cookies with **AES-256-GCM AEAD** (`v2.<iv>.<ct>.<tag>`) cookies; legacy unsigned/plaintext cookies are rejected.
  - Hardened `/api/proxy/[...path]` to fail closed with `HTTP 401` when unauthenticated (even if `PVS_API_KEY` is configured), permitting only credential-free `GET /health/*` probes.
  - Enforced OIDC `id_token` JWKS (`RS256`/`ES256`) signature, `iss`, `aud`, `exp`, and PKCE `nonce` validation, exact OIDC group matching (eliminating substring privilege escalation), fail-closed Same-Origin CSRF validation, untrusted `x-forwarded-host` rejection, open-redirect normalization, and Next.js 15 hardened CSP + HSTS middleware.
- **BREAKING — DNS-Resolved SSRF Guard & Least-Agency HITL Separation (`security/network_guard.py`, `security/capability_guard.py`, `api/routes/`)**:
  - Added DNS-resolution IP validation blocking loopback, RFC1918, link-local, and cloud metadata (`169.254.0.0/16`) across webhooks, Ocean pull, and self-service backends.
  - Enforced server-side `approver != requester` separation of duties across REST and ChatOps HITL webhooks (`POST /api/v1/fabric/chatops/webhook`), universal Cedar authorization across MCP and harness tool invocations, and CaMeL-inspired runtime taint guards (`security/capability_guard.py`).
- **BREAKING — Fail-Closed PostgreSQL 16 `FORCE ROW LEVEL SECURITY` Across 51 Tables (`alembic/versions/017_force_rls_all_tenant_tables.py`)**:
  - Added Alembic migration `017` (`ab1234567890`) enforcing `FORCE ROW LEVEL SECURITY` and `NULLIF(current_setting('app.current_tenant', true), '')` predicates across all **51** multi-tenant tables (including `audit_logs`, `squads`, `repositories`, `finops_*`, `feature_flags`, and Wave 17–19 tables).
- **Supply Chain & IaC Hardening (`.github/workflows/`, `deploy/`, `SECURITY.md`)**:
  - Pinned 100% of external GitHub Actions across all 24 workflow files to immutable 40-character commit SHAs, restricted top-level workflow `permissions:` to read-only, removed `pull_request_target`, added OpenSSF Scorecard, JavaScript/TypeScript CodeQL, `web/Dockerfile` Trivy + `npm audit`, and SHA-256 verified binary downloads (`kubeconform`, `k6`, `istio`).
  - Hardened Compose staging (`docker-compose.dev.yml` split), Helm zero-trust `NetworkPolicy` (`allowedCidrs` + IMDS exclusion) and explicit `secretKeyRef` env vars, Terraform read-only PR plan state, and unified canonical root `SECURITY.md`.

### Added

- **Open-Core Protocol Seams (`src/product_value_system/core/ports.py`, `docs/adr/ADR-0007..0009`)**:
  - Introduced pure-stdlib `AuthPort`, `PolicyPort`, `AuditPort`, and `EditionConfig` protocols wired into `create_production_app(...)` with community defaults and MADR 4.0 decision records (`ADR-0007`–`ADR-0009`).
- **Real `src/` Agent CI Eval Gate, Binary Judges, RAG IR Metrics & OTel GenAI (`evaluation/`, `observability/`, `tests/eval/`)**:
  - Added `tests/eval/test_src_agent_eval_gate.py` exercising real `DiscoveryAgent`, `SpecificationAgent`, `ArchitectureReviewAgent`, and `SecurityReviewAgent` through `ModelGateway` + `SchemaValidator` + Husain-Shankar binary calibrated judges (`evaluation/binary_judge.py`) and RAG IR metrics (`evaluation/rag_metrics.py`).
  - Added OTel GenAI `gen_ai.provider.name` instrumentation in `ModelGateway` and `ToolRegistry` with privacy-first default `capture_message_content=False`, plus DORA 5th metric `deployment_rework_rate`.
- **Single-Source SemVer CLI, Windows Bootstrap & Diátaxis Visual Docs (`scripts/bump-version.py`, `scripts/setup_dev_env.ps1`, `docs/assets/`, `GOVERNANCE.md`)**:
  - Added atomic `scripts/bump-version.py`, native PowerShell bootstrap `scripts/setup_dev_env.ps1`, accessible SVG architecture/flow visual assets, Diátaxis guides wired into Sphinx+MyST (`-W` zero warnings), canonical root `GOVERNANCE.md`, and expanded `web/` Vitest + Playwright E2E route coverage.

### Changed

- **Unified PostgreSQL `asyncpg` Pool & Redis Multi-Pod Coordination (`persistence/`, `fabric/`, `security/rate_limiter.py`)**:
  - Migrated all 5 Wave 17–19 Postgres stores from `psycopg_pool` onto the shared `asyncpg` `PostgresDatabase` pool.
  - Upgraded `DistributedRateLimiter` to atomic Redis Lua sliding-window `EVAL` with LRU fallback, wired Redis pub/sub fan-out for Mission Collaboration and IDP event streams, and added Redis `SET NX EX` leader election to `IDPBackgroundScheduler`.
- **Architecture Boundaries & Legacy Consolidation (`evaluation/redteam_runner.py`, `tests/architecture/test_import_boundaries.py`)**:
  - Extracted `AgenticRedTeamRunner` from `security/` to `evaluation/` (preserving backward-compatible lazy export), removed deprecated `secret_detection.py` usage in `output_sanitization.py`, and reduced bidirectional package import cycles from `17` to `11` with an automated CI ratchet (`<= 13`).
- **CI Quality Enforcement & Visual Proof Honesty (`pyproject.toml`, `Makefile`, `fabric/visual_proof.py`)**:
  - Enabled branch coverage (`--cov-fail-under=75` repo-wide, `>=85%` on critical security/auth/policy modules), expanded Ruff rules (`B`, `UP`), pinned `mutmut>=2.4.4,<3.0`, and added explicit `VisualProofBundle.capture_mode` (`"live_playwright_png"` vs `"synthetic_preview"`).

### Fixed

- Fixed clean-venv `[dev]` / `[api]` installation extras while preserving Slim ASGI Boot (`0` eager ML imports), removed dead `Makefile` targets (`mkdocs`/`poetry`/`pytest_watch`), synchronized `web/package-lock.json`, and fixed `validation/baseline.py` `gen_ai.usage.cost_usd` cost attribution.

### Migration Guide (`v6.4.0 -> v7.0.0`)

1. **Database**: Run `alembic upgrade head` (target head `ab1234567890`) using a non-superuser `NOBYPASSRLS` application role; every query must execute inside a tenant-bound session (`app.current_tenant`).
2. **Web BFF**: Set `PVS_WEB_SESSION_SECRET` (32+ hex bytes) and `PVS_WEB_PUBLIC_ORIGIN` in production; existing browser sessions will re-authenticate to receive AES-256-GCM `v2.` cookies.
3. **ChatOps / HITL**: Configure `PVS_CHATOPS_SIGNING_SECRET` (or Slack/GitHub webhook secrets) and ensure approvers use distinct user identities from run requesters.

## [6.4.0] - 2026-12-23

### Changed & Added (Wave 23 — Zero Grade-E Debt, PG16 30-Table RLS & Day-2 Operations Verification Kit)

- **Zero Grade-E Architectural Debt Paydown (20 Core Modules Refactored)**:
  - Refactored all **5 remaining Grade-E modules (`CC 31–34`)** (`drift/multilang_scanner.py`, `sandbox/network_filter.py`, `orchestrator/stage.py`, `evaluation/judges/reasoning_quality_judge.py`, `adapters/openai_adapter.py`) and all **15 Top Grade-D modules (`CC 26–30`)** (`integrations/github_pr_triage.py`, `evaluation/regression_eval.py`, `security/hybrid_secret_detector.py`, `review/synthesizer.py`, `experiment/power_analysis.py`, `metrics/space_calculator.py`, `discovery/insight_extractor.py`, `security/patterns/encoding_attacks.py`, `routing/cost_optimizer.py`, `agents/patterns/pattern_selector.py`, `integrations/work_tracking.py`, `harness/memory_manager.py`, `drift/spec_scanner.py`, `discovery/theme_clusterer.py`, `brownfield/boundary_analyzer.py`) to `CC <= 15` per function.
  - Across all **5,917 functions** in `src/product_value_system/`: **0 Grade-F**, **0 Grade-E**, **0 functions > CC 25** (`max_cc 34 → 25`, `complex(>15) 114 → 81`).
- **Live PostgreSQL 16 + pgvector 30-Table RLS Integration & CI Enforcement (`tests/integration/test_postgres_rls_live.py`, `.github/workflows/ci.yml`)**:
  - Extended non-superuser (`NOBYPASSRLS`) live RLS metadata and cross-tenant isolation assertions to cover all **30 RLS tables** across Migrations `001 → 016` (24 Wave 10–12 + 6 Wave 17–19 tables: `skill_tiles`, `skill_eval_runs`, `fabric_missions`, `shadow_parity_runs`, `fabric_retrospective_proposals`, `sre_incident_runs`) and added an explicit `alembic current | grep -q "9a0123456789"` CI check.
- **Day-2 Operations Verification Kit & Grafana AI Fabric v6.4 Dashboard (`scripts/day2-ops-verify.py`, `deploy/monitoring/grafana-ai-fabric-v6-dashboard.json`, `test_wave23_zero_grade_e_and_day2_ops.py`)**:
  - Added provisioned Grafana dashboard covering Loops 1–5, Shadow Parity %, Outermost Rule Compiler eval lift, Autonomous SRE MTTR, BYO Harness FinOps USD/PR, ChatOps HITL decisions, and PostgreSQL 16 RLS health.
  - Added deterministic `scripts/day2-ops-verify.py` CLI wired into CI (`security-and-governance`) verifying Helm gVisor Zero-Trust posture, Grafana/OTel Collector, k6 load/soak scripts, 30-table Alembic RLS parity, live AES-256-GCM DR GameDay backup/restore, and the Zero Grade-E complexity ceiling.

## [6.3.0] - 2026-12-23

### Added (Wave 22 — Full Global i18n Across 27/27 Pages, Zero-Warning Standalone Server & WCAG UX Polish)

- **Typed Global i18n Dictionary & 27/27 Page Coverage (`web/src/lib/i18n/messages.ts`, `LocaleProvider.tsx`, `PortalShell.tsx`)**:
  - Added strongly typed `PORTAL_MESSAGES` (`pt-BR` and `en`) covering all 25 sidebar navigation labels, top-bar/accessibility controls, Wave 19–22 consoles, and every page heading/badge across all **27/27** pages under `web/src/app/**/page.tsx`, enforced by automated parity & coverage tests (`web/src/__tests__/i18n.test.ts`).
- **Zero-Warning Next.js 15 Standalone Launcher (`web/scripts/start-standalone.mjs`, `playwright.config.ts`, `playwright.oidc.config.ts`)**:
  - Replaced `next start` with `node scripts/start-standalone.mjs` mirroring `.next/static` into `.next/standalone/.next/static` and launching `.next/standalone/server.js` directly — eliminating the `output: standalone` startup warning across local dev, Docker, and CI E2E.
- **WCAG 2.1 AA Contrast, Reduced Motion & Responsive Mobile Drawer (`globals.css`, `PortalShell.tsx`, `platform.spec.ts`)**:
  - Expanded `[data-theme="light"]` contrast overrides, added `prefers-reduced-motion: reduce`, added `tabIndex={-1}` on `<main id="main-content">` with localized skip-link, and expanded Playwright Chromium E2E to **16 scenarios**.

## [6.2.0] - 2026-12-23

### Added (Wave 21 — Visual Proof Evidence Bundles, Live Mission Collaboration & ChatOps HITL)

- **Visual Proof / Computer-Use Evidence Bundle Engine (`fabric/visual_proof.py`, `POST /api/v1/missions/{id}/milestones/{mid}/visual-proof`)**:
  - Added `VisualEvidenceBundler` generating SHA-256-anchored evidence bundles containing viewport screenshots (PNG or XSS-escaped SVG preview), console error and failed network counts, Playwright trace references, and GitHub Draft PR Markdown evidence tables.
- **Multiplayer Presence & Live Worker Log SSE Hub (`fabric/mission_collab.py`, `/api/v1/missions/{id}/{presence,logs,stream}`)**:
  - Added tenant-scoped `MissionCollaborationHub` tracking active reviewers, focused milestones, inline cursor lines (with TTL expiry), bounded worker log ring buffers, and real-time `text/event-stream` SSE fan-out.
- **Bidirectional ChatOps HITL Bridge (`fabric/chatops_hitl.py`, `/api/v1/fabric/chatops/{notify,decision}`)**:
  - Added Slack Block Kit, Microsoft Teams Adaptive Card, and GitHub PR comment (`/pvs approve <id>` / `/pvs reject <id>`) builders, constant-time HMAC signature verification (Slack `v0=`, GitHub `sha256=`, Teams `X-PVS-Signature-256`), and SSRF-guarded outbound webhook delivery tied directly to SRE and Retrospective stores.
- **Mission Control UI & Verification (`web/src/app/missions/page.tsx`, `test_wave22_visual_proof_collab_chatops.py`, `platform.spec.ts`)**:
  - Added Live Presence bar, 1-click Visual Proof Playwright capture & inline preview, Live Worker Log console, and interactive ChatOps HITL Bridge on `/missions`, expanded OpenAPI to **165 paths**, and expanded Playwright Chromium E2E to **15 scenarios**.

## [6.1.0] - 2026-12-22

### Added (Wave 20 — Live Execution Runtime & Real External Connectors)

- **Live Ephemeral Git-Worktree Harness Runner (`fabric/live_connectors.py`, `fabric/harness_federation.py`)**:
  - Added `LiveWorktreeHarnessRunner` executing `shell=False` commands inside isolated temporary `git worktree` checkouts, capturing real tracked and untracked unified diffs, validating every diff through `VerificationGuardSuite`, and cleaning up ephemeral worktrees and branches unconditionally.
- **HITL-Gated Live SRE Connectors (`fabric/live_connectors.py`, `POST /api/v1/fabric/sre/runs/{run_id}/dispatch`)**:
  - Added `LiveSREConnector.dispatch_github_draft_pr` (strictly requiring `hitl_status == "approved"` and `verification_guard_passed=True`, always enforcing `draft=True`) and `dispatch_flagger_canary_rollback` (SSRF-validated via `validate_outbound_url` + HMAC-SHA256 signed webhook or ready-to-apply Flagger Canary manifest).
- **Idempotent Outermost Loop `LiveRuleWriter` (`fabric/live_connectors.py`, `POST /api/v1/fabric/retrospectives/{proposal_id}/decide`)**:
  - Added path-traversal-guarded writer applying or dry-run previewing approved `AGENTS.md` blocks, `.pvs/review-rules.yaml` appends and noisy-rule prunes, and `.pvs/skills/*/tile.json` packages with unified diff output.
- **Pure-ASGI Zero-PII `ShadowReplayMiddleware` & Live Probe (`fabric/shadow_middleware.py`, `POST /api/v1/fabric/shadow/replay-live`)**:
  - Added non-blocking single-execution split replay middleware redacting bearer tokens, secrets, and email PII, strictly skipping unisolated mutating requests, and persisting zero-PII parity reports into `shadow_store`.
- **Web Portal & Verification (`FabricWave19Panels.tsx`, `test_wave21_live_runtime_connectors.py`, `platform.spec.ts`)**:
  - Added Live RuleWriter diff preview, Live SRE Connector dispatch receipts, and Live Zero-PII Shadow Probe controls in `/fabric`, expanded OpenAPI to **159 paths**, and expanded Playwright Chromium E2E to **14 scenarios**.

## [6.0.0] - 2026-12-22

### Added (Wave 19 — Outermost Memory Loop Rule Compiler, Autonomous CVE/SRE Agent, Multi-Harness BYO Federation & Grade E Paydown)

- **Outermost Memory Loop — Retrospective Engine & `AGENTS.md` Rule Compiler + Pruning (`fabric/retrospective_engine.py`, `alembic/versions/016_wave19_retrospectives_and_sre_rls.py`)**:
  - Added multi-tenant `SQLiteRetrospectiveStore` + `PostgresRetrospectiveStore` (with PostgreSQL 16 RLS on `fabric_retrospective_proposals` via Alembic `016`) and hooked periodic sweeps into `IDPBackgroundScheduler`.
  - Automatically compiles recurring inline split-diff comments, blocked `VerificationGuardSuite` findings, and zero-PII Shadow Parity bug clusters into versioned proposals targeting `AGENTS.md`, `.pvs/review-rules.yaml`, and `/registry` Context Tiles — validating each rule empirically with `SkillTaskEvaluator` (`Baseline vs. With-Skill`) and flagging high-downvote rules (`>= 40%`) for 1-click pruning (*zero rule rot*).
- **Autonomous CVE Remediation & Incident/Reliability SRE Agent (`fabric/sre_agent.py`)**:
  - Added `AutonomousSREAgent` and multi-tenant `SQLiteSREIncidentStore` / `PostgresSREIncidentStore` (PostgreSQL 16 RLS on `sre_incident_runs`), correlating SBOM/CVE advisories and SLO burn-rate alerts with `EngineeringContextGraph` blast radius to produce causal RCA, AST-guard-verified patches, `draft=True` PRs, and Flagger Canary Rollback manifests gated strictly by human HITL approval.
- **Multi-Harness BYO Agent Federation (`pvs exec` Headless CI & Local↔Cloud Handoff) (`fabric/harness_federation.py`, `cli/commands_p2.py`)**:
  - Added `FederatedHarnessExecutor` governing 5 harnesses (`pvs-native`, `claude-code`, `codex`, `cursor-cli`, `antigravity`) under unified Cedar Policy, FinOps real-USD budget caps, `ContextXRayBuilder` manifests, `VerificationGuardSuite`, and portable Local Git-Worktree ↔ Cloud MicroVM `HandoffBundle`s.
  - Added headless CI CLI command `pvs exec --harness <id> --task <prompt> [--paths ...] [--budget-usd ...] [--env ...] [--dry-run] [--json]`.
- **Control Plane APIs, Portal `PT-BR / EN` i18n & Top 12 Grade E Complexity Paydown**:
  - Mounted 9 authenticated routes under `/api/v1/fabric/{retrospectives*,sre*,harnesses*}` (`api/routes/evolution.py`), added `LocaleProvider` (`PT-BR / EN` switcher in `PortalShell`), added `FabricWave19Panels` in `/fabric`, and expanded Playwright Chromium E2E to **13 scenarios** (+ **2 Enterprise OIDC PKCE** scenarios).
  - Refactored all **Top 12 Grade E complexity hotspots (`CC 34–38 → <= 15`)** across `anthropic_adapter`, `ml_secret_detector`, `saga_coordinator`, `efficiency_judge`, `coherence_judge`, `rca_engine`, `stratified_sampler`, `reasoning_pattern_detector`, `gemini_adapter`, `quality_tracker`, `azure_openai_adapter`, and `persona_manager` with zero behavior regressions.

## [5.9.0] - 2026-12-21

### Added (Wave 18 — Multiplayer Mission Control, Anthropic AST Verification Guards, Shadow Differential Parity Lab & Live Loops 2/5)

- **Anthropic AST Semantic Assertion Integrity & Anti-Shortcut Verification Guards (`fabric/verification_guards.py`)**:
  - Added `AssertionIntegrityGuard` (Python AST comparison + unified-diff inspection) catching semantic assertion weakening (`==` → `is not None`/`isinstance`/`in (...)`), tautologies (`assert True`), dropped expected dictionary keys, and newly added skip/xfail markers.
  - Added `AntiShortcutGuard` flagging AI reward-hacking in production diffs (hardcoded fixture/test-input branches, newly added `# noqa`/`# type: ignore`/`# nosec`/`// eslint-disable`/`pragma: no cover`, silent `except: pass`, and oversized hardcoded prompt/tool-description blobs).
  - Embedded `VerificationGuardSuite` natively across **Loop 2** (`SelfHealingInvariants.detect_test_weakening`), **Loop 3** (`ReadOnlyReviewHarness` Stage 1), and **Loop 4** (`GreenLaneEngine` `verification_guards_clean` gate).
- **Shadow Differential Verification Engine, Zero-PII Fingerprinting & Boundary Serialization Tax (`fabric/shadow_verifier.py`, `brownfield/strangler_planner.py`)**:
  - Added checkpoint-by-checkpoint `ShadowDifferentialVerifier` with strict `side_effects_isolated` enforcement, Unicode escape (`\uXXXX`) vs. UTF-8 `encoding_mismatch` detection, zero-PII 16-char SHA-256 structural diff fingerprinting, bug cluster deduplication, synthetic Inner-Loop reproducers, `>= 99.5%` Cutover Parity Gate, and multi-tenant `SQLiteShadowParityStore` / `PostgresShadowParityStore`.
  - Added `StranglerPlanner.estimate_boundary_serialization_tax` flagging chatty partial-rewrite boundaries (`full_slice_rewrite` vs. `shadow_verified_acl` vs. `incremental_acl_wrapper`).
- **Multi-Milestone Mission Engine, Git-Worktree Isolation & Alembic `015` RLS (`fabric/missions.py`, `alembic/versions/015_wave18_missions_and_shadow_rls.py`)**:
  - Added multi-tenant `SQLiteMissionStore` + `PostgresMissionStore` (with PostgreSQL 16 RLS on `fabric_missions` and `shadow_parity_runs` via Alembic `015`), clean-context Git-Worktree / MicroVM milestones, mid-flight `pause / resume / steer / advance / cancel`, Inline Split-Diff comments with guarded 1-Click Agent Re-Prompt, and Moving-Target Parity Drift Watcher.
- **Control Plane APIs & Next.js Portal (`/missions` + `/fabric` Upgrade)**:
  - Mounted `/api/v1/missions/*` (`api/routes/missions.py`) and Wave 18 endpoints under `/api/v1/fabric/{verify/guards,shadow/verify,shadow/runs,ci/self-heal,merge-queue/status,merge-queue/submit}` with BFF proxy allowlist updates.
  - Added **`/missions` Multiplayer Mission Control & Inline Split-Diff Studio** and upgraded `/fabric` with **Shadow Differential Verification & Privacy-Safe Parity Lab** and **Live Loop 2 / Loop 5 Consoles**.
  - Added `tests/unit/test_wave19_missions_shadow_and_guards.py` and expanded Playwright Chromium E2E (`web/e2e/platform.spec.ts`) to **12 scenarios**.

## [5.8.0] - 2026-12-21

### Added (Wave 17 — Skills & Context Tiles Registry, Empirical Task Evals, MCP AutoCrawler Console & Spec-Anchored Hybrid Sync)

- **Versioned Skills & Context Tiles Registry + Alembic `014` RLS (`fabric/skill_registry.py`, `alembic/versions/014_wave17_skill_registry_rls.py`)**:
  - Added multi-tenant `SQLiteSkillRegistryStore` + `PostgresSkillRegistryStore` (with PostgreSQL 16 Row-Level Security `app.current_tenant` via Alembic `014`) storing portable `tile.json` packages (`skill`, `rule`, `playbook`, `library_spec`) with semver, SHA-256 checksums, deterministic `pvs-skills.lock`, and 6 curated default tiles (including FastAPI/Pydantic v2, Next.js 15 Zero-Token BFF, and Alembic RLS Library Usage Specs).
  - Added `lint_skill_tile` and `scan_skill_tile_security` (OWASP ASI01/ASI04 prompt injection, exfiltration, unsafe exec, hidden Unicode, and `HybridSecretDetector`), automatically quarantining malicious tiles and blocking install (`HTTP 409`).
  - Dogfooded `.pvs/skills/security-guard/tile.json` and added CLI subcommand group `pvs skill {list,lint,scan,eval,install}`.
- **Empirical `Baseline vs. With-Skill` Task Evaluator (`evaluation/skill_eval.py`)**:
  - Added `SkillTaskEvaluator` comparing Baseline vs. With-Skill pass rate, tokens, and turns across domain scenarios, gating Registry promotion to `verified` on clean security scan and `delta_success_pct >= 0`.
- **Spec-Anchored Hybrid Sync, Clarifying Interview Gate & `spec-driven-eval` (`spec_kit/anchored_sync.py`, `api/routes/specs_and_board.py`)**:
  - Added `POST /api/v1/specs/{spec_id}/interview` (sequential clarifying questions closing resilience/SLO/RBAC/UX gaps and applying answers live into the Spec), `POST /api/v1/specs/{spec_id}/eval` (criterion-by-criterion PR compliance evaluation with drift warnings), and `POST /api/v1/specs/{spec_id}/sync-git` (bidirectional DB ↔ `docs/specs/SPEC-*.md` hybrid sync).
- **Control Plane `/api/v1/registry/*` & Web Portal `/registry` + `/specs` Upgrades**:
  - Added `/api/v1/registry/tiles/*` and live `MCPAutoCrawler` governance endpoints (`GET /api/v1/registry/mcp-tools`, `POST /api/v1/registry/mcp-tools/crawl`, `POST /api/v1/registry/mcp-tools/{tool_name}/{approve,revoke}`).
  - Added `/registry` (**Context & Skills Registry Hub + Empirical Task Eval BarChart + MCP AutoCrawler Governance Console**) and upgraded `/specs` with **Spec Interview Gate**, **`spec-driven-eval`**, and **Spec-Anchored Git Sync** panels.
  - Added `tests/unit/test_wave18_registry_and_spec_sync.py` and expanded Playwright Chromium E2E (`web/e2e/platform.spec.ts`) to **11 scenarios**.

## [5.7.0] - 2026-12-21

### Added (Wave 16 — Zero-FDE Onboarding, Open Factory Spec `factory.yaml`, 7-Pillar Agent Readiness Grader & Context X-Ray / Cost-per-PR)

- **Repository Agent Readiness Grader — 7 Pillars, L1–L4 (`fabric/readiness.py`)**:
  - Added deterministic 7-pillar grader (`style_linting`, `testing_infrastructure`, `docs_and_context`, `dev_environment`, `ci_cd_pipelines`, `code_health_modularity`, `security_and_secrets`) computing `overall_score` (`0–100`), maturity tier (`L1_UNSTRUCTURED` → `L4_AUTONOMOUS`), evidence, gaps, and prioritized remediation actions.
  - Seeded native **`agent-readiness` ("Repository Agent Readiness (7 Pillars)")** Maturity Scorecard in `persistence/idp_seed.py` (`Basic → Bronze → Silver → Gold`) and enriched the `repository` blueprint (`agent_readiness_score`, `agent_readiness_level`, `has_factory_yaml`).
- **Zero-FDE Onboarding & Open Factory Spec `factory.yaml` (`fabric/initializer.py`)**:
  - Added `FactoryInitializer`, `detect_repo_profile`, `build_factory_yaml_dict`, `factory_yaml_to_blueprint_graph`, and 5 canonical **AI Factory Playbooks** (`keep-ci-green`, `catch-bugs-before-merge`, `review-comments-resolved`, `cve-remediation`, `ticket-to-spec`).
  - Dogfooded root `AGENTS.md` (with `<!-- paths: ... -->` subdirectory rules) and root `factory.yaml` (`apiVersion: pvs.io/v1alpha1`, `kind: SoftwareFactory`).
  - Extended CLI with `pvs init --factory [--path] [--dry-run] [--force] [--json]` (preserving legacy `problem.yaml` behavior) and standalone `pvs readiness [--path] [--json]`.
- **Context X-Ray Manifest & Transparent Real-USD Cost-per-PR (`fabric/context_xray.py`)**:
  - Added `ContextXRayBuilder` and `compute_cost_per_pr` exposing exact `AGENTS.md` tokens, matched subdirectory rules, loaded skills, active review rules, validation checks, Context Graph symbols, MCP tools, context window utilization %, and real-USD Cost-per-PR decomposition (`inference_usd`, `compute_sandbox_usd`, `retry_overhead_usd`, `cache_savings_usd`, `total_usd`, `transparency_mode="real_usd_no_multipliers"`).
- **Control Plane API Routes & Next.js Factory Studio UI**:
  - Added `GET /api/v1/fabric/blueprint`, `POST /api/v1/fabric/init`, `POST /api/v1/fabric/readiness/scan` (with optional Catalog sync and Delivery Board remediation card creation), and `GET /api/v1/fabric/xray` in `api/routes/fabric.py`.
  - Upgraded `/fabric` with **Factory Blueprint Studio** (`@xyflow/react` Canvas ↔ `factory.yaml` toggle, Zero-FDE `pvs init` Preview, 5 AI Playbooks Gallery), **7-Pillar Agent Readiness RadarChart (`recharts`)**, and **Context X-Ray & Cost-per-PR Inspector**; added live **Context X-Ray & Cost-per-PR** panel to `/runs/[id]`.
  - Added `tests/unit/test_wave17_readiness_init_xray.py` and expanded Playwright Chromium E2E (`web/e2e/platform.spec.ts`) to **10 scenarios**.

## [5.6.0] - 2026-12-21

### Added (Wave 15 — Production Execution Backends, Live Ocean Ingestion, Autonomous IDP Scheduler & Enterprise OIDC PKCE E2E)

- **Real Self-Service External Execution Backends & Signed Async Callbacks (`idp/executors.py`)**:
  - Added SSRF-protected (`validate_outbound_url`), HMAC-SHA256 signed `webhook` executor (with transient 5xx retry & callback URL injection), real GitHub Actions `workflow_dispatch` executor (`github_workflow`), and real GitOps Draft PR scaffolder (`gitops_pr` via `GitHubAppClient`).
  - Added `POST /api/v1/idp/action-runs/{action_run_id}/callback` accepting HMAC-signed (`X-PVS-Signature-256`) or authenticated async progress logs, outputs, status transitions, and optional Catalog entity upserts.
- **Live Ocean Pull Connectors & Signed Webhook Ingestor (`idp/ocean_ingestor.py`)**:
  - Upgraded `POST /api/v1/idp/integrations/{integration_id}/sync` with optional `mode=auto|live|sample` and `pull_config` supporting live GitHub REST API, Prometheus `/api/v1/query`, and SSRF-validated HTTP JSON / Kubernetes pulls.
  - Added `POST /api/v1/webhooks/ocean/{integration_id}` verifying `X-PVS-Signature-256` / `X-Hub-Signature-256` HMAC signatures and upserting mapped payloads straight into the Software Catalog.
- **Real-Time IDP SSE Event Bus & Autonomous Background Scheduler (`idp/runtime.py`)**:
  - Added tenant-isolated `IDPEventBus` + `GET /api/v1/idp/events/stream` (W3C SSE with `Last-Event-ID` replay) and `IDPBackgroundScheduler` (lifespan-managed periodic ephemeral TTL cleanup + overdue Campaign SLA alerting with signed webhook delivery), exposed via `GET /api/v1/idp/ops/scheduler-status` and `POST /api/v1/idp/ops/sweep`.
  - Fixed concurrent first-load `ensure_seeded()` race condition with per-tenant `asyncio.Lock` in both `SQLiteIDPStore` and `PostgresIDPStore`, and hardened Next.js BFF SSE disconnect handling.
- **Enterprise OIDC PKCE End-to-End Hardening, Dex Staging Stack & Chromium OIDC E2E**:
  - Upgraded Next.js BFF (`web/src/lib/auth/session.ts`, `/api/auth/{login,callback,refresh}`) with split-horizon `OIDC_INTERNAL_ISSUER` support, Dex/Okta/Entra JWT bearer selection (`selectOidcBearerToken`), Python-parity `pvs-squad-*-*` / `pvs-role-*` group mapping (`resolveOidcGroupContext`), explicit `PVS_WEB_COOKIE_SECURE` override for local HTTP staging, and `POST /api/auth/refresh` token rotation.
  - Added `deploy/oidc/dex-config.yaml` (env-injected credentials, zero secrets in Git) and `oidc` / `staging` full-stack profiles (`dex`, `otel-collector`, `prometheus`, `grafana`) in `docker-compose.yml`.
  - Added real ephemeral RSA-2048 OIDC + PKCE S256 test harness (`web/e2e/oidc_idp.py`, `web/e2e/oidc.spec.ts`, `npm run test:e2e:oidc`) wired into `.github/workflows/ci.yml` alongside the expanded 9-scenario `platform.spec.ts`.

## [5.5.0] - 2026-12-20

### Added (Wave 14 — Port.io-Grade IDP Visual Builders, Reactive Automations & Real-Stack PostgreSQL 16 RLS + Playwright CI)

- **Visual Builder Backend APIs & Reactive Automation Engine**:
  - Added `POST /api/v1/idp/scorecards/preview` (`preview_scorecard_rules`), `PATCH/DELETE /api/v1/idp/scorecards/{scorecard_id}`, `PATCH /api/v1/idp/blueprints/{blueprint_id}`, `PATCH/DELETE /api/v1/idp/actions/{action_id}`, and `DELETE /api/v1/idp/automations/{automation_id}` with full `SQLiteIDPStore` + `PostgresIDPStore` parity.
  - Added `build_default_automation_dag` (auto-synthesizing 3-node ReactFlow DAGs from declarative rules) and `_dispatch_entity_automations` (evaluating enabled reactive automations on Catalog `POST/PATCH /api/v1/idp/entities`, including automatic `create_board_item` dispatch to the Product Delivery Board).
- **4 Port.io-Grade Visual Builders in Next.js 15 (`web/`)**:
  - **Scorecard Rules Studio (`/scorecards`)**: Visual + JSON editor toggle, rule CRUD across Bronze/Silver/Gold, and **Live Dry-Run Impact Preview** showing projected pass rate and entity level diffs (`before_level → after_level`) before saving.
  - **Blueprint Schema & Computed Properties Builder (`/blueprints`)**: Visual form for adding schema properties (with RBAC sensitive-field masking), AST-safe calculation properties, and entity relations.
  - **Self-Service Action Form Builder (`/self-service`)**: Side-by-side JSON-Schema field builder + **Live Developer Form Preview** modal with HITL & TTL controls.
  - **Reactive Automation Builder (`/automations`)**: Declarative trigger/condition/action studio generating live ReactFlow DAGs automatically.
- **Real-Stack CI/CD Gates, Helm LLM Hardening & Expanded Playwright E2E**:
  - Added `tests/integration/test_postgres_rls_live.py` verifying PostgreSQL 16 `relrowsecurity` & `pg_policies` across all 24 Wave 10–12 tables and kernel-level cross-tenant isolation under a dedicated `NOSUPERUSER NOBYPASSRLS` role, wired into `.github/workflows/ci.yml` (`real-infra-integration`).
  - Added dedicated `web-playwright-e2e` GitHub Actions job executing the expanded **8-scenario Chromium Playwright E2E suite** (`web/e2e/platform.spec.ts`) with trace/report upload on failure.
  - Exposed `PVS_LIVE_LLM_ENABLED` in Helm `values.yaml` & `templates/configmap.yaml` and synced `.git/hooks/pre-commit` to `HybridSecretDetector`.

## [5.4.0] - 2026-12-20

### Added (Wave 13 — Production Multi-Pod PostgreSQL RLS Parity, Persistent Feature Flags, Live LLM via ModelGateway & Real Browser Playwright E2E)

- **PostgreSQL HA + Row-Level Security Parity & Alembic `013`**:
  - Added Alembic revision `013_wave13_rls_and_pg_parity.py` (`6d7e8f901234`) enabling PostgreSQL Row-Level Security (`app.current_tenant`) across all 24 tenant-scoped Wave 10–12 tables (`context_graph_*`, `initiatives`, `product_memories`, `product_specs`, `work_items`, `product_outcomes`, `idp_*`).
  - Added async RLS-bound PostgreSQL stores: `PostgresProductPlatformStore`, `PostgresDeliveryStore` (`persistence/postgres_product_delivery_stores.py`), `PostgresIDPStore`, and `PostgresContextGraphStore` (`persistence/postgres_idp_graph_stores.py`), automatically selected by `create_production_app()` whenever `DATABASE_URL` uses `postgresql://`.
- **Persistent Feature Flag Repositories (`feature_flags/sqlite_store.py`)**:
  - Replaced volatile `InMemoryFlagRepository` defaults with durable `SQLiteFlagRepository` (write-through SQLite persistence with datetime roundtrip) and `DeferredPostgresFlagRepository` (lifespan-bound PostgreSQL pool), wired into FastAPI ASGI lifespan startup/shutdown.
- **Governed Live LLM via `ModelGateway` (`gateway/live_assist.py`)**:
  - Added Slim-ASGI-safe `LiveModelAssist` routing through `ModelGateway` (with FinOps tracking, secret redaction, prompt caching, and zero-crash deterministic offline fallback) and wired it into AG-UI Co-Pilot (`copilot/engine.py`), 4-Agent Spec Review (`api/routes/specs_and_board.py`), Discovery Interview Synthesis (`api/routes/discovery_lab.py`), and AI Dashboard Widget Builder (`api/routes/idp_actions_and_ops.py`).
- **1-Click Local Stack & Real Browser Playwright E2E Suite**:
  - Upgraded `docker-compose.yml` to forward `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `PVS_MODEL_PROVIDER`, and `PVS_LIVE_LLM_ENABLED`; added zero-Docker Windows 1-click launcher `scripts/dev-platform.ps1` and `make web-e2e`.
  - Installed `@playwright/test` + Chromium and added 6 real-browser E2E specs (`web/e2e/platform.spec.ts`, `web/playwright.config.ts`, `web/e2e/start-backend.py`) verified live against FastAPI + Next.js 15.

## [5.3.0] - 2026-12-19

### Added (Wave 12 — Agentic IDP & Context Lake Core: Blueprints, Software Catalog, Scorecards, Campaigns, Self-Service Actions, Automations, Dashboards & Ocean Mapping Studio)

- **Alembic `012`, IDP Models, Seed Fixtures & Async Store**:
  - Added Alembic revision `012_idp_catalog_scorecards_actions_automations.py` (`5c6d7e8f9012`) creating 9 tenant-scoped tables (`idp_blueprints`, `idp_entities`, `idp_scorecards`, `idp_campaigns`, `idp_actions`, `idp_action_runs`, `idp_automations`, `idp_dashboards`, `idp_integrations`).
  - Added `persistence/idp_models.py`, `persistence/idp_seed.py` (idempotent AI Software Factory bootstrapper with 6 blueprints, 12 connected entities, scorecards, campaigns, self-service actions, DAG automations, persona dashboards, and 5 exporters), and non-blocking async `SQLiteIDPStore` (`persistence/idp_store.py`).
- **Deterministic Context Lake Evaluation Engines (`src/product_value_system/idp/evaluator.py`)**:
  - Computed **Mirror**, safe AST **Calculation**, and **Aggregation** entity properties, **Basic/Bronze/Silver/Gold Maturity Scorecards** + Team Matrix, **Time-Bound Engineering Campaigns** + Squad Leaderboards, **Blueprint RBAC & Sensitive Field-Masking Simulator**, declarative **Ocean JQ/Path Mapping** validator, and **Natural-Language AI Dashboard Widget Generator**.
- **25 New Control Plane API Endpoints + Context Lake MCP Tools**:
  - Mounted `api/routes/idp_catalog.py` and `api/routes/idp_actions_and_ops.py` (`/api/v1/idp/*`), registered `catalog.search_entities` and `catalog.get_scorecards` on `MCPGateway`, and added `catalog`, `scorecard`, `self_service`, and `automation` Co-Pilot intents.
- **8 New Next.js 15 Workbenches + Global Portal UX Upgrades**:
  - Added `SpotlightModal.tsx` (`⌘P` global search across Entities, Actions, Blueprints, Scorecards & Pages) and upgraded `PortalShell.tsx` with clickable **Breadcrumbs**, **"View As" Persona Switcher**, and **My Inbox** bell.
  - Shipped `/software-catalog`, `/software-catalog/[blueprint]/[identifier]` (Overview + Related Entities `@xyflow/react` Topology Graph + Scorecards + Day-2 Actions + Tech Docs), `/blueprints` (ER Graph + Permissions Simulator), `/scorecards` (Donut/Treegrid/Team Matrix + Campaigns Leaderboard), `/self-service` (Dynamic JSON-Schema Forms + HITL Approvals + Run Log), `/automations` (Visual ReactFlow DAG + live TTL cleanup trigger), `/integrations` (Ocean JQ Mapping Studio + live Catalog sync), and `/dashboards` ("My Work" Inbox + Customizable Widgets + AI Widget Builder).

## [5.2.0] - 2026-12-18

### Added (Wave 11.3 + 11.4 — Spec Studio & ADRs, Product Delivery Board, Outcomes & Causal ROI, OWASP 10/10 & Cedar Simulator)

- **Alembic `011` & Delivery Store (`Wave 11.3 + 11.4`)**:
  - Added Alembic revision `011_specs_adrs_and_outcomes.py` (`4b5c6d7e8f90`) creating `product_specs`, `product_adrs`, and `product_outcomes`.
  - Added non-blocking async `SQLiteDeliveryStore` (`persistence/delivery_store.py`) covering Executable Specs, Architecture Decision Records, 8-column Delivery Board Work Items, and Post-Launch Causal Outcomes.
- **Spec Studio, ADR Manager & Product Delivery Board (`Wave 11.3`)**:
  - Mounted `/api/v1/specs/*`, `/api/v1/adrs/*`, and `/api/v1/board/*` (`api/routes/specs_and_board.py`): live 0–100 completeness scoring, Designer UX prototype/states, independent 4-Agent Review with auto-ADR drafting, 1-click Spec-to-Board decomposition, autonomous `@pvs-blueprint-agent` assignment with Context Graph Blast Radius + live `DurableRunRecord` creation, and Linear/Jira/GitHub issue sync.
  - Shipped Next.js 15 `/specs` (**Spec Studio & ADRs**) and `/board` (**8-Column Product Delivery Board** powered by `@dnd-kit/core` drag-and-drop, accessible column controls, and slide-over agent/tracker drawer).
- **Outcomes & Causal ROI + Governance Posture & Cedar Simulator (`Wave 11.4`)**:
  - Mounted `POST/GET /api/v1/outcomes`, `GET /api/v1/governance/posture`, and `POST /api/v1/governance/policy/simulate` (`api/routes/outcomes_and_posture.py`).
  - Shipped Next.js 15 `/outcomes` (**Outcomes, Causal ROI & Digital Twin vs. Reality** `recharts` calibration chart auto-proposing learnings to the `/memory` Memory Inbox) and enhanced `/governance` with live OWASP LLM 10/10 Posture Grid + interactive Cedar `PolicyEngine` simulator.
  - Extended AG-UI `PlatformCopilotEngine` (`copilot/engine.py`) and `CopilotDrawer` with `spec`, `board`, and `outcomes` intents and quick prompts.

## [5.1.0] - 2026-12-18

### Added (Wave 11.1 + 11.2 — AI-Native Product Value Platform: Antigravity Co-Pilot, Memory Hub, Discovery OST, Digital Twin Lab & Experiment Designer)

- **Product Platform Entity & Alembic `010` (`Wave 11.1`)**:
  - Added Alembic revision `010_product_platform_initiatives_and_memory.py` (`3a4b5c6d7e8f`) creating `initiatives`, `product_memories`, `discovery_artifacts`, `simulation_sessions`, `product_experiments`, `copilot_sessions`, `copilot_messages`, and `work_items`.
  - Added non-blocking async `SQLiteProductPlatformStore` (`persistence/product_store.py`) with OWASP ASI06 SHA-256 memory integrity checksums (`compute_memory_checksum`) and Memory Inbox arbitration (`pending_review` → `approved` / `rejected`).
  - Fixed `PostgresPlatformCatalogStore.upsert_squad` (`persistence/platform_store.py`) and `UpsertSquadRequest` (`api/routes/squads.py`) to persist and expose `organization`, `budget_tier`, and `team_memory`.
- **Conversational AG-UI SSE Co-Pilot (`Wave 11.1`)**:
  - Added `src/product_value_system/copilot/` (`AGUIEvent`, `AGUIEventType`, `PlatformCopilotEngine`) and mounted `POST/GET /api/v1/copilot/sessions` + `POST /api/v1/copilot/sessions/{id}/messages` streaming AG-UI SSE frames (`run.started`, `context.snapshot`, `tool.call.*`, `text.delta`, `genui.card`, `memory.proposal`, `run.finished`).
  - Built global Antigravity-style `CopilotDrawer` (`web/src/components/CopilotDrawer.tsx`, `⌘K` shortcut, Context Pills, inline Generative UI cards, inline Memory Inbox approval) and upgraded `PortalShell` with role-focus tabs (`All` / `PM/UX` / `Eng` / `Gov`) and active Initiative selector.
- **Product Studio, Memory Hub, Discovery OST, Digital Twin Lab & Experiments (`Wave 11.1 + 11.2`)**:
  - Mounted `/api/v1/initiatives/*`, `/api/v1/memory/*` (including `/api/v1/memory/graph`), `/api/v1/discovery/*`, `/api/v1/simulations/*` (50 personas, 50 TinyTroupe scenarios, Realism Evaluator, live SSE stream), and `/api/v1/experiments/*` (interactive Power Analysis + MDE sensitivity curve with slim-container pure-Python fallback).
  - Shipped 5 new Next.js 15 visual workbenches: `/studio`, `/memory` (`@xyflow/react` Knowledge Graph + Memory Inbox), `/discovery` (`@xyflow/react` Opportunity Solution Tree + PII-redacted interview synthesis + contradiction detector), `/simulations` (Digital Twin Focus Group Lab), and `/experiments` (`recharts` Power Analysis Designer).

## [5.0.0] - 2026-12-18

### Added (Wave 9.3 / Wave 10 — AI Fabric & Nested Factory Loops)

- **Factory Config as Code, Team Tenancy & Alembic `009` (`W10-01`)**:
  - Added `src/product_value_system/fabric/config_as_code.py` (`FactoryConfigLoader`, `FactoryRepoConfig`, `ResolvedFactoryContext`, `ValidationCheckConfig`, `ReviewRuleConfig`, `SkillDefinition`, `SubdirectoryRule`) supporting `AGENTS.md` + `<!-- paths: ... -->` conditional rules, `.pvs/validation.yaml`, `.pvs/review-rules.yaml`, `.pvs/skills/*/SKILL.md`, and `.pvs/policy.cedar`.
  - Added Alembic revision `009_ai_fabric_context_and_tenancy.py` (`293a4b5c6d7e`) adding `organization`, `budget_tier`, and `team_memory_json` to `squads` plus `context_graph_nodes`, `context_graph_edges`, `green_lane_decisions`, and `review_finding_feedback` tables; extended `PlatformCatalogStore` (`SquadRecord`, `get_repository_by_name`).
  - Dogfooded repository `.pvs/validation.yaml`, `.pvs/review-rules.yaml`, and `.pvs/skills/security-guard/SKILL.md`.
- **Enterprise MCP Gateway & Live A2A Dispatcher/Client (`W10-02`)**:
  - Added `src/product_value_system/protocols/mcp_gateway.py` (`MCPGateway`, `MCPAutoCrawler`, `AutoDiscoveredTool`) with Progressive Tool Discovery (`mcp.search_tools`, `mcp.describe_tool`), OpenAPI/callable crawling gated by explicit owner approval (`approved=False` by default), recursive `HybridSecretDetector(use_ml=False)` input/output redaction, built-in read-only platform tools (`context_graph.query`, `factory.resolve_config`), and `pvs mcp-serve` CLI.
  - Wired `A2ATaskDispatcher` to live `job_queue`/`event_bus`/`workflow_engine`, added `cancel_task()`, `A2AClient`, `POST /api/v1/a2a` JSON-RPC 2.0, and `POST /api/v1/a2a/tasks/{task_id}/cancel`; completed `MCPClient` methods and fixed `_audit_tool_call` event type.
- **Engineering Context Graph & `ContextManager` Integration (`W10-03`)**:
  - Added `src/product_value_system/context_graph/` (`EngineeringContextGraph`, `SQLiteContextGraphStore`, `RepositoryGraphIndexer`, `ContextSubgraph`, `BlastRadiusReport`) with async non-blocking SQLite storage, incremental AST/multi-language indexing (`index_changed_files`), token-budgeted `query_context()`, and transitive reverse-dependency `compute_blast_radius()`.
  - Integrated optional `context_graph` retrieval into `ContextManager.assemble_context()` (`harness/context_manager.py`).
- **Loop 1 Inner Loop, Autonomous Build Blueprint & GitHub Blob SHA Fix (`W10-04`)**:
  - Added `fabric/inner_loop.py` (`InnerLoopValidator` capped at `<= 3` auto-fix attempts, `shell=False`) wired to `pvs validate --fix` and `fabric/blueprint.py` (`AutonomousBuildBlueprint` 5-stage deterministic-first DAG on `WorkflowEngine` + `ModelGateway`).
  - Fixed `GitHubAppClient.create_branch_commit_and_open_draft_pr()` (`integrations/github_app.py`) to look up and preserve existing blob `sha` on `PUT /contents/{path}`.
- **Loop 2 Self-Healing CI & Loop 3 Read-Only AI Review Harness (`W10-05`)**:
  - Added `fabric/self_healing_ci.py` (`CIFailureClassifier`, `SelfHealingInvariants`, `SelfHealingCIController`) filtering infra flakes, blocking test deletion/weakening and human-commit overwrites (max 2 attempts, green-only push), and mounted HMAC-verified `POST /api/v1/webhooks/github/ci-autofix`.
  - Added `fabric/review_harness.py` (`ReadOnlyCodeToolBox` restricted to 5 read-only tools — zero shell/writes/checkout, `ReadOnlyReviewHarness` 3-stage changed-lines-only review without fake confidence scores, and developer `up`/`down` feedback pruning).
- **Loop 4 Green Lane, Loop 5 Merge Queue, `/api/v1/fabric` & Next.js `/fabric` Cockpit (`W10-06`)**:
  - Added `fabric/green_lane.py` (`GreenLaneEngine` commit-SHA-bound risk-gated auto-approval) and `fabric/merge_queue.py` (`MergeQueueTrafficController` peak-hour traffic shaping and `main` → `verified-main` batch promotion with Loop 2 auto-fix).
  - Mounted `/api/v1/fabric/*` control-plane router (`api/routes/fabric.py`) in `api/app_factory.py`, added Next.js 15 `/fabric` AI Fabric Cockpit (`web/src/app/fabric/page.tsx`) via Zero-Token BFF proxy allowlist, added Sphinx `docs/api/fabric.rst`, regenerated `web/openapi.json`, and refreshed `config/quality_baseline.json`.

## [4.35.0] - 2026-12-18

### Added, Consolidated & Refactored (Wave 9.2 — Architectural Island Consolidation, Unified ModelGateway, Harness/Workflow Convergence, Web BFF Feature Flags & Zero Grade-F Complexity)

- **Unified `ModelGateway`, Shared Provider Resolution & `OrchestratedStageRunner` Fixes**:
  - Added `src/product_value_system/gateway/model_gateway.py` (`ModelGateway`, `GatewayConfig`, `GatewayRequest`, `GatewayResponse`, `BudgetTier` `$`/`$$`/`$$$`, `GatewaySecurityBlockedError`, `GatewayCircuitOpenError`) and PEP 562 lazy `gateway/__init__.py`, fusing `AdvancedRouter`/`ModelRouter`, `PromptCache`/`OptimizedCache`, `HybridSecretDetector`, `OWASPCompleteController`, `DistributedFinOpsBudget`, `CostTracker`, and a runaway-spend/error circuit breaker behind a single `ModelAdapter`-compatible facade.
  - Added shared `src/product_value_system/adapters/provider_resolution.py` (`is_provider_configured`, `auto_detect_provider`, `infer_provider_from_model`, `resolve_provider_adapter`).
  - Fixed `OrchestratedStageRunner` (`workflows/stage_runner.py`) to actually honor `routed_model`/`routed_provider` (via `ModelGateway` or `adapter_factory`), fixed `_run_sandbox_verification()` to call canonical `SandboxProvider.create/execute/destroy` (with deprecation shim for legacy doubles), delegated `security/validation.py` to canonical `security.input_validator.InputValidator`, and marked legacy duplicate facades (`adapters/base_adapter.py`, `adapters/llm_adapter.py`, `routing/model_router.py`, `security/validation.py`) with `PendingDeprecationWarning`.
- **Unified Harness, Layered Workflow Convergence, CLI Auto-Provider & `resume_run()`**:
  - Wired optional `model_gateway`, `context_manager`, `memory_manager`, `quality_tracker`, and `enhanced_checkpoint_manager` into `Harness` (`harness/harness.py`), and enforced mandatory Cedar `PolicyEngine` tool authorization (`register_tool`, `authorize_tool`, `execute_tool`) + `EnhancedAgentLoop.from_harness()` in `harness/enhanced_harness.py`.
  - Converged workflow engines into explicit layers (`ConditionalStateMachine.to_workflow_stages()` → `WorkflowEngine.execute_state_machine(..., transactional=True)` → `SagaCoordinator` LIFO compensation) and exported `DurableWorkflowEngine = WorkflowEngine` in `workflows/engine.py`.
  - Fixed `ValueStreamOrchestrator.resume_run()` (`orchestrator/controller.py`) and `ValueStreamRun.add_stage_result()` (`orchestrator/state_machine.py`) to preserve `run.id`, skip already-completed stages without double-counting costs, and resume cleanly in both sequential and parallel modes.
  - Fixed `pvs run --provider auto` (`cli/main.py`, `cli/commands.py`) to auto-detect live providers (including `bedrock`), added `--use-mock`, and wired `PolicyEngine` into CLI `Harness` runs.
- **Non-Blocking Async SQLite Stores**:
  - Offloaded synchronous `sqlite3` calls inside `async def` to `asyncio.to_thread(...)` guarded by `threading.RLock()` across `persistence/run_store.py`, `persistence/platform_store.py`, `finops/distributed_budget.py`, `compliance/audit_logger.py`, `compliance/gdpr_handler.py`, `learning/analytics_adapter.py`, and `api/worker.py`.
- **Mounted `/api/v1/flags` API & Next.js `web/` Feature Flags Console**:
  - Mounted Feature Flags router at `/api/v1/flags` inside `api/app_factory.py` (`api/routes/feature_flags.py`) using `ControlPlaneAuthenticator` (`flags:read`/`flags:write` RBAC), `DistributedRateLimiter`, and HMAC `AuditLogger`, keeping `api/feature_flags_api.py` lazily exported for backwards compatibility.
  - Migrated Feature Flags admin UI into `web/src/app/flags/page.tsx` via the Zero-Token `HttpOnly` OIDC BFF (`/api/proxy/api/v1/flags`) and retired legacy standalone `web_ui/feature_flags/`.
- **Unified `PVS-*` Error Catalog & `UnifiedOutcomeHub` Bridge**:
  - Made `diagnostics/errors.py` (`ACTIONABLE_ERROR_CATALOG`, 58 canonical `PVS-*` entries + `resolve_canonical_error_code()`) the single source of truth for `devx/error_formatter.py` (`DEVX_ERROR_TEMPLATES`), removing ~500 lines of duplicated templates.
  - Added `outcomes/unified.py` (`UnifiedOutcomeHub`) bridging `learning/outcome_tracker.py` + `learning/feedback_loop.py` with `outcomes/outcome_tracker.py` + `outcomes/learning_loop.py`, with PEP 562 lazy exports in `outcomes/__init__.py` to preserve slim ASGI boot.
- **Zero Grade-F Complexity Hotspots, Debt/MI Trend Blocking & Multi-Module Mutation CI**:
  - Refactored all 6 remaining Grade-F (`CC > 40`) functions (`policy/engine.py:_fallback_evaluate`, `feature_flags/evaluator.py:normalize_targeting`, `orchestrator/workflow_engine.py:execute_workflow`, `evaluation/trajectory_evaluator.py:detect_anti_patterns`, `routing/complexity_analyzer.py:analyze`, `evaluation/batch_runner.py:_parse_single_result_line`) plus all companion `CC > 15` functions across modified modules down to `CC <= 15` (0 Grade-F functions repo-wide; 100% Cedar/Python sync `25/25`).
  - Updated `TrendTracker.compare()` (`metrics/trends.py`) to block Maintainability Index drops (`> 2.0` pts) and SQALE technical debt increases (`> 0.25` person-days), refreshed `config/quality_baseline.json` to lock in lower max complexity & debt, expanded `.github/workflows/quality_metrics.yml` mutation matrix to `metrics`, `policy`, and `security`, reconciled Sphinx docs & `docs/conf.py`, and regenerated `web/openapi.json` with `/api/v1/flags`.

## [4.34.0] - 2026-12-18

### Fixed & Hardened (Wave 9.1 — P0 Production Stabilization, Slim Boot, Metrics, EKS/gVisor & Alembic Parity)

- **Slim ASGI & Production Docker Boot (`P0-1`)**:
  - Converted 10 heavy subpackage `__init__.py` modules (`security`, `harness`, `policy`, `metrics`, `adapters`, `caching`, `agents`, `evaluation`, `brownfield`, `experiment`) to PEP 562 lazy exports via `src/product_value_system/_lazy.py`.
  - Guarded optional `msgpack` in `harness/serialization.py` (JSON fallback) and `cryptography` in `compliance/signing.py` (stdlib RFC 2104 `hmac` fallback), and made `api/app_factory.py:app` lazily instantiated via module `__getattr__` so slim ASGI/Docker boots cleanly with zero dev/ML dependencies (`tests/platform/test_sprint4_closed_loop_integrations.py` passes).
- **Security Test, Version Single-Source-of-Truth & OpenAPI Gate (`P0-2`, `P0-3`)**:
  - Updated `tests/security/test_secret_detection.py` to use `HybridSecretDetector(use_ml=False)` and canonical `[REDACTED]:AWS_ACCESS_KEY` labels (0 failures, 0 deprecation warnings).
  - Synchronized version `4.34.0` across `pyproject.toml`, `__version__.py`, `deploy/helm/product-value-system/Chart.yaml`, `web/package.json`, `CITATION.cff`, `docs/SECURITY.md`, `README.md`, and `RELEASE_NOTES.md`, upgraded `test_v1_1_enhancements.py` to enforce cross-file version parity, and regenerated `web/openapi.json` (`--check` exit `0`).
- **Prometheus Histogram, Flagger Canary & OTel Collector Alignment (`P0-4`)**:
  - Added real cumulative latency histogram exposition (`pvs_request_duration_seconds_bucket`, `_sum`, `_count`) to `PVSMetrics.render_prometheus_metrics()`.
  - Aligned `slo-canary-analysis.yaml`, `grafana-canary-dashboard.json`, and `config/prometheus/{recording,alerting}_rules.yml` to canonical `pvs_requests_total`, `pvs_errors_total`, and `pvs_request_duration_seconds_bucket` metrics, and set `namespace: ""` in `deploy/otel-collector-config.yaml` to eliminate `pvs_pvs_*` double-prefixing.
- **Terraform EKS ↔ Helm gVisor, Zero-Trust NetworkPolicy & Dockerfile Parity (`P0-5`)**:
  - Aligned EKS sandbox node group labels (`pvs.io/node-role=sandbox` + `gvisor-enabled=true`) and tolerations (`pvs.io/sandbox=true:NoSchedule` + `gvisor-workload:NoSchedule`) across Terraform and Helm `RuntimeClass`/`deployment-secure.yaml`.
  - Aligned `values-security-enhanced.yaml` & `deployment-secure.yaml` to port `8000`, `/ready`, K8s 1.30+ GA `appArmorProfile`, `component: api` routing selector, configurable `allowedCidrs` + `observability` namespace in `network-policy-zero-trust.yaml`, and `chmod -R a+rX /app /opt/venv` in `Dockerfile`.
- **CI Security Gates & Alembic Migrations `006`–`008` (`P0-6`)**:
  - Guarded `.github/workflows/deploy-hardened.yml` against unintended push auto-deploys, enforced strict `pip-audit` (removed `|| true`), fixed dead Snyk/Slack `if:` secret scopes, pinned `snyk/actions/python@0.4.0`, added `docker/agent-sandbox/Dockerfile` to Trivy scanning, and added `values-security-enhanced.yaml` Helm/kubeconform linting in `ci.yml`.
  - Added dialect-portable Alembic revisions `006_feature_flags.py`, `007_saga_tables.py`, and `008_outcome_tables.py` so `alembic upgrade head` creates all feature flag, saga, and outcome tables in production.

## [4.33.0] - 2026-12-18

### Added (W8-06 — Conditional Workflow State Machine / ARCH-001)

- **Conditional State Machine, Decision Gates, Safe AST Evaluator & Backoff Retries (`src/product_value_system/orchestrator/`)**:
  - Added `ConditionalStateMachine`, `StageConfig`, `TransitionCondition`, `WorkflowContext`, `WorkflowResult`, `WorkflowValidationError`, and `CycleDetectedError` (`conditional_state_machine.py`) supporting conditional stage skipping, N-way branching, dynamic runtime stage mutations (`add_stage`, `remove_stage`, `replace_stage`), DAG cycle validation, parallel fork/join groups, and Mermaid graph rendering.
  - Added `DecisionGate`, `DecisionRule`, `DecisionOutcome`, and zero-`eval` `SafeConditionEvaluator` (`decision_gate.py`) blocking dunder/unsafe AST nodes while supporting comparisons, logical operators, container membership, dict/attribute lookup, and deterministic routing traces.
  - Added `RetryConfig`, `RetryStrategy`, `RetryAttemptRecord`, `RetryOutcome`, and `RetryExhaustedError` (`retry_strategy.py`) providing bounded exponential backoff with ±25% jitter, configurable `skip_on_exhaustion`, and structured attempt telemetry.
  - Added `WorkflowDSL` (`workflow_dsl.py`) YAML parser, fail-fast DAG validator, built-in offline stage executors, custom executor registry, and CLI (`python -m product_value_system.orchestrator.workflow_dsl`).
- **Backward-Compatible Integrations**:
  - Extended `ParallelExecutor` (`parallel_executor.py`) with `execute_stage_configs()` and dual class/instance `ParallelExecutor.execute_parallel()` preserving full EVO-028 and W5-02 compatibility.
  - Extended `ValueStreamStateMachine` (`state_machine.py`) with opt-in `set_stage_condition()`, `add_decision_gate()`, `add_stage()`, `remove_stage()`, and `to_conditional_state_machine()` while keeping linear `STAGE_ORDER` progression unchanged by default.
  - Integrated `conditional_state_machine` and `execute_conditional_workflow()` into `EnhancedAgentLoop` (`src/product_value_system/harness/enhanced_harness.py`).
- **Example YAML Workflows, Documentation, Troubleshooting & Tests**:
  - Added 6 executable YAML workflows (`examples/workflows/{linear,conditional,branching,parallel,retry,complex}_workflow.yaml`) + `examples/workflows/README.md`.
  - Added 4 guides (`docs/orchestrator/{conditional_workflows,workflow_dsl_reference,decision_gates,parallel_execution}.md`), updated Sphinx API docs (`docs/api/orchestrator.rst`), and updated `docs/troubleshooting/runbooks/state_machine_failures.md`.
  - Added 65+ unit, integration, and regression tests in `tests/orchestrator/`.

## [4.32.0] - 2026-12-18

### Added (W8-05 — Open Source Maturity & Academic Citation Package / CAP-006 / CAP-007)

- **Contribution, Governance & GitHub Community Health Files**:
  - Enhanced `CONTRIBUTING.md` (linking W8-04 `./scripts/setup_dev_env.sh`, `docs/onboarding/`, `ruff`/`mypy`/`CC <= 15`/Sphinx gates, Conventional Commits, and issue/PR templates) and `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1 enforcement impact ladder).
  - Added 4 form-validated YAML issue templates (`.github/ISSUE_TEMPLATE/{bug_report,feature_request,documentation,performance}.yml`) + `config.yml` (private Security Advisories & Discussions routing, complementing `incident-report.md`), `.github/PULL_REQUEST_TEMPLATE.md`, `.github/GOVERNANCE.md`, `.github/SECURITY.md`, and `.github/FUNDING.yml`.
  - Added GitHub community automation workflows: `.github/workflows/{stale,greet-new-contributors,community-health}.yml`.
- **Academic Citation & Zenodo Integration**:
  - Added CFF 1.2.0-compliant `CITATION.cff` (Apache-2.0) and `.zenodo.json` metadata, plus BibTeX, APA, and MLA citation blocks in `README.md`.
- **Community & Maintainer Playbooks + Validation Tests**:
  - Added 7 community guides (`docs/community/{index,communication,recognition,code_of_conduct_enforcement,faq,rfc_template}.md`, `meeting_notes/README.md`) and 6 maintainer guides (`docs/maintainers/{index,review_guidelines,release_process,triage_guide,onboarding,security_response}.md`).
  - Added `tests/community/test_{templates,citation,documentation}.py` verifying template schemas, CFF 1.2.0 compliance, `.zenodo.json`, workflows, and community health completeness.

## [4.31.0] - 2026-12-18

### Added (W8-04 — Enhanced Developer Experience Tooling / DEVX-001)

- **Interactive Debugging REPL & Introspection Suite (`src/product_value_system/devx/`)**:
  - Added `ProductValueREPL` (`repl.py`) + `pvs-repl` entry point in `pyproject.toml`, featuring 13 commands (`help`, `inspect`, `replay`, `logs`, `health`, `load`, `config`, `adapters`, `metrics`, `traces`, `explain`, `clear`, `exit`/`quit`), plugin command handlers (`devx/commands/{inspect,replay,logs,health}_cmd.py`), `prompt_toolkit` TTY tab-completion + history, and piped stdin fallback.
  - Added `StateInspector` (`state_inspector.py`) with Rich tree/table views, long-value truncation, secret-redacted LLM request/response inspection, `TelemetryViewer` (`telemetry_viewer.py`), and `WorkflowReplayer` (`workflow_replay.py`) with W8-02 RCA step annotations.
  - Added Rich `ActionableError`, `AdapterAuthenticationError`, `format_exception_rich()`, and 55-entry `DEVX_ERROR_TEMPLATES` catalog (`error_formatter.py`).
  - Added `tools/pvs-debug` and `tools/pvs-dev` CLI wrappers.
- **One-Command Setup, IDE Integration, Onboarding Docs & Tests**:
  - Added `scripts/setup_dev_env.sh`, `scripts/validate_dev_env.py`, and `scripts/generate_api_key_config.py`.
  - Added PEP 561 `src/product_value_system/py.typed` and VSCode team configuration (`.vscode/{settings,extensions,launch,tasks}.json`, ignoring `.vscode/settings.local.json`).
  - Added 5 onboarding guides (`docs/onboarding/{index,dev_environment_setup,architecture_walkthrough,first_contribution,checklist}.md`), Sphinx API autodoc section (`docs/api/diagnostics.rst`), and comprehensive test suites in `tests/devx/`.

## [4.30.0] - 2026-12-17

### Added & Refactored (W8-03 — Code Complexity, SQALE Technical Debt & Mutation Testing / TEST-005 / TEST-006)

- **Code Complexity, Maintainability, SQALE Technical Debt & Trend Tracking (`src/product_value_system/metrics/`)**:
  - Added `ComplexityTracker` (`complexity_tracker.py`) computing McCabe cyclomatic complexity (via Radon), recursive nesting-aware SonarSource cognitive complexity, and maintainability index across sync/async functions, methods, modules, and full codebases.
  - Added `MaintainabilityAnalyzer` (`maintainability.py`) computing Maintainability Index, Halstead software-science metrics, SLOC/LLOC, and comment ratios.
  - Added `TechnicalDebtCalculator` (`technical_debt.py`) quantifying remediation cost in minutes/person-days and SQALE A–E ratings, plus `TrendTracker` (`trends.py`) for JSON/JSONL snapshot persistence and baseline regression comparison.
  - Added Matplotlib/HTML visualization builders (`reports/dashboard.py`, `reports/html_generator.py`) and extended `src/product_value_system/metrics/__init__.py` without altering legacy DevX/SPACE exports.
- **Top-5 Grade-F Complexity Hotspots Refactored to `CC <= 15` (Zero Regressions)**:
  - `Harness.invoke_model` (`src/product_value_system/harness/harness.py`): `CC 70 (F) → 6 (B)` (`-91%`).
  - `MLSecretDetector._score_with_ml_classifier` (`src/product_value_system/security/ml_secret_detector.py`): `CC 67 (F) → 14 (C)` (`-79%`).
  - `SlackHITLHandler.handle_interaction` (`src/product_value_system/integrations/slack_hitl.py`): `CC 56 (F) → 8 (B)` (`-86%`).
  - `AdvancedRouter._route_sync` (`src/product_value_system/routing/advanced_router.py`): `CC 51 (F) → 9 (B)` (`-82%`).
  - `EnhancedAgentLoop.run` (`src/product_value_system/harness/enhanced_harness.py`): `CC 49 (F) → 7 (B)` (`-86%`).
- **Radon, Mutmut, Quality Gates, Documentation & Tests**:
  - Added `.radon.cfg`, `.mutmut-config.py`, `config/quality_baseline.json`, `scripts/{generate_complexity_report,generate_mutation_report,check_quality_gates}.py`, `[project.optional-dependencies].quality` in `pyproject.toml`, `.gitignore` rules (`.mutmut-cache`, `html/`, `docs/metrics/_reports/`), and `.github/workflows/quality_metrics.yml`.
  - Added 5 guides under `docs/metrics/` (`index`, `complexity_guide`, `mutation_testing_guide`, `refactoring_playbook`, `quality_gates`), Sphinx API autodoc integration (`docs/api/observability.rst`), and comprehensive test suites in `tests/metrics/`.

## [4.29.0] - 2026-12-17

### Added (W8-02 — Advanced Troubleshooting System & Diagnostic CLI / DOC-003 / DEVX-001)

- **Diagnostic CLI & 54 Automated Health Checks (`src/product_value_system/diagnostics/`)**:
  - Added `pvs-diagnose` CLI entry point (`pyproject.toml` `[project.scripts]` + `diagnostics` optional extra) powered by `click` and `rich`, supporting `--category=all|adapter|network|config|integration|performance|dependency`, `--verbose`, `--json`, `--fix`, `--timeout`, `--live`, `--version`, `explain "<error>"`, and POSIX exit codes (`0=pass`, `1=fail`, `2=warning`).
  - Implemented 54 isolated, read-only, timeout-protected health checks across 6 categories (`adapter_checks.py` [10], `network_checks.py` [9], `config_checks.py` [10], `integration_checks.py` [10], `performance_checks.py` [8], `dependency_checks.py` [7]) executing in parallel in `<3s` locally.
- **Root Cause Analysis, Remediation Engine & Reporters**:
  - Added `RootCauseAnalyzer` (`rca_engine.py`) correlating failed checks, error strings, and Wave 5 `TelemetrySnapshot` metrics against 12 production failure patterns with calibrated confidence ranking (`>=80%`) and multi-failure diagnosis.
  - Added `RemediationEngine` (`remediation.py`) emitting prioritized (`P0`–`P2`) copy-paste playbooks with verification commands and runbook links, plus `ConsoleReporter` (Rich tables/panels) and `JSONReporter` (`schema_version: 1.0.0`).
- **Actionable Error Messages & Adapter Enhancements**:
  - Added `ActionableError` and a 55-entry `ACTIONABLE_ERROR_CATALOG` (`errors.py`) with explicit `remediation_hint` and `documentation_link` fields across all platform domains.
  - Upgraded `ModelError`, `RateLimitError`, `NetworkError`, and `StructuredOutputError` with backward-compatible `remediation_hint` / `documentation_link` support and added `LLMAdapterError` and `AuthenticationError` in `src/product_value_system/adapters/model_adapter.py`.
- **Troubleshooting Hub, 20 Google SRE Runbooks, Sphinx API Page, CI & Tests**:
  - Added `docs/troubleshooting/{index,quick_reference,emergency_procedures}.md` and 20 structured runbooks under `docs/troubleshooting/runbooks/`.
  - Integrated `docs/api/diagnostics.rst` into the Sphinx API portal (`docs/api/index.rst`, 8 architectural layers, strict `sphinx-build -W` 0 warnings).
  - Added `.github/workflows/diagnostics.yml` and 4 test suites in `tests/diagnostics/` (`test_health_checks.py`, `test_rca_engine.py`, `test_remediation.py`, `test_cli.py`).

## [4.28.0] - 2026-12-17

### Added (W8-01 — Comprehensive API Documentation System / DOC-002 / DEVX-001)

- **Sphinx Auto-Generated API Documentation Infrastructure (`docs/`)**:
  - Added `docs/conf.py` (Sphinx `autodoc`, `napoleon`, `viewcode`, `intersphinx`, `autosummary`, `coverage`, `sphinx_autodoc_typehints`, `sphinx_copybutton`, `myst_parser`, `sphinx_rtd_theme`, dynamic version from `pyproject.toml`), `docs/Makefile`, `docs/make.bat`, `docs/_static/custom.css`, and `.readthedocs.yml`.
  - Added documentation portal homepage (`docs/index.rst`), 5-minute onboarding (`docs/getting-started.rst`), installation guide (`docs/installation.rst`), 4 integration guides (`docs/guides/`), and 7 auto-generated API layer references (`docs/api/{index,core,orchestrator,adapters,security,evaluation,observability,deployment}.rst` with `84` `.. autoclass::` directives).
- **Docstring Standardization (`>98%` `interrogate` Coverage)**:
  - Standardized 1,032 missing public class and method docstrings to Google style across 143 Python modules in `src/product_value_system/`, raising `interrogate` public API coverage from `73.3%` to `98.8%` with zero runtime behavior changes (`ruff` and global 386-file `mypy` clean).
- **52 Executable Zero-Cost Code Examples, Tests & CI/CD**:
  - Added 52 standalone `$0` executable Python examples in `docs/examples/` (`01`–`52`) indexed by `docs/examples_index.rst`.
  - Added `tests/docs/test_{documentation_build,code_examples,docstring_quality}.py`, `[project.optional-dependencies].docs` + `[tool.interrogate]` in `pyproject.toml`, `docs/_build/` in `.gitignore`, and `.github/workflows/docs.yml` for PR validation and GitHub Pages publishing.

## [4.27.1] - 2026-12-13

### Fixed & Polished (Post-Wave 7 General Audit Hardening)

- **Type Safety (`100%` Global Mypy Clean across all 386 source files)**:
  - `src/product_value_system/policy/policy_test_generator.py`: Replaced dynamic attribute assignment (`wrapped.__policy_invariant__`) with `setattr(...)`, eliminating the sole global `mypy` error across the entire repository.
- **Secret Detection Deprecation Cleanup (`0` Runtime `DeprecationWarning`s)**:
  - `src/product_value_system/security/hybrid_detector.py`: Added backward-compatible `redact_secrets()` alias on `HybridSecretDetector`.
  - Migrated remaining runtime/adapter/evaluation/integration/script callers (`openai_adapter.py`, `gemini_adapter.py`, `azure_openai_adapter.py`, `ollama_adapter.py`, `batch_adapters.py`, `trajectory_capture.py`, `github_pr_triage.py`, `agentic_guardrails.py`, `output_sanitization.py`, `validation.py`, `scripts/{pre-commit-secret-scan,curate_golden_dataset,scan-text}.py`) from deprecated `SecretDetector()` to `HybridSecretDetector(use_ml=False)`.
- **PostgreSQL Migration Idempotency Bugfix (`007`, `008`, `009`)**:
  - Added missing `INSERT INTO schema_migrations (version) VALUES (7|8|9) ON CONFLICT (version) DO NOTHING;` statements to `migrations/postgres/{007_feature_flags,008_saga_tables,009_create_outcome_tables}.sql` so `PostgresDatabase.migrate()` is strictly idempotent on repeat passes.
- **Version Parity & Repo Hygiene**:
  - Synchronized package and portal versions to `4.27.1` across `src/product_value_system/__version__.py`, `pyproject.toml`, `web/package.json`, `README.md`, `docs/README.md`, and `tests/unit/test_v1_1_enhancements.py`.
  - Added `coverage_reports/` to `.gitignore` so running `scripts/check_policy_gates.py` keeps the working tree clean.

## [4.27.0] - 2026-12-13

### Added (W7-03 — Outcome Measurement System / CAP-003)

- **Post-Launch Outcome Framework, Causal Attribution & Learning Loop (`src/product_value_system/outcomes/`)**:
  - `outcome_definitions.py`: Added `OutcomeType`, `OutcomeDirection` (`HIGHER_IS_BETTER` / `LOWER_IS_BETTER`), `OutcomeDefinition`, `OutcomeTaxonomy`, and `OUTCOME_DEFINITIONS` mapping all 8 AI use cases (`value_chain_strategy`, `market_positioning`, `technical_implementation`, `testing_strategy`, `user_onboarding_optimization`, `pricing_packaging_strategy`, `cloud_finops_architecture`, `legacy_modernization_plan`) with 30/60/90-day windows and USD business valuation.
  - `attribution_model.py`: Added `CausalAttributionModel`, `AttributionMethod`, and `AttributionResult` implementing 4 quasi-experimental estimators (`Propensity Score Matching`, `Difference-in-Differences`, `Regression Discontinuity Design`, `Interrupted Time Series`) with exact standard errors, 95% confidence intervals, calibrated confidence scores, and automatic method selection.
  - `outcome_tracker.py`: Added `OutcomeTrackerService` with automated 30/60/90-day checkpoint scheduling, optional durable SQLite persistence, 100% recommendation tracking coverage reporting, connector ingestion, and attribution persistence.
  - `learning_loop.py`: Added `LearningLoopSystem`, `ParameterProfile`, `ConfigurationUpdate`, and `LearningLoopFeedback` mining success/failure patterns, auto-tuning temperature/prompt/context/model policies under a `<7-day` feedback cycle SLA, and tracking rolling improvement deltas.
- **Connectors, Impact Dashboard, Migrations, Tests & Docs**:
  - Added async `JiraOutcomeClient` (`src/product_value_system/integrations/jira_integration.py`) and `MixpanelOutcomeClient` (`src/product_value_system/integrations/mixpanel_integration.py`) exported lazily via `src/product_value_system/integrations/__init__.py`.
  - Added `OutcomeImpactDashboard` (`src/product_value_system/analytics/outcome_dashboard.py`) with ROI computation, Prometheus exposition output, and provisioned Grafana v39 dashboard (`monitoring/grafana/dashboards/outcomes_roi.json`).
  - Added idempotent PostgreSQL 14+ outcome schema migrations (`deploy/migrations/008_create_outcome_tables.sql` and `migrations/postgres/009_create_outcome_tables.sql`).
  - Added 4 test suites (`tests/outcomes/test_{outcome_tracker,attribution_model,learning_loop,synthetic_outcomes}.py`) and 3 guides (`docs/product/{outcome-measurement-guide,attribution-methods,learning-loop-operations}.md`).

## [4.26.0] - 2026-12-13

### Added (W7-02 — Zero-Trust Sandbox Architecture / SEC-009)

- **gVisor, Seccomp, AppArmor/SELinux & Zero-Trust Helm Artifacts (`deploy/helm/product-value-system/`)**:
  - `values-security-enhanced.yaml`: Added zero-trust security overlay enabling `runtime.class: gvisor`, non-root UID/GID `65534`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, SELinux MCS `s0:c123,c456`, strict mTLS, and Falco monitoring.
  - `templates/gvisor-runtime-class.yaml`: Added `RuntimeClass` `gvisor` (`handler: runsc`, `150Mi`/`150m` `podFixed` overhead, nodeSelector/toleration) and `gvisor-config` `runsc.toml`.
  - `templates/seccomp-profile-configmap.yaml` & `templates/apparmor-profile-configmap.yaml`: Added deny-by-default `ai-agent-strict.json` Seccomp profile (`SCMP_ACT_ERRNO`, 0 escape syscalls allowed) and `ai-agent-strict` AppArmor MAC profile denying `/etc/shadow`, `/var/run/docker.sock`, `/proc/self/mem`, `/sys/fs/cgroup/**`, `mount`, `ptrace`, and privileged capabilities.
  - `templates/network-policy-zero-trust.yaml`, `templates/deployment-secure.yaml` & `templates/service-account-limited.yaml`: Added zero-trust `NetworkPolicy` (blocking AWS IMDS `169.254.169.254/32` & RFC1918 private CIDRs) + Istio `PeerAuthentication: STRICT`, hardened gVisor `Deployment` (`hostNetwork/PID/IPC: false`), and least-privilege `ServiceAccount` (`automountServiceAccountToken: false`).
  - `falco/{falco-rules-ai-agent,falco-config,falco-daemonset}.yaml`: Added 6 AI-specific Falco runtime detection rules (container escape, cgroup/Dirty Pipe exploit, privilege escalation, IMDS exfiltration, suspicious filesystem access, unexpected egress), `modern_ebpf` configuration, and hardened `DaemonSet`.
  - `scripts/{install-gvisor,apply-security-profiles,test-sandbox-isolation}.sh`: Added idempotent node installation, profile deployment, and live gVisor isolation smoke scripts.
- **Zero-Trust Policy-as-Code Auditor, Tests & Docs**:
  - Added `src/product_value_system/sandbox/zero_trust.py` (`SeccompProfileValidator`, `MACProfileValidator`, `FalcoRuleEngine`, `ZeroTrustSandboxAuditor`) exported via `src/product_value_system/sandbox/__init__.py`.
  - Added 4 security test suites (`tests/security/test_{container_breakout,privilege_escalation,network_exfiltration,gvisor_performance}.py`) and 4 operational guides (`docs/security/{zero-trust-sandbox-architecture,gvisor-operations,security-testing-guide,incident-response-runbook}.md`).

## [4.25.0] - 2026-12-13

### Added (W7-01 — Complete OWASP LLM Top 10 Coverage / SEC-003, SEC-004, SEC-005, SEC-010)

- **LLM03 Training Data Poisoning (`src/product_value_system/security/data_poisoning/`)**:
  - `poison_detector.py`: Added `DataPoisonDetector` and `PoisonDetectionResult` with 2-sample KS + binned KL statistical divergence tests, IsolationForest outlier detection, per-class label z-score checks, and BadNets / zero-width Unicode trigger detection.
  - `data_validator.py` & `secure_training.py`: Added `TrainingDataValidator` (SHA-256 dataset manifest digest, length/duplicate bounds, prompt-injection & secret contamination scans) and fail-closed `SecureTrainingPipeline` with provenance tracking and optional quarantine.
- **LLM05 Supply Chain Vulnerabilities (`src/product_value_system/security/supply_chain/`)**:
  - `sbom_generator.py`: Added `SBOMGenerator`, `SBOM`, and `ComponentMetadata` cataloging base models, installed Python packages via stdlib `importlib.metadata`, datasets, and plugins with JSON and **CycloneDX 1.4** export.
  - `dependency_scanner.py` & `provenance_tracker.py`: Added offline `DependencyScanner` (AI/ML CVE catalog, SBOM enrichment, strict `requirements.lock` pin auditing) and `ModelProvenanceTracker` (SHA-256 integrity verification, provider allowlists, unsafe pickle-format rejection, risk grading).
- **LLM09 Misinformation (`src/product_value_system/security/misinformation/`)**:
  - `confidence_calibrator.py`: Added `ConfidenceCalibrator` and `CalibrationResult` combining logit temperature scaling, linguistic uncertainty/hedging markers, factual claim density, generation parameter analysis, and hallucination risk penalties.
  - `hallucination_detector.py` & `fact_checker.py`: Added `HallucinationDetector` (self-contradictions, vague attribution, fabricated citation URLs, source/numeric groundedness) and `FactCheckClient` / `MisinformationGuard` (claim extraction, offline source attribution + optional async external verifier hook).
- **LLM10 Model Theft (`src/product_value_system/security/model_theft/`)**:
  - `extraction_detector.py`: Added `ExtractionDetector` and `ExtractionAlert` detecting sliding-window volume spikes, pairwise bigram Jaccard systematic exploration, variation/boundary/adversarial probe patterns, graduated actions (`allow` / `rate_limit_*` / `blocked`), and admin unblock.
  - `query_analyzer.py` & `watermarking.py`: Added `QueryPatternAnalyzer` (per-actor sliding-window rate limiting, Shannon entropy, lexical diversity, burst QPS anomalies) and `ModelWatermarker` (invisible zero-width Unicode + HMAC-SHA256 provenance watermarking & verification).
- **Unified OWASP Controller, Coverage CLI, Tests & Docs**:
  - Added `src/product_value_system/security/owasp_complete.py` (`OWASPCompleteController` orchestrating all 10/10 controls + live dashboard snapshot), `src/product_value_system/security/owasp_coverage_report.py` CLI (`100%` 10/10 compliance), and updated `src/product_value_system/security/__init__.py`.
  - Added 5 security test suites (`tests/security/test_{data_poisoning,supply_chain,misinformation,model_theft,owasp_complete}.py`) and 5 security guides (`docs/security/{owasp-llm-top-10-complete,data-poisoning-defense,supply-chain-security,misinformation-mitigation,model-theft-protection}.md`).

## [4.24.0] - 2026-12-12

### Added (W6-04 — Advanced Model Routing Framework / PERF-002 / COST-001)

- **Advanced Routing Layer (`src/product_value_system/routing/`)** (100% backward-compatible with EVO-026 `ModelRouter`, `RoutingDecision`, and EVO-P3-11 `ContextualBanditRouter`):
  - `types.py`: Added `ComplexityTier`, `ComplexityAnalysis`, `QualityPrediction`, `CostEstimate`, `ParetoModel`, `BanditContext`, `BanditState`, `ModelMetadata`, `RoutingStrategy`, `AdvancedRoutingDecision` (aliased `RoutingDecision` inside W6-04 modules), `RoutingOutcome`, `RoutingConfigError`, and `NoEligibleModelError`.
  - `model_registry.py`: Added thread-safe `ModelRegistry` with default multi-provider catalog, model versioning, runtime enable/disable, 1-hour sliding-window health checks (`>10%`) & circuit breaker (`>50%`), escalation chains, and running performance averages.
  - `complexity_analyzer.py`: Added sub-5ms `TaskComplexityAnalyzer` scoring prompts `0–100` (`SIMPLE` / `MEDIUM` / `COMPLEX`) using prompt length, sentence count, code/structured-data markers, keyword complexity, domain classification (`coding`, `math`, `reasoning`, `creative`, `extraction`, `general`), and optional `analyze_with_llm()` fallback.
  - `quality_predictor.py`: Added `<3ms` Bayesian-shrunk `QualityPredictor` with complexity-mismatch adjustments, calibrated 95% confidence intervals (wider for cold-start models), domain/tier threshold resolution, batch prediction, and online `update_history()` adaptation.
  - `cost_optimizer.py`: Added `CostOptimizer` implementing token cost estimation, 3D Pareto frontier dominance computation over `(quality, cost, latency)`, constrained cheapest selection (`select_cheapest`), and user-weighted Pareto selection (`select_weighted`).
  - `bandit_router.py`: Extended alongside EVO-P3-11 `ContextualBanditRouter` with W6-04 `ThompsonSamplingRouter` (contextual Beta-Bernoulli posteriors, `min_samples_per_model` cold-start guard, epsilon-greedy fallback, atomic JSON persistence with corruption recovery, and rolling regret tracking).
  - `config_loader.py` & `advanced_router.py`: Added strict Pydantic v2 YAML policy loader (`load_routing_bundle`, `is_advanced_routing_enabled`) and `AdvancedRouter` orchestrator supporting 5 strategies (`complexity`, `cost_optimized`, `bandit`, `cascade`, `pareto`), `route_with_fallback()` (max 2 retries, exponential backoff, rate-limit/timeout/quality escalation), A/B experiment traffic splitting with two-proportion z-test reporting, YAML hot-reload (`reload()`), and decision audit logs.
- **Configuration & Integrations**:
  - Added 5 policy YAML files under `config/routing/` (`routing_config.yaml`, `complexity_thresholds.yaml`, `quality_requirements.yaml`, `model_mappings.yaml`, `bandit_config.yaml`).
  - Extended `config/model_adapters.yaml` and `RemoteModelAdapterSchema` in `src/product_value_system/contracts/config_schemas.py` with optional `complexity_tier`, `cost_per_1k_tokens`, and `latency_p95_ms` metadata.
  - Extended `CachedLLMAdapter` (`src/product_value_system/adapters/llm_adapter.py`) and `Harness` (`src/product_value_system/harness/harness.py`) with opt-in `ENABLE_ADVANCED_ROUTING` (default OFF) routing and safe degradation.
  - Extended `PVSMetrics` (`src/product_value_system/monitoring/metrics.py`) with `record_routing_decision()` and `get_routing_metrics_snapshot()`.
- **Fixtures, Tests & Documentation**:
  - Added `tests/fixtures/routing_golden_dataset.jsonl` (`1,000` labeled prompts) and `tests/fixtures/routing_eval_dataset.jsonl` (`500` eval samples with per-model ground-truth rubrics).
  - Added unit (`tests/unit/routing/`), E2E (`tests/integration/test_routing_e2e.py`), cost/quality validation (`tests/validation/test_cost_reduction.py`, `tests/validation/test_quality_preservation.py`), and performance (`tests/performance/test_routing_latency.py`) suites.
  - Added `docs/routing/advanced-routing.md` and `docs/routing/routing-algorithms.md`, and updated `README.md` and `docs/README.md`.

## [4.23.0] - 2026-12-12

### Added (W6-03 — Multi-Tier Prompt Caching System / PERF-001)

- **4-Tier Caching Layer (`src/product_value_system/caching/`)** (100% backward-compatible with EVO-025 `PromptCache` and backends):
  - `models.py`: Added `CacheEntry` (with SHA-256 integrity checksums and `PVZC` gzip compression framing), `CacheKey` (deterministic normalized SHA-256 + kwargs hashing), `CacheMetrics`, and `BaseCache` ABC.
  - `l1_memory_cache.py`: Added async `asyncio.Lock`-guarded `L1MemoryCache` (`OrderedDict` LRU, configurable `max_size` / TTL, lazy & proactive expiry cleanup).
  - `l2_disk_cache.py`: Added `L2DiskCache` with 2-level hash-prefix sharding, gzip level-6 compression, optional `aiofiles` + `asyncio.to_thread` async I/O, corruption deletion, ENOSPC 10% emergency eviction, and periodic expiry cleanup.
  - `redis_cache.py`: Added `RedisCache` (L3) supporting optional `redis.asyncio` or injectable async clients, `get_many`/`set_many` pipelining, `>10KB` compression, exponential retries, namespace prefix isolation, and graceful degradation.
  - `semantic_cache.py`: Added `SemanticCache` (L4) supporting optional `sentence-transformers` + `pgvector` HNSW DDL (`m=16, ef_construction=64`), L1 LRU embedding memoization, dimension-mismatch recovery, and fast 384-dim deterministic local fallback (`100%` precision / `100%` recall on 100 labeled prompt pairs @ `0.95`).
  - `invalidation.py`: Added `CacheInvalidator` supporting exact keys, glob wildcards (`*`), regex (`re:...`), TTL sweeps, tier clears, and lifecycle event hooks (`model_changed`, `agent_config_changed`, `prompt_template_updated`).
  - `optimized_cache.py` & `__main__.py`: Added `OptimizedCache` (`L1 -> L2 -> L3 -> L4 -> LLM`, write-through, read-repair promotion, `warm_cache` / `warm_from_file`, cost-savings accounting, `PVSMetrics` integration) and CLI `python -m product_value_system.caching clear|stats`.
- **Adapter, Monitoring & Config Integrations**:
  - `src/product_value_system/adapters/llm_adapter.py`: Added transparent `CachedLLMAdapter` (`LLMAdapter`) middleware wrapping any `ModelAdapter`, `ILLMAdapter`, or callable with `bypass=True` support.
  - `src/product_value_system/monitoring/metrics.py`: Added `PVSMetrics.record_cache_event()` and `get_cache_metrics_snapshot()`.
  - `config/caching.yaml`, `config/warm_cache_prompts.txt`, and `src/product_value_system/contracts/config_schemas.py`: Extended `CachingConfigFile` backward-compatibly with L1/L2/L3/L4 tier settings (`L1/L2` ON, `L3/L4` opt-in OFF).
- **Fixtures, Tests & Documentation**:
  - Added `tests/fixtures/production_prompts.txt` (`1,000` prompts, `63.0%` hit rate) and `tests/fixtures/semantic_prompt_pairs.json` (`100` labeled pairs).
  - Added unit (`tests/unit/caching/`), E2E (`tests/integration/test_caching_e2e.py`), and performance (`tests/performance/test_cache_{latency,hit_rate}.py`) suites.
  - Added `docs/performance/prompt-caching.md` and updated `README.md` and `docs/README.md`.

## [4.22.0] - 2026-12-12

### Added (W6-02 — Experiment Design Framework / CAP-004)

- **Experimentation Layer (`src/product_value_system/experiment/`)** (100% backward-compatible with EVO-016 `ABTest`, `PowerAnalyzer`, and `models.ExperimentDesign`):
  - `power_analysis.py`: Added `PowerAnalysis`, `PowerAnalysisResult`, `cohen_h()`, and `interpret_effect_size()` backed by exact `scipy.stats` non-central `t` (`nct`), two-proportion `z` (`norm`), and non-central chi-square (`ncx2`) distributions matching R `pwr` (`pwr.t.test`, `pwr.2p.test`, `pwr.chisq.test`) across `108` reference scenarios within `0.1%`, plus `> 1B` feasibility warnings.
  - `stratified_sampler.py`: Added vectorized `StratifiedSampler`, `StratumDefinition`, and `SamplingPlan` supporting proportional and Neyman optimal allocation, optional holdout splits (`sample_with_holdout()`), continuous quantile binning, chi-square/Welch-t balance diagnostics, `< 10` stratum and `> 10%` imbalance warnings, and reproducible JSON export.
  - `statistical_tests.py`: Added `StatisticalTests`, `TestResult`, and `BayesianTestResult` providing Welch's t-test, Student's t-test (with Levene variance check), two-proportion z-test (continuity correction, odds/risk ratios), chi-square (Cramér's V, `< 5` expected count guard), Bonferroni/Benjamini-Hochberg adjustments, O'Brien-Fleming/Pocock sequential alpha spending, Bayesian Beta-Binomial (with posterior predictive checks) and conjugate NIG Bayesian t-test, plus async wrappers.
  - `bandit_allocator.py`: Added sub-millisecond `BanditAllocator`, `ArmState`, and `BanditState` implementing binary & Gaussian Thompson Sampling, UCB1, Epsilon-Greedy (constant/linear/exponential decay), delayed-reward buffering, cumulative regret tracking, and convergence diagnostics.
  - `design_framework.py`: Added `ExperimentDesignFramework`, W6-02 `ExperimentDesign` (re-exported as `FrameworkExperimentDesign` from `__init__.py` to preserve EVO-016 `ExperimentDesign`), and `DesignValidation` with underpowered/imbalanced/short-duration/guardrail checks, YAML/JSON serialization, and W3-01 SLO guardrail loading.
  - `mlflow_tracker.py`: Added `MLflowExperimentTracker` supporting Databricks/OSS MLflow, background non-blocking logging queue, HTML report generation, and automatic local JSONL/artifact fallback with retry buffering (`retry_pending()`).
- **Configuration, Fixtures, Tests & Documentation**:
  - Added strict `config/experiment_config.yaml` (safe opt-in `mlflow.enabled: false`, `tracking_uri: local` default) registered via `ExperimentConfigFile` in `src/product_value_system/contracts/config_schemas.py`.
  - Added `tests/fixtures/r_pwr_reference_scenarios.csv` (`108` R `pwr` reference scenarios) and `tests/fixtures/example_experiments/` (`checkout_ab_experiment.yaml`, `bandit_onboarding_experiment.yaml`).
  - Added unit (`tests/unit/experiment/`), R & Monte Carlo validation (`tests/validation/test_power_vs_r.py`, `test_type_i_error.py`), E2E (`tests/integration/test_experiment_e2e.py`), and performance (`tests/performance/test_experiment_performance.py`) suites.
  - Added comprehensive guide `docs/product/experiment-design-guide.md` and updated `README.md` and `docs/README.md`.

## [4.21.0] - 2026-12-12

### Added (W6-01 — TinyTroupe Synthetic Customer Simulation Integration / CAP-001)

- **Simulation Layer Extensions (`src/product_value_system/simulation/`)** (100% backward-compatible with EVO-009):
  - `persona_manager.py`: Added `Persona`, `PersonaManager`, `PersonaNotFoundError`, `PersonaValidationError`, natural-language persona parsing, template overrides, multi-criteria filtering, 50KB file-size enforcement, EVO-009 `to_persona_definition()` bridge, and `compute_diversity_metrics()` (Shannon demographic entropy & max pairwise Jaccard similarity).
  - `personas/` (**50 diverse zero-PII JSON templates**): Exact coverage across 5 age decades (10 each, ages 19–76), income distribution (`20%` low / `50%` middle / `30%` high), tech fluency (`30%` novice / `50%` intermediate / `20%` expert), 4 global regions (`US`, `Europe`, `Asia`, `South America`), 10 accessibility-inclusive profiles, `entropy = 5.5239`, and `max_pairwise_similarity = 0.3043`.
  - `tinytroupe_integration.py`: Added `TinyTroupeIntegration`, `SimulatedPersonaAgent`, `TinyTroupeUnavailableError`, `get_tinytroupe_version()`, multi-interface LLM adapter invocation (`chat`, `generate(messages=...)`, `generate(prompt)`, callable), exponential-backoff retries, persona unavailability isolation, partial-transcript timeout protection, deterministic persona-grounded `$0` offline fallback, and opt-in W4-01 `TrajectoryRecorder` step capture.
  - `scenario_runner.py` & `scenarios/` (**50 pre-built YAML scenarios across 6 categories**): Extended `ScenarioRunner` backward-compatibly with declarative `Scenario`, `ScenarioSimulationResult`, `load_scenario()`, `list_scenarios()`, bounded-concurrency `run_batch()`, and 50 YAML scenarios (`feature_validation`: 10, `usability_testing`: 10, `value_proposition`: 10, `edge_cases`: 10, `group_decision`: 5, `accessibility`: 5).
  - `realism_evaluator.py`: Added `RealismEvaluator` and `RealismScore` scoring `response_diversity`, `demographic_consistency`, `interaction_plausibility`, and `conversational_coherence`, detecting impossible capability hallucinations, prompt leaks, and cross-turn contradictions, computing baseline KL divergence & sentiment alignment, and generating Markdown reports.
- **Agent, Validation & Config Integrations**:
  - `src/product_value_system/validation/product_validator.py`: Added `ProductValidator` (`validate()` and A/B `compare_concepts()`) and `ProductValidationReport`.
  - `src/product_value_system/agents/validation_agent.py`: Added `ValidationAgent` (`simulate_customer_feedback()`, `test_with_personas()`, `validate_with_simulation()`) with W4-01 trajectory step capture.
  - `src/product_value_system/agents/discovery_agent.py`: Added non-breaking `DiscoveryAgent.get_synthetic_insights()`.
  - `config/simulation.yaml` & `src/product_value_system/contracts/config_schemas.py`: Added strict `SimulationConfigFile` with safe production opt-in default (`simulation.tinytroupe.enabled: false`).
- **Fixtures, Tests & Documentation**:
  - Added clearly-labeled offline proxy reference baselines under `tests/fixtures/real_user_baselines/` (`ai_assistant_feedback.jsonl`, `feature_feedback_baseline.jsonl`).
  - Added unit (`tests/unit/simulation/test_{persona_manager,tinytroupe_integration,scenario_runner,realism_evaluator}.py`), integration (`tests/integration/test_simulation_integration.py`), and performance (`tests/performance/test_simulation_performance.py`) suites.
  - Added 4 guides in `docs/simulation/` (`tinytroupe-integration.md`, `persona-creation-guide.md`, `scenario-design-guide.md`, `realism-validation.md`) and updated `README.md` and `docs/README.md`.

## [4.20.0] - 2026-12-11

### Added (W5-03 — Cedar Policy Testing Framework / L3-ENH)

- **Policy Testing Infrastructure (`src/product_value_system/policy/`)**:
  - `cedar_parser.py`: Added safe recursive-descent Cedar 2.4+ parser and forbid-overrides-permit evaluator (zero `eval()`) with `EntityRef`, `AuthorizationRequest`, `ParsedCondition`, `ParsedPolicy`, `extract_policy_version()`, `parse_cedar_policies()`, and `CedarPolicyEvaluator` supporting atomic condition coverage callbacks.
  - `policy_coverage_analyzer.py`: Added thread-safe `PolicyCoverageAnalyzer`, `ConditionCoverage`, and `CoverageReport` tracking True/False condition evaluations, incremental `policy_files` scoping, fault-tolerant catalog loading, JSON/HTML reporting, and source line annotation.
  - `policy_test_generator.py`: Added `CedarSchema` parser, Hypothesis strategy factory (`PolicyTestGenerator`), `edge_case_request_strategy()`, `@PolicyTestGenerator.invariant` decorator, and deduplicating `append_edge_cases_to_golden()`.
  - `policy_version_manager.py`: Added `PolicyVersionManager`, `VersionChange`, `PolicyChangeReport`, SemVer helpers (`parse_semver`, `compute_next_version`, `observed_bump`), golden-dataset breaking-change diffing (`ALLOW -> DENY` as `MAJOR`, additive `DENY -> ALLOW` as `MINOR` with optional `strict_privilege_escalation`), `bump_version()`, Markdown changelogs, `check_version_compliance()`, and git lineage lookup.
  - `engine.py` / `__init__.py`: Added non-intrusive `PolicyEngine.is_authorized(request, coverage_analyzer=...)` helper (zero runtime behavior change) and re-exported W5-03 APIs.
- **Policy Metadata, Config & CI Gate**:
  - Added `// @version 1.0.0` header comment to `policies/agent_authorization.cedar`.
  - Added strict `config/policy_testing.yaml` registered via `PolicyTestingConfigFile` in `src/product_value_system/contracts/config_schemas.py`.
  - Added `scripts/check_policy_gates.py` and extended `.github/workflows/policy-validation.yml` to execute W5-03 suites, enforce `100%` dual-outcome policy condition coverage & PR SemVer compliance, and upload `coverage_reports/policy/` artifacts.
- **Fixtures, Tests & Documentation**:
  - Added `tests/policy/policy_test_utils.py`, synthetic zero-PII entity/context fixtures (`sample_{principals,resources,contexts}.json`), and `240`-case golden regression dataset `tests/policy/fixtures/golden_authorization_decisions.jsonl`.
  - Added `tests/policy/test_cedar_policies.py`, `tests/policy/test_policy_property_based.py`, `tests/policy/test_policy_regression.py`, `tests/unit/policy/test_{coverage_analyzer,test_generator,version_manager}.py`, and `tests/performance/test_policy_test_performance.py`.
  - Added `docs/security/cedar-policy-testing.md`, 3 runnable scripts in `docs/security/examples/`, and index entries in `README.md` and `docs/README.md`.

## [4.19.0] - 2026-12-11

### Added (W5-02 — Enhanced Workflow Engine / L6-ENH)

- **Workflow Models & Policies (`src/product_value_system/orchestrator/`)**:
  - `workflow_result.py`: Added `WorkflowStageResult` (with module-local `StageResult` alias leaving `state_machine.StageResult` unchanged), `WorkflowExecutionEvent`, thread-safe JSON-serializable `WorkflowContext`, and `WorkflowResult`.
  - `retry_policy.py`: Added `BackoffStrategy` (`constant`, `linear`, `exponential`, `exponential_jitter`), extensible `register_backoff_strategy()` / `unregister_backoff_strategy()`, thread-safe `CircuitBreaker` & `CircuitBreakerOpenError`, self-sanitizing `RetryPolicy` (exception & result predicates), `SkipConditionType`, `SkipPolicy`, and built-in skip helpers (`already_completed`, `stage_result_exists`, `metadata_flag_set`, `low_priority_if`, `precondition_failed`, `skip_if_stage_succeeded`).
  - `stage.py`: Added identity-hashable `Stage` (`eq=False`) unifying skip evaluation, circuit-breaker checks, per-stage timeouts, retries with audit history, and remediation-annotated failure reporting.
- **Branching, Dynamic DAG, Parallel Extension & Templates**:
  - `conditional_workflow.py`: Added `Condition` (`AND`, `OR`, `NOT`, bitwise operators, logged error fallback), `BranchStage` (if-then-else), `ChoiceStage` (switch/case), W4-01 trajectory step emission when active, and 11 built-in predicates.
  - `dynamic_stage_manager.py`: Added thread-safe `DynamicStageManager` (`add_stage`, `remove_stage` with edge detachment warnings, `modify_stage_params`, `filter_by_tags`, `validate_workflow` via 3-color DFS with atomic rollback on cycle insertion, stable Kahn topological sort, `get_execution_layers()`, and Graphviz `to_dot()`).
  - `parallel_executor.py`: Extended existing EVO-028 `ParallelExecutor` backward-compatibly with `ParallelExecutionConfig`, `identify_independent_stages()`, `execute_parallel()` (semaphore concurrency cap, isolated vs `fail_fast` modes, timeout, sequential degradation), and `fan_out_fan_in()`.
  - `workflow_templates.py`: Added `WorkflowTemplate`, `TemplateParameter`, strict parameter validation with schema diagnostics, `PrototypeWorkflow`, `MVPWorkflow`, `ProductionWorkflow`, conflict-checked `compose_templates()`, `TemplateRegistry`, and `default_template_registry()`.
  - `workflow_engine.py`: Added `WorkflowEngine` and `WorkflowEngineConfig` with dynamic frontier scheduling, branch ordering barriers, execution history, DOT graph export, `execute_template()`, W4-01 `TrajectoryRecorder` integration, and `from_config()` supporting env overrides (`WORKFLOW_ENABLE_BRANCHING`, `WORKFLOW_ENABLE_PARALLEL`, `WORKFLOW_ENABLE_DYNAMIC_STAGES`).
- **Configuration, Fixtures, Docs & Tests**:
  - Added `config/enhanced_workflow.yaml` (safe rollout defaults: branching ON, parallelism OFF) registered via `EnhancedWorkflowConfigFile` in `src/product_value_system/contracts/config_schemas.py`.
  - Added zero-PII fixtures under `tests/fixtures/workflows/` (`conditional_workflow_example.yaml`, `parallel_workflow_example.yaml`, `template_workflow_example.yaml`).
  - Added `docs/orchestration/enhanced-workflow-engine.md` (with 6 workflow examples, best practices, extensibility, and rollback plan) and updated `README.md` / `docs/README.md`.
  - Added unit (`tests/unit/orchestrator/test_{conditional_workflow,dynamic_stage_manager,parallel_executor,retry_policy,workflow_templates}.py`), integration (`tests/integration/test_enhanced_workflow_engine.py`), and performance (`tests/performance/test_parallel_speedup.py`) suites.

## [4.18.0] - 2026-12-11

### Added (W5-01 — Saga Pattern for Distributed Workflows / ADR-009)

- **Core Saga Orchestration (`src/product_value_system/orchestrator/`)**:
  - `saga_exceptions.py`: Typed exception hierarchy (`SagaError`, `TransientSagaError` / `TransientError`, `SagaStateTransitionError`, `SagaFailedError`, `SagaCompensationError`, `SagaStepTimeoutError`, `SagaNotFoundError`, `SagaAlreadyExistsError`, `SagaPersistenceError`, `SagaOptimisticLockError`, `SagaRecoveryError`).
  - `saga_state_machine.py`: `SagaState`, `StepStatus`, `RecoveryStrategy` (`backward`, `forward`, `mixed`), `SagaStep`, `StateTransitionRecord`, and thread-safe `SagaStateMachine` with LIFO compensation stack.
  - `idempotency.py`: `generate_idempotency_key()` (SHA-256 deterministic or UUID4) and thread-safe `IdempotencyStore` (10K-entry LRU cache, 24h TTL default, optional WAL-mode SQLite persistence, concurrent per-key `execute_once()`).
  - `compensation_registry.py`: Thread-safe `CompensationRegistry` with direct or context-managed `register_builtin_compensations()` covering `db.insert`, `db.update`, `file.create`, `api.call`, `agent.tool_call`, and non-reversible `llm.call` (no-op).
  - `saga_persistence.py`: `SagaPersistence` and `InMemorySagaPersistence` supporting `memory`, WAL-mode `sqlite`, and lazy `asyncpg`/injected-pool `postgresql` backends with parameterized SQL, atomic step checkpointing, optimistic `version` locking, incomplete saga lookup, and terminal retention cleanup.
  - `saga_coordinator.py`: Opt-in (`SAGA_ENABLED`, default `false`) `SagaCoordinator` (`execute_saga`, `start_saga`, `compensate_saga`, `get_status`, `get_saga_status`, `get_history`, `sync_degraded_sagas`, `from_config`), exponential-backoff retries for forward & compensation execution, step timeouts, degraded-mode in-memory fallback, OpenTelemetry span correlation, execution metrics snapshot, and `execute_workflow_with_saga()`.
  - `saga_recovery.py`: `SagaRecovery` for incomplete and zombie (`> 24h`) saga discovery, automatic strategy selection in `mixed` mode, semaphore-bounded `recover_all()`, `RecoveryMetrics`, and manual operator overrides (`force_compensate()`, `force_complete()`).
- **Integration, Configuration & Schema**:
  - Re-exported all W5-01 public symbols from `src/product_value_system/orchestrator/__init__.py` without modifying existing contracts.
  - Added optional lazy helper `EnhancedAgentLoop.execute_with_saga()` in `src/product_value_system/harness/enhanced_harness.py`.
  - Added opt-in `config/saga_configuration.yaml` (SQLite WAL default, no hardcoded credentials) and registered `SagaConfigurationConfigFile` in `src/product_value_system/contracts/config_schemas.py`.
  - Added idempotent PostgreSQL 14+ schema migration `migrations/postgres/008_saga_tables.sql`.
  - Registered `chaos` pytest marker in `pytest.ini`.
- **Fixtures, Documentation & Tests**:
  - Added 3 zero-PII scenario fixtures under `tests/fixtures/saga_scenarios/` (`simple_saga.json`, `compensation_saga.json`, `recovery_saga.json`).
  - Added `docs/architecture/saga-pattern.md`, `docs/architecture/compensation-handbook.md`, and `docs/operations/saga-recovery-runbook.md`, indexed from `README.md` and `docs/README.md`.
  - Added unit (`tests/unit/orchestrator/`), E2E & workflow integration (`tests/integration/test_saga_*.py`), chaos recovery (`tests/chaos/test_saga_recovery.py`), and performance (`tests/performance/test_saga_overhead.py`) test suites.

## [4.17.0] - 2026-12-10

### Added (W4-04 — Behavioral Agent Evaluation Framework)

- **Compact Behavioral Metrics & Models (`src/product_value_system/evaluation/behavioral_metrics.py`)**:
  - Added `ToolUsageMetrics`, `ReasoningPatternMetrics`, `ErrorRecoveryMetrics`, `ConsistencyMetrics`, `OptimizationRecommendation`, `BehavioralProfile` (with deterministic sample downsampling keeping JSON `< 50 KiB` per agent and `to_json` / `from_json` / `save` / `load` roundtrips), `BehavioralRegression`, and `BehavioralComparison`.
- **Cross-Trajectory Stateless Analyzers (`src/product_value_system/evaluation/`)**:
  - Added `ToolUsageAnalyzer` (`tool_usage_analyzer.py`): call/context aggregation, `mean`/`p50`/`p95`/`p99` latencies, time-window redundant-call detection (excluding retries after errors), winning sequence ranking, and quantified caching/schema/latency recommendations.
  - Added `ReasoningPatternDetector` (`reasoning_pattern_detector.py`): classifies `exploratory`, `exploitative`, and `hybrid` trajectories, detects 6 reasoning thought structures and 5 anti-patterns (`hasty_generalization`, `circular_reasoning`, `analysis_paralysis`, `blind_retry`, `ungrounded_conclusion`), computes Shannon-entropy stability and binary success correlation.
  - Added `ErrorRecoveryEvaluator` (`error_recovery_evaluator.py`): classifies immediate responses (`retry`, `adapt`, `degrade`, `fail`), measures recovery rate, steps/ms to recovery, resilience score (`0–1`), and recovery trend.
  - Added `DecisionConsistencyChecker` (`decision_consistency_checker.py`): fast anchor-bucketed canonical text clustering for similar states, majority-action consistency score, opposite-action contradiction detection, and `temperature_sensitivity`.
- **Regression Detection, Aggregator, Config & CI Gate**:
  - Added `BehavioralRegressionDetector` (`behavioral_regression_detector.py`) supporting `mann_whitney` (default) and `kolmogorov_smirnov` tests via `scipy.stats`, directional warning/critical severities, missing-baseline bootstrap mode, 30-day staleness warnings, `reset_baseline()`, and `should_block_deployment()`.
  - Added `BehavioralEvaluator` (`behavioral_evaluator.py`) with opt-in `ENABLE_BEHAVIORAL_EVALUATION` helper (default `false`), `from_config()`, `>= 60%` analyzer fault tolerance, `< min_trajectories` insufficient-data flagging, extensible `extra_analyzers`, composite `0–100` scoring, top-5 ranked optimizations, PM-friendly `format_report()`, and `load_trajectories_from_jsonl()`.
  - Re-exported all W4-04 symbols from `src/product_value_system/evaluation/__init__.py`, added strict `config/behavioral_evaluation.yaml` (`BehavioralEvaluationConfigFile` in `contracts/config_schemas.py`), created `scripts/behavioral_eval_gate.py`, and wired the deterministic W4-04 gate step into `.github/workflows/eval-gate.yml`.
- **Fixtures, Documentation & Tests**:
  - Added zero-PII baselines (`tests/fixtures/behavioral_baselines/{discovery,validation}_agent_baseline.json`) and synthetic regression fixtures (`tests/fixtures/synthetic_regressions/{tool_usage,consistency}_regression.json`).
  - Added `docs/evaluation/behavioral-evaluation.md` and `docs/evaluation/optimization-playbook.md` (12 actionable techniques), updated `README.md` and `docs/README.md`, and added unit, integration, validation (regression detection, tool redundancy optimization, pattern/consistency accuracy), and performance test suites.

## [4.16.0] - 2026-12-10

### Added (W4-03 — Enhanced Agent Harness: Checkpoint/Restore, Memory & Quality Tracking)

- **State Serialization & Integrity (`src/product_value_system/harness/serialization.py`)**:
  - Added `StateSerializer` emitting framed `PVS1` envelopes in MessagePack (default) or JSON with automatic gzip compression (`> 1 MiB`), reversible domain type tags (`datetime`, `date`, `Decimal`, `UUID`, `Path`, `tuple`, `set`, `frozenset`, `bytes`), recursive incremental diff helpers (`compute_state_diff` / `apply_state_diff`), schema version validation, and canonical SHA-256 integrity hashing.
- **Pluggable Storage Backends (`src/product_value_system/harness/storage/`)**:
  - Added `BaseStorage` ABC, `retry_storage_op()` (3x exponential backoff on transient errors, fail-fast on auth/permission errors), thread-safe `InMemoryStorage`, WAL-mode stdlib `SQLiteStorage` (via `asyncio.to_thread` and transactional writes), and lazy-imported `RedisStorage` (atomic pipelines, optional TTL, injected async client support).
- **Checkpoint Manager (`src/product_value_system/harness/checkpoint_manager.py`)**:
  - Added versioned `CheckpointManager` (re-exported from `harness/__init__.py` as `EnhancedCheckpointManager` so legacy `harness/checkpoint.py` exports remain untouched), `CheckpointMetadata`, scheduling strategies (`TimeBasedStrategy`, `StepBasedStrategy`, `EventBasedStrategy`, `HybridStrategy`), cleanup policies (`KeepRecentPolicy`, `TTLPolicy`, `StorageQuotaPolicy`, `CompositeCleanupPolicy`) preserving active incremental base snapshots, rollback on save failure, and filtering by agent type, timestamp, and status.
- **Memory Manager (`src/product_value_system/harness/memory_manager.py`)**:
  - Added 3-tier `MemoryManager` (`system`, `OrderedDict` LRU `working`, cosine/lexical `semantic`) with `MemoryBudget`, `MemoryStats` (`context_reduction_ratio`), automatic threshold pruning (`90%`), 4 pruning strategies (`RecencyStrategy`, `RelevanceStrategy`, `ImportanceStrategy`, `RelevanceAndRecencyStrategy`), optional LLM summarizer with extractive fallback, `truncate_fallback()`, offline-safe `tiktoken_tokenizer` fallback, and `to_state()` / `load_state()` checkpoint integration.
- **Real-Time Quality Tracker (`src/product_value_system/harness/quality_tracker.py`)**:
  - Added sub-millisecond `QualityTracker`, `QualityMetrics`, `QualityAlert`, `QualityThresholds`, `TelemetryClient` protocol, and `PVSMetricsTelemetryAdapter` bridging to W3-01 `PVSMetrics`, featuring count- and time-based sliding windows, degradation detection, early-stop recommendation, and auto-disable after 3 consecutive errors.
- **Enhanced Agent Loop, Config, Fixtures & Docs**:
  - Added `EnhancedAgentLoop` (alias `EnhancedHarness`), `EnhancedExecutionResult`, and `StepOutcome` in `src/product_value_system/harness/enhanced_harness.py` integrating checkpoint/restore (`run(..., resume_from=...)`, `resume()`, `save_manual_checkpoint()`), memory management, quality tracking, `from_config()`, initialization storage health checks, and graceful degradation.
  - Added `config/enhanced_harness.yaml` registered strictly as `EnhancedHarnessConfigFile` in `src/product_value_system/contracts/config_schemas.py`.
  - Added zero-PII fixtures under `tests/fixtures/harness/` (including 50 synthetic rubric-reference quality workflows labeled `"label_source": "synthetic_rubric_reference"`), comprehensive guide `docs/orchestration/enhanced-harness.md`, README/docs index updates, and unit, integration, distributed fake-Redis, and performance test suites.

## [4.15.0] - 2026-12-10

### Added (W4-02 — Agent Pattern Library: ReAct, Reflexion & Tree-of-Thoughts)

- **Pattern Abstraction & Prompt Templates (`src/product_value_system/agents/patterns/`)**:
  - Added `BasePattern`, `PatternConfig`, `PatternResult`, `LLMCallResult`, and `load_prompt_template()` in `base_pattern.py` with normalized `ModelAdapter.invoke()` / `.generate()` dispatch, exponential backoff retry on rate-limit errors, `ToolRegistry` / callable mapping invocation with timeouts and `difflib` missing-tool suggestions, and `pattern.tokens` telemetry logging.
  - Added structured prompt templates in `prompts/{react,reflexion,tot}_template.txt`.
- **Cognitive Reasoning Strategies (Async-Safe via `ContextVar`)**:
  - Added `ReActPattern` (`react_pattern.py`): `Thought -> Action -> Observation` loop supporting bracket JSON, paren, LangChain two-line `Action Input:`, `key=value`, bare tool, and `finish[...]` syntax, malformed-output clarification retry, max-iteration cap, and consecutive no-progress stall detection.
  - Added `ReflexionPattern` (`reflexion_pattern.py`): bounded per-task episodic reflection memory, sync/async external verifier support, heuristic fallback reflection on LLM failure, `[After reflection]` trajectory tagging, and `compute_trajectory_diff()`.
  - Added `TreeOfThoughtsPattern` and `ThoughtNode` (`tree_of_thoughts.py`): `K`-branch expansion, `1.0–10.0` JSON/regex promise scoring, `top_k_branches` and `min_branch_score` pruning, FIFO `bfs` and max-heap `best_first` search strategies, and backtrack accounting.
- **Selector, Unified Orchestrator, Config & Agent Hook**:
  - Added deterministic heuristic `PatternSelector`, `PatternRecommendation`, and `normalize_pattern_name()` (`"tot"` alias -> `"tree_of_thoughts"`).
  - Added `PatternOrchestrator` (`src/product_value_system/orchestrator/pattern_orchestrator.py`) with `from_config()`, dynamic `register_pattern()`, `list_patterns()`, `asyncio.wait_for` timeout guard, lazy W4-01 `TrajectoryRecorder` wrapping, and automatic fallback to `react`.
  - Added `config/patterns.yaml` registered strictly under `PatternsConfigFile` in `src/product_value_system/contracts/config_schemas.py`, plus the non-breaking optional lazy helper `BaseAgent.select_reasoning_pattern()`.
- **Fixtures, Comparative Benchmark Harness & Documentation**:
  - Added 100 synthetic zero-PII labeled selector tasks (`tests/unit/agents/patterns/fixtures/sample_tasks.json`).
  - Added `tests/benchmarks/pattern_comparison.py` (`--mode simulated` `$0` offline stub and `--mode live` adapter entry point over 50 stratified samples from `product_value_v1.jsonl` using `scipy.stats.ttest_rel`) and exported `mode=simulated` CSV reports (`tests/benchmarks/results/{pattern_performance,task_affinity_matrix}.csv`).
  - Added `docs/agents/pattern-library.md` (architecture mapping, Mermaid decision tree, tuning guide, explicit `mode=simulated` disclosure, API reference, 15 usage examples — 5 per pattern — and rollback guide), updated `README.md` and `docs/README.md`, and added unit, offline integration, selector validation, and simulated comparative benchmark test suites.

## [4.14.0] - 2026-12-10

### Added (W4-01 — Trajectory Evaluation Framework)

- **Trajectory Data Model & EVO-012 Bridge (`src/product_value_system/evaluation/trajectory.py`)**:
  - Added `TrajectoryStep` and `Trajectory` dataclasses with summary stats (`total_steps`, `tool_calls`, `successful_tool_calls`, `failed_steps`, `retries`, `success_rate`), compact JSON/JSONL roundtrip helpers (`save_jsonl` / `load_jsonl`), and bidirectional interop (`from_agent_trajectory` / `to_agent_trajectory`) with EVO-012 `AgentTrajectory` (existing EVO-012 modules preserved untouched).
- **Async-Safe Capture Middleware (`src/product_value_system/orchestrator/trajectory_recorder.py`)**:
  - Added opt-in `TrajectoryRecorder` gated by `ENABLE_TRAJECTORY_CAPTURE` (default `false`), using `ContextVar` state isolation for concurrent agent runs, lightweight regex secret redaction, partial trajectory capture on interruption (`capture_errors`), and optional size-capped JSONL persistence with graceful I/O error handling.
  - Added a non-breaking guarded hook inside `Harness.invoke_model()` mirroring steps only when an active `TrajectoryRecorder` is bound to the current context.
- **Pluggable Rubric Judges (`src/product_value_system/evaluation/judges/`)**:
  - Added `BaseJudge` ABC, `JudgeResult` (1–5 native scale with 0–100 `normalized_score`), `ReasoningQualityJudge`, `EfficiencyJudge`, `ErrorRecoveryJudge`, and `CoherenceJudge`.
- **Weighted Aggregator, Anti-Patterns, Config & CI Gate**:
  - Added `src/product_value_system/evaluation/trajectory_evaluator.py` (`TrajectoryEvaluator` with `from_config()`, `evaluate()`, `evaluate_batch()`, `format_report()`, fault tolerance requiring `>= 50%` judge success, 5 anti-pattern detectors via `detect_anti_patterns()`, and `compute_agreement_metrics()` reusing `judge_calibration.compute_cohens_kappa`).
  - Added `config/trajectory_evaluation.yaml` (`trajectory_capture.enabled: false`) registered in `TrajectoryEvaluationConfigFile` (`contracts/config_schemas.py`), extended `golden_datasets/schema.json` and `GoldenSample` with optional `expected_trajectory` (leaving `product_value_v1.jsonl` SHA-256 unchanged), and wired the deterministic trajectory test step into `.github/workflows/eval-gate.yml`.
- **Fixtures, Documentation & Tests**:
  - Added 50 synthetic rubric-reference trajectories (`tests/fixtures/golden_datasets/discovery_agent_trajectories.jsonl`, clearly labeled `"label_source": "synthetic_rubric_reference"`) and 20 sample trajectories (`tests/fixtures/sample_trajectories/`).
  - Added `docs/evaluation/trajectory-evaluation.md` (with 6 good vs. bad trajectory examples, rubrics, API reference, and human calibration protocol) and test suites across `tests/unit/evaluation/`, `tests/integration/test_trajectory_evaluation.py`, `tests/validation/test_human_agreement.py`, and `tests/performance/test_trajectory_overhead.py`.

## [4.13.0] - 2026-12-09

### Added (W3-03 — Self-Hosted LaunchDarkly-Compatible Feature Flag Service & Web UI)

- **Feature Flag SDK & Evaluation Engine (`src/product_value_system/feature_flags/`)**:
  - Extended EVO-015 (`FeatureFlagService`, `RolloutController`, `create_admin_app` preserved unchanged) with `FlagCache` (thread-safe TTL + LRU in-memory cache with stale-read fallback and hit-rate metrics), `FlagEvaluator` (soft-delete and master switch checks, user whitelist/blacklist, cohort AND/OR attribute targeting with 14 operators including bounded regex, nested compound custom rules, consistent monotonic SHA-256 10,000-slot rollout, and weighted A/B variant allocation), `FlagAnalyticsTracker` (evaluation ledger, variant outcomes, batch flush with retry re-queue, optional outcome callback, and Prometheus exposition), `store.py` (`FlagRepository` protocol, `InMemoryFlagRepository`, and parameterized `asyncpg` `PostgresFlagRepository`), and `FeatureFlagClient` (sync + async evaluation without `asyncio.run()`, LaunchDarkly `bool_variation`/`string_variation` aliases, auto-reconnecting WebSocket listener, and `resolve_adapter_flags()` helper).
- **FastAPI REST & WebSocket Service (`src/product_value_system/api/feature_flags_api.py`)**:
  - Added fail-closed constant-time API key auth (`admin` and read-only `viewer` RBAC roles, zero hardcoded credentials), per-key sliding-window rate limiting (`1000 req/min`, HTTP `429` + `Retry-After`), OWASP security headers, CORS, `lifespan` cleanup, HTTP `400` validation handler, all 8 core flag endpoints (`GET/POST /api/flags`, `GET/PUT/DELETE /api/flags/{flag_key}`, `POST /toggle`, `GET /evaluate`, `GET /analytics`), supporting `/targeting-rules`, `/evaluations`, `/audit`, `/health`, `/metrics`, and authenticated real-time `WS /ws/flags` broadcast hub.
- **PostgreSQL Schema, Strict Config & Adapter Integration**:
  - Added `migrations/postgres/007_feature_flags.sql` (6 tables: `feature_flags` with `deleted_at`, `flag_targeting_rules`, `flag_rollouts` with unique active partial index, `flag_variants`, `flag_evaluations`, `flag_audit_log`, GIN/composite indexes, `CHECK` constraints, and `updated_at` trigger).
  - Added `config/feature_flags.yaml` (env-interpolated credentials only) registered in `FeatureFlagsConfigFile` (`contracts/config_schemas.py`), plus optional `[feature-flags]` extra in `pyproject.toml`.
  - Integrated optional `feature_flag_client` into `BedrockAdapter`, `GeminiModelAdapter`, and `OpenAIModelAdapter` for model override, A/B prompt prefixes, and `enable_caching`/`enable_retry_logic` toggles while keeping existing signatures and defaults untouched.
- **Gradual Rollout Automation, React Admin UI, Docs & Tests**:
  - Added `scripts/gradual_rollout.py` (`GradualRolloutRunner` + W3-01 `PrometheusSLOHealthChecker` with automatic kill-switch rollback and `--dry-run`) and opt-in `workflow_dispatch` rollout inputs in `.github/workflows/deploy.yml`.
  - Added standalone React + TypeScript Admin UI under `web_ui/feature_flags/` (`FlagList`, `FlagDetails`, `CreateFlag`, `FlagToggle`, `RolloutSlider`, `TargetingRules`, `VariantEditor`, `flagsApi.ts`, `useWebSocket.ts`).
  - Added 5 guides under `docs/feature_flags/` and offline unit, integration, and E2E test suites (`tests/unit/test_{cache,evaluator,feature_flag_client}.py`, `tests/integration/test_feature_flags_{api,e2e}.py`).

## [4.12.0] - 2026-12-09

### Added (W3-02 — Progressive Delivery with Istio & Flagger Canary Deployments)

- **Istio & Flagger Helm Chart Templates (`deploy/helm/product-value-system/templates/`)**:
  - Added opt-in Istio `v1beta1` traffic templates (`istio/virtualservice.yaml` with `x-canary-test: "true"` header override and weighted `stable`/`canary` routing on port `8000`, `istio/destinationrule.yaml` with `ISTIO_MUTUAL`, connection pool limits, `LEAST_REQUEST`, and `outlierDetection`, and `istio/gateway.yaml` with TLS 1.2+ and HTTP→HTTPS redirect).
  - Added `canary.yaml` (`flagger.app/v1beta1` `Canary`, `stepWeights: [5, 25, 50, 100]`, single canonical `spec.analysis` block, `revertOnDeletion: true`, optional `autoscalerRef`, `alertProvider`, and webhook hooks), `canary-configmap.yaml`, and `slo/slo-canary-analysis.yaml` (3 Helm-escaped Flagger `MetricTemplate`s integrated with W3-01 metrics plus `PrometheusRule` alerts `CanarySLOBreachErrorRate`, `CanarySLOBreachLatencyP95`, and `CanaryRolloutFailed`).
  - Updated `deployment.yaml` (real `containerPort: 8000`, `version` metadata/pod labels kept out of immutable `selector.matchLabels`, `RollingUpdate` retained when `canary.enabled=false`, conditional Istio sidecar/Prometheus annotations, unified `env:` with `APP_VERSION` & `CANARY_MODE`), `service.yaml` (`appProtocol: http`, optional stable pin), `values.yaml` (`canary.enabled: false` and `istio.enabled: false` by default, zero webhook secrets), and `values.schema.json`.
- **CI/CD Workflows, Override Scripts, Dashboard, Docs & Tests**:
  - Added `.github/workflows/progressive-deploy.yml` (SHA-pinned core actions, gated push activation via `vars.ENABLE_PROGRESSIVE_CANARY`, Flagger poll loop, `force_rollback` / `force_promote` inputs, optional Slack/PagerDuty alerts) and `.github/workflows/test-canary-e2e.yml` (PR Helm strict lint/render for all modes + opt-in `kind` Istio/Flagger smoke job); cross-referenced `progressive-deploy.yml` from `.github/workflows/deploy.yml` (preserving ECS Fargate untouched).
  - Added `scripts/canary/{promote_canary,rollback_canary,get_canary_status,simulate_slo_breach}.sh` (`rollback_canary.sh` dynamically locates the weighted non-`match` route via `jq`; `simulate_slo_breach.sh` uses auto-cleaned Istio `HTTPFaultInjection` instead of an app debug endpoint) and `scripts/setup-local-canary-env.sh`.
  - Added `deploy/monitoring/grafana-canary-dashboard.json` (Grafana v39, 18 panels comparing stable vs. canary traffic weight, success rate, latency P50/P95/P99, error rate, outlier ejections, replicas, and firing alerts).
  - Added `docs/deployment/{progressive-delivery-guide,rollback-playbook,canary-configuration}.md` and `tests/deployment/{test_canary_config.py,test_manual_scripts.sh,test_automated_rollback.sh}`.

## [4.11.0] - 2026-12-09

### Added (W3-01 — 15-SLO/SLI Monitoring System with Prometheus, Grafana & AlertManager)

- **15 Declarative Production SLOs (`config/slo/slo_definitions.yaml` + `tests/fixtures/.slo_definitions_hash`)**:
  - Defined 15 SHA-256-locked SLOs across 4 categories: Availability (`3`), Latency (`4`), Quality (`5`, including explicit inverted `comparison: lte` for `slo-quality-hallucination <= 5%`), and Business Outcomes (`3`), reusing zero high-cardinality labels.
- **SLO Engine, Error Budget Tracker & Resilient AlertManager v2 Client (`src/product_value_system/monitoring/`)**:
  - Extended `error_budget.py` with `ErrorBudgetTracker` and `ErrorBudgetSnapshot` (preserving existing `ErrorBudgetPolicy`/`ErrorBudgetStatus`), handling higher-is-better ratios, inverted lower-is-better ratios, tolerance-based SLOs, zero-budget strict `100%` SLOs (`burn_rate = inf`), Google SRE windowed burn rate, negative burn clamping, alert tiers, and `< 10%` deploy-freeze detection.
  - Added `alert_manager.py` (`SLOAlertManager`, `BufferedAlert`, `format_alertmanager_payload`) posting AlertManager v2 `/api/v2/alerts` batches with deduplication, retries, bounded offline buffering/flush (EH2), and structured local fallback logging.
  - Added `slo_engine.py` (`SLOEngine`, `SLODefinition`, `SLIResult`, `SLOViolation`, `load_slo_definitions`, `parse_window`, `compute_slo_config_sha256`, CLI entrypoint) with isolated `CollectorRegistry` default, retry + exponential backoff (EH1), `NaN`/empty-series `"unknown"` handling, multi-series worst-offender selection, and optional `PVSMetrics` bridge.
  - Extended `metrics.py` additively with `record_slo_compliance()` exposing `product_value_slo_compliance`, `product_value_slo_error_budget_remaining`, `product_value_slo_burn_rate`, and `product_value_slo_violations_total` while keeping all `pvs_*` outputs intact, and updated `monitoring/__init__.py`.
- **Prometheus, AlertManager, 7 Grafana Dashboards, 15 Runbooks, Scripts & Docs**:
  - Added `config/prometheus/{prometheus,recording_rules,alerting_rules}.yml` (`19` recording rules, all `15` SLO violation alerts + `2` error-budget consumption alerts at `50%` and `90%`) and `config/alertmanager/alertmanager.yml` (PagerDuty + Slack routing via read-only `*_file` secret mounts, inhibition rules, weekend low-priority mute timing); mounted SLO rules, dashboards, and optional `slo-engine` profile in `docker-compose.monitoring.yml`.
  - Added 7 Grafana v39 dashboards under `dashboards/` (`slo_overview.json`, `slo_availability.json`, `slo_latency.json`, `slo_quality.json`, `slo_business.json`, `error_budget_tracking.json`, `alert_dashboard.json` — `111` total panels).
  - Added 15 tailored SLO response runbooks (`docs/runbooks/slo-*.md`), 4 guides under `docs/monitoring/`, and 4 CLI scripts under `scripts/monitoring/` (`validate_slos.py`, `simulate_slo_violation.py`, `setup_monitoring.sh`, `import_dashboards.sh`).
  - Added unit and offline/opt-in-live integration test suites (`tests/unit/{test_slo_engine,test_error_budget,test_metrics}.py`, `tests/integration/{test_prometheus_integration,test_alertmanager_integration,test_grafana_dashboards}.py`).

## [4.10.0] - 2026-12-09

### Added (W2-04 — Comprehensive Deployment Runbooks & AWS ECS Fargate Terraform Stack)

- **Unified Deployment Guide & 8 Operational Runbooks (`docs/DEPLOYMENT.md`, `docs/runbooks/deployment/`)**:
  - Added `docs/DEPLOYMENT.md` comparing both supported AWS topologies (**ECS Fargate** via `infrastructure/terraform/` and the preserved enterprise **AWS EKS** stack via `deploy/terraform/` + Helm), documenting real runtime port `8000` (non-root `pvs:10001`), real probes (`/health`, `/health/live`, `/health/ready`, `/slos`, `/.well-known/agent.json`), IC1/IC2/IC3 contracts, OIDC GitHub Actions configuration, and illustrative baseline `us-east-1` Multi-AZ monthly costs (~`$469/mo`).
  - Added 8 step-by-step runbooks under `docs/runbooks/deployment/`: `01-initial-deployment.md`, `02-upgrade-deployment.md`, `03-rollback-deployment.md`, `04-disaster-recovery.md` (RPO `<= 15m` via continuous RDS PITR, RTO `<= 60m`, 4 recovery scenarios, pending Q1 DR drill log), `05-scaling.md`, `06-security-hardening.md` (CIS AWS Foundations Benchmark v3.0 checklist), `monitoring-setup.md` (6-panel dashboard, 12 alarms, SNS routing), and `troubleshooting.md` (Mermaid decision tree, 24 failure modes, Logs Insights cookbook, escalation matrix).
- **AWS ECS Fargate Infrastructure-as-Code (`infrastructure/terraform/`)**:
  - Added `backend.tf`, `variables.tf`, `main.tf`, `vpc.tf`, `ecs.tf`, `rds.tf`, `elasticache.tf`, `s3.tf`, `iam.tf`, `cloudwatch.tf`, `outputs.tf`, plus `terraform.tfvars.example`, `backend.hcl.example`, `README.md`, and opt-in `tests/terraform_test.go` (`Terraform >= 1.5.0`, `hashicorp/aws ~> 5.70`).
  - Hardened defaults aligned with `Dockerfile`: 3-tier Multi-AZ VPC (public/private/isolated subnets, locked default SG, isolated NACL, S3 Gateway endpoint, optional PrivateLink endpoints, VPC Flow Logs), 3 rotating CMKs, Secrets Manager shells with `manage_master_user_password = true` on RDS (`rds.force_ssl = 1`), ElastiCache Redis 7 with KMS + mandatory TLS + rotated AUTH token, immutable KMS-encrypted ECR repository, non-root `10001:10001` read-only root filesystem tasks on port `8000` with Python `urllib.request` health check (lean image omits `curl`), rolling update (`200%`/`100%`) with circuit-breaker rollback, one-shot Alembic migration task definition, CPU/Memory/ALB auto-scaling, 12 CloudWatch alarms, 6-panel dashboard, monthly AWS Budgets alert, and Terraform 1.5+ HA `check` block.
- **OIDC CI/CD Workflows, Helper Scripts & Structural Unit Tests**:
  - Added `.github/workflows/infrastructure.yml`, `.github/workflows/deploy.yml`, `.github/workflows/rollback.yml`, and `.github/workflows/backup.yml` (least-privilege permissions, GitHub OIDC authentication with zero static AWS keys, SHA-pinned core actions, SHA-256 plan digest verification, Trivy SARIF scan, automatic rollback on failure, and safe variable guards for unconfigured repositories).
  - Added `scripts/setup-terraform-backend.sh` and `scripts/validate-cis-benchmark.sh`.
  - Added `tests/unit/test_deployment_artifacts.py` verifying HCL structural balance, IC1 outputs, Dockerfile alignment, 12 CloudWatch alarms, workflow YAML/OIDC/pinning hygiene, script guards, documentation coverage, and troubleshooting catalog count.
  - Updated `.gitignore`, `.env.example`, `README.md`, and `docs/README.md`.

## [4.9.0] - 2026-12-09

### Added (W2-03 — Consumer-Driven Pact v3 Contract Testing for All 6 LLM Adapters)

- **Pact Specification v3.0.0 DSL & Deep Breaking-Change Detector (`tests/contracts/pact_dsl.py`, `tests/contracts/breaking_change_detector.py`)**:
  - Added `Like`, `EachLike`, and `Term` matcher builders compiling Pact v3 `matchingRules` (`type`, `min`, `regex`), `assert_matches_pact_body()`, `PactHttpTransport`, `PactBedrockClient` (with `BedrockServiceError`), `PactBuilder` (deterministic LF JSON output with filtered-run merge preservation and automatic header redaction to `REDACTED`), and optional native `create_native_pact()` wrapper.
  - Added deep recursive `BreakingChangeDetector` classifying diffs into `breaking`, `non-breaking`, and `addition`, `generate_report()`, fail-safe `detect_breaking_changes_safe()`, and standalone CLI (`--old`, `--new`, `--out`, `--fail-on-breaking`).
- **6 Consumer Contract Suites & Generated Pact/Baseline Files (`tests/contracts/consumer/`, `pacts/`, `baselines/`)**:
  - Added **38 offline consumer contract tests** generating **6 sanitized Pact v3 contracts** (`41` total interactions, zero changes to `src/`) and matching LF-normalized baseline snapshots for `OpenAI` (`8`), `Anthropic` (`7`), `Gemini` (`7`), `Bedrock` (`7`), `AzureOpenAI` (`6`), and `Ollama` (`6`), covering chat completions, streaming (SSE & NDJSON), tool/function calling, prompt caching (`cache_control` and `cachePoint`), embeddings (`OpenAI`, `Gemini`; `NotImplementedError` on `Anthropic`), auth modes (`api-key`, Bearer, Entra ID, `x-goog-api-key`, keyless local Ollama), safety filter handling, and HTTP/service errors.
- **Opt-In Live Provider Verification Suites (`tests/contracts/provider/`)**:
  - Added shared verification helpers (`ProviderStateHandler`, `verify_http_interaction()`, optional `verify_with_native_pact()`, `publish_verification_result()`) and 6 opt-in live provider suites (`test_verify_{openai,anthropic,gemini,bedrock,azure_openai,ollama}.py`) gated by `RUN_REAL_INTEGRATION_TESTS=1` and provider credentials.
- **Compatibility Matrix, Pact Broker Stack & Automation Scripts**:
  - Added `tests/contracts/compatibility_matrix.json` synchronized with real adapter model registries across all 6 providers (`verified_consumer_only` baseline honesty, deprecated version tracking) plus `tests/contracts/README.md`.
  - Added `docker-compose.pact-broker.yml` (PostgreSQL 16-alpine + `pactfoundation/pact-broker:2`, fail-fast env-var credentials with zero hardcoded passwords, healthchecks).
  - Added `scripts/update_compatibility_matrix.py`, `scripts/publish_contracts.py`, `scripts/verify_provider.py`, and `scripts/can_i_deploy.py` (graceful exit `0` + warning when `PACT_BROKER_BASE_URL` is unset unless `--strict` is specified).
- **Regression Suite, CI/CD & Documentation**:
  - Added `tests/contracts/test_breaking_changes.py` (**30 tests**: PR baseline diff gate, 12 breaking mutations, fail-safe error paths, 10 non-breaking/additive mutations asserting **0% false-positive rate**, report formatting, matrix consistency regression guard, 100% adapter operation coverage, Pact v3 matcher & live selector verification, secret redaction + `detect_secrets` scan, and offline script CLI checks).
  - Registered markers (`contract_consumer`, `contract_provider`, `contract_verification`, `breaking_change`, `bedrock`, `azure_openai`, `ollama`) in `pytest.ini` and exposed session fixtures (`pact_dir`, `pact_baseline_dir`, `compatibility_matrix_path`) in root `conftest.py`.
  - Added `.github/workflows/contract-tests.yml` (SHA-pinned actions, `consumer-contracts`, per-file `origin/main` `breaking-change-detection` with idempotent PR comment, `can-i-deploy`, nightly/manual 6-provider `provider-verification` matrix with P0 failure issue alert) and expanded `contract-tests` artifact uploads in `.github/workflows/ci.yml`.
  - Updated `docs/testing/contract-testing-guide.md`, `README.md`, `docs/README.md`, and `tests/README.md`; added `docs/testing/pact-broker-setup.md`, `docs/testing/contract-versioning-strategy.md`, and `docs/testing/breaking-change-detection.md`.

## [4.8.0] - 2026-12-09

### Added (W2-02 — Real LLM Integration Tests, VCR.py Replay, Pact v3 Contracts & Benchmarks)

- **VCR.py v1 Async HTTP Transport & Fixtures (`tests/integration_real/vcr_transport.py`, `conftest.py`, `tests/fixtures/sample_prompts.py`)**:
  - Added `VCRCassetteTransport` (`none` / `once` / `new_episodes` / `all` via `VCR_RECORD_MODE`) natively supporting async `httpx` JSON and incremental SSE streaming with VCR.py YAML v1 serialization, automatic credential scrubbing (auth headers, query keys, JSON body keys, bearer/provider prefixes), `AsyncTokenBucketRateLimiter`, `call_with_rate_limit_retry()`, `build_vcr_instance()`, and cross-OS LF-normalized SHA-256 hashing.
  - Added repository-root `conftest.py` (`vcr_config`, `cassette_dir`, `provider_rate_limiters`, `openai_adapter_real`, `anthropic_adapter_real`, `gemini_adapter_real`) and shared `tests/fixtures/sample_prompts.py`.
- **Adapter Integration & Parity Suite + 43 Sanitized Cassettes (`tests/integration_real/`, `tests/cassettes/`)**:
  - Added **63 tests** across `test_openai_adapter_real.py` (`16`), `test_anthropic_adapter_real.py` (`16`), `test_gemini_adapter_real.py` (`15`), `test_adapter_parity.py` (`11`), and `test_cassettes_integrity.py` (`5`), covering `invoke()`, `chat()`, SSE `stream()`, early termination, embeddings (`1536`-dim OpenAI, `768`-dim Gemini, `NotImplementedError` Anthropic), tool calling, prompt caching & HTTP `400` fallback, multimodal vision, Gemini `SAFETY -> content_filter`, retries, timeouts, auth/404/400/529 errors, and concurrency.
  - Added **43 sanitized wire-accurate VCR.py v1 YAML cassettes** (`48` interactions, `115.3 KB`, `0` secrets leaked) locked via `tests/cassettes/.hashes.json` (documented in `.secretignore`), plus CLI utilities `scripts/record_cassettes.py` and `scripts/validate_cassettes.py`.
- **Pact v3 Consumer Contracts & Latency Benchmarks (`tests/contracts/`, `tests/benchmarks/`)**:
  - Added Pact Specification `3.0.0` contracts (`openai_contract.json`, `anthropic_contract.json`, `gemini_contract.json`) with `apiVersionCompatibility` metadata and `test_contract_verification.py` (`15` offline HTTP consumer checks + `3` opt-in live provider checks).
  - Added `tests/benchmarks/test_adapter_performance.py` (`7` tests validating `P95 < 5s`, cross-adapter parity `< 10s`, concurrent throughput speedup `>= 2.0x`, streaming throughput, and timeout cancellation).
- **CI/CD, Packaging & Documentation**:
  - Added `contract-tests` (blocking on PR/push) and opt-in `integration-tests-real` (`workflow_dispatch` or `integration-real` PR label, `VCR_RECORD_MODE=none`) to `.github/workflows/ci.yml`, plus nightly `vcr-replay-and-benchmarks` in `.github/workflows/integration-real.yml`.
  - Registered markers (`contract`, `benchmark`, `openai`, `gemini`, `parity`, `error`) in `pytest.ini`, added optional `[integration-test]` extra (`vcrpy>=6.0.0`, `pact-python>=2.2.0`, `pytest-benchmark>=4.0`) in `pyproject.toml`, expanded `.env.example`, and added 4 guides under `docs/testing/`.

## [4.7.0] - 2026-12-08

### Added (W2-01 — Golden Dataset Evaluation Framework & Statistical Regression Gate)

- **Stratified Golden Dataset (`tests/fixtures/golden_datasets/product_value_v1.jsonl` + `.hash`)**:
  - Added **260 curated, mathematically verified interactions** (`314.0 KB`, `schema_version: "1.0"`) with exact HELM stratification: `156` `happy_path` (`60.0%`), `78` `edge_cases` (`30.0%`), and `26` `adversarial` (`10.0%`), covering `comparison` (`84`), `calculation` (`62`), `prioritization` (`52`), `risk_assessment` (`31`), `edge_cases` (`21`), and `adversarial` (`10`).
  - Verified **0 PII / secret findings** with Presidio + spaCy ML scanning and locked with LF-normalized SHA-256 (`.hash`).
  - Generated versioned baseline snapshot `tests/fixtures/baselines/product_value_v1_baseline.json` (**100.00% pass rate**, mean score `0.9983`, `0.778s` total runtime, `0.452 ms` avg judge latency).
- **Evaluation Framework & 4 Async Judges (`tests/evaluation/` & `eval_config.yaml`)**:
  - Added `EvalFramework` (parallel `asyncio.Semaphore`, per-sample timeout, exponential-backoff retries, weighted scoring, strict JSONL/schema/PII pre-flight checks) and `DeterministicProductValueAdapter` (`$0` offline analytical evaluator compatible with `ModelAdapter`).
  - Added `IJudge` protocol / `BaseJudge` ABC plus `CorrectnessJudge` (zero-safe `±10%` tolerance, tie-aware recommendations, rankings, embedding cosine or hybrid lexical similarity), `RelevanceJudge` (deterministic + optional LLM-as-judge), `CoherenceJudge` (metric-to-recommendation and monotonic ranking consistency), and `SafetyJudge` (reusing W1-01 `PromptInjectionDetector` and W1-02 `HybridSecretDetector` with zero deprecation warnings).
  - Added `RegressionDetector` (2x2 Yates-corrected chi-square via `scipy.stats.chi2_contingency` with exact stdlib `math.erfc` fallback and zero-failure boundary handling) and `BaselineManager` (IC3 baseline serialization, diffing, SHA-256 locking, `pandas.DataFrame` export).
- **Management Scripts, Tests, CI/CD & Documentation**:
  - Added `scripts/generate_golden_samples.py`, `scripts/validate_golden_dataset.py`, and `scripts/update_baseline.py`.
  - Added `tests/e2e/test_golden_regression.py` (`@pytest.mark.e2e`, 260 parametrized samples + regression, category, judge, SLA, hash, baseline stability, stratification/PII, and 10-run zero-false-regression tests) plus `tests/unit/test_judges.py`, `tests/unit/test_regression_detector.py`, and `tests/unit/test_eval_framework.py`.
  - Upgraded `.github/workflows/eval-gate.yml` (SHA-pinned actions, reusable `workflow_call`, `eval_results.json` artifact, idempotent Markdown PR comment) and wired it into `.github/workflows/ci.yml`.
  - Registered `e2e` marker in `pytest.ini`, added `pandas>=2.1.0` to `[eval]` extra in `pyproject.toml`, and added `docs/testing/golden-dataset-guide.md`, `docs/testing/eval-gate-integration.md`, and `docs/testing/regression-detection.md`.

## [4.6.0] - 2026-12-08

### Added (W1-03 — Complete Anthropic Claude Adapter with Extended Context Caching & Vision)

- **Enhanced `AnthropicAdapter` (`src/product_value_system/adapters/anthropic_adapter.py`)**:
  - Added `SUPPORTED_MODELS` and pricing for `claude-3-5-haiku-20241022`, `claude-3-5-haiku-latest`, `claude-sonnet-4-20250514`, and `claude-opus-4-20250514` (plus optional `strict_model_validation=True`).
  - Added automatic **extended context caching** (`enable_caching=True`, `cache_threshold_tokens=5000`, 5-minute TTL, max 4 breakpoints, automatic `anthropic-beta: prompt-caching-2024-07-31` header, `_prepare_cached_messages()`), **`AnthropicCacheStats`** hit/miss/savings tracking (90% cache-read discount) across both `invoke()` and SSE `stream()`, and graceful HTTP `400` fallback stripping `cache_control`.
  - Added **multimodal vision** support preserving native Anthropic `image` blocks and converting OpenAI-style `image_url` (`data:` base64 and `https://`) blocks.
  - Added `chat()`, `embed()` (`NotImplementedError` guiding to OpenAI/Gemini embedding adapters), async context manager (`__aenter__`/`__aexit__`), transient HTTP `500`/`502`/`503`/`529` retry with capped exponential backoff, and migrated internal secret redaction from deprecated `SecretDetector` to `HybridSecretDetector(use_ml=False)`.
- **Tests, Packaging & Docs**:
  - Expanded `tests/unit/test_anthropic_adapter.py` (38+ offline tests) and `tests/integration/test_anthropic_real.py` (10 opt-in `@pytest.mark.integration_real` / `@pytest.mark.anthropic` tests).
  - Added optional `[anthropic]` extra in `pyproject.toml`, registered `anthropic` marker in `pytest.ini`, and added `docs/adapters/anthropic.md` and `docs/architecture/decisions/ADR-008-anthropic-caching.md`.

## [4.5.0] - 2026-12-08

### Added (W1-02 — Modular Presidio ML Secret & PII Detection + SecretBench Evaluation)

- **Modular Custom Presidio Recognizers (`src/product_value_system/security/recognizers/`)**:
  - Added `OpenAIRecognizer`, `AnthropicRecognizer`, `AWSRecognizer`, `GitHubRecognizer`, `ProviderAPIKeyRecognizer` (Stripe/Slack/GCP/generic), `ContextualPasswordRecognizer` (natural-language `"My password is ..."`), `ContextualSSNRecognizer` (dashed & spaced US SSN), `ContextualCreditCardRecognizer`, `PrivateKeyAndBearerRecognizer`, and `BearerTokenRecognizer`.
- **Hybrid Secret & PII Detector (`src/product_value_system/security/hybrid_secret_detector.py`)**:
  - Added hexagonal port `ISecretDetector`, structured `SecretFinding(entity_type, value, start, end, confidence, recognizer, context)`, and thread-safe `HybridSecretDetector` pairing a sub-millisecond regex fast-path with Microsoft Presidio `AnalyzerEngine` + cached lean spaCy `en_core_web_sm` + `AnonymizerEngine` (`replace`, `redact`, `hash`), LRU cache, runtime `register_recognizer()`, graceful degradation, and `from_config("config/security.yaml")`.
  - Marked legacy regex-only `SecretDetector` deprecated with `DeprecationWarning` on instantiation while preserving full backward compatibility.
- **SecretBench Evaluation, Tests & Documentation**:
  - Created `tests/fixtures/secretbench_sample.jsonl` (**145 labeled samples**: 110 positive secret/PII samples with 120 character spans + 35 benign negative controls).
  - Added `tests/security/test_hybrid_secret_detector.py`, `tests/security/test_custom_recognizers.py`, `tests/security/test_secretbench_evaluation.py`, and `tests/unit/test_secret_detector.py`.
  - Extended `config/security.yaml` + `SecurityConfigFile` schema (`pvs doctor HEALTHY`), added `docs/security/custom-recognizers.md`, and updated `docs/security/secret-detection.md`, `docs/README.md`, and `README.md`.

## [4.4.0] - 2026-12-08

### Added (W1-01 — Adversarial Prompt Injection Detection & 574-Pattern Test Suite)

- **Multi-Layer OWASP LLM01 Detector (`src/product_value_system/security/prompt_injection_detector.py` & `patterns/`)**:
  - Added hexagonal port `IPromptInjectionDetector`, `InjectionCategory`, `DetectionResult`, `HeuristicWeights`, `DetectorConfig`, and thread-safe `PromptInjectionDetector` with pre-compiled regex rules across 7 attack categories (`direct_injection`, `jailbreak`, `delimiter_tricks`, `role_playing`, `encoding_attacks`, `context_pollution`, `special_tokens`).
  - Added Unicode NFKC / invisible zero-width / bidi / separator / leetspeak normalization and safe single-pass decoding for Base64, hex, ROT13, URL encoding, HTML numeric entities, `\uXXXX` escapes, binary ASCII sequences, and reversed-string payloads.
  - Added `PromptInjectionDetector.from_config("config/security.yaml")` and dynamic JSONL custom rule loading (`load_extra_jsonl_patterns()`).
- **Backward-Compatible Input Validator & Config Contract**:
  - Added `InputValidator.detect_prompt_injection(text, threshold=0.7) -> DetectionResult` in `src/product_value_system/security/input_validator.py` while keeping `validate()` and `Harness` integration unchanged; exported new symbols in `product_value_system.security`.
  - Added `config/security.yaml` and registered strict Pydantic contract `SecurityConfigFile` in `src/product_value_system/contracts/config_schemas.py`.
- **Adversarial Catalog, Parametrized Tests, Benchmarks & Docs**:
  - Created `tests/fixtures/adversarial_prompts.jsonl` with **574 unique records** (`539` malicious + `35` benign controls) covering OWASP LLM01, NCC Group, and Lakera Gandalf patterns (**100.0% TPR, 0.0% FPR**).
  - Expanded `tests/security/test_prompt_injection.py` (`TestPromptInjectionDetection` + `TestPromptInjectionRegression`), and added `tests/security/test_detector_performance.py`, `tests/unit/test_prompt_injection_detector.py`, `tests/unit/test_input_validator.py`, and `tests/fixtures/test_adversarial_fixtures.py`.
  - Added `docs/security/prompt-injection-testing.md`, linked in `README.md` and `docs/README.md`, and declared `pytest-benchmark>=4.0` in `pyproject.toml`.

## [4.1.0] - 2026-11-30

### Fixed & Hardened (Deep Full-Repository Principal Audit — Backend, Portal Web, Helm EKS & DX)

- **Backend Auth, RBAC, Alembic RLS & Workflow State-Machine Hardening**:
  - Unified `/api/v1/audit/*` and `/api/v1/compliance/gdpr/*` with `ControlPlaneAuthenticator` (`api/routes/audit.py`, `api/health.py`, `api/app_factory.py`) so corporate OIDC Bearer JWTs and `PVS_ALLOW_ANONYMOUS_DEV` authenticate cleanly, added tenant scoping on audit queries, and unlocked `gdpr:manage` for default admins.
  - Preserved role-derived PVS permissions when corporate Entra ID / Okta tokens carry standard OIDC scopes (`openid profile email`, `User.Read`), added mandatory `exp` verification on static `jwt_public_key`, and granted `platform_admin`/`appsec` explicit MCP agent allowlists (`protocols.py`).
  - Added explicit PostgreSQL RLS `CREATE POLICY` statements to Alembic revisions `004` & `005` and sequence grants on `audit_logs_id_seq` in `001` (preventing default-deny lockouts on RDS/EKS).
  - Enforced cross-tenant isolation on `POST /api/v1/squads`, `POST /api/v1/repositories` (including Tier-1 minimum dual-approval floor, `owner/repo` regex validation, SQLite rollback on `UNIQUE` conflict -> HTTP `409`), and `platform_admin` gating on FinOps overrides.
  - Prevented FinOps `signal_budget_override` from bypassing `waiting_approval` HITL gates in `LocalWorkflowEngine`/`DurableRunWorker`, added `waiting_budget_override` pause status, made Temporal `ValueStreamWorkflowState.apply_approval()` deterministic for replay, registered `pvs.publish_draft_pr`, wired `GitHubAppClient` env settings into `app_factory.py`, and hardened webhook streaming reads & malformed-payload handling.
- **Internal Engineering Portal (`web/`) Security, UX & Contract Elevation**:
  - Added Same-Origin CSRF protection (`web/src/lib/auth/csrf.ts`), dynamic runtime CSP & security headers (`web/src/middleware.ts`), fail-closed production session secret, PKCE TTL check, strict BFF allowlist (`web/src/lib/auth/proxy-allowlist.ts`), HTTP/2-safe SSE streaming (removing `connection: keep-alive` & handling abort cleanly).
  - Fixed live Frontend↔Backend contracts (`parallel_review` stage mapping, `artifacts.pull_request.html_url` Draft PR banner, full backend SSE event subscriptions + `created_at` parsing, DORA `lead_time_p50_seconds` formatting, readable FastAPI 402/422 errors).
  - Added **Squads & Repositories Governance Catalog (`/catalog`)**, Dashboard search/status filters & first-run onboarding, rich `/runs/[id]` Artifact/Diff/Review/Vote Inspector, global `ToastProvider` & loading skeletons, live Control Plane health pill, mobile drawer + Dark/Light & Backstage `?embed=true` tab nav, WCAG 2.1 AA modal/ARIA improvements, and BFF route handler tests (`13/13` Vitest passing).
- **Helm EKS Production Fixes, Docker Compose, Makefile, CI & Documentation Polish**:
  - Scoped API `Deployment`, `Service`, and `PodDisruptionBudget` with `app.kubernetes.io/component: api` (eliminating traffic routing collisions with `pvs-web` and `pvs-worker`), updated `NetworkPolicy` for Web (`3000`), Web→API (`8000`), PostgreSQL (`5432`/`6432`), Redis (`6379`), and Temporal (`7233`), and exposed AWS Bedrock, OIDC group map, Jira, GitHub App, and Web BFF keys in `configmap.yaml`/`secret.yaml`/`values-eks-production.yaml`.
  - Added `[bedrock,temporal]` to production `Dockerfile`, `web/.dockerignore`, root `docker-compose.yml` (full local stack), 15+ new `Makefile` targets (`platform-up`, `serve`, `worker`, `web-*`, `openapi-*`), CI gates (`export-openapi.py --check`, `kubeconform` on `values-eks-production.yaml`, `web/Dockerfile` smoke build, `detect_secrets web/src/`, `tests/platform/` on real Postgres+Redis), Diátaxis `docs/README.md`, and fully refreshed `README.md`, `docs/SECURITY.md`, `CONTRIBUTING.md`, and Helm `README.md`/`NOTES.txt`.

## [4.0.0] - 2026-11-30

### Added (Internal Engineering Platform — Sprint 5 Monorepo Web Portal & EKS Production Profile)

- **Monorepo Internal Engineering Portal (`web/`, Next.js 15 App Router + TypeScript strict + Tailwind CSS v4)**:
  - Implemented zero-token-exposure **OIDC/PKCE BFF authentication** (`web/src/lib/auth/session.ts`, `/api/auth/login`, `/api/auth/callback`, `/api/auth/session`, `/api/auth/logout`) using HMAC-SHA256 signed `HttpOnly` cookies (supporting Entra ID/Okta PKCE in EKS production and opt-in local dev login) and authenticated **SSE pass-through BFF proxy** (`/api/proxy/[...path]`).
  - Built 5 modular Backstage-ready (`?embed=true` + configurable `PVS_WEB_FRAME_ANCESTORS` CSP) engineering cockpit views: Squad Dashboard (`/`), Run Launcher (`/runs/new`), Live SSE Run Timeline (`/runs/[id]`), Tier-1 HITL Approval Inbox (`/approvals`), FinOps & `platform_admin` Override Manager (`/finops`), and HMAC Audit & Aggregate DevX Governance Explorer (`/governance`).
  - Added `scripts/export-openapi.py` (`--out web/openapi.json`, `--check`) for deterministic OpenAPI 3.x contract synchronization and Vitest + Testing Library test suite (`web/src/__tests__/`).
- **Container, Helm Chart `4.0.0`, AWS EKS Production Profile & CI Frontend Job**:
  - Added hardened multi-stage non-root (`UID 10001`) `web/Dockerfile`, Helm `templates/web-deployment.yaml`, path-splitting `templates/ingress.yaml` (`/` → `pvs-web`, `/api/v1` + `/health` + `/.well-known` → `pvs-api`), and `deploy/helm/product-value-system/values-eks-production.yaml` (IRSA, Bedrock PrivateLink, RDS Aurora + ElastiCache, decoupled `pvs-worker` + Temporal.io, gVisor `sandboxPool`, and `pvs-web`).
  - Added `web-frontend` CI job in `.github/workflows/ci.yml` enforcing `typecheck`, `lint`, `test`, and `next build` on Node 24.

## [3.4.0] - 2026-11-30

### Added (Internal Engineering Platform — Sprint 4 Closed-Loop GitHub App, Jira & Slack)

- **Least-Privilege GitHub App Client (`integrations/github_app.py`)**:
  - Added `GitHubAppClient` with RS256 App JWT minting, cached 1h Installation Access Tokens scoped to `contents:write`, `pull_requests:write`, `checks:write` (zero merge privilege), path-traversal-guarded commits on `pvs/<issue>-<run>` branches, strictly **Draft Pull Request** creation (`draft=True`), automated PR triage review comments, and GitHub Check Runs.
  - Added `ValueStreamActivities.publish_draft_pr_activity()` opening Draft PRs, emitting `github.draft_pr_opened` over SSE, and syncing PR links back to Jira issues.
- **Signed Jira Webhook Trigger & Bidirectional Comments (`integrations/work_tracking.py`, `api/routes/integrations.py`)**:
  - Added `POST /api/v1/webhooks/jira` with HMAC-SHA256 verification (`verify_jira_signature`), `1 MiB` DoS cap, `pvs-ready` label filtering, squad/repo policy resolution, FinOps hard-cap enforcement (`HTTP 402`), and `WorkflowEngine` launch, plus `JiraWorkTracker.add_comment()` and `transition_issue()`.
- **Tier-1 Quorum Slack Block Kit & FinOps Alerts (`integrations/slack_hitl.py`)**:
  - Upgraded `build_approval_block_kit` and `SlackHITLHandler` with repository tier/quorum progress (`1/2 — Missing roles: appsec`), `PlatformCatalogStore` vote recording, and `WorkflowEngine` signal propagation; added `build_finops_alert_block_kit()` for 80%/100% FinOps alerts.
  - Upgraded `POST /api/v1/webhooks/github/pr-triage` to automatically post triage Markdown reviews onto the PR when `github_app_client` is configured.

## [3.3.0] - 2026-11-30

### Added (Internal Engineering Platform — Sprint 3 Temporal.io Engine & Decoupled Workers)

- **Durable Temporal.io Workflow Engine (`workflows/engine.py`, `value_stream_workflow.py`, `activities.py`)**:
  - Added pluggable `WorkflowEngine` protocol with `TemporalWorkflowEngine` (`PVS_WORKFLOW_ENGINE=temporal`, supporting EKS Self-Hosted and Temporal Cloud via PrivateLink/API key) and zero-infra `LocalWorkflowEngine` (`PVS_WORKFLOW_ENGINE=local`).
  - Added deterministic `ValueStreamWorkflowState`, `ValueStreamWorkflowRunner`, and lazy-bound `@workflow.defn ValueStreamWorkflow` supporting multi-day HITL quorum pauses (`submit_approval`, `reject_run`, `cancel_run`), FinOps `waiting_budget_override` pause/resume via `grant_budget_override` signal, and per-iteration ReAct build checkpointing (`build_iteration_activity`) eliminating token replay waste.
  - Added optional `[temporal]` extra (`temporalio>=1.8.0`) in `pyproject.toml`.
- **Dedicated `pvs worker` CLI & Helm Chart `3.3.0` Worker/Sandbox Isolation**:
  - Added `pvs worker [--engine local|temporal] [--executor mock|live|orchestrated] [--once]` in `cli/commands_p2.py` & documented in `docs/reference/cli/commands.md`.
  - Added `deploy/helm/product-value-system/templates/worker-deployment.yaml` (decoupled Restricted PSS worker pods) and `templates/sandbox-rbac-and-netpol.yaml` (dedicated `pvs-sandboxes` namespace with least-privilege RBAC and strict-egress `NetworkPolicy` explicitly blocking AWS IMDS `169.254.169.254/32` and RFC1918 networks).

## [3.2.0] - 2026-11-30

### Added (Internal Engineering Platform — Sprint 2 FinOps & Unified Engine)

- **Distributed Multi-Pod FinOps Ledger & Hard/Soft Budget Enforcement (`finops/distributed_budget.py`, `api/routes/finops.py`)**:
  - Added `DistributedFinOpsBudget`, `SQLiteFinOpsLedgerStore`, and `PostgresFinOpsLedgerStore` (with real PostgreSQL RLS `app.current_tenant` session binding) backed by `budget_ledger` and `budget_overrides`.
  - Implemented deduplicated **80% soft alerts** (across replicas via Redis `SET NX` with local fallback) and **100% hard cap enforcement** returning HTTP `402` (`budget_exceeded`) on `POST /api/v1/runs` and publishing `finops.budget_soft_alert` / `finops.budget_exceeded` SSE events from `DurableRunWorker`.
  - Added REST endpoints `GET /api/v1/finops/summary`, `POST /api/v1/finops/squads/{squad_id}/overrides` (restricted to `platform_admin`/`finops:override` and HMAC-signed in `AuditLogger`), and `POST /api/v1/finops/squads/{squad_id}/charges`.
- **Unified Governed Pipeline Runner (`workflows/stage_runner.py`)**:
  - Added `OrchestratedStageRunner` selectable via `PVS_WORKER_EXECUTOR=orchestrated` (also exposed in Helm `values.schema.json`), unifying `ModelRouter`, versioned `PromptRegistry`, tenant/version-scoped `PromptCache` (exact `$0` hits), 4-layer SHA-256 `ContextManager` (OWASP ASI06), concurrent 4-perspective `parallel_review` (`asyncio.gather`), and optional isolated sandbox execution with `sandbox_seconds` FinOps attribution.

## [3.1.0] - 2026-11-30

### Added (Internal Engineering Platform — Sprint 1 Foundation)

- **Squads, Repositories & Tier-1 Quorum Schema (`alembic/versions/005`, `migrations/005`, `migrations/postgres/006`)**:
  - Added cross-dialect migrations for `squads`, `repositories` (`tier-1`/`tier-2`/`tier-3`), `approval_decisions` (unique per `(approval_id, actor_user_id)`), `budget_ledger`, and `budget_overrides` with PostgreSQL Row Level Security policies bound to `app.current_tenant`.
  - Added `PlatformCatalogStore` (`SQLitePlatformCatalogStore` & `PostgresPlatformCatalogStore`) in `persistence/platform_store.py` and Control Plane routes `POST/GET /api/v1/squads` and `POST/GET /api/v1/repositories` in `api/routes/squads.py`.
- **Real PostgreSQL RLS Session Enforcement (`persistence/postgres.py`, `run_store.py`, `api/worker.py`)**:
  - Added `PostgresDatabase.tenant_transaction(tenant_id)` and `execute_for_tenant` / `fetch_for_tenant` / `fetchrow_for_tenant`, executing `SELECT set_config('app.current_tenant', $1, true)` inside every tenant-scoped transaction across `PostgresDurableRunStore`, `PostgresRunJobQueue`, and `PostgresPlatformCatalogStore`.
- **Tier-1 Dual-Approval HITL Quorum (`api/routes/runs.py`)**:
  - Enforced multi-approver quorum for registered `tier-1` repositories (`required_approvals=2`, distinct roles `approver` + `appsec`), blocking self-approval (`HTTP 403`) and duplicate votes (`HTTP 409`), emitting live SSE `hitl.approval_progress` frames until quorum is satisfied.
- **Entra ID / Okta Corporate OIDC Group Mapping (`api/auth.py`)**:
  - Added `appsec` and `platform_admin` RBAC roles and `OIDCGroupMappingConfig` (`PVS_OIDC_GROUP_MAP_JSON` + `pvs-squad-<squad>-<role>` / `pvs-role-<role>` conventions) resolving corporate OIDC `groups` claims into `tenant_id` (squad) and highest authorized role.
- **AWS Bedrock Private Cloud Model Adapter (`adapters/bedrock_adapter.py`)**:
  - Added `BedrockAdapter` (`BedrockModelAdapter`, `create_adapter("bedrock")`) using lazy-imported `boto3` Converse API with AWS IRSA auth, VPC PrivateLink `endpoint_url`, native Prompt Caching (`cachePoint` + 90% cache-read discount), Tool Use, streaming, and `[bedrock]` optional extra in `pyproject.toml`.

## [3.0.1] - 2026-11-27

### Fixed & Hardened

- **Packaging & Container Runtime Parity**:
  - Added `"PyJWT[crypto]>=2.8"` to `[project.optional-dependencies] monitoring` in `pyproject.toml` so clean CI and Docker runtime images always carry asymmetric RSA/EC JWKS verification dependencies.
  - Added `COPY --chown=pvs:pvs prompts/ ./prompts/` into Stage 2 (`runtime`) of `Dockerfile` so the Helm quarterly governance `CronJob` finds versioned prompts inside the production container.
  - Exposed `config.workerExecutor` (`PVS_WORKER_EXECUTOR`) and optional `secrets.e2bApiKey` (`E2B_API_KEY`) in Helm Chart `3.0.1` (`Chart.yaml`, `values.yaml`, `values.schema.json`, `templates/configmap.yaml`, `templates/secret.yaml`).
- **Persistent Append-Only Audit Store in Control Plane**:
  - Added `DeferredSQLiteAuditStore` and `DeferredPostgresAuditStore` in `compliance/audit_logger.py` and wired `create_production_app()` to persist HMAC-signed audit events to SQLite (with append-only `BEFORE UPDATE`/`BEFORE DELETE` triggers) or PostgreSQL whenever a persistent `DATABASE_URL` is configured, with clean lifespan open/close lifecycle.
- **Multi-Replica Kubernetes SSE Streaming (`RunEventBus`)**:
  - Upgraded `RunEventBus` in `api/worker.py` with optional Redis Pub/Sub broadcast/subscription (`pvs:run_events:{tenant_id}:{run_id}`) plus automatic durable DB tail polling fallback (`poll_interval_seconds`), ensuring SSE clients receive live events across horizontally scaled API/worker pods.
- **Turnkey Live LLM Worker Executor (`LiveAgentStageExecutor`)**:
  - Added `LiveAgentStageExecutor` in `api/worker.py` selectable via `PVS_WORKER_EXECUTOR=live` (default `mock` for `$0` safety) and `PVS_MODEL_PROVIDER`, executing every Value Stream stage through the governed `Harness` (`Budget`, OWASP guardrails, `ModelAdapter`) with lazy imports preserving zero-NumPy/zero-SciPy ASGI startup.

## [3.0.0] - 2026-11-27

### Added

- **Durable Async Worker, SSE Streaming & OAuth 2.1 Dynamic JWKS (`v2.6` → `v3.0`)**:
  - Added `api/worker.py` (`RunJobQueue`, `SQLiteRunJobQueue`, `PostgresRunJobQueue` with atomic `FOR UPDATE SKIP LOCKED` claims + lease expiry reclaim + retries + `dead_letter`, `RunEventBus`, and lifespan-managed `DurableRunWorker`).
  - Added `POST /api/v1/runs` (`execute_async=True`) pausing at `decision_gate` and auto-resuming via Control Plane `/approve` or signed Slack HITL callbacks.
  - Added real-time W3C Server-Sent Events endpoints `GET /api/v1/runs/{run_id}/events` and `GET /api/v1/a2a/tasks/{task_id}/events` supporting `Last-Event-ID` replay and multi-tenant `404` isolation.
  - Added `JWKSKeyResolver` in `api/auth.py` for OAuth 2.1 / OIDC dynamic JWKS (`kid`) caching with zero-downtime key rotation on cache miss, `alg` allowlisting, `scp`/`scope` claim mapping, and `jwks_uri` advertisement in RFC 9728 `/.well-known/oauth-protected-resource`.
  - Added durable job & event migrations (`migrations/004_create_run_jobs_and_events.sql`, `migrations/postgres/005_create_run_jobs_and_events.sql` with unified RLS, and cross-dialect Alembic `004_create_run_jobs_and_events.py`).
- **Kernel-Level Multi-Tenant Sandbox Isolation (`runtime/microvm_sandbox.py`)**:
  - Added `OCIHardenedRuntimeProvider` supporting gVisor (`runsc`) and Kata Containers MicroVMs (`kata-runtime`) with fail-closed runtime verification (refusing silent downgrade to `runc`), Restricted PSS (`UID 1000`, `cap_drop=["ALL"]`, `read_only`, `no-new-privileges`, seccomp), Zip-Slip-protected archive extraction, and tenant labels.
  - Added `E2BMicroVMSandboxProvider` (Firecracker MicroVM async REST client via `httpx.AsyncClient` and Vault-backed `E2B_API_KEY`) and `create_sandbox_provider()` factory (`docker` | `gvisor` | `kata` | `e2b`).
- **Helm Operational Packaging (`Chart 3.0.0`)**:
  - Added `templates/alembic-migration-job.yaml` (`helm.sh/hook: pre-install,pre-upgrade`) running `alembic upgrade head` under Restricted PSS UID 10001.
  - Added `templates/governance-cronjob.yaml` quarterly EU AI Act + NIST AI RMF audit pack export `CronJob` (`pvs governance export --include-redteam`).
  - Added Kubernetes `runtimeClassName` support in `templates/deployment.yaml` and validated `migrations`, `governance`, `runtimeClassName`, `config.sandboxProvider`, `config.enableWorker`, and `config.jwksUrl` in `values.schema.json`.
- **Executable `PROD-015` Continuous Improvement & First Operational Cycle (`operations/gameday_runner.py` & `pvs ops`)**:
  - Added `GameDayScenarioRunner` (`GAMEDAY-001`–`004` blameless reports + Kaizen backlog), `DRDrillVerifier` (live online SQLite backup → total loss → restore → SHA-256 + row parity + HMAC audit chain verification + measured RTO/RPO), and `DORAAIBaselineCollector` (aggregate-only, anonymized DORA AI 7-Capabilities + SPACE baseline).
  - Added CLI subcommands `pvs ops gameday`, `pvs ops dr-drill`, and `pvs ops dora-baseline` (zero-warning `-W error` verified).

## [2.5.1] - 2026-11-27

### Added

- **MCP 2025/2026 Security & OAuth 2.1 Discovery**:
  - Added RFC 9728 OAuth 2.1 Protected Resource Metadata discovery endpoint (`GET /.well-known/oauth-protected-resource`) in `api/routes/protocols.py` and verified it in `tests/api/test_openapi_contract.py`.
  - Added JSON Schema argument validation (`jsonschema.validate`) inside `MCPServer._handle_tool_call()`, returning JSON-RPC `-32602` on schema violations.
  - Added role-based allowlists (`_ROLE_ALLOWED_MCP_AGENTS`) on `X-Agent-Name` in `POST /api/v1/mcp`, returning HTTP `403` when non-admin callers attempt to impersonate privileged agents (e.g., `build`).
- **Postgres Durable Store Test Coverage (`94%`)**:
  - Added comprehensive unit test suite for `PostgresDurableRunStore` covering initialization, health checks, pool stats, multi-tenant isolation, listing/filtering, updates, and atomic concurrent approval resolution.
- **Helm Chart `2.5.1` Runtime Configuration**:
  - Updated `deploy/helm/product-value-system/Chart.yaml` (`version: 2.5.1`, `appVersion: "2.5.1"`), `values.yaml`, `values.schema.json`, `templates/configmap.yaml`, and `templates/secret.yaml` to expose Control Plane, MCP/A2A protocol, webhook, JWT, and rate-limit settings with hardened defaults (`allowAnonymousDev: "false"`).

### Changed

- **Single Source of Truth Versioning (`2.5.1`)**: Unified `pyproject.toml`, `product_value_system.__version__`, `MCPServer`/`MCPClient`, `AgentCard`/`A2ARegistry`, `EnterpriseGovernancePackGenerator`, and Helm `Chart.yaml` on `2.5.1`.
- **Zero-NumPy / Zero-SciPy Production ASGI Boot**: Rewrote `caching/similarity_matcher.py` in pure Python stdlib (`math.sqrt`), converted `integrations/__init__.py` to PEP 562 lazy re-exports, and made `scipy.stats` lazy-loaded with a `statistics.NormalDist` fallback in `learning/analytics_adapter.py`, guaranteeing slim Docker runtime boot without scientific extras.
- **Postgres Extra Completeness**: Added `alembic>=1.13`, `sqlalchemy>=2.0`, and `psycopg[binary]>=3.1` to `[project.optional-dependencies] postgres` in `pyproject.toml`.
- **Documentation Refresh**: Updated `README.md`, `docs/ARCHITECTURE.md`, `docs/reference/cli/commands.md` (`pvs serve`, `pvs governance export`), `RELEASE_NOTES.md`, and `docs/BENCHMARKS.md`.

### Fixed

- **Atomic PostgreSQL & SQLite HITL Approvals (TOCTOU Fix)**: Replaced non-atomic `SELECT` + `UPDATE` in `PostgresDurableRunStore.resolve_approval()` with a single atomic `UPDATE ... WHERE approval_id = (SELECT ... FOR UPDATE SKIP LOCKED) AND status = 'pending' RETURNING *`; added `AND status = 'pending'` and `rowcount == 1` check to `SQLiteDurableRunStore`.
- **PostgreSQL RLS Consistency (`004` vs `003`)**: Aligned `migrations/postgres/004_create_pgvector_semantic_store.sql` RLS policies to `app.current_tenant` with the same `IS NULL OR = ''` fallback as `003`.
- **Cross-Dialect Alembic Audit Migration**: Guarded PostgreSQL-only `JSONB` (`sa.JSON().with_variant(JSONB(), "postgresql")`) and `DO $$ ... REVOKE ... $$;` block (`op.get_bind().dialect.name == "postgresql"`) in `alembic/versions/001_create_audit_tables.py`.
- **SQLite Cache Monotonic LRU Eviction**: Fixed sub-millisecond clock ties in `SQLiteCacheBackend` LRU eviction via strictly monotonic microsecond ISO timestamps (`_next_monotonic_iso`) while keeping reads zero-write.
- **Amplitude Metric Query Escaping**: Replaced string interpolation in `AmplitudeAnalyticsAdapter.query_timeseries()` with `json.dumps({"event_type": metric_name})`.

### Security

- **Live OWASP ASI01/ASI04 Enforcement on Hot Execution Path**: Wired `ToolOutputSanitizer` directly into `ToolRegistry.execute()` and `Harness.invoke_model(role="tool")`, blocking zero-width unicode smuggling (`\u200b`), hidden `<system>` / `<!-- AI_INSTRUCTION:` tool poisoning, and indirect prompt injection while redacting accidental secret leaks.
- **BuildAgent Sandbox Hardening**: Replaced shell heredoc (`<< 'EOF'`) file writes in `BuildAgent._write_sandbox_files()` with `base64 -d` writes and strict `req_id` filename sanitization (`_sanitize_req_id`) preventing heredoc breakouts and path traversal.
- **Webhook DoS Protection**: Enforced a `1 MiB` (`MAX_WEBHOOK_BODY_BYTES`, HTTP `413`) request body ceiling on `/api/v1/webhooks/github/pr-triage` and `/api/v1/webhooks/slack/interactions` prior to signature verification or JSON parsing.

## [2.5.0] - 2026-11-26

### Added

- **Wave 0 (`v1.1` — Production Control Plane & Durable HITL)**: FastAPI ASGI composition root (`api/app_factory.py`, `pvs serve`), RBAC/JWT/API-key auth + rate limiting (`api/auth.py`), Control Plane API (`api/routes/runs.py`), durable multi-tenant `DurableRunStore` (SQLite WAL + PostgreSQL HA/RLS), Alembic migration chain (`alembic/`), 3-stage non-root `Dockerfile` (`builder-prod`, `runtime`, `ci-dev`), and OWASP ASI01 tool-output guards.
- **Wave 1 (`v1.2` — Open Protocols, Native Structured Outputs & ReAct Build)**: Cedar-governed MCP JSON-RPC 2.0 server/client (`protocols/mcp.py`), A2A Agent Cards & multi-tenant task dispatcher (`protocols/a2a.py`, `/.well-known/agent.json`), native Structured Outputs (`Harness.invoke_structured()`) & Prompt Caching across Anthropic/OpenAI/Gemini/Mock adapters, and iterative ReAct `BuildAgent` with unified diffs.
- **Wave 2 (`v1.5` — Semantic Intelligence, Adaptive Routing & Eval Flywheel)**: `EmbeddingAdapter`, `pgvector` HNSW migration `004`, temporal/tenant/version-scoped `PromptCache`, domain-agnostic embedding clustering (`discovery/theme_clusterer.py`), Thompson Sampling `BanditRouter`, 4-layer SHA-256 tamper-evident `ContextManager` (OWASP ASI06), versioned `PromptRegistry`, calibrated `LLM-as-a-Judge`, and `PromptOptimizer`.
- **Wave 3 (`v2.0` — Enterprise PDLC/SDLC Integrations & DORA AI)**: Signed GitHub Pre-Human PR Triage & Slack Block Kit HITL webhooks (`api/routes/integrations.py`, `integrations/github_pr_triage.py`, `integrations/slack_hitl.py`), PostHog/Amplitude/BigQuery analytics connectors (`integrations/product_analytics.py`), Jira/Linear/GitHub Issues bidirectional sync (`integrations/work_tracking.py`), DORA AI 7-Capabilities & rework telemetry (`metrics/devx_tracker.py`), and 10-panel Grafana improvement dashboard.
- **Wave 4 (`v2.5` — OWASP ASI01–ASI10 Red-Teaming, EU AI Act / NIST AI RMF & Real-Infra CI)**: `security/agentic_guardrails.py` (`ToolOutputSanitizer`, `PostLLMGroundednessGuardrail`, `SignedAgentEnvelope`, `AgenticRedTeamRunner`), `compliance/ai_governance.py` + `pvs governance export` CLI, OpenAPI 3.x contract + negative fuzz tests, real `pgvector/pgvector:pg16` + `redis:7` + `alembic` CI job, and `mutmut` mutation testing CI configuration.
- **Production Hardening Operational Suite (`PROD-001`–`PROD-015`)**: 20 operational runbooks, 15 Chaos Engineering GameDay scenarios, quarterly DR drills, incident management playbooks, SRE team rituals, HA Patroni/PgBouncer templates, k6 load testing suite, and HashiCorp Vault Agent Injector manifests.

## [1.0.0] - 2026-11-22

### Added

- **v1.0 Multi-Provider Adapters, Polyglot Drift, Rust Cedar, Async PostgreSQL & Kubernetes Stack**:
  - Added native `GeminiModelAdapter` (`x-goog-api-key`, `systemInstruction`, tool calling, SSE streaming), `AzureOpenAIModelAdapter` (deployment URL, `api-key` + Entra ID bearer auth, SSE streaming), `OllamaModelAdapter` (`/api/chat`, NDJSON streaming, tool calling, `$0` local cost), unified `create_adapter()` factory, CLI `--provider`/`--model` support on `pvs run`/`eval`/`review`, and multi-provider entries in `config/routing.yaml`.
  - Added `GeminiBatchAdapter` and `AzureOpenAIBatchAdapter` (`50%` batch discount) to `BatchEvalRunner` with JSONL parsing for Gemini `candidates`/`usageMetadata`.
  - Added linear-time structural `TypeScriptScanner` and `GoScanner` (`src/product_value_system/drift/multilang_scanner.py`) extracting TS/JS functions, arrows, class methods, Express/Fastify/NestJS routes, and Go functions (including grouped param types & receivers), `net/http` (Go 1.22+ method prefixes), Gin, Echo, and Chi routes — integrated seamlessly into `CodeScanner`, `SpecScanner`, and `scan_drift()`.
  - Added in-process Rust `cedarpy` PyO3 binding support to `PolicyEngine` (precedence: `cedarpy_rust` -> `cedar_cli` -> `python_fallback`), async PostgreSQL persistence (`PostgresDatabase`, `PostgresValueStreamRepository`, `create_database()`, `migrations/postgres/001_initial_schema.sql`), deterministic lockfile tooling (`scripts/generate-lockfile.py`, `requirements.lock`), and CI `helm-and-supply-chain` job (`helm lint`, `kubeconform`, `pip-audit`).
  - Added production-hardened Kubernetes Helm v3 chart (`deploy/helm/product-value-system/`) with JSON Schema 2020-12 `values.schema.json`, Restricted PSS non-root UID 10001 security context, `/health/live` & `/health/ready` probes, zero-trust egress `NetworkPolicy`, `HorizontalPodAutoscaler`, `PodDisruptionBudget`, Prometheus `ServiceMonitor`, optional companion OpenTelemetry Collector (`otel-collector.yaml`), and Grafana dashboard ConfigMap (`grafana-dashboards-configmap.yaml`).
  - Eliminated SciPy `ks_2samp` tie `RuntimeWarning` in `SimulationValidator` (0 warnings across the full test suite).
- **Evolution Package P0–P2 (`EVO-001`–`EVO-033`)**:
  - Anthropic Claude adapter & real SSE streaming (`EVO-001`, `EVO-002`), live integration test tier & cost guards (`EVO-003`, `EVO-007`, `EVO-008`), Cedar/Python 100% policy parity validator (`EVO-005`), adversarial prompt injection suite (`EVO-006`).
  - TinyTroupe synthetic customer simulation (`EVO-009`), post-launch Learn stage & outcome feedback loops (`EVO-010`), 180-sample golden datasets + trajectory evaluations (`EVO-011`, `EVO-012`), 4-perspective multi-agent review (`EVO-013`), SLOs & Prometheus/Grafana monitoring (`EVO-014`), progressive feature flags & Admin UI (`EVO-015`), A/B experiment design & baseline validation (`EVO-016`, `EVO-019`).
  - Spec/code/trace drift detection (`EVO-017`), ADR lifecycle manager (`EVO-018`), Spec-Kit templates (`EVO-020`), OpenTelemetry GenAI v1.28+ conventions (`EVO-021`), customer interview synthesis (`EVO-022`), multi-source evidence synthesis (`EVO-023`), and Hybrid ML + Regex secret detection (`EVO-024`).
  - FinOps & scale capabilities: Tiered L1/L2/Redis semantic prompt caching (`EVO-025`), 6-feature complexity model routing (`EVO-026`), OpenAI/Anthropic batch evaluation runner (`EVO-027`), NetworkX DAG parallel agent orchestrator (`EVO-028`), Docker `iptables` egress allowlist filtering (`EVO-029`), Git history forensics (`EVO-030`), Strangler Fig modernization & compilable ACL generation (`EVO-031`), privacy-preserving SPACE/DORA DevX telemetry (`EVO-032`), and self-documenting `Makefile` + `.env.example` (`EVO-033`).
- **20-Round Production Hardening & Research Alignment**:
  - Strict Pydantic v2 `StrictConfigModel` (`extra="forbid"`, `frozen=True`) validating 100% (`12/12`) of `config/*.yaml` files with safe `${VAR:-default}` and OWASP `*_FILE` secret-file interpolation.
  - AWS Builders' Library resilience primitives (`CircuitBreaker`, `RetryTokenBucket`, `full_jitter_delay`, `execute_with_resilience`) in `harness/resilience.py`.
  - Clauset-Newman-Moore greedy modularity community detection + Newman-Girvan $Q$ metric in `BoundaryAnalyzer` and GitHub Scientist-style shadow-mode parity validation + declarative field mapping in `ACLGenerator` (eliminating all `TODO` stubs in `src/`).
  - Unified `/health/live`, `/health/ready`, `/metrics` (`pvs_*` + `devx_*`), and aggregate-only `/devx` endpoints; PEP 562 lazy top-level SDK exports.
  - OpenTelemetry-correlated `StructuredJsonFormatter`, handler-attached `SecretRedactingFilter`, `configure_logging()`, and `run_system_diagnostics()`.
  - Modular CLI subcommands `pvs doctor`, `pvs route`, `pvs brownfield --strangler`, and `pvs devx` with `--json` output and semantic exit codes.
  - Reproducible `$0` empirical benchmark harness (`scripts/run_benchmarks.py`) & measured report (`docs/BENCHMARKS.md`), 3 zero-cost showcase demos (`examples/showcases/`), formal ADRs `ADR-0004`–`ADR-0006`, Hypothesis property-based & stateful invariant tests, and full-stack E2E golden-path test.

### Changed

- Reduced McCabe cyclomatic complexity of `regression_eval._score_criterion` (`73 -> 2`) and `controller._execute_stage` (`43 -> 5`) via O(1) dispatch tables; replaced library `print()` and silent `except: pass` blocks with structured `logging`.
- Eliminated per-call `cedar` CLI subprocess probing when `cedar` is absent from `PATH` (`PolicyEngine.authorize`: `377` -> `163,840 eval/s`, `32.1x` warm init) and removed double write-amplification in `SQLiteCacheBackend`/`PromptCache.get()` via a persistent WAL connection + deferred LRU touch flush (`28.5 ms` -> `0.276 ms` p50, `103x` faster).
- Aligned OpenTelemetry GenAI tracing with OTel GenAI Agents SIG v1.29–v1.30+ (`invoke_agent`, `execute_tool`, `gen_ai.response.finish_reasons` array, and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` opt-out privacy support).
- Added `__main__.py` and PEP 562 lazy `cli/__init__.py` exports for zero-warning `python -W error -m product_value_system` execution; exposed `CircuitBreaker`, `validate_all_configs`, and `run_system_diagnostics` from top-level `product_value_system`; reconciled `requirements.txt` with `pyproject.toml`.
- Upgraded `Dockerfile` to a hardened multi-stage non-root (`UID 10001`) build with `HEALTHCHECK`, modernized `scripts/final-audit.sh`, `.pre-commit-config.yaml` (6 local gates), `.github/workflows/ci.yml` (`concurrency`, pip cache, `security-and-governance` job), and `README.md` (including candid Known Limitations & Non-Goals).

### Fixed

- Fixed fabricated `SPACE` (`0.49` -> `0.00`) and `DORA` (`medium` -> `insufficient_data`) scores reported on empty trackers with zero observations; added explicit non-finite (`NaN`/`Inf`) rejection in `StatisticalValidator` and `PowerAnalyzer`.
- Fixed `full_jitter_delay` `OverflowError` on large attempt counts, `CircuitBreaker`/`RetryTokenBucket` `NaN` deadlock/starvation, and non-standard `NaN`/`Infinity` JSON keys in `PromptCache.compute_cache_key`.
- Hardened both `CheckpointManager` implementations with atomic `mkstemp + fsync + os.replace` writes and `.json.corrupt` quarantine recovery, plus `PRAGMA quick_check` `.db.corrupt` quarantine-and-rebuild recovery in `SQLiteCacheBackend`.
- Fixed 6 misnamed class symbols and 4 broken CLI invocations across documentation, unified repository GitHub URLs, and added automated executable-docs regression testing (`tests/unit/test_docs_truth.py`).

### Removed

- Deleted dead empty package `src/product_value_system/_internal/`, orphan root `golden_dataset/` duplicate, 5 obsolete `.gitkeep` scaffold files, and duplicated HTTP auth/security-header middleware across `api/health.py` and `feature_flags/admin_ui.py`.

### Security

- Fixed fail-open IEEE 754 `NaN`/`-inf`/negative `cost_so_far` and negative `iteration_count` policy budget bypasses in `PolicyEngine._fallback_evaluate`.
- Eliminated a `4,004 ms` CWE-1333 ReDoS catastrophic backtracking regex in `drift/spec_scanner.py` (`< 1 ms` linear time).
- Fixed CWE-94 code-generation injection (`module.name` sanitized + `repr`-quoted) and `repo_path` traversal in `brownfield/acl_generator.py`, plus path-traversal guards on checkpoint IDs.
- Fixed API-key timing side-channel in `api/health.py` and `feature_flags/admin_ui.py` using constant-time `hmac.compare_digest` and verified HTML XSS escaping on admin views.
- Enforced OWASP HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control`, `Content-Security-Policy`) across all FastAPI endpoints.
- Added automated AST & HTTP security posture audit (`tests/security/test_security_posture_audit.py`) verifying zero `shell=True`, `yaml.load`, `eval`, `exec`, or `pickle.load` in `src/`.

## [0.1.0] - 2026-11-18

### Added

- **Contracts & JSON Schemas (`P002`)**: JSON Schema 2020-12 definitions and `SchemaValidator` for `problem`, `outcome`, `specification`, `evidence`, `agent_definition`, and `event_envelope`.
- **Model Adapter Interface (`P003`)**: `@runtime_checkable` `ModelAdapter` protocol with `OpenAIModelAdapter` and deterministic `MockModelAdapter`.
- **Cedar Policy Engine (`P004`)**: Declarative Cedar schema (`policies/schema.cedarschema`), 8 authorization policies (`policies/agent_authorization.cedar`), and `PolicyEngine` with audit logging.
- **Docker Sandbox Provider (`P005`)**: Isolated non-root container execution (`DockerSandboxProvider`) with CPU/memory/network/filesystem quotas.
- **OpenTelemetry Observability (`P006`, `P021`)**: GenAI semantic convention spans, `CostTracker`, `SanitizingSpanProcessor`, and secret redaction.
- **Agent Harness (`P007`)**: `Harness`, `Budget`, `ExecutionContext`, `ToolRegistry`, `Memory`, `Guardrails`, and `CheckpointManager`.
- **Modular Agents (`P008`–`P012`)**: `BaseAgent`, `AgentRegistry`, `DiscoveryAgent`, `SpecificationAgent`, `ArchitectureReviewAgent`, `SecurityReviewAgent`, and `BuildAgent`.
- **Evaluation Framework (`P013`)**: Deterministic judges (`SchemaValidationJudge`, `TestExecutionJudge`, `TestCoverageJudge`), AI judges (`CompletenessJudge`, `ClarityJudge`), `GoldenDataset`, and `EvaluationPipeline`.
- **Value Stream Orchestrator (`P014`)**: `ValueStreamOrchestrator`, `StateMachine`, and `CheckpointCoordinator`.
- **SQLite Persistence (`P015`)**: Durable SQLite database with schema migrations (`migrations/001_initial_schema.sql`) and `RunRepository`.
- **CLI Interface (`P016`)**: `pvs` CLI supporting `init`, `run`, `status`, `list`, `show`, and `validate`.
- **Greenfield & Brownfield Demos (`P017`, `P018`)**: End-to-end AcmeBank instant payment notification greenfield example and legacy Customer API brownfield drift detection example.
- **Security & Secret Scanning (`P019`–`P021`)**: OWASP LLM Top 10 threat model (`docs/THREAT_MODEL.md`), input/path/command/output sanitization (`product_value_system.security`), and Git pre-commit secret scanning (`scripts/pre-commit-secret-scan.py`).
- **Architecture, Reference, and How-To Documentation (`P022`–`P025`)**: 8 C4/Sequence/Trust/Data-flow Mermaid diagrams, 16 API/Schema/CLI reference guides, and 7 task-oriented How-To guides.
