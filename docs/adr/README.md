# Architecture Decision Records

This directory contains Architecture Decision Records (ADRs) documenting
significant architecture decisions made in the AI-Native Product Value System.

## Format

Each ADR follows a consistent structure:
- **Context**: Problem statement, constraints, and requirements
- **Decision**: Chosen architectural direction
- **Alternatives Considered**: Pros, cons, and rejection/selection verdicts
- **Consequences**: Positive, negative, and neutral trade-offs
- **Metadata**: Machine-readable YAML block for CLI indexing and traceability

## Status Lifecycle

- **Proposed**: Draft awaiting human/team review (including agent-generated drafts)
- **Accepted**: Approved and active architectural standard
- **Deprecated**: No longer recommended for new work
- **Superseded**: Replaced by a newer ADR

## Index

<!-- ADR-INDEX-START -->
| ID | Status | Date | Title |
| :--- | :--- | :--- | :--- |
| [ADR-0001](ADR-0001-use-cedar-for-policy-engine.md) | accepted | 2026-11-20 | Use Cedar for Policy Engine |
| [ADR-0002](ADR-0002-elephant-goldfish-multi-agent-review.md) | accepted | 2026-11-20 | Elephant-Goldfish Multi-Agent Independent Review |
| [ADR-0003](ADR-0003-progressive-delivery-and-feature-flags.md) | accepted | 2026-11-20 | Consistent SHA-256 Feature Flags and Progressive Delivery |
| [ADR-0004](ADR-0004-finops-caching-routing-and-batch-optimization.md) | accepted | 2026-11-22 | FinOps Caching, Model Routing, Batching, and Resilience Stack |
| [ADR-0005](ADR-0005-zero-trust-sandbox-egress-and-hybrid-secret-detection.md) | accepted | 2026-11-22 | Zero-Trust Sandbox Egress and Hybrid ML Secret Detection |
| [ADR-0006](ADR-0006-brownfield-modularity-and-non-punitive-devx-governance.md) | accepted | 2026-11-22 | Brownfield Modularity Detection and Non-Punitive SPACE/DORA Governance |
| [ADR-0007](ADR-0007-unified-asyncpg-and-force-rls.md) | accepted | 2026-12-23 | Unified `asyncpg` Pooling, 51-Table Fail-Closed `FORCE ROW LEVEL SECURITY`, and Redis Multi-Pod Coordination |
| [ADR-0008](ADR-0008-zero-trust-bff-aead-and-least-agency.md) | accepted | 2026-12-23 | Zero-Token BFF AES-256-GCM AEAD Sessions, DNS-Resolved SSRF Protection, and Least-Agency Runtime Taint Guard |
| [ADR-0009](ADR-0009-open-core-protocol-seams.md) | accepted | 2026-12-23 | Open-Core Protocol Seams (`core/ports.py`) and Evolutionary Import-Boundary Fitness Gate |
| [ADR-0010](ADR-0010-asymmetric-pr-governance-and-four-role-sod.md) | accepted | 2026-12-31 | Banking-Scale Asymmetric PR Governance, 4-Role Separation of Duties, and Runtime Containment Shields |
| [ADR-0011](ADR-0011-three-route-open-outcome-eval-and-blind-calibration.md) | accepted | 2026-12-31 | Three-Route Open-Outcome Evaluation, Anti-Overclaim Grounding, and Server-Side Blind Calibration |
<!-- ADR-INDEX-END -->

## Historical Architecture Decisions

Earlier phase-specific architectural decision records remain preserved under `docs/architecture/decisions/`, including:
- [ADR-008: Anthropic Prompt Caching](../architecture/decisions/ADR-008-anthropic-caching.md)
