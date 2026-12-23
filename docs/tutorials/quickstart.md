# Quickstart Tutorial: First Governed Run in Under 2 Minutes

This tutorial walks you from a clean checkout to a verified, `$0` offline control-plane check,
FinOps model routing decision, and running Internal Engineering Portal (`web/`).

## Prerequisites

- Python `3.12+`
- Node.js `24+` (only required if running the `web/` Next.js 15 portal)

## 1. Install and Verify Health (`$0` Offline)

```bash
git clone https://github.com/vfcarida/AI-Native-Product-Value-System.git
cd AI-Native-Product-Value-System
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m product_value_system doctor --repo-root .
```

You should see `PVS Doctor v7.0.0 — HEALTHY` validating all `27` YAML config contracts,
`8` JSON Schema 2020-12 files, and the Cedar authorization policy engine.

## 2. Run Your First Governed Workflow Offline

Execute the greenfield payment-flow value stream using the deterministic mock adapter:

```bash
python -m product_value_system run examples/greenfield/problem_payment_flow.yaml
```

Inspect routing and complexity classification on any prompt:

```bash
python -m product_value_system route \
  --prompt "Extract HTTP status codes from access logs" \
  --task-type extraction --json
```

## 3. Launch the Control Plane API and Web Portal Locally

Start the FastAPI control plane and Next.js 15 Zero-Token BFF portal in two terminals:

```bash
# Terminal 1 — Control Plane API (:8000)
python -m product_value_system serve --allow-anonymous-dev

# Terminal 2 — Web Portal (:3000)
cd web && npm ci && npm run dev
```

Open `http://localhost:3000`, click **Local Dev Session**, and explore `/dashboards`,
`/specs`, `/missions`, `/fabric`, `/scorecards`, and `/governance`.
