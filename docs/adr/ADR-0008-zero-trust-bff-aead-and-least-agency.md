---
status: accepted
date: 2026-12-23
decision-makers:
  - "@security-engineering"
  - "@platform-architecture"
consulted:
  - "@web-portal-team"
---

# ADR-0008: Zero-Token BFF AES-256-GCM AEAD Sessions, DNS-Resolved SSRF Protection, and Least-Agency Runtime Taint Guard

**Status**: Accepted  
**Date**: 2026-12-23  
**Authors**: @security-engineering, @platform-architecture  
**Related Requirements**: REQ-SEC-001, REQ-SEC-006, OWASP-ASI01  
**Related Code**: `web/src/lib/auth/session.ts`, `src/product_value_system/security/capability_guard.py`, `src/product_value_system/idp/executors.py`  

## Context

Security reconnaissance identified four critical defense-in-depth gaps across the Next.js Zero-Token BFF and Agentic Control Plane:
1. Session cookies serialized OIDC `accessToken`/`idToken` in plaintext base64url (HMAC-signed only) and `/api/proxy/*` fell back to anonymous/shared `PVS_API_KEY` calls when no user session cookie was present.
2. Outbound HTTP/webhook SSRF validation inspected string hostnames without resolving DNS (vulnerable to DNS rebinding and hex/decimal IP obfuscation), and OIDC JWT validation did not enforce cryptographic `RS256`/`ES256` JWKS verification.
3. Human-in-the-Loop (HITL) approval routes lacked separation of duties (`reviewer != proposer`), Slack interactive callbacks lacked replay-window timestamp checks, and MCP/federated harness routes did not universally evaluate Cedar policies before execution.
4. Untrusted external text (webhooks, tool outputs, user prompts) lacked a runtime provenance/taint gate prior to mutating external write sinks (PR creation, Slack/Jira/Linear writes, command execution).

## Decision

1. **Authenticated Encryption & Fail-Closed BFF (`web/src/lib/auth/`)**: Encrypt BFF session cookies with **AES-256-GCM AEAD** using an `HKDF-SHA256`-derived key (`v2` envelope), verify OIDC `RS256`/`ES256` tokens against IdP JWKS via Node `crypto.createPublicKey`, fail closed (`401`) on unauthenticated `/api/proxy/*` calls (except explicitly allowlisted `/health/ready` and `/health/live`), and enforce strict Same-Origin CSRF validation on all mutating routes.
2. **DNS-Resolved SSRF Guard (`idp/executors.py` & `fabric/live_connectors.py`)**: Resolve destination hostnames via `socket.getaddrinfo`, reject private/loopback/link-local/IMDS (`169.254.0.0/16`) IPs on every address, and disable automatic HTTP redirects (`follow_redirects=False`).
3. **Least-Agency HITL & CaMeL Runtime Taint Guard (`security/capability_guard.py`)**: Enforce separation of duties (`proposer != approver`) across retrospective and ChatOps HITL gates, enforce 300s replay windows on HMAC-signed Slack callbacks, evaluate Cedar policies across all MCP and federated harness invocations, and block tainted untrusted data from mutating sinks unless explicitly approved by a human actor.

## Alternatives Considered

### 1. Add External `jose` npm Dependency for JWT/JWE

**Pros**:
- Familiar high-level JWT/JWE helper API in JavaScript ecosystems

**Cons**:
- Expands web portal supply-chain attack surface and adds runtime dependency churn
- Unnecessary when Node.js 24 built-in `node:crypto` provides audited native primitives

**Verdict**: Rejected — Node.js 24 native `node:crypto` provides zero-dependency `aes-256-gcm`, `hkdfSync`, and JWK `createPublicKey` verification.

### 2. Prompt-Only LLM Instructions Against Tool Misuse

**Pros**:
- Fast to author without runtime middleware or capability wrappers

**Cons**:
- Trivially bypassed via indirect prompt injection (OWASP ASI01) embedded in external issue bodies or webhook payloads
- Provides no deterministic audit proof for enterprise security reviews

**Verdict**: Rejected — deterministic runtime taint tracking and Cedar authorization gates enforce non-bypassable boundaries.

## Consequences

### Positive

- `document.cookie` remains 100% token-free and server-side session cookies are confidentiality- and integrity-protected with AES-256-GCM
- DNS-resolved SSRF protection closes DNS rebinding and IMDS exfiltration vectors
- Runtime capability taint gating blocks prompt-injected writes before external side effects occur

### Negative

- Breaking change (`v7.0.0`): legacy `v1` unencrypted BFF cookies are rejected on read (users re-authenticate cleanly), unauthenticated `/api/proxy/*` requests return `401`, and self-approval of agent proposals returns `403`

### Neutral

- Both local dev and OIDC PKCE Playwright E2E suites validate `v2` AEAD cookies and fail-closed `/api/proxy/*` behavior on every CI run

## Implementation Plan

1. Implement `v2` AES-256-GCM session sealing and JWKS verification in `web/src/lib/auth/`.
2. Add DNS-resolved SSRF checks with disabled redirects in `idp/executors.py` and `fabric/live_connectors.py`.
3. Implement `CapabilityGuard` taint enforcement, separation-of-duties HITL checks, and Slack replay-window validation.

## Validation

- [x] Playwright E2E (`local` + `oidc`) confirms zero exposed tokens in `document.cookie` and fail-closed `401` on unauthenticated proxy requests
- [x] `tests/security/test_task02_least_agency_and_taint.py` achieves >= 75% mutation kill score on `capability_guard.py`
- [x] `tests/api/test_oauth21_jwks.py` verifies `RS256`/`ES256` JWKS validation and rejection of forged tokens

## References

- [OWASP Top 10 for Agentic Applications](https://genai.owasp.org/)
- [CaMeL: Defeating Prompt Injections by Design](https://arxiv.org/abs/2503.18813)

## Metadata

```yaml
id: ADR-0008
status: accepted
date: '2026-12-23'
authors:
- security-engineering
- platform-architecture
supersedes: []
related_requirements:
- REQ-SEC-001
- REQ-SEC-006
- OWASP-ASI01
related_code:
- web/src/lib/auth/session.ts
- src/product_value_system/security/capability_guard.py
- src/product_value_system/idp/executors.py
tags:
- security
- bff
- aead
- ssrf
- capability-guard
```
