# Explanation: Architecture, Security Invariants, and the Open-Core Boundary

This guide explains *why* the **AI-Native Product Value System** separates deterministic governance
from probabilistic LLM execution and defines explicit Open-Core extension seams.

## Deterministic Control Plane Around Probabilistic Agents

Unconstrained agent loops struggle in regulated engineering organizations because model outputs are
stochastic. PVS wraps every agent invocation inside deterministic invariants:

1. **Contract Validation**: Artifacts conform to JSON Schema 2020-12 (`schemas/`) before state transitions commit.
2. **Universal Cedar Authorization**: `PolicyEngine` (25/25 verified parity between Cedar and Python fallback) gates API routes, MCP JSON-RPC tool invocations, and harness tool execution.
3. **Least-Agency Separation of Duties**: Tier-1 approvals enforce dual quorum (`approver` + `appsec`), block self-approval across REST and ChatOps webhooks, and restrict autonomous GitHub actions to `draft=True` pull requests.
4. **Runtime Capability & Taint Guards**: Untrusted tool outputs are flagged with CaMeL-inspired taint labels (`security/capability_guard.py`) to block exfiltration and destructive side effects, while outbound webhooks verify resolved DNS IPs against RFC1918, loopback, and cloud metadata ranges (`169.254.0.0/16`).

## Open-Core Protocol Seams (`core/ports.py`)

To support both self-hosted Apache-2.0 open-source adoption and corporate enterprise deployments
without code forks, `src/product_value_system/core/ports.py` defines pure
standard-library `typing.Protocol` interfaces:

- **`AuthPort`**: Plug in custom enterprise OIDC/SAML/SPIFFE identity resolvers.
- **`PolicyPort`**: Plug in external PDP / enterprise Cedar bundle distributors.
- **`AuditPort`**: Plug in enterprise SIEM, WORM object-lock, or immutable ledger sinks.
- **`EditionConfig`**: Declares `community` vs `enterprise` edition and runtime capability flags.

`create_production_app(...)` accepts optional `auth_port`, `policy_port`, `audit_port`, and
`edition_config` arguments with zero-config Apache-2.0 defaults. See
[ADR-0009](../adr/ADR-0009-open-core-protocol-seams.md) for full architectural rationale.

## Enforced Import Boundaries

Architectural decay is prevented in CI via `tests/architecture/test_import_boundaries.py`:

- `security/` and `policy/` packages may never import outer layers (`api/`, `cli/`, `adapters/`).
- `core/` remains 100% pure Python stdlib (zero internal package outgoing edges and zero FastAPI,
  SQLAlchemy, or SDK coupling).
- Bidirectional package import cycles are ratcheted at **`0`** (strict layered DAG achieved in
  `v7.6.0`, down from `17` in `v6.4.0` and `5` in `v7.5.0`).
