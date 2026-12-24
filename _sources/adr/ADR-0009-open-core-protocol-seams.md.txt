---
status: accepted
date: 2026-12-23
decision-makers:
  - "@platform-architecture"
  - "@open-source-maintainers"
---

# ADR-0009: Open-Core Protocol Seams (`core/ports.py`) and Evolutionary Import-Boundary Fitness Gate

## Context

Operating the AI-Native Product Value System under a **Dual-Track** strategy (clean Apache-2.0 Open Core + Enterprise deployment seams) requires strict dependency inversion around authentication, authorization, and compliance auditing. Previously:
- `api/app_factory.py` directly instantiated enterprise `ControlPlaneAuthenticator`, `PolicyEngine`, and `AuditLogger` without minimal protocol seams or an explicit edition capability manifest.
- Core `security/` imported outer packages (`adapters/`, `harness/`, `integrations/`) via embedded red-team probes, creating 17 bidirectional package import cycles across `src/product_value_system/`.

## Decision

1. **Pure-Stdlib Protocol Ports (`src/product_value_system/core/ports.py`)**: Introduce dependency-free `@runtime_checkable` `typing.Protocol` interfaces (`AuthPort`, `PolicyPort`, `AuditPort`) and `EditionConfig` (`PVS_EDITION=open_core|enterprise`) with `get_edition_capabilities()` documenting the explicit Apache-2.0 Open Core vs Enterprise capability boundary.
2. **Control-Plane Dependency Injection (`api/app_factory.py`)**: Accept optional `auth_port`, `policy_port`, `audit_port`, and `edition_config` kwargs on `create_production_app(...)` while keeping 100% backward compatibility with all existing kwargs.
3. **Evolutionary Architecture Fitness Gate (`tests/architecture/test_import_boundaries.py`)**: Extract `AgenticRedTeamRunner` into `evaluation/redteam_runner.py` (with lazy backward-compatible re-export in `security/agentic_guardrails.py`), decouple `feature_flags/admin_ui.py`, `compliance/ai_governance.py`, and `learning/__init__.py`, and enforce an AST CI gate ensuring `security/` and `policy/` never import `api/`, `cli/`, or `adapters/`, `core/ports.py` stays 100% stdlib-only, and bidirectional package cycles remain strictly below the tightened ratchet (`<= 13`, down from `17`).

## Alternatives Considered

- **Split into two separate Git repositories immediately**: Rejected (YAGNI) — premature repo splitting doubles CI/release overhead; clean protocol ports inside a single repository enable drop-in enterprise plugins with zero fork divergence.
- **Delete legacy `PresidioHybridSecretDetector` / `SecretDetector` exports**: Rejected — breaks backward-compatible public API contracts; instead, internal runtime modules use canonical `HybridSecretDetector` with zero `DeprecationWarning` on boot while preserving legacy exports for callers.

## Consequences

- **Clean Open Core Boundary**: Any open-source contributor or enterprise operator can plug custom auth/policy/audit providers into `create_production_app(...)` without patching core routes.
- **Architectural Decay Prevention**: CI fails automatically if any PR introduces forbidden layer imports into `security/`/`policy/`, adds third-party dependencies to `core/ports.py`, or regresses bidirectional package cycles.
