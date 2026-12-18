# Architecture Walkthrough (8 Platform Layers)

This guided tour maps the codebase layout under `src/product_value_system/` so new contributors can locate any module in seconds.

## End-to-End Lifecycle Flow

```text
Intake (Portal / Jira / CLI)
  -> Discovery & Evidence (agents/, simulation/, experiment/)
  -> Executable Spec (spec_kit/)
  -> 4-Perspective Review & Tier-1 HITL Quorum (integrations/slack_hitl.py, policy/)
  -> Sandboxed Build & Draft PR (harness/, orchestrator/, sandbox/)
  -> Progressive Release & SLO Monitoring (feature_flags/, monitoring/, observability/)
  -> Post-Launch Causal Outcome Learning (outcomes/, analytics/)
  -> Diagnostics, Complexity & DevX Tooling (diagnostics/, metrics/, devx/)
```

## Directory Map

| Layer | Key Packages | Responsibility |
| :--- | :--- | :--- |
| **1. Core & Product** | `spec_kit/`, `agents/`, `outcomes/`, `experiment/`, `simulation/` | Specs, specialized agents, TinyTroupe personas, A/B power/bandits, causal ROI |
| **2. Orchestration** | `orchestrator/`, `harness/`, `workflows/`, `agents/patterns/` | State machine, DAG workflow engine, Saga compensation, ReAct/Reflexion/ToT, checkpoints |
| **3. Adapters & FinOps** | `adapters/`, `caching/`, `routing/`, `finops/` | 7 LLM adapters (Anthropic, OpenAI, Gemini, Bedrock, Azure, Ollama, Mock), L1–L4 cache, Pareto/Thompson routing |
| **4. Security & Sandbox** | `security/`, `policy/`, `sandbox/`, `compliance/` | OWASP LLM 10/10, Presidio ML secret detection, Cedar policy engine, gVisor/Seccomp/Falco |
| **5. Evaluation** | `evaluation/`, `validation/` | 260-sample golden datasets, trajectory & behavioral analytics, statistical gates |
| **6. Observability & Metrics** | `observability/`, `monitoring/`, `metrics/`, `analytics/` | OpenTelemetry tracing, 15 SLOs, SPACE/DORA DevX, Radon complexity & SQALE debt |
| **7. Control Plane & Delivery** | `api/`, `feature_flags/`, `persistence/`, `integrations/` | FastAPI control plane, PostgreSQL RLS, LaunchDarkly-compatible flags, Jira/Slack/GitHub |
| **8. Diagnostics & DevX** | `diagnostics/`, `devx/` | `pvs-diagnose` (54 checks, RCA, 20 runbooks), `pvs-repl`, state inspector, workflow replay |

## Hands-On Exploration in `pvs-repl`

```bash
pvs-repl
pvs>>> adapters
pvs>>> config
pvs>>> metrics
pvs>>> replay demo
pvs>>> health dependency
pvs>>> exit
```

Back to [Onboarding Hub](index.md) · Next: [First Contribution Tutorial](first_contribution.md).
