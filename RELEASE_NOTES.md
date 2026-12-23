# Release Notes: v6.4.0 (Wave 23 — Zero Grade-E Debt, PG16 30-Table RLS & Day-2 Operations Verification Kit)

**Date**: 2026-12-23  
**Status**: v6.4.0 Zero-Grade-E Hardened AI-Native Product & IDP Platform (0 Grade-E Functions, Max CC <= 25 + Live 30-Table PostgreSQL 16 RLS + Grafana v6.4 Dashboard + Automated Day-2 Ops Verification Kit)

## Highlights Since v6.3.0 (Wave 23)

1. **Zero Grade-E Architectural Debt Across 5,917 Functions**:
   - Refactored all 20 highest-complexity modules (`CC 26–34 → <= 15`), eliminating every Grade-E function (`CC >= 31`) across `src/product_value_system/`, cutting `max_cc` from `34` to `25`, and shrinking `complex(>15)` functions from `114` to `81` (`-28.9%` in Wave 23, `-42.6%` since v5.9.0) with 1,225+ targeted unit/integration tests passing.
2. **PostgreSQL 16 + pgvector Live 30-Table RLS Parity (`001 → 016`)**:
   - Extended `tests/integration/test_postgres_rls_live.py` (`NOBYPASSRLS` non-superuser role) and `.github/workflows/ci.yml` (`alembic current | grep -q "9a0123456789"`) to verify kernel-level multi-tenant isolation across all **30 RLS tables** including Wave 17–19 (`skill_tiles`, `skill_eval_runs`, `fabric_missions`, `shadow_parity_runs`, `fabric_retrospective_proposals`, `sre_incident_runs`).
3. **Day-2 Operations Verification Kit & Grafana AI Fabric v6.4 Dashboard**:
   - Shipped `deploy/monitoring/grafana-ai-fabric-v6-dashboard.json` (12 panels across Nested Loops, Shadow Parity, Rule Compiler Lift, Autonomous SRE MTTR, Multi-Harness FinOps, ChatOps HITL, and RLS health) and `scripts/day2-ops-verify.py` (wired into CI, including a live AES-256-GCM DR GameDay backup/restore verification drill).

---

# Release Notes: v6.3.0 (Wave 22 — Full 27-Page Global i18n, Zero-Warning Standalone Server & WCAG UX Polish)

**Date**: 2026-12-23  
**Status**: v6.3.0 Globally Localized & WCAG-Hardened AI-Native Product & IDP Portal (27/27 Pages PT-BR ↔ EN + Standalone Server + Light/Dark Contrast + Mobile Drawer)

## Highlights Since v6.2.0 (Wave 22)

1. **Full 27/27 Page Global i18n (`web/src/lib/i18n/messages.ts`, `LocaleProvider.tsx`)**:
   - Wired typed `useLocale()` translations across all **27 portal pages** and all **25 sidebar navigation links**, persisting locale in `localStorage` and syncing `<html lang>`, backed by automated Vitest parity & coverage enforcement (`web/src/__tests__/i18n.test.ts`).
2. **Zero-Warning Standalone Server Launcher (`web/scripts/start-standalone.mjs`)**:
   - Eliminated Next.js `output: standalone` warnings in `npm start` and Playwright E2E by mirroring `.next/static` and launching `.next/standalone/server.js` directly.
3. **WCAG 2.1 AA Contrast, Reduced Motion & Mobile Responsiveness (`globals.css`, `PortalShell.tsx`)**:
   - Hardened Light/Dark theme contrast, keyboard skip-to-main focus landmark, `prefers-reduced-motion`, and mobile slide-over drawer — verified across **16 Platform Chromium E2E + 2 Enterprise OIDC PKCE E2E scenarios**.

---

# Release Notes: v6.2.0 (Wave 21 — Visual Proof Evidence Bundles, Live Mission Collaboration & Bidirectional ChatOps HITL)

**Date**: 2026-12-23  
**Status**: v6.2.0 Visually Verified & Multiplayer AI Software Factory (Playwright Visual Proof Bundles + Live Mission Presence & Worker Log SSE + Slack/Teams/GitHub ChatOps HITL)

## Highlights Since v6.1.0 (Wave 21)

1. **Visual Proof / Computer-Use Evidence Bundles (`fabric/visual_proof.py`)**:
   - Capture SHA-256-anchored visual proofs (screenshot/SVG render, console/network zero-error checks, trace ref, and Draft PR Markdown evidence) directly on Mission milestones and inspect them inline in `/missions`.
2. **Real-Time Multiplayer Presence & Worker Log Streaming (`fabric/mission_collab.py`)**:
   - Track active human reviewers, cursor lines, and worker/steering events per Mission with live `GET /api/v1/missions/{id}/stream` SSE frames and tenant isolation.
3. **Bidirectional ChatOps HITL Bridge (`fabric/chatops_hitl.py`)**:
   - Dispatch Slack Block Kit, Microsoft Teams Adaptive Cards, or GitHub PR HITL prompts and resolve SRE/Retrospective approvals directly via `/pvs approve <id>` / `/pvs reject <id>` with constant-time HMAC verification and SSRF guards — verified across **15 Platform Chromium E2E + 2 Enterprise OIDC PKCE E2E scenarios**.

---

# Release Notes: v6.1.0 (Wave 20 — Live Execution Runtime & Real External Connectors)

**Date**: 2026-12-22  
**Status**: v6.1.0 Live-Governed AI Software Factory & Enterprise IDP Platform (Real Git-Worktree Subprocess Runner + HITL GitHub Draft PR / Flagger Rollback Dispatch + Live `AGENTS.md` Rule Writer + Zero-PII ASGI Shadow Replay Middleware)

## Highlights Since v6.0.0 (Wave 20)

1. **Live Ephemeral `git worktree` BYO Harness Runner (`fabric/live_connectors.py`)**:
   - Run real `shell=False` agent commands inside isolated `git worktree` sandboxes, capture real unified diffs, enforce `VerificationGuardSuite` on every modified line, and clean up worktrees unconditionally without touching the primary working tree.
2. **HITL-Gated Live SRE Dispatch (`POST /api/v1/fabric/sre/runs/{run_id}/dispatch`)**:
   - Dispatch approved CVE remediations to real GitHub `draft=True` PRs and approved SLO burn-rate rollbacks to SSRF-hardened, HMAC-SHA256 signed Flagger Canary Rollback webhooks (with deterministic dry-run/manifest receipts when outbound credentials are absent).
3. **Idempotent `LiveRuleWriter` (`AGENTS.md`, `.pvs/review-rules.yaml`, `tile.json`)**:
   - Preview or apply approved Outermost Memory Loop rule proposals and noisy-rule prunes directly inside governance-allowlisted repository files with strict path-traversal protection and unified diff previews in `/fabric`.
4. **Pure-ASGI Zero-PII `ShadowReplayMiddleware` & Live Probe (`POST /api/v1/fabric/shadow/replay-live`)**:
   - Perform non-blocking split shadow replay over real HTTP/ASGI traffic with automatic credential/email redaction, refusing to replay unisolated mutations — verified across **14 Platform Chromium E2E + 2 Enterprise OIDC PKCE E2E scenarios**.

---

# Release Notes: v6.0.0 (Wave 19 — Self-Improving Outermost Memory Loop, Autonomous CVE/SRE Agent, Multi-Harness BYO Federation & Grade E Paydown)

**Date**: 2026-12-22  
**Status**: v6.0.0 Self-Improving, Multi-Harness Agentic Software Factory & Enterprise IDP Platform (Outermost Rule Compiler + Autonomous DevSecOps/SRE + `pvs exec` BYO Agents + Global PT-BR/EN Polish)

## Highlights Since v5.9.0 (Wave 19)

1. **Outermost Memory Loop — Retrospective Engine & `AGENTS.md` Rule Compiler (`fabric/retrospective_engine.py`, Alembic `016`)**:
   - Close the self-improving factory loop by compiling recurring inline split-diff comments, blocked `VerificationGuardSuite` findings, and zero-PII Shadow Parity bug clusters into versioned `AGENTS.md`, `.pvs/review-rules.yaml`, and Context Tile proposals — empirically validated via `Baseline vs. With-Skill` Task Evals and paired with 1-click noisy-rule pruning (*zero rule rot*).
2. **Autonomous CVE Remediation & Incident/Reliability SRE Agent (`fabric/sre_agent.py`)**:
   - Correlate SBOM/CVE advisories and Prometheus/OTel SLO burn-rate alerts against `EngineeringContextGraph` blast radius to generate causal RCA, AST-guard-verified patches, `draft=True` PRs, and Flagger Canary Rollbacks strictly under human HITL sign-off.
3. **Multi-Harness BYO Agent Federation & `pvs exec` Headless CI (`fabric/harness_federation.py`)**:
   - Run **`pvs-native`**, **`claude-code`**, **`codex`**, **`cursor-cli`**, or **`antigravity`** under uniform Cedar Policy, FinOps real-USD caps, Context X-Ray SHA-256 manifests, AST Verification Guards, and portable Local Git-Worktree ↔ Cloud MicroVM `HandoffBundle`s.
4. **Global Portal `PT-BR / EN` Switcher & Top 12 Grade E Complexity Paydown**:
   - Added live `PT-BR / EN` localization toggle in `PortalShell` (`LocaleProvider`), interactive Wave 19 consoles in `/fabric` verified across **13 Platform Chromium E2E + 2 Enterprise OIDC PKCE E2E scenarios**, and refactored all **Top 12 Grade E hotspots (`CC 34–38 → <= 15`)** across the backend codebase.

---

# Release Notes: v5.9.0 (Wave 18 — Multiplayer Mission Control, Anthropic AST Verification Guards, Shadow Differential Parity Lab & Live Loops 2/5)

**Date**: 2026-12-21  
**Status**: v5.9.0 Verified Autonomous Software Factory & Migration Control Plane (Git-Worktree Missions + AST Anti-Shortcut Guards + Zero-PII Shadow Parity Cutover Gate + Live Loops 2/5)

## Highlights Since v5.8.0 (Wave 18)

1. **Anthropic AST Semantic Assertion Integrity & Anti-Shortcut Guards (`fabric/verification_guards.py`)**:
   - Eliminate false-positive green suites by catching weakened assertions (`==` → `is not None`, `assert True`, dropped dict keys, `@pytest.mark.skip`) and production reward-hacking shortcuts (hardcoded fixture branches, checker suppressions, silent `except: pass`, oversized hardcoded tool/prompt blobs) directly inside **Loops 2, 3, and 4**.
2. **Shadow Differential Verification & Privacy-Safe Parity Lab (`fabric/shadow_verifier.py`, `/fabric`)**:
   - Run checkpoint-by-checkpoint differential verification between legacy and candidate implementations with strict side-effect isolation, Unicode escape drift detection, zero-PII SHA-256 structural diff fingerprinting, deduplicated bug clusters, synthetic Inner-Loop reproducers, `>= 99.5%` Cutover Parity Gate, and FFI/RPC **Boundary Serialization Tax** analysis in `StranglerPlanner`.
3. **Multiplayer Mission Control & Inline Split-Diff Review Studio (`/missions`, `fabric/missions.py`, Alembic `015`)**:
   - Orchestrate multi-milestone missions in isolated **Git Worktrees / MicroVMs** with clean-context sessions, live **Interactive Plan Editor**, mid-flight `pause / steer / resume / advance`, **Moving-Target Parity Drift Watcher**, and inline diff comments with **1-Click Guarded Agent Re-Prompt**.
4. **Live Loop 2 (Self-Healing CI) & Loop 5 (Merge Queue `main → verified-main`) APIs & UI (`/fabric`)**:
   - Execute real-time CI failure classification + AST invariant validation and Merge Queue traffic shaping + `verified-main` batch promotion directly via API and Portal — verified across **12 Chromium Playwright E2E scenarios** and **2 Enterprise OIDC PKCE E2E scenarios**.

---

# Release Notes: v5.8.0 (Wave 17 — Skills & Context Tiles Registry, Empirical Task Evals, MCP AutoCrawler Governance & Spec-Anchored Hybrid Sync)

**Date**: 2026-12-21  
**Status**: v5.8.0 Eval-Driven Context Control Plane & Spec-Anchored Software Factory (Portable `tile.json` Registry + Baseline vs. With-Skill Evals + MCP AutoCrawler Console + Spec Interview & PR Eval)

## Highlights Since v5.7.0 (Wave 17)

1. **Versioned Skills & Context Tiles Registry (`fabric/skill_registry.py`, `pvs skill`, Alembic `014`)**:
   - Package **Skills**, **Rules**, **Playbooks**, and **Open-Source Library Usage Specs** (FastAPI/Pydantic v2, Next.js 15 BFF, Alembic RLS) as portable `tile.json` + `SKILL.md` + SHA-256 `pvs-skills.lock` with automated linting and OWASP prompt-injection/exfiltration quarantine.
2. **Empirical `Baseline vs. With-Skill` Task Evals (`evaluation/skill_eval.py`)**:
   - Prove measurable pass-rate lift (`delta_success_pct`, `delta_tokens`, `delta_turns`) before promoting any tile to `verified` in the Registry, while tracking real activation counts across sessions.
3. **MCP AutoCrawler Governance Console (`/registry`, `/api/v1/registry/mcp-tools/*`)**:
   - Crawl OpenAPI 3.x specs directly into a fail-closed pending queue (`approved=false`) and Approve or Revoke discovered MCP tools with HMAC audit logging.
4. **Spec-Anchored Hybrid Sync, Clarifying Interview Gate & `spec-driven-eval` (`/specs`, `spec_kit/anchored_sync.py`)**:
   - Close ambiguity gaps via targeted clarifying interviews before decomposition, evaluate PRs criterion-by-criterion against Spec Acceptance Criteria, and sync DB Specs ↔ Git `docs/specs/SPEC-*.md` bidirectionally without restricting direct code editing — verified across **11 Chromium Playwright E2E scenarios**.

---

# Release Notes: v5.7.0 (Wave 16 — Zero-FDE Onboarding, Open Factory Spec `factory.yaml`, 7-Pillar Agent Readiness Grader & Context X-Ray / Cost-per-PR)

**Date**: 2026-12-21  
**Status**: v5.7.0 Open-Standard Agentic Software Factory & IDP Platform (Zero-FDE Onboarding + 7-Pillar Readiness Radar + Transparent Context X-Ray & Real-USD Cost-per-PR)

## Highlights Since v5.6.0 (Wave 16)

1. **Zero-FDE Onboarding & Open Factory Spec (`factory.yaml`, `pvs init --factory`)**:
   - Inspect any repository stack in seconds (`python`, `typescript-node`, `go`, `rust`, `docker`, `helm-k8s`, `terraform`) and scaffold `factory.yaml` (`pvs.io/v1alpha1`), `AGENTS.md`, `.pvs/validation.yaml`, and `.pvs/review-rules.yaml` with zero consulting overhead, plus 5 out-of-the-box AI Factory Playbooks.
2. **Repository Agent Readiness Grader (7 Pillars, L1–L4) & Native IDP Scorecard**:
   - Deterministically grade any repository across 7 engineering pillars via `pvs readiness` or `POST /api/v1/fabric/readiness/scan`, sync scores directly into the Software Catalog (`pvs-core-repo`), evaluate the native **`agent-readiness` IDP Maturity Scorecard**, and optionally create Delivery Board remediation cards.
3. **Context X-Ray Manifest & Transparent Real-USD Cost-per-PR (`GET /api/v1/fabric/xray`)**:
   - Inspect every `AGENTS.md` token, matched subdirectory rule, loaded skill, Context Graph symbol, and MCP tool entering an agent session alongside real-USD Cost-per-PR telemetry (`inference_usd`, `compute_sandbox_usd`, `retry_overhead_usd`, `cache_savings_usd`, zero credit multipliers).
4. **Factory Blueprint Studio & Run Inspector UI (`/fabric`, `/runs/[id]`)**:
   - Toggle live between the interactive `@xyflow/react` Factory Blueprint Canvas and `factory.yaml`, view the 7-pillar `recharts` Readiness Radar, inspect Context X-Ray & Cost-per-PR on `/fabric` and `/runs/[id]`, verified end-to-end across **10 Chromium Playwright scenarios**.

---

# Release Notes: v5.6.0 (Wave 15 — Production Execution Backends, Live Ocean Ingestion, Autonomous IDP Scheduler & Enterprise OIDC PKCE E2E)

**Date**: 2026-12-21  
**Status**: v5.6.0 Enterprise-Ready Agentic Product & IDP Platform (Real External Action Backends + Live Ocean Pull/Webhook + Autonomous Scheduler & SSE + Real RS256 OIDC PKCE E2E)

## Highlights Since v5.5.0 (Wave 15)

1. **Real External Self-Service Execution Backends & Signed Async Callbacks (`idp/executors.py`)**:
   - Execute Self-Service Actions against real external systems via SSRF-hardened HMAC-SHA256 signed **Webhooks (`webhook`)**, **GitHub Actions `workflow_dispatch` (`github_workflow`)**, and **GitOps Draft PR Scaffolder (`gitops_pr`)**, receiving async logs/outputs and Catalog updates at `POST /api/v1/idp/action-runs/{id}/callback`.
2. **Live Ocean Pull & Real-Time Signed Webhook Ingestion (`idp/ocean_ingestor.py`)**:
   - Pull real upstream inventory from GitHub, Prometheus `/api/v1/query`, or SSRF-validated HTTP JSON endpoints (`POST /api/v1/idp/integrations/{id}/sync`) or push signed live events directly into `POST /api/v1/webhooks/ocean/{integration_id}`.
3. **Autonomous Background Scheduler & Real-Time Tenant SSE Push (`idp/runtime.py`)**:
   - Periodic background sweeps clean expired ephemeral TTL environments and fire overdue Campaign SLA alerts (with optional signed webhook delivery), broadcasting live updates to browser clients over `GET /api/v1/idp/events/stream` (`SSE: live` badge + `POST /api/v1/idp/ops/sweep`).
4. **Enterprise OIDC PKCE + RS256 JWKS Verification & Full-Stack Staging (`deploy/oidc/dex-config.yaml`, `web/e2e/oidc.spec.ts`)**:
   - Added `POST /api/auth/refresh`, split-horizon `OIDC_INTERNAL_ISSUER`, Dex/Okta/Entra JWT bearer selection, group-to-squad/role parity, `docker compose --profile staging up`, and live Chromium OIDC PKCE + RS256 JWKS E2E verification (`test:e2e:oidc`) wired into GitHub Actions CI.

---

# Release Notes: v5.5.0 (Wave 14 — Port.io-Grade IDP Visual Builders, Reactive Automations & Real-Stack PostgreSQL 16 RLS + Playwright CI)

**Date**: 2026-12-20  
**Status**: v5.5.0 Interactive Agentic Product & IDP Platform (Visual Rules/Schema/Action/Automation Studios + Live PostgreSQL 16 Non-Superuser RLS & 8-Scenario Chromium E2E CI)

## Highlights Since v5.4.0 (Wave 14)

1. **Scorecard Rules Studio with Live Dry-Run Impact Preview (`/scorecards`)**:
   - Edit Bronze/Silver/Gold rules visually or in raw JSON, run non-mutating **Dry-Run Previews (`POST /api/v1/idp/scorecards/preview`)** displaying exact entity level diffs (`before → after`) before saving, and persist changes via `PATCH /api/v1/idp/scorecards/{id}`.
2. **Blueprint Schema Builder, Self-Service Form Builder & Reactive Automation Studio (`/blueprints`, `/self-service`, `/automations`)**:
   - Visually extend Blueprint schemas (with sensitive-field RBAC masking), AST-safe calculation properties, and entity relations; design Self-Service Action JSON-Schema modals with a side-by-side **Live Developer Form Preview**; and create Reactive Automations that auto-synthesize ReactFlow DAGs and fire automatically on entity mutations (e.g., auto-opening Delivery Board cards on Critical CVEs).
3. **Real-Stack CI/CD Verification (`.github/workflows/ci.yml`, `tests/integration/test_postgres_rls_live.py`)**:
   - Wired authentic PostgreSQL 16 non-superuser (`NOSUPERUSER NOBYPASSRLS`) cross-tenant RLS isolation tests across all 24 Wave 10–12 tables into `real-infra-integration`, added a dedicated `web-playwright-e2e` Chromium CI job running all **8 real-browser E2E specs**, exposed `PVS_LIVE_LLM_ENABLED` in Helm Charts, and synced `.git/hooks/pre-commit` to `HybridSecretDetector`.

---

# Release Notes: v5.4.0 (Wave 13 — Production Multi-Pod PostgreSQL RLS, Persistent Feature Flags, Live LLM via ModelGateway & Real Browser Playwright E2E)

**Date**: 2026-12-20  
**Status**: v5.4.0 Production-Hardened Multi-Pod Agentic Product & IDP Platform (Full PostgreSQL RLS Parity + Live Governed LLM + Real Chromium E2E Verification)

## Highlights Since v5.3.0 (Wave 13)

1. **Multi-Pod PostgreSQL HA + Row-Level Security Parity (`alembic 013`)**:
   - Enabled PostgreSQL RLS (`app.current_tenant`) across all **24 tenant-scoped Wave 10–12 tables** and implemented full async RLS-bound PostgreSQL stores (`PostgresProductPlatformStore`, `PostgresDeliveryStore`, `PostgresIDPStore`, `PostgresContextGraphStore`) auto-wired by `app_factory.py` on `postgresql://` DSNs.
2. **Durable Feature Flags Across Restarts (`feature_flags/sqlite_store.py`)**:
   - Eliminated volatile in-memory defaults with `SQLiteFlagRepository` (local persistent SQLite) and `DeferredPostgresFlagRepository` (lifespan-bound PostgreSQL), managed cleanly through FastAPI lifespan hooks.
3. **Live Governed LLM Reasoning via `ModelGateway` (`gateway/live_assist.py`)**:
   - Wired `LiveModelAssist` into the AG-UI Co-Pilot (`model_gateway.complete` tool chip), 4-Agent Spec Review (`live_llm_summary` + `live_llm_risks`), Discovery Interview Synthesis (`llm_summary` + `llm_opportunities`), and AI Dashboard Widget Builder (`llm_meta`) with 100% deterministic zero-crash offline fallback and preserved Slim ASGI Boot.
4. **1-Click Stack & Real Browser Playwright E2E (`make web-e2e`, `web/e2e/platform.spec.ts`)**:
   - Added `scripts/dev-platform.ps1` (zero-Docker 1-click launcher), upgraded `docker-compose.yml` to forward live LLM provider keys, and shipped a 6-test Chromium Playwright E2E suite exercising real BFF login, Spotlight `⌘P` + Entity Graph, Spec Studio -> 4-Agent Review -> Board -> Autonomous Agent Dispatch, Self-Service dynamic JSON-Schema modal -> Scorecards -> Automations TTL sweep, AI Widget Builder, Outcomes Calibration + Cedar Simulator, and AG-UI Co-Pilot SSE streaming.

---

# Release Notes: v5.3.0 (Wave 12 — Agentic IDP & Context Lake Core: Port.io-Class Operational Platform)

**Date**: 2026-12-19  
**Status**: v5.3.0 Unified AI-Native Product Value & Agentic IDP Platform (End-to-End Product Discovery + Spec/Build Factory + Context Lake Catalog, Scorecards, Campaigns, Self-Service Actions, Automations & Custom Dashboards)

## Highlights Since v5.2.0 (Wave 12)

1. **Extensible Blueprints, Computed Properties & Generic Software Catalog (`/blueprints`, `/software-catalog`, `/software-catalog/[blueprint]/[identifier]`)**:
   - Schema-driven Blueprints with `@xyflow/react` ER Data Model graph, computed **Mirror**, **Calculation**, and **Aggregation** entity properties, interactive **Field-Level RBAC Permissions Simulator**, Group By + CSV export + bottom distribution bar, and rich Entity Detail pages with interactive Topology Graph and Markdown Tech Docs.
2. **Maturity Scorecards & Time-Bound Engineering Campaigns (`/scorecards`)**:
   - Multi-tier `Basic → Bronze → Silver → Gold` rule engine, donut & treegrid compliance charts, `Rule results by team` matrix, and time-bound Engineering Campaigns with deadline countdowns and Squad Leaderboards.
3. **Self-Service Actions Hub & Event Automations (`/self-service`, `/automations`)**:
   - Categorized `create` / `day-2` / `delete` Factory Line actions rendered via dynamic JSON-Schema modal forms with Catalog Entity Pickers, ephemeral environment **TTL** expiration, HITL approval gating, linked `DurableRunRecord` launches, and Visual ReactFlow DAG Automations with live TTL cleanup sweep.
4. **My Work Inbox, Customizable Dashboards + AI Widget Builder, Ocean Mapping Studio & Global Spotlight (`/dashboards`, `/integrations`, `⌘P`)**:
   - Added Port-style **"My Work"** inbox (*"Tasks Waiting for Me"* with *"Why It Needs a Person"*, SLA/TTL alerts, *"Shipped Without Me"*), persona dashboards with natural-language **AI Widget Builder**, Ocean-style **JQ/Path Mapping Studio** with live test & Catalog sync, Global **Spotlight Search (`⌘P`)**, **Breadcrumbs**, **"View As" Persona Switcher**, and **Context Lake MCP Tools** (`catalog.search_entities`, `catalog.get_scorecards`).

---

# Release Notes: v5.2.0 (Wave 11.3 + 11.4 — Spec Studio & ADRs, Product Delivery Board, Outcomes & Causal ROI, Governance Posture)

**Date**: 2026-12-18  
**Status**: v5.2.0 Complete AI-Native Product Value Platform (End-to-End Lifecycle: Studio → Discovery → Digital Twins → Experiments → Spec Studio → Delivery Board → Outcomes & Causal ROI → Memory Learning Loop)

## Highlights Since v5.1.0 (Wave 11.3 + 11.4)

1. **Spec Studio & ADR Manager (`/specs`, `/api/v1/specs/*`, `/api/v1/adrs/*`)**:
   - Co-authored Executable Specifications with live **0–100 completeness scoring**, Designer UX prototype links & UI/accessibility state checklists, **4-Agent Independent Review** (Architecture, Security, Performance, Maintainability) with automatic ADR creation, and 1-click decomposition into Board work items.
2. **Product Delivery Board (`/board`, `/api/v1/board/*`)**:
   - Interactive 8-column lifecycle Kanban (`Discovery` → `Spec Ready` → `Queued` → `In Progress` → `CI & Review` → `Green Lane` → `Shipped` → `Measuring`) powered by `@dnd-kit/core` drag-and-drop plus accessible keyboard/drawer controls.
   - Visually distinguishes Human vs. Autonomous Agent (`@pvs-blueprint-agent`) cards, computes **Engineering Context Graph Blast Radius** and starts a governed `DurableRunRecord` on agent assignment, and synchronizes external references with **Linear**, **Jira**, and **GitHub Issues**.
3. **Outcomes, Causal ROI & Digital Twin vs. Reality (`/outcomes`, `/api/v1/outcomes`)**:
   - Measures post-launch business metrics via DiD/PSM/RDD/ITS attribution with 95% confidence intervals, Portfolio ROI Multiple, a **`recharts` BarChart** comparing Digital Twin predicted lift vs. production causal lift, and an automatic learning loop proposing calibration insights into `/memory` Memory Inbox.
4. **Enterprise Governance Posture & Live Cedar Simulator (`/governance`, `/api/v1/governance/*`)**:
   - Added live **OWASP LLM Top 10 (10/10)** control posture grid and an interactive **Cedar Policy Simulator** backed directly by `PolicyEngine.authorize()`.

---

# Release Notes: v5.1.0 (Wave 11.1 + 11.2 — AI-Native Product Value Platform: Conversational AG-UI Co-Pilot, Memory Hub, Discovery OST, Digital Twin Lab & Experiment Designer)

**Date**: 2026-12-18  
**Status**: v5.1.0 Product Value Platform (Product Trio Workbenches + Antigravity-Style Hybrid Conversational & Visual UX)

## Highlights Since v5.0.0 (Wave 11.1 + 11.2)

1. **Antigravity-Style Hybrid Workspace (Global Co-Pilot + Visual Canvases)**:
   - Added AG-UI SSE conversational backend (`src/product_value_system/copilot/`, `/api/v1/copilot/*`) and global `CopilotDrawer` (`⌘K` shortcut) in `PortalShell` with route/initiative awareness, toggleable Context Pills, live tool-call chips, Generative UI action cards, and inline Memory Inbox proposals.
   - Upgraded `PortalShell` with persona focus switching (`All` / `PM/UX` / `Eng` / `Gov`) and a persistent Active Product Initiative switcher across all pages.
2. **Product Studio (`/studio`) & Memory Hub (`/memory`)**:
   - Introduced first-class `Initiative` and OWASP ASI06 SHA-256 tamper-verified `ProductMemory` persistence (Alembic `010`, `SQLiteProductPlatformStore`), writable squad `team_memory`, human-in-the-loop Memory Inbox (`approve` / `reject`), and an interactive `@xyflow/react` Unified Knowledge & Context Graph.
3. **Discovery Studio (`/discovery`), Digital Twin Lab (`/simulations`) & Experiment Designer (`/experiments`)**:
   - Unlocked the previously dark Python product-discovery engines over REST + SSE: PII-redacted interview synthesis feeding an interactive `@xyflow/react` Opportunity Solution Tree, evidence contradiction detection, all **50 personas & 50 TinyTroupe scenarios** with `RealismEvaluator` calibration scorecards and auto-Memory Inbox proposals, and an interactive `recharts` A/B Power Analysis designer.

---

# Release Notes: v5.0.0 (Wave 9.3 / Wave 10 — AI Fabric & Nested Software Factory Loops)

**Date**: 2026-12-18  
**Status**: v5.0.0 AI Fabric Platform (Nested Factory Loops 1–5, Enterprise MCP Gateway, Engineering Context Graph & Next.js `/fabric` Cockpit)

## Highlights Since v4.35.0 (Wave 9.3 / Wave 10)

1. **Factory Config as Code & Multi-Tenant Governance (`W10-01`)**:
   - Introduced `FactoryConfigLoader` (`src/product_value_system/fabric/config_as_code.py`) supporting `AGENTS.md` (including conditional `<!-- paths: ... -->` sections), `.pvs/validation.yaml`, `.pvs/review-rules.yaml`, `.pvs/skills/*/SKILL.md`, and `.pvs/policy.cedar`.
   - Added Alembic revision `009_ai_fabric_context_and_tenancy.py` (`293a4b5c6d7e`) extending `squads` with `organization`, `budget_tier`, and `team_memory_json`, plus persistent Context Graph, Green Lane, and Review Feedback tables.
2. **Enterprise MCP Gateway & Live A2A Protocol (`W10-02`)**:
   - Built `MCPGateway` with Progressive Tool Discovery (`mcp.search_tools`, `mcp.describe_tool`), OpenAPI/callable `MCPAutoCrawler` with mandatory owner approval (`approved=False` default), recursive gateway secret redaction, built-in `context_graph.query` / `factory.resolve_config` platform tools, and `pvs mcp-serve`.
   - Wired `A2ATaskDispatcher` to live `job_queue`/`event_bus`/`workflow_engine` with `tasks/cancel`, `POST /api/v1/a2a` JSON-RPC 2.0, and outbound `A2AClient`.
3. **Engineering Context Graph (`W10-03`)**:
   - Implemented `EngineeringContextGraph` (`src/product_value_system/context_graph/`) with async non-blocking SQLite persistence, incremental Python AST + TS/Go + ADR/Spec/SLO indexing, token-budgeted `query_context()`, reverse-dependency `compute_blast_radius()`, and integration into `ContextManager.assemble_context()`.
4. **Nested Factory Loops 1–5 (`W10-04`, `W10-05`, `W10-06`)**:
   - **Loop 1 (Inner Loop & Build Blueprint)**: `pvs validate --fix` (`InnerLoopValidator`, `<= 3` auto-fix attempts) and deterministic-first 5-stage `AutonomousBuildBlueprint` + `GitHubAppClient` existing-blob SHA preservation.
   - **Loop 2 (Self-Healing CI)**: `CIFailureClassifier`, `SelfHealingInvariants` (blocking test deletion/weakening & human-commit overwrites, max 2 attempts, green-only push), `SelfHealingCIController`, and HMAC-verified `POST /api/v1/webhooks/github/ci-autofix`.
   - **Loop 3 (Lightweight Read-Only AI Review Harness)**: Strictly 5-tool `ReadOnlyCodeToolBox` (zero shell/writes/checkout), 3-stage review (`general` → `global_skills` → `team_skills`), changed-lines-only diff filtering, no fake confidence scores, and developer `up`/`down` feedback pruning.
   - **Loop 4 (Risk-Gated Green Lane) & Loop 5 (Merge Queue Traffic Rules)**: Commit-SHA-bound `GreenLaneEngine` and peak-hour traffic-shaping `MergeQueueTrafficController` (`main` → `verified-main`).
5. **Control Plane `/api/v1/fabric` & Next.js `/fabric` Cockpit**:
   - Mounted `/api/v1/fabric/*` in `create_production_app()`, shipped `web/src/app/fabric/page.tsx` via the Zero-Token `HttpOnly` OIDC BFF, dogfooded `.pvs/` configs at repo root, added Sphinx `docs/api/fabric.rst`, regenerated `web/openapi.json`, and refreshed `config/quality_baseline.json`.

---

# Release Notes: v4.35.0 (Wave 9.2 — Architectural Consolidation: ModelGateway, Unified Harness/Workflows, Web BFF Feature Flags & Zero Grade-F Complexity)

**Date**: 2026-12-18  
**Status**: v4.35.0 Consolidated Platform (Post-Wave 9.1 Stabilization & Wave 9.2 Architectural Consolidation)

## Highlights Since v4.34.0 (Wave 9.2)

1. **Unified `ModelGateway` & `OrchestratedStageRunner` Convergence**:
   - Introduced `ModelGateway` (`src/product_value_system/gateway/model_gateway.py`) with `BudgetTier` (`$` / `$$` / `$$$`) fusing intelligent routing, multi-tier caching, hybrid secret redaction, OWASP controls, distributed FinOps accounting, and runaway-spend circuit breaking behind one `ModelAdapter`-compatible gateway.
   - Fixed `OrchestratedStageRunner` to honor routed models and canonical `SandboxProvider.create/execute/destroy` lifecycles, shared provider detection in `adapters/provider_resolution.py`, and added deprecation shims to legacy duplicate facades.
2. **Unified Harness, Layered Workflows & Non-Blocking Async SQLite**:
   - Wired mandatory Cedar `PolicyEngine` tool authorization and `EnhancedAgentLoop.from_harness()` into the unified harness, converged `ConditionalStateMachine → WorkflowEngine → SagaCoordinator`, fixed `ValueStreamOrchestrator.resume_run()` + `pvs run --provider auto`, and offloaded synchronous `sqlite3` calls inside `async def` across all 7 platform stores to `asyncio.to_thread` with `threading.RLock()`.
3. **Mounted `/api/v1/flags` + Next.js `web/` Feature Flags Console & Unified Catalogs**:
   - Mounted `/api/v1/flags` directly into `create_production_app()` under `ControlPlaneAuthenticator` (`flags:read`/`flags:write`) and HMAC `AuditLogger`, migrated the admin console to `web/src/app/flags/page.tsx` via Zero-Token `HttpOnly` OIDC BFF (retiring legacy `web_ui/feature_flags/`), unified `devx` and `diagnostics` onto canonical `PVS-*` error codes, and bridged `learning/` ↔ `outcomes/` via `UnifiedOutcomeHub`.
4. **Zero Grade-F Hotspots (`CC <= 40` Repo-Wide) & Stricter Quality/Mutation Gates**:
   - Refactored all 6 Grade-F (`CC > 40`) complexity hotspots and all companion `CC > 15` functions across modified modules to `CC <= 15` while maintaining `25/25 (100%)` Cedar/Python policy sync.
   - Updated `TrendTracker.compare()` to block Maintainability Index drops and technical debt increases, expanded `.github/workflows/quality_metrics.yml` mutation testing to `metrics/`, `policy/`, and `security/`, refreshed `config/quality_baseline.json`, reconciled Sphinx docs, and regenerated `web/openapi.json`.

---

# Release Notes: v4.34.0 (Wave 9.1 — P0 Production Stabilization, Slim ASGI Boot, OpenAPI/Version Parity, Metric Alignment, EKS/gVisor & Alembic Hardening)

**Date**: 2026-12-18  
**Status**: v4.34.0 Production-Stabilized Platform (Post-Wave 8 Polish & Wave 9.1 P0 Remediation)

## Highlights Since v4.27.1 (Wave 8 + Wave 9.1)

1. **Wave 9.1 P0 Emergency Stabilization (`v4.34.0`)**:
   - **Slim ASGI & Production Docker Boot (P0-1)**: Converted heavy subpackage `__init__.py` modules (`security`, `harness`, `policy`, `metrics`, `adapters`, `caching`, `agents`, `evaluation`, `brownfield`, `experiment`) to PEP 562 lazy loading, guarded optional `msgpack` and `cryptography` imports, and made `api.app_factory.app` lazily instantiated on first access so slim ASGI/Docker boots with zero optional ML/dev packages installed.
   - **Security Test, Version Parity & OpenAPI Gate (P0-2 / P0-3)**: Fixed `tests/security/test_secret_detection.py` redaction label parity with `HybridSecretDetector`, synchronized canonical version `4.34.0` across `pyproject.toml`, `__version__.py`, `Chart.yaml`, `web/package.json`, `CITATION.cff`, and `docs/SECURITY.md`, and regenerated `web/openapi.json` (`--check` exit `0`).
   - **Observability, EKS/gVisor & CI/Alembic Hardening (P0-4 / P0-5 / P0-6)**: Added real Prometheus HTTP latency histogram (`pvs_request_duration_seconds`), aligned Flagger canary & Prometheus/Grafana queries and OTel collector namespace, resolved Terraform EKS ↔ Helm gVisor scheduling/port/UID/NetworkPolicy mismatches, guarded `deploy-hardened.yml`, enforced `pip-audit` and Snyk/Slack CI conditions, scanned `docker/agent-sandbox/Dockerfile` in Trivy, and added Alembic revisions `006`–`008` for feature flags, sagas, and outcomes.
2. **Wave 8 Polish & Maturity (`v4.28.0` – `v4.33.0`)**:
   - Comprehensive Sphinx API portal + 52 executable examples (`W8-01`), `pvs-diagnose` CLI with 54 health checks + 20 SRE runbooks (`W8-02`), Radon/SQALE complexity & mutation gates + top-5 hotspot refactoring (`W8-03`), `pvs-repl` interactive DevX suite + onboarding (`W8-04`), OSS maturity package + CFF 1.2.0 citation (`W8-05`), and `ConditionalStateMachine` + `SafeConditionEvaluator` AST + YAML `WorkflowDSL` (`W8-06`).

---

# Release Notes: v4.1.0 (Deep Repository Audit — Security Hardening, Web Portal `/catalog` & UX Elevation, Helm EKS Fixes & Full DX Polish)

**Date**: 2026-11-30  
**Status**: v4.1.0 Production-Hardened Internal Engineering Platform (Full Backend + BFF + Helm EKS + Docs Audit Remediation)

## Highlights Since v4.0.0

1. **Critical Backend & Alembic Security Fixes**:
   - Unified OIDC JWT & anonymous-dev auth across `/api/v1/audit/*` and `/api/v1/compliance/gdpr/*`, preserved role permissions with corporate OIDC `scope`/`scp` claims, added PostgreSQL RLS `CREATE POLICY` definitions to Alembic revisions `004` & `005`, enforced strict cross-tenant isolation & Tier-1 governance floor, and prevented FinOps overrides from bypassing pending HITL gates.
2. **Portal Web (`web/`) Security, Features & UX Elevation**:
   - Added BFF Same-Origin CSRF validation, runtime CSP middleware (`PVS_WEB_FRAME_ANCESTORS`), HTTP/2-safe SSE proxy, **Squads & Repositories Catalog (`/catalog`)**, Dashboard search/status filters & onboarding, rich Artifact/Diff/Vote Inspector, global toasts/skeletons/health pill, Dark/Light Backstage embed mode, and BFF route Vitest coverage (`13/13` tests).
3. **Helm EKS Packaging, Docker Compose, CI & Documentation Overhaul**:
   - Eliminated Helm API/Worker/Web `Service` selector collision (`component: api`), fixed EKS `NetworkPolicy` & `ConfigMap`/`Secret` Bedrock/OIDC/Web BFF parity, added one-command `docker-compose.yml` + 15+ `Makefile` targets + expanded CI gates, and overhauled `README.md`, `docs/README.md`, `docs/SECURITY.md`, `CONTRIBUTING.md`, and Helm `README.md`.

---

# Release Notes: v4.0.0 (Internal Engineering Platform GA — Monorepo Web Portal, OIDC/PKCE BFF, Live SSE Cockpit & AWS EKS Production Profile)

**Date**: 2026-11-30  
**Status**: v4.0.0 Internal Engineering Platform GA (Full 5-Sprint AI-Native IDP: Squads & RLS + Distributed FinOps + Temporal.io Workers + Closed-Loop GitHub/Jira/Slack + Next.js Web Portal & EKS Profile)

## Highlights Since v3.4.0

1. **Monorepo Internal Engineering Portal (`web/`)**:
   - Built Next.js 15 App Router + TypeScript strict + Tailwind CSS v4 engineering cockpit with 5 core views (Squad Dashboard, Run Launcher, Live SSE Run Timeline, Tier-1 Dual-Approval HITL Inbox, FinOps & Admin Override Manager, and HMAC Audit & Aggregate DevX Governance Explorer).
   - Implemented **OIDC/PKCE BFF** (`HttpOnly` HMAC-signed cookies, zero browser token exposure), pass-through **SSE proxy** (`/api/proxy/[...path]`), Backstage embed readiness (`?embed=true` + CSP `frame-ancestors`), deterministic OpenAPI export (`scripts/export-openapi.py`), and Vitest component/session tests.
2. **Hardened Container, Helm Chart `4.0.0`, EKS Production Profile & CI Gate**:
   - Added non-root `UID 10001` `web/Dockerfile`, `templates/web-deployment.yaml`, Ingress API/Web split routing, full AWS EKS production overlay (`values-eks-production.yaml` with IRSA, Temporal workers, gVisor sandbox pool, and ESO secrets), and `web-frontend` CI job in `.github/workflows/ci.yml`.

---

# Release Notes: v3.4.0 (Internal Engineering Platform Sprint 4 — Closed-Loop GitHub App Draft PRs, Jira Webhook Sync & Slack Tier-1 Quorum)

**Date**: 2026-11-30  
**Status**: v3.4.0 Internal Platform (Closed-Loop Jira → Temporal/HITL → Sandbox → GitHub Draft PR → Jira Comment + Automated PR Triage Comments)

## Highlights Since v3.3.0

1. **Least-Privilege GitHub App Client (`integrations/github_app.py`)**:
   - Mints RS256 App JWTs and 1h Installation Access Tokens without merge privilege, commits validated diffs to `pvs/<issue>-<run>`, opens **Draft PRs (`draft=True`)**, posts automated Pre-Human PR Triage comments, and publishes Check Runs.
2. **Closed-Loop Jira Webhook & Slack Tier-1 Quorum**:
   - Added signed `POST /api/v1/webhooks/jira` triggering runs on `pvs-ready` issues with squad/repo policy + FinOps 100% enforcement, `JiraWorkTracker.add_comment()`/`transition_issue()`, Tier-1 quorum progress in `SlackHITLHandler` + `build_approval_block_kit()`, and `build_finops_alert_block_kit()` for 80%/100% alerts.

---

# Release Notes: v3.3.0 (Internal Engineering Platform Sprint 3 — Temporal.io Durable Workflow Engine, Dedicated `pvs worker` CLI & Helm Sandbox Isolation)

**Date**: 2026-11-30  
**Status**: v3.3.0 Internal Platform (Temporal.io Durable Engine, Per-Iteration Build Checkpointing, Decoupled K8s Worker Deployment & IMDS-Blocking Sandbox NetworkPolicy)

## Highlights Since v3.2.0

1. **Temporal.io Durable Workflow Engine (`PVS_WORKFLOW_ENGINE=temporal|local`)**:
   - Added pluggable `WorkflowEngine` protocol (`TemporalWorkflowEngine` + `LocalWorkflowEngine`), deterministic `ValueStreamWorkflow`, idempotent `ValueStreamActivities` with per-iteration ReAct build checkpoints, and Temporal Signals (`submit_approval`, `reject_run`, `cancel_run`, `grant_budget_override`).
2. **Dedicated `pvs worker` CLI & Helm Chart `3.3.0` Decoupled Topology**:
   - Added `pvs worker` CLI command, `templates/worker-deployment.yaml`, and `templates/sandbox-rbac-and-netpol.yaml` isolating ephemeral gVisor/Kata sandboxes in `pvs-sandboxes` with explicit AWS IMDS (`169.254.169.254/32`) egress blocking.

---

# Release Notes: v3.2.0 (Internal Engineering Platform Sprint 2 — Distributed FinOps 80%/100% Caps + Admin Override & Unified OrchestratedStageRunner)

**Date**: 2026-11-30  
**Status**: v3.2.0 Internal Platform (Distributed FinOps Enforcement, HMAC-Audited Admin Overrides & Unified Router/Cache/Context/Parallel-Review Pipeline)

## Highlights Since v3.1.0

1. **Distributed Squad FinOps (`80%` Soft Alert / `100%` Hard Cap + Admin Override)**:
   - Added `DistributedFinOpsBudget` backed by PostgreSQL (with RLS) / SQLite `budget_ledger` + Redis multi-pod counters, deduplicated 80% soft alerts, 100% hard caps (`HTTP 402` on new runs), and temporary HMAC-audited overrides via `POST /api/v1/finops/squads/{squad_id}/overrides`.
2. **Unified Governed Engine (`OrchestratedStageRunner`)**:
   - Added `PVS_WORKER_EXECUTOR=orchestrated` connecting the Control Plane worker directly to `ModelRouter`, `PromptRegistry`, tenant/version-scoped `PromptCache`, SHA-256 `ContextManager` (OWASP ASI06), concurrent 4-perspective review, and optional sandbox execution with `sandbox_seconds` attribution.

---

# Release Notes: v3.1.0 (Internal Engineering Platform Sprint 1 — Squads, Real PostgreSQL RLS, Tier-1 Quorum HITL, OIDC Groups & AWS Bedrock)

**Date**: 2026-11-30  
**Status**: v3.1.0 Internal Platform Foundation (Squad/Repo Governance, Real PG RLS, Tier-1 Dual-Approval Quorum & Private AWS Bedrock)

## Highlights Since v3.0.1

1. **Squad & Repository Catalog + Tier-1 Dual-Approval Quorum**:
   - Added cross-dialect migrations (`005` SQLite/Alembic, `006` PostgreSQL with RLS), `PlatformCatalogStore`, and `/api/v1/squads` + `/api/v1/repositories` endpoints.
   - Tier-1 repositories enforce dual approval by distinct roles (Tech Lead `approver` + `appsec`), block self-approval (`403`) and duplicate votes (`409`), and stream `hitl.approval_progress` over SSE until quorum is met.
2. **Real PostgreSQL Row Level Security (RLS) Enforcement**:
   - Wired `PostgresDatabase.tenant_transaction(tenant_id)` (`SELECT set_config('app.current_tenant', $1, true)`) across `PostgresDurableRunStore`, `PostgresRunJobQueue`, and `PostgresPlatformCatalogStore`.
3. **Corporate OIDC Group Mapping (Entra ID / Okta)**:
   - Added `appsec` and `platform_admin` RBAC roles and `OIDCGroupMappingConfig` mapping corporate OIDC `groups` claims directly to `squad_id` and role permissions.
4. **AWS Bedrock Private Cloud Adapter**:
   - Added lazy-imported `BedrockModelAdapter` (`boto3` Converse API, AWS IRSA, VPC PrivateLink `endpoint_url`, native Prompt Caching, and Tool Use) registered under `create_adapter("bedrock")`.

---

# Release Notes: v3.0.1 (Production-Readiness Hardening: PyJWT Extra, Persistent Audit Store, Multi-Pod SSE & Live Worker Executor)

**Date**: 2026-11-27  
**Status**: v3.0.1 Production-Hardened Platform (Zero-Warning Suite, Multi-Pod SSE, Persistent Append-Only Audit Trail & Turnkey Live Worker Mode)

## Highlights Since v3.0.0

1. **Packaging, Container & Helm Parity**:
   - Added `PyJWT[crypto]>=2.8` to `[monitoring]` in `pyproject.toml`, copied `prompts/` into the `Dockerfile` production `runtime` stage for `governance-cronjob.yaml`, and exposed `E2B_API_KEY` and `PVS_WORKER_EXECUTOR` in Helm Chart `3.0.1`.
2. **Persistent Append-Only Audit Trail in Control Plane**:
   - Wired `DeferredSQLiteAuditStore` (SQLite WAL + immutable `BEFORE UPDATE`/`BEFORE DELETE` triggers) and `DeferredPostgresAuditStore` into `create_production_app()` so HMAC-signed compliance logs survive pod restarts.
3. **Multi-Replica Kubernetes SSE Streaming**:
   - Upgraded `RunEventBus` with Redis Pub/Sub cross-pod fan-out and durable DB tail polling fallback so horizontally scaled API pods stream live worker events without loss.
4. **Turnkey Live Worker Mode (`PVS_WORKER_EXECUTOR=live`)**:
   - Added `LiveAgentStageExecutor` executing each Value Stream stage through the governed `Harness` (`Budget`, OWASP guardrails, `ModelAdapter`) while preserving zero-NumPy/zero-SciPy ASGI startup.

---

# Release Notes: v3.0.0 (Async Durable Control Plane, SSE Streaming, Dynamic JWKS, Kernel Sandboxes & Executable PROD-015)

**Date**: 2026-11-27  
**Status**: v3.0.0 Enterprise-Ready Platform (Zero-Warning Suite, Kernel-Isolated Sandboxes, Automated Helm Ops & Executable SRE Drills)

## Highlights Since v2.5.1

1. **Durable Async Worker & Real-Time SSE Streaming**:
   - Background `DurableRunWorker` backed by `SQLiteRunJobQueue` / `PostgresRunJobQueue` (`FOR UPDATE SKIP LOCKED`, lease expiry reclaim, retries, dead-letter queue) executes runs asynchronously, pauses at `decision_gate`, and resumes automatically upon Control Plane API or Slack HITL approval.
   - Standard W3C Server-Sent Events streams (`GET /api/v1/runs/{run_id}/events` and `GET /api/v1/a2a/tasks/{task_id}/events`) with `Last-Event-ID` delta replay and strict multi-tenant isolation.
2. **OAuth 2.1 / OIDC Dynamic JWKS Key Rotation**:
   - `JWKSKeyResolver` supports RSA/EC (`RS256`/`ES256`) verification with TTL caching, automatic cache-miss key rotation on rotated `kid`, strict algorithm allowlisting, `scp`/`scope` permission mapping, and RFC 9728 `jwks_uri` advertisement.
3. **Kernel-Level Multi-Tenant Sandbox Isolation**:
   - Added `OCIHardenedRuntimeProvider` (gVisor `runsc` & Kata MicroVM `kata-runtime` with fail-closed runtime validation and Zip-Slip protection), `E2BMicroVMSandboxProvider` (Firecracker MicroVMs), `create_sandbox_provider()`, and Kubernetes `runtimeClassName` support.
4. **Operational Helm Chart `3.0.0` & Executable `PROD-015` SRE Cycle**:
   - Added pre-upgrade `alembic upgrade head` Helm hook (`alembic-migration-job.yaml`) and quarterly EU AI Act / NIST AI RMF `governance-cronjob.yaml` under Restricted PSS UID 10001.
   - Added executable `PROD-015` engine (`GameDayScenarioRunner`, `DRDrillVerifier`, `DORAAIBaselineCollector`) exposed via `pvs ops gameday`, `pvs ops dr-drill`, and `pvs ops dora-baseline`.

---

# Release Notes: v2.5.1 (Enterprise Control Plane, Open Protocols, OWASP ASI01–ASI10 & Post-Audit Hardening)

**Date**: 2026-11-27  
**Status**: v2.5.1 Enterprise-Ready Reference Implementation (Zero-Warning Suite, 1,170+ Passing Tests, 94% Durable RunStore Coverage)

## Highlights Since v1.0.0

1. **Production Multi-Tenant ASGI Control Plane & Durable HITL (`Wave 0` + `v2.5.1`)**:
   - Runnable ASGI composition root via `pvs serve` and 3-stage non-root `Dockerfile` (`builder-prod` / `runtime` / `ci-dev`), empirically verified to boot with zero `numpy` or `scipy` runtime dependencies.
   - Multi-tenant `DurableRunStore` with SQLite WAL and PostgreSQL HA + Row-Level Security (`app.current_tenant` unified across migrations `003` and `004`), atomic `FOR UPDATE SKIP LOCKED` approval resolution, and cross-dialect Alembic migrations (`alembic/`).
   - Updated Helm Chart `2.5.1` ([deploy/helm/product-value-system/Chart.yaml](deploy/helm/product-value-system/Chart.yaml)) exposing Control Plane, MCP/A2A, webhook, JWT, and rate-limit configuration with hardened defaults (`allowAnonymousDev: "false"`).
2. **Open Interoperability Protocols & Iterative ReAct Build (`Wave 1` + `v2.5.1`)**:
   - Cedar-governed MCP JSON-RPC 2.0 server & client (`POST /api/v1/mcp` + stdio) hardened with `jsonschema` parameter validation (`-32602`), role-based `X-Agent-Name` RBAC allowlists (`403`), and RFC 9728 OAuth 2.1 Protected Resource Metadata (`GET /.well-known/oauth-protected-resource`).
   - A2A Agent Cards (`GET /.well-known/agent.json`, `/api/v1/a2a/agents`) and tenant-isolated A2A task dispatch linked to durable HITL approvals.
   - Native Structured Outputs (`Harness.invoke_structured()`) & Prompt Caching across Anthropic, OpenAI, Gemini, and Mock adapters, plus iterative ReAct `BuildAgent` with unified diffs, safe `base64` sandbox file writes, and strict `req_id` filename sanitization.
3. **Semantic Intelligence, Bandit FinOps Routing & Eval Flywheel (`Wave 2`)**:
   - `pgvector` HNSW semantic cache & memory migration (`004`), tenant/version/temporal-scoped `PromptCache` (with strictly monotonic SQLite LRU timestamps), domain-agnostic theme clustering, Thompson Sampling `BanditRouter`, 4-layer SHA-256 tamper-evident `ContextManager` (OWASP ASI06), versioned `PromptRegistry`, calibrated `LLM-as-a-Judge`, and `PromptOptimizer`.
4. **Enterprise PDLC/SDLC Integrations & DORA AI Telemetry (`Wave 3` + `v2.5.1`)**:
   - HMAC-signed GitHub Pre-Human PR Triage & Slack Block Kit HITL approval webhooks (protected by a `1 MiB` HTTP `413` body-size DoS ceiling), PostHog/Amplitude (safe `json.dumps` escaping)/BigQuery analytics connectors, Jira/Linear/GitHub Issues bidirectional sync, DORA AI 7-Capabilities rework/churn metrics, and 10-panel Grafana dashboard.
5. **OWASP Agentic Top 10 (ASI01–ASI10), EU AI Act / NIST AI RMF Governance & Real-Infra CI (`Wave 4` + `v2.5.1`)**:
   - Live `ToolOutputSanitizer` enforced on the hot path of `ToolRegistry.execute()` and `Harness.invoke_model(role="tool")` (blocking zero-width unicode smuggling, hidden `<system>`/`<!-- AI_INSTRUCTION:` tool poisoning, and indirect injection while redacting secrets).
   - Automated OWASP ASI01–ASI10 red-teaming gate (`AgenticRedTeamRunner`), EU AI Act (Annex IV / Article 14) + NIST AI RMF audit pack export (`pvs governance export`), OpenAPI 3.x contract + negative fuzz suite, and CI jobs for `pgvector/pgvector:pg16` + `redis:7` + `alembic` and `mutmut` mutation testing.

---

# Release Notes: v1.0.0 (Multi-Provider, Polyglot Drift, Cloud-Native & Hardened Control Plane)

**Date**: 2026-11-22  
**Status**: v1.0 Reference Implementation (Production-Hardened Architecture, Zero-Warning Local & CI Suite)

## Highlights Since v0.1.0

1. **Multi-Provider LLM & Batch Evaluation Stack**:
   - Native `GeminiModelAdapter`, `AzureOpenAIModelAdapter`, and `OllamaModelAdapter` alongside `OpenAI`, `Anthropic`, and `Mock`, wired through `create_adapter()` and CLI `--provider` / `--model` flags (`pvs run`, `pvs eval`, `pvs review`).
   - 50% discounted `GeminiBatchAdapter` and `AzureOpenAIBatchAdapter` integrated into `BatchEvalRunner`, plus turnkey 5-provider FinOps routing catalog (`config/routing_multiprovider.yaml`).
2. **Polyglot AST Drift Detection**:
   - Deterministic structural TypeScript/JavaScript (`TypeScriptScanner`) and Go (`GoScanner`) AST drift scanning integrated end-to-end into `CodeScanner`, `SpecScanner`, and `scan_drift()`.
3. **Production-Hardened Governance, Persistence & Cloud-Native Deployment**:
   - Optional in-process Rust `cedarpy` PyO3 authorization backend (`cedarpy_rust` → `cedar_cli` → `python_fallback`) with 100% (`25/25`) verified parity and fail-closed numeric context guards.
   - Async PostgreSQL persistence backend (`PostgresDatabase`, `PostgresValueStreamRepository`, `create_database()`, `migrations/postgres/001_initial_schema.sql`) alongside WAL-mode SQLite.
   - Kubernetes Helm v3 chart (`deploy/helm/product-value-system/`, chart `1.1.0`) enforcing Restricted PSS, `NetworkPolicy`, HPA, PDB, `ServiceMonitor`, optional hardened companion OpenTelemetry Collector, and Grafana sidecar dashboard ConfigMap.
   - Deterministic supply-chain lockfile (`requirements.lock`, `scripts/generate-lockfile.py --check`) and expanded CI (`helm lint --strict`, `kubeconform`, `pip-audit`, `detect_secrets src/ config/ deploy/`).
4. **Complete Evolution Stack (`EVO-001`–`EVO-033`) & Continuous Architectural Hardening**:
   - **Contracts & Resilience**: 100% (`13/13`) strict Pydantic v2 validation for `config/*.yaml`, OWASP `*_FILE` secret expansion, AWS Builders' Library `CircuitBreaker` + `RetryTokenBucket` + full-jitter retries.
   - **FinOps & Performance**: Tiered exact + semantic `PromptCache`, 6-feature `ModelRouter`, `ParallelExecutor` DAG orchestration, `mtime_ns`-cached Cedar policy init, and reproducible benchmark harness (`docs/BENCHMARKS.md`).
   - **Security & DevX**: Default-deny `iptables` sandbox egress allowlists, Hybrid ML secret detection, constant-time `hmac.compare_digest` auth, OWASP HTTP security headers, handler-attached secret-redacting JSON logs, Git forensics & Clauset-Newman-Moore Strangler Fig modernization, non-punitive SPACE/DORA DevX telemetry, and `pvs doctor`/`route`/`brownfield`/`devx` CLI commands.

---

# Release Notes: v0.1.0

**Release Date**: 2026-11-18  
**Status**: Initial Release (Reference Implementation)

---

## Overview

The **AI-native Product Value System v0.1.0** is a reference implementation demonstrating AI-native product development from problem → outcome → discovery → specification → build → review → release → learn.

**This is a reference implementation for educational and research purposes.** It is NOT production-ready software.

---

## What's Included

### Core System

- **Value Stream Orchestrator**: Coordinates agents through the complete product development lifecycle
- **Agent System**: Modular agents (Discovery, Specification, Build, Architecture Review, Security Review)
- **Harness System**: Context, tools, memory, budget enforcement, checkpoints, and guardrails for agents
- **Policy Engine**: Cedar-based declarative authorization for agent actions
- **Sandbox Runtime**: Docker-based isolated execution
- **Evaluation Framework**: Deterministic + AI-based judges for quality gates
- **Observability**: OpenTelemetry GenAI instrumentation with cost tracking and secret redaction
- **Persistence & CLI**: SQLite persistence (`pvs.db`) and `pvs` command-line interface

### Agents

1. **Discovery Agent**: Analyzes problems and generates measurable outcome hypotheses
2. **Specification Agent**: Produces detailed specifications with functional/non-functional requirements and acceptance criteria
3. **Architecture Review Agent**: Reviews specifications for architectural soundness and scalability
4. **Security Review Agent**: Reviews specifications for security risks and compliance controls
5. **Build Agent**: Implements specifications and executes unit tests in an isolated sandbox

### Security

- Cedar policy engine for least-privilege authorization
- Docker sandbox with non-root user (`UID 1000`), dropped Linux capabilities, and resource limits
- Input validation, path traversal prevention, command sanitization, and output sanitization
- Secret detection (pre-commit Git hook, CI workflow, and OpenTelemetry span sanitization)
- Comprehensive threat model documentation covering OWASP LLM Top 10 ([docs/THREAT_MODEL.md](docs/THREAT_MODEL.md))

### Documentation

- Architecture documentation with 8 Mermaid C4/Sequence/Trust/Data-flow diagrams ([docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/architecture/DIAGRAMS.md](docs/architecture/DIAGRAMS.md))
- API, Configuration, Schema, and CLI Reference ([docs/reference/README.md](docs/reference/README.md))
- Task-oriented How-To Guides and Troubleshooting ([docs/howto/README.md](docs/howto/README.md))
- Threat model and secret management documentation ([docs/THREAT_MODEL.md](docs/THREAT_MODEL.md), [docs/SECRET_MANAGEMENT.md](docs/SECRET_MANAGEMENT.md))
- Complete greenfield and brownfield examples ([examples/](examples/))

---

## Requirements

- **Python**: 3.12 or higher
- **Docker**: Docker Desktop or Docker Engine
- **Git**: For artifact versioning and pre-commit secret scanning
- **Model API**: OpenAI API key (or `--mock` for local deterministic runs)

---

## Installation

```bash
# Clone repository
git clone https://github.com/vfcarida/AI-Native-Product-Value-System.git
cd AI-Native-Product-Value-System

# Install dependencies
pip install -e ".[dev]"

# Install Git hooks (secret scanning)
./scripts/install-git-hooks.sh

# Set API key (optional when using --mock)
export OPENAI_API_KEY="sk-..."

# Run example
make demo
```

---

## Quick Start

```bash
# Run greenfield example (payment flow)
pvs run examples/greenfield/problem_payment_flow.yaml

# Run brownfield example (legacy API documentation)
pvs run examples/brownfield/problem_document_legacy.yaml

# View previous runs
pvs list

# Show run details
pvs show <run-id>
```

---

## Known Limitations

### MVP Scope

- **Single-machine deployment**: No distributed orchestration
- **SQLite persistence**: Single-node SQLite database (`pvs.db`)
- **Local execution only**: No cloud deployment
- **Synthetic data only**: Designed for synthetic/non-PII workloads

### Not Production-Ready

- No formal external security audit (reference implementation only)
- No SLA or support guarantees
- No high-availability or disaster recovery

### Security Considerations

- Docker container isolation (not microVMs such as Firecracker/gVisor)
- Regex-based secret detection (not ML/entropy-hybrid)
- No global distributed rate limiting

See [THREAT_MODEL.md](docs/THREAT_MODEL.md) for detailed security analysis.

---

## Performance Baseline

**Greenfield Example** (`examples/greenfield/problem_payment_flow.yaml`):

- **Mock Mode**: `$0.00`, `<1.5s` end-to-end
- **Live GPT-4 Estimate**: `~$2.45`, `~15m 32s` across Discovery → Specification → Review → Build

**Test Suite** (`pytest tests/ --cov=product_value_system`):

- **Total Tests**: 149 collected (`142 passed, 7 skipped` when Docker daemon / live OpenAI key are absent)
  - Unit tests (`tests/unit/`): 79 passed, 1 skipped
  - Integration tests (`tests/integration/`): 30 passed, 6 skipped
  - Evaluation tests (`tests/eval/`): 7 passed
  - Security tests (`tests/security/`): 26 passed
- **Test Coverage**: `79%` across `src/product_value_system`
- **Total Duration**: `1m 10s`

---

## Breaking Changes

**N/A** (initial release)

---

## Deprecations

**N/A** (initial release)

---

## Contributors

- AI-Native Product Value System Team

---

## License

Apache License 2.0

---

## Next Steps

### For Users

- Review [documentation](docs/)
- Try [examples](examples/)

### For Contributors

- Read [CONTRIBUTING.md](CONTRIBUTING.md)
- Review [architecture docs](docs/ARCHITECTURE.md)

---

## Roadmap (Future Versions)

**v0.2.0** (Q1 2027):

- Multi-agent collaboration
- MCP (Model Context Protocol) support
- Trajectory evaluations
- Enhanced knowledge integration

**v0.3.0** (Q2 2027):

- Cloud deployment (Kubernetes)
- PostgreSQL support
- Model gateway with routing
- Advanced observability dashboards

**v1.0.0** (Q3 2027):

- Stable contracts
- Conformance test suite
- Production hardening
- External security audit

---

**Thank you for using the AI-native Product Value System!**
