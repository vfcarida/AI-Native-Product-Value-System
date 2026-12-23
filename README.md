# AI-Native Product Value System

<div align="center">

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Next.js 15 + TypeScript](https://img.shields.io/badge/portal-Next.js%2015%20%2B%20TS%20Strict-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)](web/package.json)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache--2.0-2F855A?style=for-the-badge)](LICENSE)
[![Status: v6.4.0 Agentic Product & IDP Platform](https://img.shields.io/badge/status-v6.4.0%20Agentic%20Product%20%26%20IDP%20Platform-2F855A?style=for-the-badge)](#roadmap)
[![Cedar Policy Sync](https://img.shields.io/badge/Cedar%20Policy%20Sync-100%25%20(25%2F25)-6B46C1?style=for-the-badge)](docs/POLICY_SYNC.md)
[![Security Scanning](https://img.shields.io/badge/Security%20Scan-OWASP%20LLM%2010%2F10%20%2B%20gVisor%20%2B%20SBOM-2B6CB0?style=for-the-badge)](docs/security/owasp-llm-top-10-complete.md)
[![Test Suite](https://img.shields.io/badge/tests-5%2C200%2B%20Python%20%2B%20Playwright%20E2E-009688?style=for-the-badge)](tests/README.md)
[![Code Complexity](https://img.shields.io/badge/complexity-Radon%20Grade%20A%20(Avg%20%3C5)-2F855A?style=for-the-badge)](docs/metrics/index.md)
[![Mutation Testing](https://img.shields.io/badge/mutation-mutmut%20%3E%3D75%25%20Gate-2B6CB0?style=for-the-badge)](docs/metrics/mutation_testing_guide.md)
[![Contributions Welcome](https://img.shields.io/badge/contributions-welcome-brightgreen?style=for-the-badge)](CONTRIBUTING.md)
[![Citation CFF](https://img.shields.io/badge/citation-CFF%201.2.0-orange?style=for-the-badge)](CITATION.cff)

**A production-hardened Internal Engineering Platform (AI-Native IDP) and deterministic control plane for governed, FinOps-controlled, AI-native software delivery — from Jira/problem intake to verified Draft Pull Requests, enterprise audit compliance, and post-launch outcome learning.**

[Quick Start](#quick-start) • [Architecture](#architecture) • [Web Portal](#internal-engineering-portal-web) • [Empirical Benchmarks](#empirical-benchmarks) • [Limitations & Non-Goals](#known-limitations--non-goals) • [CLI & SDK](#python-sdk--cli-examples) • [Documentation](#documentation)

</div>

---

## Executive & Technical Value Proposition

Most AI coding tools accelerate *code generation* while leaving architecture, governance, security, FinOps cost control, and business outcome verification behind. The **AI-Native Product Value System** provides a **deterministic control plane** and **Internal Developer Platform (IDP)** around **probabilistic AI agents** across the complete product lifecycle:

> `Jira / Portal Intake → Discovery & Evidence → Executable Specification → 4-Perspective Review → Tiered HITL Quorum Gate → Sandboxed ReAct Build & Draft PR → Progressive Release → Post-Launch Outcome Learning`

### Platform Capabilities (v6.4.0)
- **Zero Grade-E Architectural Debt, Live PG16 30-Table RLS & Day-2 Operations Verification Kit (`v6.4.0` — Wave 23)**: Eliminated **100% of Grade E complexity hotspots (`CC >= 31`)** and all functions above `CC 25` across **20 core modules** (`5,917` functions scanned: `0` Grade F, `0` Grade E, `max_cc 34 → 25`, `complex(>15) 114 → 81`); extended the live non-superuser (`NOBYPASSRLS`) PostgreSQL 16 + pgvector RLS integration test suite (`tests/integration/test_postgres_rls_live.py`) and GitHub Actions CI head check (`9a0123456789`) across **all 30 RLS tables (Migrations `001 → 016`)**; added the provisioned Grafana AI Fabric v6.4 dashboard (`deploy/monitoring/grafana-ai-fabric-v6-dashboard.json`) and deterministic **Day-2 Operations Verification Kit** (`scripts/day2-ops-verify.py` validating Helm gVisor Zero-Trust posture, Grafana/OTel, k6 load/soak scripts, 30-table Alembic RLS parity, live AES-256-GCM DR GameDay backup/restore, and Zero Grade-E complexity ceiling in CI).
- **Full Global i18n (`27/27` Portal Pages PT-BR ↔ EN), Zero-Warning Standalone Server & WCAG 2.1 AA UX Polish (`v6.3.0` — Wave 22)**: Typed global translation dictionary (`web/src/lib/i18n/messages.ts`) with 100% `pt-BR` / `en` parity enforced by Vitest (`i18n.test.ts`), live `useLocale()` wiring across **all 27 portal pages** + all 25 sidebar navigation links + `<html lang>` synchronization; zero-warning Next.js standalone server launcher (`web/scripts/start-standalone.mjs` mirroring `.next/static` + running `node .next/standalone/server.js` across `npm start` and Playwright E2E); and WCAG 2.1 AA light/dark contrast tokens, `prefers-reduced-motion`, skip-to-main landmark, and verified mobile drawer responsiveness.
- **Visual Proof (Computer Use / Playwright Evidence Bundle), Live Mission Collaboration & ChatOps HITL (`v6.2.0` — Wave 21)**: SHA-256-anchored **Visual Evidence Bundles** (`fabric/visual_proof.py`, `POST /api/v1/missions/{id}/milestones/{mid}/visual-proof`) attaching viewport screenshot/SVG renders, console/network zero-error checks, Playwright trace references, and PR-ready Markdown evidence directly into `/missions`; **Live Multiplayer Presence & Worker Log SSE Streaming** (`fabric/mission_collab.py`, `/api/v1/missions/{id}/{presence,logs,stream}`); and **Bidirectional ChatOps HITL Bridge** (`fabric/chatops_hitl.py`, `/api/v1/fabric/chatops/{notify,decision}`) supporting Slack Block Kit, Microsoft Teams Adaptive Cards, and GitHub PR `/pvs approve|reject` commands with constant-time HMAC signature verification and SSRF-guarded webhook dispatch.
- **Live Execution Runtime & Real External Connectors (`v6.1.0` — Wave 20)**: Bridges the governed Control Plane into real execution (`fabric/live_connectors.py`, `fabric/shadow_middleware.py`, `/api/v1/fabric/sre/runs/{id}/dispatch`, `/api/v1/fabric/shadow/replay-live`) with **ephemeral `git worktree` + `shell=False` subprocess runner** (`LiveWorktreeHarnessRunner`) capturing real `git diff` patches verified by `VerificationGuardSuite`, **HITL-gated `LiveSREConnector`** dispatching real `draft=True` GitHub PRs and SSRF-guarded HMAC-SHA256 signed Flagger Canary Rollbacks, **idempotent `LiveRuleWriter`** applying/pruning approved `AGENTS.md` / `.pvs/review-rules.yaml` / `tile.json` patches with path-traversal guards, and **pure-ASGI `ShadowReplayMiddleware`** performing zero-PII single-execution split replay without ever replaying unisolated mutations.
- **Self-Improving Outermost Memory Loop, Autonomous CVE/SRE Agent, Multi-Harness BYO Federation & Global Polish (`v6.0.0`)**: Closed-loop **Retrospective Engine & `AGENTS.md` Rule Compiler** (`fabric/retrospective_engine.py`, Alembic `016` + PostgreSQL 16 RLS, `/api/v1/fabric/retrospectives/*`, hooked into `IDPBackgroundScheduler`) automatically compiling recurring inline-diff comments, blocked `VerificationGuardSuite` findings, and zero-PII Shadow Parity bug clusters into versioned `AGENTS.md` rules, `.pvs/review-rules.yaml` checks, and `/registry` Context Tiles empirically validated via `SkillTaskEvaluator` (`Baseline vs. With-Skill`) while flagging noisy review rules (`>= 40%` downvotes) for 1-click pruning (*zero rule rot*); **Autonomous CVE Remediation & Incident/Reliability SRE Agent** (`fabric/sre_agent.py`, `/api/v1/fabric/sre/*`) correlating SBOM/CVE advisories and Prometheus/OTel SLO burn-rate alerts against `EngineeringContextGraph` blast radius to synthesize RCA + AST-guard-verified patches + `draft=True` PRs or Flagger Canary Rollbacks strictly under HITL approval; **Multi-Harness BYO Agent Federation (`pvs exec` Headless CI & Local↔Cloud Handoff)** (`fabric/harness_federation.py`, `/api/v1/fabric/harnesses/*`) governing **`pvs-native`**, **`claude-code`**, **`codex`**, **`cursor-cli`**, and **`antigravity`** under uniform Cedar + FinOps + Context X-Ray + AST Guard invariants with portable Git-Worktree ↔ Cloud MicroVM `HandoffBundle` envelopes; plus unified **Portal `PT-BR / EN` i18n switcher** (`LocaleProvider`) and full paydown of the **Top 12 Grade E complexity hotspots (`CC 34–38 → <= 15`)**.
- **Multiplayer Mission Control, Anthropic AST Verification Guards, Shadow Differential Parity Lab & Live Loops 2/5 (`v5.9.0`)**: Multi-tenant **Multiplayer Mission Control (`/missions`, `fabric/missions.py`, `/api/v1/missions/*`, Alembic `015` + PostgreSQL 16 RLS)** decomposing work into parallel milestones isolated in dedicated **Git Worktrees / MicroVMs** with clean-context session IDs, **Interactive Plan Editor**, mid-flight `pause / steer / resume / advance / cancel`, **Moving-Target Parity Drift Watcher**, and **Inline Split-Diff Review Studio with 1-Click Guarded Agent Re-Prompt**; **Anthropic AST Semantic Assertion Integrity Guard & Anti-Shortcut / Anti-Reward-Hacking Guard (`fabric/verification_guards.py`)** embedded across **Loops 1–4** to block weakened assertions (`==` → `is not None`, `assert True`, dropped dict keys, `@pytest.mark.skip`) and reward-hacking shortcuts (hardcoded fixture branches, `# noqa`/`# nosec` suppressions, silent `except: pass`, oversized hardcoded tool/prompt blobs); **Checkpoint-by-Checkpoint Shadow Differential Verification Engine (`fabric/shadow_verifier.py`)** with **zero-PII structural diff fingerprinting (SHA-256)**, Unicode escape (`\uXXXX`) vs. UTF-8 drift detection, bug cluster deduplication, synthetic Inner-Loop reproducer generation, `>= 99.5%` Cutover Parity Gate, and **Boundary Serialization Tax** heuristic in `brownfield/strangler_planner.py`; plus **Live Loop 2 (Self-Healing CI) & Loop 5 (Merge Queue `main → verified-main`) APIs & Consoles** in `/fabric`.
- **Versioned Skills & Context Tiles Registry, Empirical Task Evals & Spec-Anchored Hybrid Sync (`v5.8.0`)**: Multi-tenant **Skills & Context Tiles Registry** (`fabric/skill_registry.py`, Alembic `014` + PostgreSQL 16 RLS, `/api/v1/registry/*`, CLI `pvs skill {list,lint,scan,eval,install}`) packaging portable `tile.json` + `SKILL.md` + SHA-256 `pvs-skills.lock` across **Skills**, **Rules**, **Playbooks**, and **Open-Source Library Usage Specs** (FastAPI/Pydantic v2, Next.js 15 BFF, Alembic RLS) with automatic OWASP ASI01/ASI04 prompt-injection/exfiltration quarantine; **Empirical `Baseline vs. With-Skill` Task Evaluator** (`evaluation/skill_eval.py`) gating promotion on proven pass-rate lift (`delta_success_pct >= 0`) and tracking real activation counts; **Spec-Anchored Hybrid Sync, Clarifying Interview Gate & `spec-driven-eval`** (`spec_kit/anchored_sync.py`, `/api/v1/specs/{id}/{interview,eval,sync-git}`) bridging Git `docs/specs/*.md` ↔ `/specs` DB without locking engineers out of direct code edits; plus the new **`/registry` Context & Skills Registry Hub + MCP AutoCrawler Owner Approval Console** and upgraded `/specs` studio.
- **Zero-FDE Onboarding (`pvs init --factory`), Open Factory Spec (`factory.yaml`), 7-Pillar Agent Readiness Grader & Context X-Ray (`v5.7.0`)**: Deterministic **7-pillar Repository Agent Readiness Grader** (`fabric/readiness.py`, `pvs readiness`, `POST /api/v1/fabric/readiness/scan`) scoring repositories `0–100` (`L1_UNSTRUCTURED` → `L4_AUTONOMOUS`) with native **IDP Maturity Scorecard (`agent-readiness`)** sync and 1-click Delivery Board remediation generation; **Zero-FDE Onboarding** (`fabric/initializer.py`, `pvs init --factory`, `POST /api/v1/fabric/init`) auto-detecting stacks and scaffolding `factory.yaml` (Open Factory Spec `pvs.io/v1alpha1`), `AGENTS.md`, `.pvs/validation.yaml`, and `.pvs/review-rules.yaml`; **Context X-Ray Manifest & Transparent Real-USD Cost-per-PR Metering** (`fabric/context_xray.py`, `GET /api/v1/fabric/xray`) decomposing `AGENTS.md` tokens, matched subdirectory rules, skills, Context Graph symbols, MCP tools, and real USD costs (`inference_usd` + `compute_sandbox_usd` + `retry_overhead_usd` − `cache_savings_usd`, zero opaque credit multipliers); plus the upgraded **Factory Blueprint Studio** (`Blueprint Canvas` `@xyflow/react` ↔ `factory.yaml` + 5 AI Playbooks + 7-pillar `RadarChart`) in `/fabric` and live **Context X-Ray & Cost-per-PR** panel in `/runs/[id]`.
- **Production Execution Backends, Live Ocean Ingestion, Autonomous IDP Scheduler & Enterprise OIDC PKCE E2E (`v5.6.0`)**: Real SSRF-hardened **Self-Service Action external backends** (`webhook` with HMAC-SHA256 signing & transient retry, `github_workflow` Actions `workflow_dispatch`, and `gitops_pr` Draft PR scaffolder) with signed async progress callbacks (`POST /api/v1/idp/action-runs/{id}/callback`); **Live Ocean Pull** (`github`, `prometheus`, `http_json`) and **Signed Real-Time Ocean Webhook Ingestion** (`POST /api/v1/webhooks/ocean/{integration_id}`); **Tenant-Scoped Real-Time IDP SSE Stream** (`GET /api/v1/idp/events/stream` with `Last-Event-ID` replay) and **Autonomous Background Scheduler** (`IDPBackgroundScheduler`, `POST /api/v1/idp/ops/sweep`) handling ephemeral TTL cleanup and overdue Campaign SLA alerting; plus **Enterprise OIDC PKCE + RS256 JWKS End-to-End Verification** (`POST /api/auth/refresh`, Dex `oidc`/`staging` Docker Compose stack, and real Chromium `test:e2e:oidc` verifying Zero-Token `HttpOnly` sessions and least-privilege group RBAC).
- **Port.io-Grade IDP Visual Builders, Reactive Automations & Real-Stack CI/CD (`v5.5.0`)**: Interactive **Scorecard Rules Studio (`/scorecards`)** with Visual/JSON editor toggle and live **Dry-Run Impact Preview (`POST /api/v1/idp/scorecards/preview`)** showing before/after entity maturity diffs before saving, **Blueprint Schema & Computed-Props Builder (`/blueprints`, `PATCH /api/v1/idp/blueprints/{id}`)**, **Self-Service Action Form Builder (`/self-service`)** with side-by-side Live Developer Form Preview, and **Reactive Automation Builder (`/automations`)** that auto-synthesizes ReactFlow DAGs and fires automatically on Catalog entity mutations (e.g., auto-creating Product Delivery Board cards on Critical CVE). Verified in GitHub Actions with **live PostgreSQL 16 non-superuser (`NOBYPASSRLS`) RLS cross-tenant isolation tests** (`tests/integration/test_postgres_rls_live.py`) and a dedicated **8-scenario Playwright Chromium E2E job** (`web-playwright-e2e`).
- **Production Multi-Pod Persistence (PostgreSQL HA + RLS), Live LLM via `ModelGateway` & Real Browser Playwright E2E (`v5.4.0`)**: Alembic `013` enables PostgreSQL Row-Level Security (`app.current_tenant`) across all **24 Wave 10–12 tables** with full async RLS-bound PostgreSQL stores (`PostgresProductPlatformStore`, `PostgresDeliveryStore`, `PostgresIDPStore`, `PostgresContextGraphStore`), durable Feature Flags (`SQLiteFlagRepository` & `DeferredPostgresFlagRepository` surviving pod restarts), governed **`LiveModelAssist`** routing AG-UI Co-Pilot, 4-Agent Spec Review, Discovery Synthesis, and AI Dashboard Widget Builder through `ModelGateway` (with zero-crash deterministic offline fallback), 1-click zero-Docker launcher (`scripts/dev-platform.ps1`) + Live LLM Docker Compose forwarding, and a real Chromium **Playwright E2E suite** (`make web-e2e`, `web/e2e/platform.spec.ts`) validating full user flows end-to-end.
- **Agentic IDP & Context Lake Core (Port.io-Class Operational Layer)**: Extensible **Blueprints & Entity-Relationship Data Model (`/blueprints`)** with computed **Mirror / Calculation / Aggregation** properties and a field-level **RBAC Permissions Simulator**, **Generic Software Catalog (`/software-catalog` + `/software-catalog/[blueprint]/[identifier]`)** with Group By, CSV export, bottom distribution bar, interactive `@xyflow/react` Relation Topology Graph, and Markdown Tech Docs, **Maturity Scorecards (`Basic → Bronze → Silver → Gold`) & Time-Bound Engineering Campaigns (`/scorecards`)** with team matrices & squad leaderboards, **Self-Service Actions Hub (`/self-service`)** with dynamic JSON-Schema modal forms, Catalog entity pickers, ephemeral **TTL** auto-cleanup & HITL approvals, **Event-Driven Automations & Visual DAG Workflows (`/automations`)** with HITL timeout branches, **Ocean-Style Integrations & JQ Mapping Studio (`/integrations`)**, **Customizable Dashboards + Natural-Language AI Widget Builder + "My Work" Human-in-the-Loop Inbox (`/dashboards`)**, **Global Spotlight Search (`⌘P`)**, **"View As" Persona Switcher**, and **Context Lake MCP Tools** (`catalog.search_entities`, `catalog.get_scorecards`).
- **Complete Product Lifecycle Platform (`web/` + AG-UI SSE)**: Global Antigravity-style **AI Co-Pilot Drawer (`⌘K`)** streaming AG-UI SSE events (`context.snapshot`, `tool.call.result`, `text.delta`, inline **Generative UI cards**, and **Memory Inbox proposals**), **AI Product Studio (`/studio`)**, **Interactive Opportunity Solution Tree & Discovery Studio (`/discovery`)** with PII-redacted interview synthesis and contradiction detection, **Digital Twin Lab (`/simulations`)** over **50 personas & 50 scenarios (TinyTroupe + `RealismEvaluator`)**, **Memory & Context Graph Hub (`/memory`)** with OWASP ASI06 SHA-256 verification and interactive `@xyflow/react` graph, **Experiment & A/B Power Designer (`/experiments`)**, **Spec Studio & ADR Manager (`/specs`)** with live 0–100 completeness scoring, Designer UX states, **4-Agent Independent Review**, and 1-click Board decomposition, **8-Column Product Delivery Board (`/board`)** with `@dnd-kit/core` drag-and-drop, human vs. autonomous `@pvs-blueprint-agent` assignment (Context Graph Blast Radius + live `DurableRunRecord`), and Linear/Jira/GitHub sync, **Outcomes & Causal ROI (`/outcomes`)** comparing Digital Twin forecasts vs. production DiD causal lift and auto-feeding Memory Inbox, plus **OWASP LLM 10/10 Posture & Live Cedar Policy Simulator (`/governance`)**.
- **AI Fabric & Nested Factory Loops (Loops 1–5)**: Colocated **Factory Config as Code** (`AGENTS.md`, `.pvs/validation.yaml`, `.pvs/review-rules.yaml`, `.pvs/skills/*/SKILL.md`, `.pvs/policy.cedar`), **Engineering Context Graph** (incremental AST/multi-language indexing, token-budgeted subgraph queries, transitive blast radius), **Enterprise MCP Gateway** (Progressive Tool Discovery `mcp.search_tools`/`mcp.describe_tool`, OpenAPI `MCPAutoCrawler` with owner-approval gating, gateway secret redaction) + live **A2A Dispatcher & Client**, **Loop 1 Inner Loop (`pvs validate --fix`) & Autonomous Build Blueprints**, **Loop 2 Self-Healing CI** (`POST /api/v1/webhooks/github/ci-autofix` with flake filtering and test/human-commit protection), **Loop 3 Lightweight Read-Only 5-Tool AI Review Harness** (changed lines only, 3 stages, `👍`/`👎` rule pruning), **Loop 4 Risk-Gated Green Lane** (commit-SHA-bound auto-approval), and **Loop 5 Merge Queue Traffic Rules** (`main` → `verified-main`).
- **Internal Engineering Portal (`web/`) & Zero-Token BFF**: Monorepo **Next.js 15 App Router + TypeScript strict + Tailwind CSS v4** cockpit with **OIDC/PKCE `HttpOnly` cookie BFF** (zero browser token exposure, Same-Origin CSRF guard, runtime CSP middleware), **SSE pass-through live timeline**, **Squads & Repositories Governance Catalog (`/catalog`)**, **Tier-1 HITL Approval Inbox**, **FinOps Chargeback & Admin Overrides**, **HMAC Audit Explorer**, Dark/Light theme, and **Backstage `?embed=true`** compatibility.
- **Multi-Tenant Control Plane, PostgreSQL RLS & Tier-1 Dual-Approval Quorum**: Runnable via `pvs serve` (`FastAPI` + `uvicorn`), enforcing **PostgreSQL Row-Level Security (`app.current_tenant`)**, **Entra ID / Okta OIDC JWKS & group-to-squad mapping**, **Tier-1 dual-approval HITL quorum** (`approver` + `appsec`, self-approval blocked, human-only merge via Draft PR), **Cedar-governed MCP JSON-RPC 2.0**, and **A2A Agent Cards & Tasks** (`/.well-known/agent.json`, `/.well-known/oauth-protected-resource`).
- **Temporal.io Durable Engine, Decoupled Workers & Kernel Sandboxes**: Pluggable `WorkflowEngine` (`TemporalWorkflowEngine` + zero-infra `LocalWorkflowEngine`), dedicated `pvs worker` CLI with per-iteration ReAct build checkpoints, and isolated **gVisor / Kata / E2B microVM sandboxes** with Kubernetes `NetworkPolicy` explicitly blocking AWS IMDS (`169.254.169.254/32`) and RFC1918 egress.
- **Distributed Multi-Pod FinOps, AWS Bedrock & Adaptive Routing**: Per-squad **80% soft alerts** (Redis deduplicated) and **100% hard caps (`HTTP 402`)** with **HMAC-audited `platform_admin` overrides**, lazy **AWS Bedrock PrivateLink + IRSA** adapter alongside OpenAI/Anthropic/Gemini/Azure/Ollama, **Thompson Sampling `BanditRouter` + complexity routing** (**90.8% cost reduction**), and **L1/L2/Redis/`pgvector` HNSW prompt caching**.
- **Closed-Loop GitHub App, Jira & Slack + OWASP ASI01–ASI10 Governance**: Least-privilege **GitHub App Client** (strictly `draft=True` PRs, zero merge privilege, Pre-Human PR Triage comments & Check Runs), signed **Jira webhook trigger** (`pvs-ready` + bidirectional comments), **Slack Block Kit Tier-1 quorum & FinOps alert cards**, **live `ToolOutputSanitizer` (ASI01/ASI04)**, **4-layer SHA-256 `ContextManager` (ASI06)**, **EU AI Act + NIST AI RMF Governance Pack (`pvs governance export`)**, and **non-punitive DORA/SPACE DevX telemetry** (`aggregate_only: true`).

---

## Architecture

```mermaid
flowchart TB
    Users["Engineers, Tech Leads, AppSec & Platform Admins (Web Portal / Backstage Embed / Slack / Jira / CLI)"]

    subgraph Portal["Internal Engineering Portal (web/ — Next.js 15 Standalone)"]
        UI["Cockpit Views: Dashboard | Squads & Repos | Run Launcher | Live SSE Timeline | HITL Inbox | FinOps | Governance"]
        BFF["OIDC/PKCE HttpOnly BFF + Same-Origin CSRF + Runtime CSP + SSE Pass-Through Proxy"]
    end

    subgraph Control["Control Plane API (pvs serve — FastAPI ASGI, Stateless)"]
        API["REST (/api/v1/runs, /squads, /repositories, /finops, /audit), MCP, A2A, Signed Webhooks, /health/*, /metrics, /devx"]
        Auth["OIDC JWKS + Group-to-Squad RBAC + Redis Rate Limiter + Cedar PolicyEngine (100% sync)"]
        DB["PostgreSQL HA (RLS app.current_tenant + pgvector HNSW + Alembic) & Redis"]
    end

    subgraph Execution["Durable Execution Plane (pvs worker + Temporal.io)"]
        WF["WorkflowEngine: Temporal.io / Local + Per-Iteration Checkpointing + Multi-Day HITL Signals"]
        Runner["OrchestratedStageRunner: ModelRouter + BanditRouter + PromptCache + ContextManager (ASI06) + ToolOutputSanitizer"]
        Sandbox["Isolated EKS Sandbox Pool (gVisor / Kata / Docker + IMDS-Blocking NetworkPolicy)"]
    end

    subgraph External["Private Cloud AI, Integrations & Observability"]
        LLM["AWS Bedrock (VPC PrivateLink + IRSA) | Anthropic | OpenAI | Gemini | Azure | Ollama"]
        Loop["Least-Privilege GitHub App (Draft PRs) | Jira Webhooks | Slack Block Kit HITL & FinOps Alerts"]
        Obs["OTel GenAI Tracing + Prometheus/Grafana + HMAC-SHA256 Audit Trail + Non-Punitive SPACE/DORA"]
    end

    Users --> UI
    Users --> Loop
    UI --> BFF
    BFF --> API
    Loop --> API
    API --> Auth
    API --> DB
    API --> WF
    WF --> Runner
    Runner --> LLM
    Runner --> Sandbox
    Runner --> DB
    WF --> Loop
    API --> Obs
    Runner --> Obs
```

Explore the documentation hub in [docs/README.md](docs/README.md), full C4/sequence diagrams in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) & [docs/architecture/DIAGRAMS.md](docs/architecture/DIAGRAMS.md), and architecture decisions in [docs/adr/README.md](docs/adr/README.md) (`ADR-0001`–`ADR-0006`).

---

## Internal Engineering Portal (`web/`)

The monorepo includes a production Next.js 15 portal (`web/`) ready for standalone EKS deployment or Backstage embedding (`?embed=true&theme=light|dark`):

| Route | Purpose |
|---|---|
| `/` | **Squad Engineering Cockpit**: KPI cards, live FinOps gauge, search & status filters, DORA/SPACE aggregate posture, and first-run onboarding checklist |
| `/catalog` | **Squads & Repository Governance**: Register squads with monthly/daily FinOps caps and enroll `tier-1`/`tier-2`/`tier-3` repositories with live quorum & egress previews |
| `/runs/new` | **Run Launcher**: Launch async/Temporal value stream runs with automatic Tier-1 HITL locking and HTTP `402` budget guardrail feedback |
| `/runs/[id]` | **Live SSE Timeline & Artifact Inspector**: Real-time stage progression, 4-perspective review summary, sandboxed build diffs, HITL vote ledger, and Draft PR link |
| `/approvals` | **HITL Approval Inbox**: Tier-1 dual-approval quorum queue (`approver` + `appsec`), spec/review preview, and audited Approve/Reject actions |
| `/finops` | **FinOps & Chargeback**: 80%/100% budget bars, multi-squad selector, active temporary overrides table, `platform_admin` override form, and spend ledger |
| `/flags` | **Feature Flags & Progressive Delivery**: Mounted `/api/v1/flags` control plane CRUD, instant kill switches, targeting rules, gradual rollouts, and audit trail via Zero-Token BFF |
| `/governance` | **Governance & Audit**: HMAC-SHA256 integrity verification sweep, SOC2 CSV/JSON audit exports, and non-punitive SPACE/DORA team metrics |

---

## Quick Start

Get verified diagnostics, demos, and the full Internal Engineering Platform running locally at **$0.00 external API cost**.

### One-Command Local Developer Setup (`< 5 min`, `$0` Offline Ready)

```bash
# Bootstrap Python 3.12+ venv, dev/docs/quality/diagnostics/devx extras, .env & validation:
./scripts/setup_dev_env.sh
# Start interactive debugging REPL or 54-check diagnostics immediately:
pvs-repl
pvs-diagnose --category=all --fix
```

See the [Developer Onboarding Hub](docs/onboarding/index.md) for the complete Day-1 walkthrough, VSCode integration, and first-contribution guide.

### Full Local Platform Stack via Docker Compose (`API + Worker + Postgres + Redis + Web Portal`)

```bash
# Starts PostgreSQL (pgvector), Redis, Alembic migrations, Control Plane API (:8000),
# decoupled Worker, and Next.js Engineering Portal (:3000) in offline $0 mock mode:
make platform-up
# Portal: http://localhost:3000  |  OpenAPI Docs: http://localhost:8000/docs
```

### Using Make (Recommended)

> **Platform Note**: Works natively on Linux and macOS; on Windows, use WSL/Git Bash or run the direct Python/npm commands below in PowerShell.

```bash
# 1. Install dependencies, initialize .env from .env.example, and configure git hooks
make dev-setup

# 2. Run environment, 16 YAML config contracts, Cedar policy & schema diagnostics
python -m product_value_system doctor

# 3. Run greenfield demo offline at $0 cost using deterministic Mock adapter
make demo USE_MOCK=1

# 4. Run zero-cost showcases (FinOps, Brownfield Modularity, Parallel DevX)
python examples/showcases/finops_optimization_demo.py
python examples/showcases/brownfield_modernization_demo.py
python examples/showcases/parallel_devx_demo.py

# 5. Start Control Plane API + Next.js Web Portal locally (in two terminals)
make serve       # http://127.0.0.1:8000 (anonymous local dev mode)
make web-dev     # http://localhost:3000  (use Local Dev Session in sidebar)

# 6. View all 60+ self-documented developer & platform targets
make help
```

### Without Make (Direct Python & Node.js CLI)

```bash
git clone https://github.com/vfcarida/AI-Native-Product-Value-System.git
cd AI-Native-Product-Value-System
pip install -e ".[dev]"

# Verify all 16 YAML configs, 8 JSON schemas, and Cedar policy engine
pvs doctor --json

# Inspect FinOps model routing for any prompt
pvs route --prompt "Convert CSV rows to JSON schema" --task-type format_conversion

# Analyze git hotspots & Strangler Fig boundaries on any repo
pvs brownfield --repo . --days 90 --strangler

# Run full greenfield value stream (offline Mock mode or with live provider credentials)
pvs run examples/greenfield/problem_payment_flow.yaml

# Start Control Plane API & Web Portal locally
pvs serve --allow-anonymous-dev
cd web && npm ci && npm run dev
```

---

## Python SDK & CLI Examples

Top-level lazy exports (`product_value_system`) expose the core control plane directly:

```python
from product_value_system import (
    CircuitBreaker,
    DevXTracker,
    ModelRouter,
    PolicyEngine,
    PromptCache,
    validate_all_configs,
)

# 1. Fail-fast startup validation across all 16 config/*.yaml contracts
report = validate_all_configs("config", expand_env=True)
assert report.is_valid, report.errors

# 2. Complexity-aware FinOps model routing
router = ModelRouter.from_yaml("config/routing.yaml")
decision = router.route(
    [{"role": "user", "content": "Extract HTTP status codes from this log line."}],
    task_type="extraction",
)
print(f"Routed -> {decision.provider}/{decision.model} (tier={decision.complexity_level.value})")
```

Sample output from `pvs doctor`:
```text
PVS Doctor v4.35.0 — HEALTHY
  [OK] python_runtime: Python 3.12.10
  [OK] yaml_config_contracts: 16 configs valid
  [OK] cedar_policy_engine: Loaded agent_authorization.cedar (cached=False)
  [OK] json_schemas: 8 schema file(s) in schemas
  [OK] llm_provider_credentials: No live API keys set (offline mock mode ready at $0 cost)
```

---

## Empirical Benchmarks

Measured deterministically at **$0.00 external API cost** via [`scripts/run_benchmarks.py`](scripts/run_benchmarks.py) (200 iterations, reporting tail latencies p50/p95/p99 per NeurIPS / HELM / FinOps Foundation standards). Full methodology and environment fingerprint in **[docs/BENCHMARKS.md](docs/BENCHMARKS.md)**.

| Subsystem | Metric | Measured Result | Tail Latency (p95 / p99) |
|---|---|---:|---:|
| **Cedar Policy Engine** | Auth throughput & mtime-cache init speedup | **163,840 eval/s** (`32.1x` warm init) | `0.0062 ms` / `0.0129 ms` |
| **Hybrid ML Secret Detector** | 17K-token clean doc scan (0 FP, `2/2` probes) | **2.59 ms** p50 (`0` FP) | `3.18 ms` / `3.18 ms` |
| **Prompt Cache (L1 Memory)** | Exact-match lookup latency | **0.0096 ms** p50 (`60%` proj. savings) | `0.0278 ms` / `0.0433 ms` |
| **Prompt Cache (L2 SQLite WAL)** | Persistent WAL exact-match lookup | **0.276 ms** p50 (zero-write reads) | `0.523 ms` / `0.817 ms` |
| **Complexity Model Router** | Routing throughput & FinOps savings | **4,551 req/s** (**90.8%** savings vs. flagship) | `0.2791 ms` / `0.3545 ms` |
| **Parallel Agent Orchestrator** | 6-agent DAG (`4` concurrent reviewers) | **2.0x** speedup (**50.0%** faster) | `141.0 ms` vs `282.0 ms` seq |
| **Batch Evaluation Pipeline** | 500-sample golden evaluation discount | **50.0%** OpenAI / **30.0%** Anthropic | Async 24h SLA |
| **Brownfield Modularity** | Clauset-Newman-Moore (60-file monolith) | **Q = 0.7336** (`4` domains detected) | `9.23 ms` total |

Reproduce on your hardware:
```bash
python scripts/run_benchmarks.py --markdown-out docs/BENCHMARKS.md
```

---

## Known Limitations & Non-Goals

### Known Limitations
- **Optional Rust Cedar Engine**: `PolicyEngine` automatically uses in-process Rust `cedarpy` PyO3 bindings when installed (`pip install 'product-value-system[cedar]'`), falls back to the `cedar` CLI if on `PATH`, and otherwise runs its 100%-parity deterministic Python evaluator (`scripts/validate-policy-sync.py`: `25/25`).
- **Kernel & Container Sandboxes**: Live container/microVM execution (`docker`, `gvisor`, `kata`, `e2b`) requires the corresponding runtime on the host or EKS sandbox node group; environments without Docker run all control-plane, evaluation, and mock workflows locally at `$0`.
- **Persistence Topology**: Local runs default to WAL-mode SQLite. For multi-pod Kubernetes/EKS deployments, configure `postgresql://` (`pip install 'product-value-system[postgres]'`) with RLS policies (`alembic upgrade head`) alongside `REDIS_URL` and Temporal.io (`pip install 'product-value-system[temporal]'`).
- **Deterministic `$0` Suite vs. Live LLM Variance**: Default test and benchmark suites run deterministically via `MockModelAdapter`. Opt in to live provider checks via `RUN_REAL_INTEGRATION_TESTS=1` (capped at `$0.05/test`, `$0.50/run`).
- **Graceful Degradation for Optional Extras**: Presidio/spaCy ML secret detection, `TinyTroupe` simulation, `boto3` (AWS Bedrock), and `temporalio` are lazy-loaded so slim ASGI containers boot cleanly without unused dependencies.

### Explicit Non-Goals
- **Not a Public Multi-Company SaaS or Open-Ended Chat IDE**: Built as a self-hosted **Internal Engineering Platform** (Control Plane API, decoupled Workers, CLI, and embeddable Next.js Engineering Portal `web/`) designed for private VPC/EKS deployment inside a single organization's governance boundary.
- **Not Individual Developer Surveillance**: DevX SPACE/DORA instrumentation enforces `aggregate_only: true`, SHA-256 anonymization, and explicit developer opt-out by design.
- **No Unreviewed Autonomous Merging**: Tier-1 repositories enforce dual-approval HITL quorum (`approver` + `appsec`), block self-approval, and strictly open **Draft Pull Requests** (`draft=True`); production merges remain human-owned.

---

## Repository Structure

```text
AI-Native-Product-Value-System/
├── src/product_value_system/   # 38 public Python packages (gateway, api, agents, workflows, finops,
│                               #   orchestrator, harness, policy, protocols, integrations,
│                               #   compliance, persistence, caching, routing, evaluation,
│                               #   sandbox, security, brownfield, metrics, operations, cli...)
├── web/                        # Internal Engineering Portal (Next.js 15 App Router, TS strict,
│                               #   OIDC/PKCE BFF, CSRF, runtime CSP, SSE proxy, Vitest, Dockerfile)
├── config/                     # 16 strictly validated YAML configs (StrictConfigModel)
├── schemas/                    # 8 JSON Schema 2020-12 artifact contracts
├── policies/                   # Declarative Cedar authorization schema & policies
├── prompts/                    # Versioned prompt registry templates with SHA-256 hashes
├── alembic/                    # Cross-dialect Alembic migrations (PostgreSQL RLS + SQLite)
├── migrations/                 # SQLite WAL & PostgreSQL HA + RLS + pgvector HNSW SQL
├── examples/                   # Greenfield, brownfield, progressive delivery & $0 showcases
├── golden_datasets/            # 180 HELM-structured eval samples & 25 golden trajectories
├── docs/                       # Diátaxis docs hub, Architecture, 6 ADRs, benchmarks & 40+ guides
├── tests/                      # 4-tier test suite (unit, platform, API, integration, eval, security)
├── scripts/                    # Benchmark harness, OpenAPI exporter, policy sync & release audit
├── deploy/helm/                # Production-hardened Helm v3 chart + AWS EKS production profile
├── deploy/terraform/           # Modular Terraform AWS EKS stack (PrivateLink, Aurora, Redis, IRSA, ESO)
├── docker-compose.yml          # One-command local platform stack (PG, Redis, API, Worker, Web)
├── Dockerfile                  # 3-stage non-root backend container (builder-prod / runtime / ci-dev)
└── Makefile                    # 60+ self-documenting developer, web & platform workflow commands
```

---

## Documentation

Start at the **[Documentation Hub (docs/README.md)](docs/README.md)** or jump directly by topic:

| Category | Key Guides |
|---|---|
| **Architecture & ADRs** | [Documentation Hub](docs/README.md) · [Architecture Guide](docs/ARCHITECTURE.md) · [C4 & Sequence Diagrams](docs/architecture/DIAGRAMS.md) · [ADR Index (`ADR-0001`–`0006`)](docs/adr/README.md) · [Empirical Benchmarks](docs/BENCHMARKS.md) |
| **API, Config & CLI** | [Reference Index](docs/reference/README.md) · [All 25 `pvs` CLI Commands](docs/reference/cli/commands.md) · [Troubleshooting Hub & `pvs-diagnose` CLI](docs/troubleshooting/index.md) · [How-To Guides](docs/howto/README.md) · [Zero-Cost Showcases](examples/showcases/README.md) |
| **FinOps & Orchestration** | [Token Caching](docs/token-caching.md) · [Model Routing](docs/model-routing.md) · [Batch Evaluations](docs/batch-evaluations.md) · [Parallel Execution](docs/parallel-execution.md) · [Cost Management](docs/COST_MANAGEMENT.md) |
| **Security & Governance** | [Security Policy](docs/SECURITY.md) · [Threat Model (OWASP LLM/Agentic)](docs/THREAT_MODEL.md) · [SOC2 Controls](docs/compliance/soc2-controls.md) · [GDPR Compliance](docs/compliance/gdpr-compliance.md) · [Retention Policy](docs/compliance/retention-policy.md) · [Vulnerability Management](docs/security/vulnerability-management.md) · [Secret Detection (Presidio ML)](docs/security/secret-detection.md) · [Sandbox Security (iptables)](docs/security/sandbox-security.md) · [HashiCorp Vault](docs/security/vault-integration.md) · [Emergency Revocation Runbook](docs/operations/runbooks/emergency-secret-revocation.md) · [Network Egress Filtering](docs/network-filtering.md) · [Policy Sync](docs/POLICY_SYNC.md) · [Secret Management](docs/SECRET_MANAGEMENT.md) · [Security Testing](docs/SECURITY_TESTING.md) |
| **Brownfield & Engineering** | [Git History Analysis](docs/git-history-analysis.md) · [Strangler Fig Modernization](docs/strangler-fig-modernization.md) · [Drift Detection](docs/drift-detection.md) · [Spec-Kit Patterns](docs/spec-kit-guide.md) |
| **Observability, SLOs & EKS** | [Terraform AWS EKS Stack](deploy/terraform/README.md) · [AWS EKS Bootstrap & Deploy Guide](docs/operations/eks-bootstrap-and-deploy.md) · [Kubernetes / AWS EKS Helm Chart](deploy/helm/product-value-system/README.md) · [Continuous Improvement (DORA & SPACE)](docs/operations/improvement-metrics.md) · [Chaos GameDay Scenarios (15)](docs/operations/gameday-scenarios/README.md) · [SRE Team Rituals](docs/operations/team-rituals.md) · [Quarterly DR Drills](docs/operations/dr-drill-procedures.md) · [Deployment Process (CI/CD)](docs/operations/deployment-process.md) · [Deployment Freeze Calendar](docs/operations/deployment-freeze-calendar.md) · [Incident Management Process](docs/operations/incident-management.md) · [Incident Severity Guide (P0–P4)](docs/operations/incident-severity-guide.md) · [Incident Commander Guide](docs/operations/incident-commander-guide.md) · [Blameless Postmortem Template](docs/operations/postmortem-template.md) · [Communication Templates](docs/operations/communication-templates.md) · [On-Call Quick Reference (20 Runbooks)](docs/runbooks/oncall-quick-reference.md) · [Troubleshooting Flowchart](docs/runbooks/troubleshooting-flowchart.md) · [Deployment Checklist](docs/runbooks/deployment-checklist.md) · [Rollback Procedure](docs/runbooks/rollback-procedure.md) · [Distributed Tracing (Jaeger)](docs/operations/tracing-guide.md) · [On-Call Handbook](docs/operations/oncall-guide.md) · [Alert Runbook Index](docs/operations/alert-runbook-index.md) · [Load Testing Guide (k6)](docs/operations/load-testing-guide.md) · [Disaster Recovery Plan](docs/operations/disaster-recovery-plan.md) · [Restore Procedures](docs/operations/restore-procedures.md) · [HA Architecture](docs/operations/ha-architecture.md) · [Failover Procedures](docs/operations/failover-procedures.md) · [High-Latency Trace Runbook](docs/runbooks/trace-high-latency.md) · [OTel GenAI Conventions](docs/otel-genai-conventions.md) · [DevX SPACE/DORA Metrics](docs/devx-metrics.md) · [Production SLOs & Alerting](docs/operations/slos.md) · [SLOs & Rollback](docs/slo-guide.md) · [Progressive Delivery](docs/progressive-delivery.md) · [Grafana Dashboards](docs/dashboards.md) |
| **Discovery & Validation** | [Evidence Synthesis](docs/evidence-synthesis.md) · [Interview Synthesis](docs/interview-synthesis.md) · [Experiment Design](docs/experiment-design.md) · [Baseline Validation](docs/baseline-validation.md) · [Golden Datasets](golden_datasets/README.md) · [Golden Eval Framework (W2-01)](docs/testing/golden-dataset-guide.md) · [Eval Gate CI/CD](docs/testing/eval-gate-integration.md) · [Regression Detection](docs/testing/regression-detection.md) |

---

## Development, Quality Gates & Testing

```bash
make lint                  # Ruff lint + strict mypy across 258+ Python files
make test-unit             # Fast unit + Hypothesis property-based invariant tests ($0)
make test-platform         # Internal Engineering Platform (Sprints 1–5 + hardening) suite
make test                  # Full 4-tier non-live suite (unit, integration, eval, security, $0)
make validate-policies     # Verify 100% Cedar / Python policy parity (25/25)
make openapi-check         # Verify web/openapi.json matches live FastAPI OpenAPI 3.x contract
make web-typecheck         # Strict TypeScript check on web/ portal
make web-lint              # ESLint check on web/ portal
make web-test              # Vitest BFF, CSRF, SSE & component test suite
make web-build             # Next.js standalone production build
./scripts/final-audit.sh   # Full release readiness audit
```

See [tests/README.md](tests/README.md) for test tiers, live integration opt-in (`RUN_REAL_INTEGRATION_TESTS=1`), and hard per-test cost limits (`$0.05/test`, `$0.50/run`).

---

## Roadmap

- ✅ **v0.1 – v1.0 (Core, FinOps, Multi-Provider, Brownfield & Production Hardening `PROD-001`–`PROD-015`)**: Multi-provider adapters (`OpenAI`, `Anthropic`, `Gemini`, `Azure OpenAI`, `Ollama`, `Mock`), Cedar policy engine (optional Rust `cedarpy`), Docker `iptables` sandboxes, TinyTroupe simulation, 180-sample golden datasets, 4-perspective multi-agent review, polyglot Python/TS/Go drift scanning, Git forensics & Strangler Fig CNM modularity, Kubernetes Helm v3 chart (Restricted PSS), 20 runbooks, 15 Chaos GameDays, and SRE rituals.
- ✅ **v1.1 – v1.2 (Waves 0–1 — Production Control Plane, Open Protocols & ReAct Build)**: Runnable ASGI composition root (`pvs serve`), durable multi-tenant HITL `DurableRunStore` (PostgreSQL HA + RLS + SQLite WAL + Alembic), 3-stage non-root `Dockerfile`, Cedar-governed MCP JSON-RPC 2.0 server/client, A2A Agent Cards & Tasks (`/.well-known/agent.json`), native Structured Outputs & Prompt Caching across providers, and iterative ReAct `BuildAgent` with unified diffs.
- ✅ **v1.5 (Wave 2 — Semantic Intelligence, Adaptive Routing & Evaluation Flywheel)**: `pgvector` HNSW semantic store, tenant/version/temporal-scoped `PromptCache`, domain-agnostic embedding theme clustering, Thompson Sampling `BanditRouter`, 4-layer SHA-256 tamper-evident `ContextManager` (OWASP ASI06), versioned `PromptRegistry`, calibrated `LLM-as-a-Judge`, and `PromptOptimizer`.
- ✅ **v2.0 – v3.0.1 (Waves 3–4, Async Durable Control Plane & Kernel Sandboxes)**: Signed GitHub Pre-Human PR Triage & Slack HITL webhooks, PostHog/Amplitude/BigQuery analytics connectors, Jira/Linear/GitHub Issues bidirectional sync, DORA AI 7-Capabilities + 10-panel Grafana dashboard, live OWASP ASI01/ASI04 `ToolOutputSanitizer`, OWASP ASI01–ASI10 automated CI Red-Teaming, EU AI Act + NIST AI RMF Governance Pack, background `DurableRunWorker` (`FOR UPDATE SKIP LOCKED`), W3C SSE streaming (`Last-Event-ID`), OAuth 2.1 dynamic JWKS, gVisor/Kata/E2B microVM sandboxes, and executable `PROD-015` SRE drills.
- ✅ **v3.1.0 – v4.0.0 (Internal Engineering Platform — AI-Native IDP)**: Squad & Repository governance catalog (`tier-1`/`tier-2`/`tier-3`), real PostgreSQL RLS session binding (`app.current_tenant`), Tier-1 dual-approval HITL quorum (`approver` + `appsec`, self-approval blocked), OIDC group mapping & lazy AWS Bedrock adapter, distributed multi-pod FinOps ledger (80% soft alerts / 100% HTTP `402` hard cap + HMAC-audited `platform_admin` overrides), unified `OrchestratedStageRunner`, Temporal.io durable `WorkflowEngine` + dedicated `pvs worker` CLI + IMDS-blocking EKS sandbox NetworkPolicy, closed-loop least-privilege GitHub App Draft PRs + signed Jira webhook trigger + Slack Tier-1 quorum & FinOps cards, monorepo Next.js App Router Engineering Portal (`web/`), and AWS EKS production Helm profile (`values-eks-production.yaml`).
- ✅ **v4.1.0 (Deep Audit Hardening, Portal UX Elevation & EKS Packaging Polish)**: Unified OIDC JWT / anonymous-dev auth on `/api/v1/audit/*` & GDPR, Entra ID/Okta standard OIDC `scope` preservation, PostgreSQL Alembic RLS `CREATE POLICY` parity, strict cross-tenant isolation & Tier-1 floor, HITL bypass guard on FinOps overrides, BFF Same-Origin CSRF + runtime CSP middleware + HTTP/2-safe SSE proxy, new `/catalog` Squads & Repos UI + Dashboard search/filters/onboarding + Dark/Light Backstage theme + Rich Artifact/Diff Inspector, Helm API/Worker/Web selector isolation & EKS `NetworkPolicy`/`ConfigMap`/`Secret` parity, one-command `docker-compose.yml`, and expanded CI gates.

- ✅ **v4.2.0 – v4.27.1 (Waves 1–7 — Frontier Security, Testing, Progressive Delivery, Distributed Orchestration, Optimization & Causal Outcomes)**: Adversarial prompt injection & hybrid ML secret detection (W1), golden datasets, VCR real integration, Pact v3 contracts & AWS deployment runbooks (W2), 15-SLO Prometheus/Grafana monitoring, Istio/Flagger canary & Feature Flag Service (W3), trajectory/behavioral eval, ReAct/Reflexion/ToT patterns & checkpointed harness (W4), Saga compensation, DAG workflow engine & 100%-coverage Cedar policy testing (W5), TinyTroupe 50-persona simulation, Experiment Design framework, L1–L4 prompt caching & Pareto/Thompson model routing (W6), complete 10/10 OWASP LLM Top 10 coverage, gVisor/Seccomp/AppArmor/Falco zero-trust sandbox & causal post-launch outcome measurement + `<7d` learning loops (W7).
- ✅ **v4.28.0 – v4.35.0 (Wave 8 Polish & Wave 9 Architectural Consolidation)**: Sphinx API portal + 52 examples, `pvs-diagnose` (54 checks + 20 runbooks), Radon/SQALE + `mutmut` quality gates, `pvs-repl` DevX suite, CFF 1.2.0 OSS maturity, `ConditionalStateMachine` + YAML `WorkflowDSL` (W8); Slim ASGI/Docker lazy boot, Prometheus latency histograms, EKS/gVisor parity & Alembic `006`–`008` (W9.1); unified `ModelGateway` (`$`/`$$`/`$$$` budget tiers), Cedar-enforced `EnhancedAgentLoop`, layered `ConditionalStateMachine → WorkflowEngine → SagaCoordinator`, non-blocking async SQLite stores, mounted `/api/v1/flags` + Next.js `/flags` BFF console (legacy `web_ui/` retired), unified `PVS-*` error catalog & `UnifiedOutcomeHub`, zero Grade-F complexity hotspots (`CC <= 40` repo-wide), and MI/debt trend blocking + multi-module mutation matrix (W9.2).

---

## Security, Contributing & License

- **Security Policy & Vulnerability Reporting**: [SECURITY.md](SECURITY.md) and [docs/SECURITY.md](docs/SECURITY.md)
- **Anthropic Claude Adapter & Extended Context Caching**: [docs/adapters/anthropic.md](docs/adapters/anthropic.md) · [ADR-008](docs/architecture/decisions/ADR-008-anthropic-caching.md) — supports Claude 3.5 Sonnet/Haiku & Claude 4 Sonnet/Opus (`invoke`, `chat`, `stream`, `embed`), automatic ephemeral `cache_control` (up to 90% read discount, 5-min TTL, `AnthropicCacheStats`), multimodal vision inputs, and graceful caching fallback.
- **Prompt Injection & Adversarial Security Testing (OWASP LLM01)**: [docs/security/prompt-injection-testing.md](docs/security/prompt-injection-testing.md) — 574-pattern JSONL catalog (`539` malicious + `35` benign controls), multi-layer `PromptInjectionDetector` (`IPromptInjectionDetector`), `InputValidator.detect_prompt_injection()`, and `pytest-benchmark` latency gates (`<1ms` typical, `<50ms` SLA). Run `pytest tests/security/test_prompt_injection.py -v`.
- **Hybrid Secret Detection & PII Anonymization (Presidio + spaCy)**: [docs/security/secret-detection.md](docs/security/secret-detection.md) · [Custom Recognizers](docs/security/custom-recognizers.md) — regex fast-path (`<1ms`) + Microsoft Presidio & `en_core_web_sm` NLP (`ISecretDetector`), 10 modular custom recognizers (OpenAI, Anthropic, AWS, GitHub, Stripe, contextual passwords, SSN, credit cards), and 145-sample SecretBench benchmark validation (`pytest tests/security/test_secretbench_evaluation.py -v -s`).
- **Golden Dataset Evaluation Framework & Regression Gate (W2-01)**: [Golden Dataset Guide](docs/testing/golden-dataset-guide.md) · [Eval Gate CI/CD](docs/testing/eval-gate-integration.md) · [Regression Detection](docs/testing/regression-detection.md) — 260-sample stratified JSONL dataset (`60%` happy path, `30%` edge cases, `10%` adversarial, 0 PII), 4 async judges (`correctness`, `relevance`, `coherence`, `safety`), Yates-corrected chi-square regression detection (`>5%` drop, `p < 0.05`), baseline/hash locking, and automated PR comments. Run `pytest tests/e2e/test_golden_regression.py -v`.
- **Real LLM Integration, VCR.py Replay & Pact v3 Contract Tests (W2-02)**: [Real Integration Guide](docs/testing/real-integration-tests-guide.md) · [VCR Cassettes](docs/testing/vcr-cassette-management.md) · [Pact v3 Contracts](docs/testing/contract-testing-guide.md) · [API Key Setup](docs/testing/api-key-setup.md) — 63 adapter VCR/parity/integrity tests across OpenAI, Anthropic, and Gemini (`43` sanitized YAML v1 cassettes, SHA-256 locked, `0` leaked secrets), Pact v3 wire-level contracts, and `pytest-benchmark` latency/throughput gates (`tests/benchmarks/test_adapter_performance.py`).
- **Consumer-Driven Pact v3 Contract Testing — All 6 LLM Adapters (W2-03)**: [Contract Testing Guide](docs/testing/contract-testing-guide.md) · [Pact Broker Setup](docs/testing/pact-broker-setup.md) · [Versioning Strategy](docs/testing/contract-versioning-strategy.md) · [Breaking-Change Detection](docs/testing/breaking-change-detection.md) — 6 sanitized Pact v3 contracts (`41` interactions across OpenAI, Anthropic, Gemini, Bedrock, Azure OpenAI, and Ollama), committed baseline snapshots, deep breaking-change detector (`0%` false positives across 10 non-breaking/additive scenarios), `tests/contracts/compatibility_matrix.json`, local `docker-compose.pact-broker.yml`, broker/verification CLI scripts (`scripts/{publish_contracts,verify_provider,update_compatibility_matrix,can_i_deploy}.py`), and `.github/workflows/contract-tests.yml` PR/nightly gates (`pytest tests/contracts/ -v -m "contract and not integration_real"`).
- **AWS Deployment Guide, Runbooks & ECS Fargate IaC (W2-04)**: [Comprehensive Deployment Guide](docs/DEPLOYMENT.md) · [Initial Deploy](docs/runbooks/deployment/01-initial-deployment.md) · [Upgrade](docs/runbooks/deployment/02-upgrade-deployment.md) · [Rollback](docs/runbooks/deployment/03-rollback-deployment.md) · [Disaster Recovery](docs/runbooks/deployment/04-disaster-recovery.md) · [Scaling](docs/runbooks/deployment/05-scaling.md) · [CIS Security Hardening](docs/runbooks/deployment/06-security-hardening.md) · [Monitoring](docs/runbooks/deployment/monitoring-setup.md) · [Troubleshooting (24 issues)](docs/runbooks/deployment/troubleshooting.md) — complete AWS ECS Fargate Terraform stack (`infrastructure/terraform/`), complementary to the enterprise AWS EKS stack (`deploy/terraform/`), plus OIDC GitHub Actions workflows (`.github/workflows/{infrastructure,deploy,rollback,backup}.yml`) and bootstrap/CIS audit helpers (`scripts/{setup-terraform-backend,validate-cis-benchmark}.sh`).
- **SLO/SLI Monitoring System with Prometheus, Grafana & AlertManager (W3-01)**: [SLO Guide](docs/monitoring/slo-guide.md) · [Error Budget Policy](docs/monitoring/error-budget.md) · [Alerting & Routing](docs/monitoring/alerting.md) · [Grafana Dashboards](docs/monitoring/grafana-dashboards.md) — 15 SHA-256-locked production SLOs (`config/slo/slo_definitions.yaml` across availability, latency, quality including inverted hallucination SLO, and business outcomes), async `SLOEngine` / `ErrorBudgetTracker` / `SLOAlertManager` (AlertManager v2 `/api/v2/alerts` with offline buffering), Prometheus recording/alerting rules (`config/prometheus/`), AlertManager routing (`config/alertmanager/alertmanager.yml`), 7 Grafana v39 dashboards (`dashboards/`, `111` panels), 15 per-SLO runbooks (`docs/runbooks/slo-*.md`), and CLI tools (`scripts/monitoring/`).
- **Progressive Delivery with Istio & Flagger Canary Deployments (W3-02)**: [Progressive Delivery Guide](docs/deployment/progressive-delivery-guide.md) · [Rollback Playbook](docs/deployment/rollback-playbook.md) · [Canary Configuration](docs/deployment/canary-configuration.md) — opt-in Flagger `Canary` (`5% → 25% → 50% → 100%`), W3-01-aligned Prometheus `MetricTemplate`s & `PrometheusRule` alerts, Istio `VirtualService` (with `x-canary-test: "true"` header override), `DestinationRule` (`LEAST_REQUEST`, mTLS, outlier detection), TLS `Gateway`, Grafana canary dashboard (`deploy/monitoring/grafana-canary-dashboard.json`), override scripts (`scripts/canary/`), and CI/CD workflows (`.github/workflows/{progressive-deploy,test-canary-e2e}.yml`).
- **Self-Hosted Feature Flag Service & Control Plane UI (W3-03 / Wave 9.2)**: [Quickstart](docs/feature_flags/quickstart.md) · [Admin UI Guide](docs/feature_flags/admin-ui-guide.md) · [Gradual Rollout Guide](docs/feature_flags/gradual-rollout-guide.md) · [Targeting Rules](docs/feature_flags/targeting-rules.md) · [API Reference](docs/feature_flags/api-reference.md) — LaunchDarkly-compatible `FeatureFlagClient` SDK with TTL/LRU local caching and stale-read fallback (`src/product_value_system/feature_flags/{cache,evaluator,analytics,store,client}.py`), mounted directly into the production FastAPI control plane at `/api/v1/flags` (`src/product_value_system/api/routes/feature_flags.py`, with standalone app `feature_flags_api.py` retained for backwards compatibility), PostgreSQL 14+ & Alembic migration `006_feature_flags.py`, strict config (`config/feature_flags.yaml`), Next.js 15 BFF console (`/flags` in `web/` using HttpOnly session cookies), and SLO-gated CLI runner (`scripts/gradual_rollout.py`).
- **Trajectory Evaluation Framework (W4-01)**: [Trajectory Evaluation Guide](docs/evaluation/trajectory-evaluation.md) — ReAct `Trajectory` / `TrajectoryStep` data model with compact JSON/JSONL roundtrip and EVO-012 `AgentTrajectory` bridge (`src/product_value_system/evaluation/trajectory.py`), opt-in `ContextVar`-isolated `TrajectoryRecorder` middleware (`ENABLE_TRAJECTORY_CAPTURE`, default `false`, hooked into `Harness.invoke_model()`), 4 pluggable rubric judges (`ReasoningQualityJudge`, `EfficiencyJudge`, `ErrorRecoveryJudge`, `CoherenceJudge`), weighted fault-tolerant `TrajectoryEvaluator` with 5 anti-pattern detectors (`Infinite loop`, `Excessive retries`, `Circular reasoning`, `Context loss`, `Irrelevant actions`), strict config (`config/trajectory_evaluation.yaml`), optional `expected_trajectory` schema field, and 50 synthetic reference trajectories plus 20 sample trajectories.
- **Cognitive Reasoning Pattern Library (W4-02 / ADR-007)**: [Pattern Library Guide](docs/agents/pattern-library.md) — pluggable `ContextVar`-isolated `ReActPattern`, `ReflexionPattern` (episodic self-reflection + sync/async verifier + `compute_trajectory_diff`), and `TreeOfThoughtsPattern` (`bfs` / `best_first` search with pruning) under `src/product_value_system/agents/patterns/`, sub-millisecond `PatternSelector` (100-task zero-PII fixture), unified `PatternOrchestrator` (`from_config()`, `"tot"` alias, timeout protection, W4-01 `TrajectoryRecorder` integration, safe fallback to `react`), strict `config/patterns.yaml` schema (`PatternsConfigFile`), optional `BaseAgent.select_reasoning_pattern()` hook, and reproducible `--mode simulated` / `--mode live` benchmark harness (`tests/benchmarks/pattern_comparison.py`).
- **Enhanced Agent Harness — Checkpoint/Restore, Memory & Quality Tracking (W4-03 / ADR-008)**: [Enhanced Harness Guide](docs/orchestration/enhanced-harness.md) — backward-compatible `EnhancedAgentLoop` (`src/product_value_system/harness/enhanced_harness.py`) preserving legacy `Harness` / `checkpoint.py` / `memory.py`, versioned SHA-256-verified `CheckpointManager` (`Time` / `Step` / `Event` / `Hybrid` strategies, `KeepRecent` / `TTL` / `Quota` / `Composite` cleanup, incremental diffs), framed `PVS1` `StateSerializer` (MessagePack default + JSON + auto gzip), pluggable `InMemoryStorage` / WAL-mode `SQLiteStorage` / lazy-imported `RedisStorage` backends, budget-enforced 3-tier `MemoryManager` (system + `OrderedDict` LRU working + cosine/lexical semantic memory with 4 pruning strategies and extractive summarizer fallback), sub-millisecond `QualityTracker` with W3-01 `PVSMetricsTelemetryAdapter` and early-stop/auto-disable guards, graceful degradation, and strict `config/enhanced_harness.yaml` schema (`EnhancedHarnessConfigFile`).
- **Behavioral Agent Evaluation Framework (W4-04 / ADR-008)**: [Behavioral Evaluation Guide](docs/evaluation/behavioral-evaluation.md) · [Optimization Playbook](docs/evaluation/optimization-playbook.md) — opt-in cross-trajectory behavioral analytics (`ENABLE_BEHAVIORAL_EVALUATION`, default `false`) built read-only on W4-01 trajectories: `ToolUsageAnalyzer` (frequencies, per-tool/context success, `p50`/`p95`/`p99` latencies, redundant-call detection, quantified recommendations), `ReasoningPatternDetector` (`exploratory` / `exploitative` / `hybrid`, 6 thought structures, 5 anti-patterns, Shannon stability, success correlation), `ErrorRecoveryEvaluator` (`retry` / `adapt` / `degrade` / `fail`, resilience score, recovery trend), `DecisionConsistencyChecker` (canonical state clustering, contradiction pairs, temperature sensitivity), `BehavioralRegressionDetector` (Mann-Whitney U & Kolmogorov-Smirnov tests, bootstrap mode, 30-day staleness warning), fault-tolerant `BehavioralEvaluator` (`>= 60%` analyzer quorum, `< 50 KiB` JSON profiles, top-5 ranked optimizations), strict `config/behavioral_evaluation.yaml` (`BehavioralEvaluationConfigFile`), and CI gate `scripts/behavioral_eval_gate.py`.
- **Saga Pattern for Distributed Workflows (W5-01 / ADR-009)**: [Saga Architecture Guide](docs/architecture/saga-pattern.md) · [Compensation Handbook](docs/architecture/compensation-handbook.md) · [Recovery Runbook](docs/operations/saga-recovery-runbook.md) — opt-in orchestration-based saga framework (`SAGA_ENABLED`, default `false`) under `src/product_value_system/orchestrator/`: thread-safe `SagaStateMachine` with LIFO compensation stack, `SagaCoordinator` (`backward` / `forward` / `mixed` recovery strategies, exponential-backoff retries, step timeouts, degraded-mode fallback + `sync_degraded_sagas()`, OpenTelemetry spans, `from_config()`, `execute_workflow_with_saga()`), `CompensationRegistry` with built-in handlers (`db.insert`, `db.update`, `file.create`, `api.call`, `agent.tool_call`, non-reversible `llm.call`), `IdempotencyStore` (10K LRU + optional SQLite WAL + 24h TTL), `SagaPersistence` (`memory`, SQLite WAL, lazy `asyncpg`/pool PostgreSQL with optimistic `version` locking), `SagaRecovery` (incomplete/zombie discovery, bounded concurrency, `force_compensate()` / `force_complete()`), optional `EnhancedAgentLoop.execute_with_saga()` hook, PostgreSQL migration `migrations/postgres/008_saga_tables.sql`, and strict `config/saga_configuration.yaml` (`SagaConfigurationConfigFile`).
- **Enhanced Workflow Engine (W5-02 / L6-ENH)**: [Enhanced Workflow Engine Guide](docs/orchestration/enhanced-workflow-engine.md) — adaptive DAG orchestrator under `src/product_value_system/orchestrator/` (`WorkflowEngine`, `Stage`, `WorkflowContext`, `WorkflowResult`, `WorkflowStageResult`, preserving legacy `state_machine.StageResult` and EVO-028 `ParallelExecutor`): `Condition` (`AND`/`OR`/`NOT` + 11 built-in predicates + error fallback), `BranchStage` (if-then-else) & `ChoiceStage` (switch/case), thread-safe `DynamicStageManager` (runtime add/remove/modify, 3-color DFS cycle rejection, topological layers, Graphviz DOT export), extended `ParallelExecutor` (`ParallelExecutionConfig`, `identify_independent_stages()`, `execute_parallel()` with semaphore bounds, error isolation & `fail_fast`, `fan_out_fan_in()`, sequential degradation), `RetryPolicy` (4 backoff curves + extensible registry + result predicates + thread-safe `CircuitBreaker`), `SkipPolicy` (`already_completed`, `low_priority_if`, `precondition_failed`, `metadata_flag_set`, `skip_if_stage_succeeded`), parameterized `WorkflowTemplate`s (`PrototypeWorkflow`, `MVPWorkflow`, `ProductionWorkflow`, `compose_templates()`, `TemplateRegistry`), W4-01 `TrajectoryRecorder` hooks, and strict `config/enhanced_workflow.yaml` (`enable_conditional_branching: true`, `enable_parallel_execution: false` safe defaults).
- **Cedar Policy Testing Framework (W5-03 / L3-ENH)**: [Cedar Policy Testing Guide](docs/security/cedar-policy-testing.md) — non-intrusive authorization QA suite targeting `policies/agent_authorization.cedar` (`// @version 1.0.0`, zero runtime logic changes): safe recursive-descent Cedar parser/evaluator (`src/product_value_system/policy/cedar_parser.py`, zero `eval()`), `PolicyCoverageAnalyzer` (dual-outcome True/False condition tracking, line annotation, JSON/HTML artifacts, `100%` coverage gate via `scripts/check_policy_gates.py`), `PolicyTestGenerator` (`CedarSchema` Hypothesis strategies, `@invariant`, edge-case fuzzer), `PolicyVersionManager` (SemVer `// @version` enforcement, golden-dataset breaking-change diffing, Markdown changelogs, git lineage), `240`-case zero-PII golden regression dataset (`tests/policy/fixtures/golden_authorization_decisions.jsonl`), fluent utilities (`tests/policy/policy_test_utils.py`), strict `config/policy_testing.yaml` (`PolicyTestingConfigFile`), and CI enforcement in `.github/workflows/policy-validation.yml`.
- **TinyTroupe Synthetic Customer Simulation (W6-01 / CAP-001)**: [TinyTroupe Integration Guide](docs/simulation/tinytroupe-integration.md) · [Persona Creation Guide](docs/simulation/persona-creation-guide.md) · [Scenario Design Guide](docs/simulation/scenario-design-guide.md) · [Realism Validation](docs/simulation/realism-validation.md) — extends EVO-009 simulation (`src/product_value_system/simulation/`) with `PersonaManager` and **50 diverse, zero-PII customer personas** (5 age decades, exact 20%/50%/30% income, 30%/50%/20% tech fluency, 4 global regions, `entropy = 5.52`, `max_pairwise_similarity = 0.30`), `TinyTroupeIntegration` (optional `tinytroupe` extra + LLM adapter routing + retries/timeouts + `$0` deterministic offline fallback + W4-01 `TrajectoryRecorder` hooks), extended `ScenarioRunner` + **50 YAML scenarios across 6 categories** (`feature_validation`, `usability_testing`, `value_proposition`, `edge_cases`, `group_decision`, `accessibility`), `RealismEvaluator` (4 weighted realism metrics, hallucination/inconsistency detection, KL-divergence baseline comparison), `ValidationAgent` (`src/product_value_system/agents/validation_agent.py`), `DiscoveryAgent.get_synthetic_insights()`, `ProductValidator` (`validate()` & `compare_concepts()`), and opt-in `config/simulation.yaml` (`tinytroupe.enabled: false` default).
- **Experiment Design Framework (W6-02 / CAP-004)**: [Experiment Design Guide](docs/product/experiment-design-guide.md) — extends EVO-016 experimentation (`src/product_value_system/experiment/`) with exact `scipy.stats` `PowerAnalysis` (`t_test`, `paired_t_test`, `z_test_proportions`, `chi_square`; `108/108` R `pwr` reference scenarios within `0.1%`), vectorized `StratifiedSampler` (proportional + Neyman optimal allocation, holdout splits, chi-square/t-test balance diagnostics, `< 1s` on 1M rows), `StatisticalTests` (Welch/Student t-test, proportion z-test, chi-square, Bonferroni/Benjamini-Hochberg, Lan-DeMets sequential alpha spending, Bayesian Beta-Binomial & NIG t-test + async wrappers), sub-millisecond `BanditAllocator` (Thompson Sampling binary/Gaussian, UCB1, Epsilon-Greedy decay, delayed rewards), `ExperimentDesignFramework` (design validation, YAML/JSON export, W3-01 SLO guardrails), `MLflowExperimentTracker` (Databricks MLflow + async non-blocking queue + local JSONL/HTML fallback), and strict `config/experiment_config.yaml` (`ExperimentConfigFile`).
- **Multi-Tier Prompt Caching System (W6-03 / PERF-001)**: [Prompt Caching Architecture Guide](docs/performance/prompt-caching.md) — extends EVO-025 caching (`src/product_value_system/caching/`) with a 4-tier hierarchy: `L1MemoryCache` (`OrderedDict` LRU, `< 5ms`), `L2DiskCache` (2-level prefix sharding + gzip level 6 + ENOSPC quota eviction, `< 20ms`), `RedisCache` (L3 distributed pool, `get_many`/`set_many` pipelining, `>10KB` gzip compression, exponential retries, `< 50ms`), `SemanticCache` (L4 384-dim cosine similarity `>= 0.95`, `pgvector` HNSW DDL + vectorized local fallback + L1 embedding cache, `< 100ms`), `OptimizedCache` facade (write-through, read-repair promotion, `warm_from_file()`, cost-savings telemetry), `CacheInvalidator` (exact, glob, `re:` regex, TTL, lifecycle events), `CachedLLMAdapter` / `LLMAdapter` (`src/product_value_system/adapters/llm_adapter.py`), CLI (`python -m product_value_system.caching clear|stats`), and backward-compatible `config/caching.yaml` (L1/L2 ON, L3/L4 opt-in OFF).
- **Advanced Model Routing Framework (W6-04 / PERF-002 / COST-001)**: [Advanced Routing Guide](docs/routing/advanced-routing.md) · [Routing Algorithms Deep-Dive](docs/routing/routing-algorithms.md) — extends EVO-026 routing (`src/product_value_system/routing/`) with `TaskComplexityAnalyzer` (`SIMPLE`/`MEDIUM`/`COMPLEX` 0–100 heuristic scoring `< 5ms` p95 + optional LLM fallback), `QualityPredictor` (Bayesian shrinkage + calibrated 95% confidence intervals + online feedback updates), `CostOptimizer` (3D Pareto frontier over quality/cost/latency + constrained cheapest & weighted selection), `ThompsonSamplingRouter` (contextual Beta-Bernoulli bandit with cold-start `min_samples_per_model`, epsilon-greedy fallback, atomic JSON persistence, and regret tracking), `ModelRegistry` (versioning, sliding-window health checks, and 50% circuit breaker), `AdvancedRouter` (5 strategies: `complexity`, `cost_optimized`, `bandit`, `cascade`, `pareto`; max-2-fallback escalation; A/B testing with z-test reporting; strict Pydantic v2 YAML policy loader in `config/routing/*.yaml` with hot-reload), opt-in `ENABLE_ADVANCED_ROUTING` (default OFF) integration in `LLMAdapter` & `Harness`, and `PVSMetrics.record_routing_decision()` (`> 65%` cost reduction and `< 5%` quality degradation vs. always-use-best baseline on offline validation sets).
- **Complete OWASP LLM Top 10 Coverage — 10/10 Controls (W7-01 / SEC-003, SEC-004, SEC-005, SEC-010)**: [Complete OWASP Guide](docs/security/owasp-llm-top-10-complete.md) · [Data Poisoning (LLM03)](docs/security/data-poisoning-defense.md) · [Supply Chain (LLM05)](docs/security/supply-chain-security.md) · [Misinformation (LLM09)](docs/security/misinformation-mitigation.md) · [Model Theft (LLM10)](docs/security/model-theft-protection.md) — completes 100% OWASP LLM Top 10 coverage in `src/product_value_system/security/` with `DataPoisonDetector`/`TrainingDataValidator`/`SecureTrainingPipeline` (KS/KL divergence, IsolationForest, label consistency, BadNets triggers, SHA-256 dataset hashing), `SBOMGenerator` (CycloneDX 1.4 via `importlib.metadata`)/`DependencyScanner`/`ModelProvenanceTracker` (CVE scanning, lockfile pin audit, pickle-format blocking), `ConfidenceCalibrator`/`HallucinationDetector`/`MisinformationGuard` (temperature scaling, linguistic uncertainty, source-grounded claim checks), `ExtractionDetector`/`QueryPatternAnalyzer`/`ModelWatermarker` (sliding-window volume/exploration detection, graduated blocking, HMAC-SHA256 output watermarks), unified `OWASPCompleteController`, and CLI `python -m product_value_system.security.owasp_coverage_report`.
- **Zero-Trust Sandbox Architecture — gVisor, Seccomp, AppArmor/SELinux & Falco (W7-02 / SEC-009)**: [Zero-Trust Sandbox Architecture](docs/security/zero-trust-sandbox-architecture.md) · [gVisor Operations](docs/security/gvisor-operations.md) · [Security Testing Guide](docs/security/security-testing-guide.md) · [Incident Response Runbook](docs/security/incident-response-runbook.md) — extends `deploy/helm/product-value-system/` with opt-in `values-security-enhanced.yaml`, `RuntimeClass` `gvisor` (`runsc` + `150Mi`/`150m` overhead), hardened `deployment-secure.yaml` (UID/GID `65534`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, `allowPrivilegeEscalation: false`, `host* = false`, SELinux MCS `s0:c123,c456`), least-privilege `service-account-limited.yaml`, deny-by-default `ai-agent-strict.json` Seccomp profile (`SCMP_ACT_ERRNO`, 0 escape syscalls), `ai-agent-strict` AppArmor profile, zero-trust `NetworkPolicy` (blocking AWS IMDS `169.254.169.254/32` & RFC1918 + Istio `STRICT` mTLS), 6 AI-specific Falco runtime detection rules + `modern_ebpf` DaemonSet, operational scripts (`install-gvisor.sh`, `apply-security-profiles.sh`, `test-sandbox-isolation.sh`), and Python policy-as-code auditor (`src/product_value_system/sandbox/zero_trust.py`).
- **Outcome Measurement System — Causal Attribution, Learning Loops & ROI (W7-03 / CAP-003)**: [Outcome Measurement Guide](docs/product/outcome-measurement-guide.md) · [Attribution Methods](docs/product/attribution-methods.md) · [Learning Loop Operations](docs/product/learning-loop-operations.md) — maps all 8 AI use cases to polarity-aware post-launch outcomes (`src/product_value_system/outcomes/outcome_definitions.py`), automates 30/60/90-day tracking with SQLite/PostgreSQL persistence (`outcome_tracker.py`, `deploy/migrations/008_create_outcome_tables.sql`, `migrations/postgres/009_create_outcome_tables.sql`), implements 4 quasi-experimental causal estimators with automatic selection (`PSM`, `DiD`, `RDD`, `ITS` in `attribution_model.py`), runs closed-loop `<7-day` parameter/prompt/model auto-tuning (`learning_loop.py`), integrates async Jira & Mixpanel outcome connectors (`src/product_value_system/integrations/{jira,mixpanel}_integration.py`), and exposes executive ROI, Prometheus metrics, and a Grafana v39 dashboard (`src/product_value_system/analytics/outcome_dashboard.py`, `monitoring/grafana/dashboards/outcomes_roi.json`).
- **Comprehensive Sphinx API Documentation Portal & 52 Executable Examples (W8-01 / DOC-002 / DEVX-001)**: [Sphinx Portal Index](docs/index.rst) · [5-Minute Getting Started](docs/getting-started.rst) · [API Reference (8 Layers)](docs/api/index.rst) · [Integration Guides](docs/guides/index.rst) · [52 Executable Examples](docs/examples_index.rst) — Sphinx autodoc/napoleon/viewcode/typehints/copybutton/MyST portal (`docs/conf.py`, `docs/Makefile`, `.readthedocs.yml`), `93` auto-documented public API classes across 8 layers, `>98%` `interrogate` docstring coverage across `src/product_value_system/`, 52 CI-executed `$0` code examples (`docs/examples/`), documentation test suites (`tests/docs/`), and GitHub Pages CI/CD pipeline (`.github/workflows/docs.yml`).
- **Advanced Troubleshooting System & Diagnostic CLI `pvs-diagnose` (W8-02 / DOC-003 / DEVX-001)**: [Troubleshooting Hub](docs/troubleshooting/index.md) · [Quick Reference](docs/troubleshooting/quick_reference.md) · [Emergency Procedures](docs/troubleshooting/emergency_procedures.md) — `pvs-diagnose` CLI (`click` + `rich`, `--category`, `--verbose`, `--json`, `--fix`, `--timeout`, `--live`, `explain "<err>"`, POSIX exit codes `0`/`1`/`2`), **54 isolated read-only health checks** across 6 categories (`adapter`, `network`, `config`, `integration`, `performance`, `dependency`), 12-pattern automated **Root Cause Analysis (`RootCauseAnalyzer`)** with Wave 5 telemetry correlation, prioritized copy-paste **Remediation Engine (`RemediationEngine`)**, **55-entry actionable error catalog** (`ActionableError` + backward-compatible `ModelError`/`AuthenticationError` hints), **20 Google SRE troubleshooting runbooks** (`docs/troubleshooting/runbooks/`), Sphinx API page (`docs/api/diagnostics.rst`), and `.github/workflows/diagnostics.yml` CI workflow.
- **Code Complexity, SQALE Technical Debt & Mutation Testing (W8-03 / TEST-005 / TEST-006)**: [Metrics Hub](docs/metrics/index.md) · [Complexity Guide](docs/metrics/complexity_guide.md) · [Mutation Testing Guide](docs/metrics/mutation_testing_guide.md) · [Refactoring Playbook](docs/metrics/refactoring_playbook.md) · [Quality Gates Policy](docs/metrics/quality_gates.md) — Radon McCabe cyclomatic complexity + recursive SonarSource cognitive complexity (`ComplexityTracker`), Maintainability Index & Halstead metrics (`MaintainabilityAnalyzer`), SQALE debt quantification (`TechnicalDebtCalculator`), baseline trend ratchet (`TrendTracker` + `config/quality_baseline.json`), Matplotlib/HTML complexity dashboard (`scripts/generate_complexity_report.py`), `mutmut` `>=75%` mutation testing gate (`scripts/generate_mutation_report.py`, `.mutmut-config.py`, `.radon.cfg`), top-5 Grade-F complexity hotspots refactored to `CC <= 15` (`Harness.invoke_model`, `MLSecretDetector._score_with_ml_classifier`, `SlackHITLHandler.handle_interaction`, `AdvancedRouter._route_sync`, `EnhancedAgentLoop.run`), and `.github/workflows/quality_metrics.yml`.
- **Enhanced Developer Experience (DevX) Tooling (W8-04 / DEVX-001)**: [Onboarding Hub](docs/onboarding/index.md) · [Dev Setup](docs/onboarding/dev_environment_setup.md) · [Architecture Walkthrough](docs/onboarding/architecture_walkthrough.md) · [First Contribution](docs/onboarding/first_contribution.md) · [Day-1 Checklist](docs/onboarding/checklist.md) — interactive `pvs-repl` shell (13 commands, tab completion, persistent history, W8-02 `health` integration, `tools/pvs-debug`, `tools/pvs-dev`), `StateInspector` (agent/workflow/config/redacted LLM payload inspection), `TelemetryViewer`, `WorkflowReplayer` with RCA hints, Rich `ActionableError` + 55-entry `DEVX_ERROR_TEMPLATES` catalog (`src/product_value_system/devx/`), one-command setup (`scripts/setup_dev_env.sh`, `scripts/validate_dev_env.py`, `scripts/generate_api_key_config.py`), PEP 561 `py.typed`, and complete VSCode configuration (`.vscode/{settings,extensions,launch,tasks}.json`).
- **Open Source Maturity & Academic Citation Package (W8-05 / CAP-006 / CAP-007)**: [Contributing Guide](CONTRIBUTING.md) · [Code of Conduct (CC 2.1)](CODE_OF_CONDUCT.md) · [Governance](.github/GOVERNANCE.md) · [CITATION.cff](CITATION.cff) · [Community Hub](docs/community/index.md) · [Maintainer Hub](docs/maintainers/index.md) — 5 GitHub issue templates + private security routing (`.github/ISSUE_TEMPLATE/`), PR checklist template (`.github/PULL_REQUEST_TEMPLATE.md`), CFF 1.2.0 citation + `.zenodo.json` DOI metadata, GitHub Actions community automation (`stale.yml`, `greet-new-contributors.yml`, `community-health.yml`), and automated community health validation tests (`tests/community/`).
- **Contributing & Community**: [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), [Governance](.github/GOVERNANCE.md), [Community Hub](docs/community/index.md), and [Maintainer Guides](docs/maintainers/index.md)
- **Changelog & Release Notes**: [CHANGELOG.md](CHANGELOG.md) and [RELEASE_NOTES.md](RELEASE_NOTES.md)
- **License**: Distributed under the **[Apache License 2.0](LICENSE)**.

---

## Citation

If you use the **AI-Native Product Value System** in academic research, architecture studies, or engineering work, please cite it using [CITATION.cff](CITATION.cff) (or click **"Cite this repository"** on GitHub):

**BibTeX**:

```bibtex
@software{ProductValueSystem2026,
  author  = {{AI-Native Product Value System Contributors}},
  title   = {AI-Native Product Value System},
  year    = {2026},
  version = {4.35.0},
  license = {Apache-2.0},
  url     = {https://github.com/vfcarida/AI-Native-Product-Value-System}
}
```

**APA**:

> AI-Native Product Value System Contributors. (2026). *AI-Native Product Value System* (Version 4.35.0) [Computer software]. https://github.com/vfcarida/AI-Native-Product-Value-System

**MLA**:

> AI-Native Product Value System Contributors. *AI-Native Product Value System*. Version 4.35.0, 2026, https://github.com/vfcarida/AI-Native-Product-Value-System.

For versioned Zenodo DOIs once published on GitHub Releases, see [Release Process & Zenodo DOI](docs/maintainers/release_process.md).

---

**Last Updated**: 2026-12-18
