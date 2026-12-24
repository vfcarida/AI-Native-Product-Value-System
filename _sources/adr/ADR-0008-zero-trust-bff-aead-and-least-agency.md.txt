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

- **Add external `jose` npm dependency for JWT/JWE**: Rejected — Node.js 24 native `node:crypto` provides zero-dependency `aes-256-gcm`, `hkdfSync`, and JWK `createPublicKey` verification without increasing supply-chain attack surface.
- **Prompt-only LLM instructions against tool misuse**: Rejected — prompt instructions are bypassable via indirect prompt injection (OWASP ASI01); deterministic runtime taint and Cedar gates enforce non-bypassable boundaries.

## Consequences

- **Breaking Change (`v7.0.0`)**: Legacy `v1` unencrypted BFF cookies are rejected on read (users re-authenticate cleanly), unauthenticated `/api/proxy/*` requests return `401`, and self-approval of agent proposals returns `403`.
- **Zero-Token Guarantee**: `document.cookie` remains 100% token-free across both local dev and OIDC PKCE browser E2E suites.
