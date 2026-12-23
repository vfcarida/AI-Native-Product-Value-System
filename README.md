# AI-Native Product Value System

<div align="center">

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Next.js 15 + TypeScript](https://img.shields.io/badge/portal-Next.js%2015%20%2B%20TS%20Strict-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)](web/package.json)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache--2.0-2F855A?style=for-the-badge)](LICENSE)
[![Release v7.0.0](https://img.shields.io/badge/release-v7.0.0-1D4ED8?style=for-the-badge)](CHANGELOG.md)
[![Cedar Policy Sync](https://img.shields.io/badge/Cedar%20Policy%20Sync-100%25%20(25%2F25)-6B46C1?style=for-the-badge)](docs/POLICY_SYNC.md)
[![OWASP LLM 10/10 + gVisor](https://img.shields.io/badge/security-OWASP%20LLM%2010%2F10%20%2B%20gVisor-2B6CB0?style=for-the-badge)](SECURITY.md)

**A self-hosted Internal Engineering Platform (Agentic IDP) and deterministic control plane that wraps probabilistic AI coding and product agents in Zero-Trust BFF auth, Cedar authorization, PostgreSQL 16 FORCE RLS, FinOps caps, and post-launch causal outcome learning.**

[Quick Start](#quick-start-2-min-0-offline) • [Comparison](#why-pvs-comparison-matrix) • [Architecture](#architecture) • [Benchmarks](#empirical-benchmarks) • [Open Core vs Enterprise](#open-core-vs-enterprise-boundary) • [Docs](#diataxis-documentation-hub) • [Citation](#citation)

</div>

![AI-Native Product Value System v7.0.0 Architecture](docs/assets/architecture-overview.svg)

---

## Quick Start (`< 2 min`, `$0` Offline)

Run full diagnostics, FinOps routing, and a governed value-stream workflow locally with **zero external API keys**.

### Direct Python & Node.js CLI

```bash
git clone https://github.com/vfcarida/AI-Native-Product-Value-System.git
cd AI-Native-Product-Value-System
pip install -e ".[dev]"

# 1. Verify Python 3.12+, all 27 YAML config contracts, 8 JSON schemas & Cedar policy parity
python -m product_value_system doctor --repo-root .

# 2. Run a deterministic $0 greenfield value stream (Discovery -> Spec -> Review -> Build)
python -m product_value_system run examples/greenfield/problem_payment_flow.yaml

# 3. Start the FastAPI Control Plane (:8000) and Next.js 15 Zero-Token Portal (:3000)
python -m product_value_system serve --allow-anonymous-dev
cd web && npm ci && npm run dev
```

### Using Make (Recommended)

> **Platform Note**: Native on Linux and macOS; on Windows use PowerShell (`./scripts/setup_dev_env.ps1` and `./scripts/dev-platform.ps1`) or WSL.

```bash
make dev-setup          # Install editable deps, initialize .env & install pre-commit secret hooks
make demo USE_MOCK=1    # Execute offline $0 greenfield demo
make platform-up        # Launch PostgreSQL 16 (pgvector), Redis, API, Worker & Web Portal
make help               # List all documented developer, security, and release targets
```

---

## Why PVS? (Comparison Matrix)

Most AI coding tools optimize *code generation* while leaving governance, multi-tenant data isolation, FinOps spend limits, and post-launch ROI verification outside the loop. PVS combines an **Internal Developer Platform** with a **deterministic agentic control plane**:

| Capability | **PVS v7.0.0** (Apache-2.0) | Backstage | Port.io | OpenHands | AWS Bedrock AgentCore |
|---|---|---|---|---|---|
| **Software Catalog, Scorecards & Self-Service** | Built-in (`27` Next.js 15 routes, Blueprints, Scorecards, Automations) | Plugin ecosystem | SaaS core | No | No |
| **Zero-Token AEAD BFF + OIDC PKCE + Strict CSRF** | Built-in (`AES-256-GCM`, JWKS `RS256`/`ES256`, fail-closed proxy) | Custom auth plugins | Managed SaaS | Basic auth | AWS IAM / Cognito |
| **Deterministic Agent Policy & Taint Guards** | Cedar (`25/25` sync), Dual-HITL Quorum, CaMeL taint, AST anti-shortcut | No | Workflow approvals | Sandbox focus | Cloud guardrails |
| **Multi-Tenant Isolation** | PostgreSQL 16 `FORCE RLS` across `51` tables (unified `asyncpg`) | DB plugin dependent | Managed SaaS | Per-session container | AWS account / VPC |
| **FinOps Routing, Caching & Hard Caps (`402`)** | Thompson Bandit + L1–L4 Cache + Redis Lua caps + 6 LLM providers | No | No | Model selector | AWS Bedrock billing |
| **Post-Launch Causal Outcomes & Learning Loops** | PSM/DiD/RDD/ITS attribution + Outermost `AGENTS.md` Rule Compiler | No | No | No | Tracing only |
| **Deployment Model** | 100% self-hosted (Local SQLite, Compose, Helm + gVisor, Terraform EKS) | Self-hosted | SaaS-first | Self-hosted / Cloud | AWS-managed |

---

## Architecture

![Governed AI Product Value Stream Lifecycle](docs/assets/control-plane-flow.svg)

```mermaid
flowchart TB
    User["Engineers, PMs & AppSec (Web Portal / CLI / GitHub / Slack)"]
    Portal["Next.js 15 Portal (27 Routes) + Zero-Token AEAD BFF"]
    API["FastAPI Control Plane (166 Paths) + Open-Core Ports"]
    Gov["Cedar 25/25 + Dual-HITL Quorum + CaMeL Taint + DNS SSRF Guard"]
    GW["ModelGateway (Bandit Router + L1-L4 Cache + 6 Providers)"]
    Exec["Durable Workers (Temporal / Local) + gVisor Kernel Sandboxes"]
    Data["PostgreSQL 16 (51 FORCE RLS Tables, asyncpg) + Redis Multi-Pod"]
    Obs["OTel GenAI SemConv + Prometheus/Grafana + HMAC Audit + DORA/SPACE"]

    User --> Portal
    User --> API
    Portal --> API
    API --> Gov
    API --> Data
    API --> Exec
    Exec --> GW
    Exec --> Data
    API --> Obs
    Exec --> Obs
```

**Architecture Legend**: All browser traffic authenticates via AES-256-GCM `HttpOnly` cookies in the Next.js BFF (zero client-side bearer tokens) and proxies exclusively to allowlisted FastAPI paths. Every agent, MCP tool, and harness action is gated by Cedar policies, FinOps hard caps, and human-only merge rules (`draft=True` PRs).

### Executable Python SDK Example

```python
import asyncio
from product_value_system import validate_all_configs
from product_value_system.routing.advanced_router import AdvancedRouter

# 1. Fail-fast validation across all 27 strict config/*.yaml contracts
report = validate_all_configs("config", expand_env=True)
assert report.is_valid, report.errors

# 2. Complexity-aware FinOps model routing (offline $0 heuristic)
decision = asyncio.run(
    AdvancedRouter().route("Extract HTTP status codes from this log line.")
)
print(f"Routed -> {decision.selected_model} (tier={decision.complexity.tier.value})")
```

---

## Verified Platform Snapshot (`v7.0.0`)

Every count below is measured directly against the repository at release `v7.0.0`:

| Dimension | Verified Measurement |
|---|---|
| **Backend & API Surface** | `47` Python packages under `src/product_value_system/`, `166` OpenAPI 3.x paths (`web/openapi.json`), `29` `pvs` CLI subcommands |
| **Contracts & Persistence** | `27` Pydantic strict YAML configs (`config/`), `8` JSON Schema 2020-12 contracts (`schemas/`), `18` Alembic migrations (`000 -> 017`) enforcing `FORCE ROW LEVEL SECURITY` on `51` multi-tenant tables via unified `asyncpg` |
| **Web Portal (`web/`)** | `27` Next.js 15 App Router pages with `pt-BR`/`en` i18n parity, WCAG 2.1 AA contrast, Vitest unit suite + Chromium Playwright E2E (local + real OIDC PKCE) |
| **Security & Supply Chain** | `25/25` Cedar policy parity, `10/10` OWASP LLM Top 10 controls, 100% SHA-pinned GitHub Actions, OpenSSF Scorecard, gVisor (`runsc`) + Seccomp/AppArmor/Falco Helm profile |
| **Code Health** | `0` Grade-F / `0` Grade-E functions repo-wide (`max CC <= 25`, new/modified `CC <= 15`), `>90%` docstring coverage (`interrogate`), Slim ASGI Boot (`0` heavy ML imports at startup) |

---

## Empirical Benchmarks

Measured deterministically at **$0.00 external API cost** on `2026-12-23` (Python `3.12.10`, Windows 11, 8 logical CPUs, `200` iterations) via `python scripts/run_benchmarks.py --markdown-out docs/BENCHMARKS.md`. Full methodology in [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

| Subsystem | Metric | Measured Result | Tail Latency (p95 / p99) |
|---|---|---:|---:|
| **Cedar Policy Engine** | Auth throughput & warm cache speedup | **21,960 eval/s** (`33.1x` warm init) | `0.0626 ms` / `0.5370 ms` |
| **Hybrid Secret Detector** | 17K-token clean doc scan (`0` FP, `2/2` probes) | **44.82 ms** p50 (`0` FP) | `64.43 ms` / `64.43 ms` |
| **Prompt Cache (L1 Memory)** | Exact-match lookup latency | **0.0159 ms** p50 (`60%` proj. savings) | `0.0408 ms` / `0.0528 ms` |
| **Prompt Cache (L2 SQLite WAL)** | Persistent WAL lookup latency | **0.623 ms** p50 | `0.855 ms` / `1.244 ms` |
| **Complexity Model Router** | Routing throughput & FinOps savings | **1,758 req/s** (**90.8%** vs. flagship) | `0.9148 ms` / `1.4884 ms` |
| **Parallel Agent Orchestrator** | 6-agent DAG (`4` concurrent reviewers) | **1.99x** (**49.6%** faster) | `140.0 ms` vs `278.0 ms` seq |
| **Brownfield Modularity** | Clauset-Newman-Moore (60-file monolith) | **Q = 0.7336** (`4` domains detected) | `16.91 ms` total |

---

## Open Core vs. Enterprise Boundary

PVS follows a clean dual-track **Apache-2.0 Open Core** design with pure-stdlib protocol seams in `src/product_value_system/core/ports.py` ([ADR-0009](docs/adr/ADR-0009-open-core-protocol-seams.md)):

| Layer | Apache-2.0 Open Core (Included) | Enterprise Extension Seam (`core/ports.py`) |
|---|---|---|
| **Identity & Auth** | OIDC PKCE + JWKS (`RS256`/`ES256`), API keys, local dev session | `AuthPort` — custom SAML/SPIFFE/mTLS identity resolvers |
| **Policy & Governance** | Cedar `PolicyEngine` (`25/25` sync), Tier-1 dual-HITL quorum | `PolicyPort` — external PDP / centralized enterprise Cedar bundles |
| **Audit & Compliance** | HMAC-SHA256 SQLite/PostgreSQL audit trail, EU AI Act export | `AuditPort` — SIEM streaming, WORM object-lock / immutable ledgers |
| **Runtime & Edition** | Full 27-route portal, 51-table `FORCE RLS`, Helm + Terraform EKS | `EditionConfig` (`community` / `enterprise` capability manifest) |

---

## Known Limitations & Explicit Non-Goals

- **Optional Rust Cedar & Kernel Sandboxes**: `PolicyEngine` uses in-process `cedarpy` when installed (`pip install -e ".[cedar]"`), falls back to the `cedar` CLI, or executes the 100%-parity Python evaluator. Live Docker/gVisor/Kata sandboxes require the corresponding container runtime on the host or EKS node group.
- **Offline Mock Suite vs. Live LLM Variance**: Default CI runs deterministically at `$0` via `MockModelAdapter` and replay fixtures. Live LLM checks require explicit opt-in (`RUN_REAL_INTEGRATION_TESTS=1`, hard cap `$0.05/test`, `$0.50/run`).
- **Not Developer Surveillance or Autonomous Production Merging**: DevX SPACE/DORA telemetry enforces `aggregate_only: true` (including DORA Deployment Rework Rate). Autonomous agents strictly open `draft=True` pull requests; human review and quorum approval remain mandatory.

---

## Diataxis Documentation Hub

| Quadrant | Start Here |
|---|---|
| **Tutorials (Learn)** | [2-Minute Quickstart](docs/tutorials/quickstart.md) · [Developer Onboarding Hub](docs/onboarding/index.md) · [52 Executable Examples](docs/examples_index.rst) |
| **How-To Guides (Build & Operate)** | [Enterprise OIDC, FORCE RLS & Redis](docs/how-to/enterprise-sso-rls.md) · [AWS EKS Bootstrap](docs/operations/eks-bootstrap-and-deploy.md) · [Troubleshooting & `pvs-diagnose`](docs/troubleshooting/index.md) · [Terraform EKS Stack](deploy/terraform/README.md) |
| **Reference (Look Up)** | [All 29 `pvs` CLI Commands](docs/reference/cli/commands.md) · [Sphinx API Portal](docs/index.rst) · [Testing Guide](tests/README.md) · [Empirical Benchmarks](docs/BENCHMARKS.md) |
| **Explanation (Understand)** | [Architecture & Open-Core Seams](docs/explanation/architecture-and-open-core.md) · [Architecture Guide](docs/ARCHITECTURE.md) · [ADR Index (`ADR-0001`–`0009`)](docs/adr/README.md) · [OWASP LLM 10/10](docs/security/owasp-llm-top-10-complete.md) |

---

## Security, Governance & Contributing

- **Security Policy**: [SECURITY.md](SECURITY.md) (`48h` initial triage, private coordinated disclosure)
- **Governance & Community**: [GOVERNANCE.md](GOVERNANCE.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [CHANGELOG.md](CHANGELOG.md)
- **License**: Distributed under the [Apache License 2.0](LICENSE).

---

## Citation

If you use the **AI-Native Product Value System** in academic research, architecture studies, or engineering benchmarks, please cite it using [CITATION.cff](CITATION.cff):

**BibTeX**:

```bibtex
@software{ProductValueSystem2026,
  author  = {{AI-Native Product Value System Contributors}},
  title   = {AI-Native Product Value System},
  year    = {2026},
  version = {7.0.0},
  license = {Apache-2.0},
  url     = {https://github.com/vfcarida/AI-Native-Product-Value-System}
}
```

**APA**:

> AI-Native Product Value System Contributors. (2026). *AI-Native Product Value System* (Version 7.0.0) [Computer software]. https://github.com/vfcarida/AI-Native-Product-Value-System

**MLA**:

> AI-Native Product Value System Contributors. *AI-Native Product Value System*. Version 7.0.0, 2026, https://github.com/vfcarida/AI-Native-Product-Value-System.
