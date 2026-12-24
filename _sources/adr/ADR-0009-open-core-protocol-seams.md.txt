---
status: accepted
date: 2026-12-23
decision-makers:
  - "@platform-architecture"
  - "@open-source-maintainers"
---

# ADR-0009: Open-Core Protocol Seams (`core/ports.py`) and Evolutionary Import-Boundary Fitness Gate

**Status**: Accepted  
**Date**: 2026-12-23  
**Authors**: @platform-architecture, @open-source-maintainers  
**Related Requirements**: REQ-ARCH-002, REQ-OSS-001  
**Related Code**: `src/product_value_system/core/ports.py`, `src/product_value_system/api/app_factory.py`, `tests/architecture/test_import_boundaries.py`  

## Context

Operating the AI-Native Product Value System under a **Dual-Track** strategy (clean Apache-2.0 Open Core + Enterprise deployment seams) requires strict dependency inversion around authentication, authorization, and compliance auditing. Previously:
- `api/app_factory.py` directly instantiated enterprise `ControlPlaneAuthenticator`, `PolicyEngine`, and `AuditLogger` without minimal protocol seams or an explicit edition capability manifest.
- Core `security/` imported outer packages (`adapters/`, `harness/`, `integrations/`) via embedded red-team probes, creating 17 bidirectional package import cycles across `src/product_value_system/`.

## Decision

1. **Pure-Stdlib Protocol Ports (`src/product_value_system/core/ports.py`)**: Introduce dependency-free `@runtime_checkable` `typing.Protocol` interfaces (`AuthPort`, `PolicyPort`, `AuditPort`) and `EditionConfig` (`PVS_EDITION=open_core|enterprise`) with `get_edition_capabilities()` documenting the explicit Apache-2.0 Open Core vs Enterprise capability boundary.
2. **Control-Plane Dependency Injection (`api/app_factory.py`)**: Accept optional `auth_port`, `policy_port`, `audit_port`, and `edition_config` kwargs on `create_production_app(...)` while keeping 100% backward compatibility with all existing kwargs.
3. **Evolutionary Architecture Fitness Gate (`tests/architecture/test_import_boundaries.py`)**: Extract `AgenticRedTeamRunner` into `evaluation/redteam_runner.py` (with lazy backward-compatible re-export in `security/agentic_guardrails.py`), decouple `feature_flags/admin_ui.py`, `compliance/ai_governance.py`, and `learning/__init__.py`, and enforce an AST CI gate ensuring `security/` and `policy/` never import `api/`, `cli/`, or `adapters/`, `core/ports.py` stays 100% stdlib-only, and bidirectional package cycles remain strictly below the tightened ratchet (`<= 13`, down from `17`).

## Alternatives Considered

### 1. Split into Two Separate Git Repositories Immediately

**Pros**:
- Physical repository boundary between Apache-2.0 Open Core and Enterprise modules

**Cons**:
- Prematurely doubles CI, release, and schema synchronization overhead (violates YAGNI)
- Creates merge friction across shared control-plane contracts

**Verdict**: Rejected — clean protocol ports inside a single repository enable drop-in enterprise plugins with zero fork divergence.

### 2. Delete Legacy `PresidioHybridSecretDetector` and `SecretDetector` Exports

**Pros**:
- Removes compatibility aliases immediately from the package surface

**Cons**:
- Breaks downstream callers importing historical class names from `product_value_system.security`

**Verdict**: Rejected — internal runtime modules use canonical `HybridSecretDetector` with zero `DeprecationWarning` on boot while preserving legacy aliases for backward compatibility.

## Consequences

### Positive

- Any open-source contributor or enterprise operator can inject custom auth, policy, or audit providers into `create_production_app(...)` without patching core routes
- Automated AST fitness gates prevent architectural decay and import cycle regressions on every pull request
- Slim ASGI boot stays fast with zero eager heavy ML imports

### Negative

- Contributors adding cross-package dependencies must respect layer boundaries or introduce explicit protocol ports in `core/ports.py`

### Neutral

- Bidirectional package cycle ratchet is tracked quantitatively (`<= 13`) and can be tightened incrementally in subsequent minor releases

## Implementation Plan

1. Define `AuthPort`, `PolicyPort`, `AuditPort`, and `EditionConfig` in `src/product_value_system/core/ports.py`.
2. Wire optional port injection into `create_production_app(...)` and extract `AgenticRedTeamRunner` into `evaluation/redteam_runner.py`.
3. Add `tests/architecture/test_import_boundaries.py` to enforce import boundaries and cycle ratchets in CI.

## Validation

- [x] `tests/architecture/test_import_boundaries.py` passes with `core/ports.py` 100% stdlib-only and bidirectional cycles `<= 13`
- [x] `create_production_app(...)` accepts custom `AuthPort`/`PolicyPort`/`AuditPort` implementations without breaking existing callers
- [x] Slim ASGI boot check confirms zero eager heavy ML imports on app startup

## References

- [Hexagonal Architecture (Ports & Adapters)](https://alistair.cockburn.us/hexagonal-architecture/)
- [Building Evolutionary Architectures (Fitness Functions)](https://evolutionaryarchitecture.com/)

## Metadata

```yaml
id: ADR-0009
status: accepted
date: '2026-12-23'
authors:
- platform-architecture
- open-source-maintainers
supersedes: []
related_requirements:
- REQ-ARCH-002
- REQ-OSS-001
related_code:
- src/product_value_system/core/ports.py
- src/product_value_system/api/app_factory.py
- tests/architecture/test_import_boundaries.py
tags:
- architecture
- open-core
- ports
- dependency-inversion
```
