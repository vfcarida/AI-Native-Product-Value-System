# Pact Broker Setup Guide (W2-03)

This repository keeps Pact v3 consumer contracts versioned in Git (`tests/contracts/pacts/*.json`) so PR gates run at **`$0`** with no external dependency. When sharing verification state across environments or enabling the remote **Can-I-Deploy** gate, run the included local Docker Compose Pact Broker or connect [PactFlow](https://pactflow.io/).

## Option A — Local Pact Broker (Docker Compose)

1. Export a database password (never commit credentials into Git or `docker-compose.pact-broker.yml`):

   ```bash
   read -rsp "Pact Broker DB password: " PACT_BROKER_DB_PASSWORD && echo
   export PACT_BROKER_DB_PASSWORD
   export PACT_BROKER_BASE_URL="http://localhost:9292"
   ```

   ```powershell
   $env:PACT_BROKER_DB_PASSWORD = Read-Host -Prompt "Pact Broker DB password" -MaskInput
   $env:PACT_BROKER_BASE_URL = "http://localhost:9292"
   ```

2. Start PostgreSQL 16 and `pactfoundation/pact-broker:2`:

   ```bash
   docker compose -f docker-compose.pact-broker.yml up -d
   docker compose -f docker-compose.pact-broker.yml ps
   ```

3. Verify the heartbeat endpoint responds `200 OK`:

   ```bash
   curl -fsS http://localhost:9292/diagnostic/status/heartbeat
   ```

4. Publish all 6 generated contracts:

   ```bash
   python scripts/publish_contracts.py --branch main --tag local
   ```

5. Inspect contracts in your browser at `http://localhost:9292`.

6. Tear down the stack (add `-v` to wipe the PostgreSQL volume):

   ```bash
   docker compose -f docker-compose.pact-broker.yml down
   ```

## Option B — Managed PactFlow in GitHub Actions

Configure these repository secrets in **Settings → Secrets and variables → Actions**:

| Secret | Required | Purpose |
| --- | --- | --- |
| `PACT_BROKER_BASE_URL` | Optional (required for remote gate) | Base URL such as `https://<org>.pactflow.io` |
| `PACT_BROKER_TOKEN` | When using PactFlow / Bearer auth | Read/write API token sent as `Authorization: Bearer` |

When `PACT_BROKER_BASE_URL` is **not** configured, both `scripts/publish_contracts.py` and `scripts/can_i_deploy.py` print a clear warning and exit `0` unless invoked with `--strict`.

## Environment Variables (`docker-compose.pact-broker.yml`)

| Variable | Default | Description |
| --- | --- | --- |
| `PACT_BROKER_DB_USER` | `pactbroker` | PostgreSQL role name |
| `PACT_BROKER_DB_PASSWORD` | *(required)* | PostgreSQL password (fail-fast interpolation) |
| `PACT_BROKER_DB_NAME` | `pactbroker` | PostgreSQL database name |
| `PACT_BROKER_PORT` | `9292` | Host port mapped to container port `9292` |
| `PACT_BROKER_PUBLIC_URL` | `http://localhost:9292` | External URL emitted in HAL links |
| `PACT_BROKER_LOG_LEVEL` | `INFO` | Broker verbosity |
| `PACT_BROKER_ALLOW_PUBLIC_READ` | `true` | Toggle unauthenticated read access locally |
