# Feature Flags Admin UI Guide (W3-03)

The React + TypeScript administration console lives in `web_ui/feature_flags/` and talks directly
to the W3-03 FastAPI service and `/ws/flags` WebSocket stream.

## Running Locally

```bash
cd web_ui/feature_flags
npm install
npm run dev
```

Open `http://localhost:3000`. To target a non-default backend, define `VITE_FLAG_API_URL` (and
optionally `VITE_FLAG_WS_URL`) before starting Vite.

## Authenticating a Session

1. Paste your `FEATURE_FLAG_API_KEY` (admin) or `FEATURE_FLAG_VIEWER_API_KEY` (read-only) into the
   header password input and click **Connect**.
2. The key is held strictly in browser `sessionStorage` for the open tab—never written to source
   files or `localStorage`.
3. Once accepted, the header badge transitions from `WS: disconnected` to `WS: connected`.

## Console Views

- **Flag List (`/flags`)**: Live KPI summary (total flags, enabled flags, active gradual rollouts),
  full-text search across key/name/description/tags, status filter, rollout progress bar, inline
  kill-switch toggle (`FlagToggle`), and soft-delete confirmation.
- **Create Flag (`/flags/new`)**: Generates a compliant lowercase slug
  (`^[a-z][a-z0-9_-]{1,63}$`), keeps new flags **OFF** by default (fail-safe), accepts tags,
  initial rollout percentage, canary whitelist IDs, and an optional 50/50 `control` / `treatment_a`
  A/B variant seed.
- **Flag Details (`/flags/:flagKey`)**:
  - **Overview & Kill Switch**: Instant master ON/OFF switch writing an audit trail row.
  - **Gradual Rollout (`RolloutSlider`)**: Continuous 0–100% slider plus preset chips (`0%`, `5%`,
    `10%`, `25%`, `50%`, `100%`) and optional audit reason; changes commit only on **Apply rollout**.
  - **Targeting Rules (`TargetingRules`)**: Edit user whitelist, user blacklist, cohort AND/OR
    combiner, and attribute conditions (`equals`, `in`, `contains`, numeric comparisons, `exists`,
    `regex`).
  - **A/B Test Variants (`VariantEditor`)**: Manage multivariate allocations with live weight-sum
    validation (`100%`).
  - **Evaluate User Context**: Live simulator invoking `GET /api/flags/{flag_key}/evaluate`.
  - **Analytics & Audit Trail**: Displays total evaluations, enabled rate, variant distribution,
    and newest-first change history (timestamp, action, actor, reason).

## Real-Time Updates

Any create, update, toggle, targeting change, or soft delete made by another user or CI rollout
script publishes a JSON notification over `/ws/flags`. Connected views reload automatically without
manual refreshes. If the server closes with code `4401` (unauthorized), reconnect stops until a new
API key is entered.
