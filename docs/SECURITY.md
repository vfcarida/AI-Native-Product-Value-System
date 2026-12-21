# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 5.x     | :white_check_mark: |
| 4.x     | Security fixes only |
| < 4.0   | :x: |

## Reporting a Vulnerability

**DO NOT** open a public issue for security vulnerabilities.

Open a private GitHub Security Advisory at:
`https://github.com/vfcarida/AI-Native-Product-Value-System/security/advisories/new`

Include:
- Description of the vulnerability and affected component (`api`, `workflows`, `sandbox`, `web/` BFF, or Helm chart)
- Steps to reproduce or proof-of-concept
- Impact assessment and suggested remediation (if any)

**Response Timeline**:
- Acknowledgment: Within 48 hours
- Initial assessment: Within 1 week
- Fix target: Within 7 days (critical), 30 days (high)

## Production Security Posture (v5.7.0)

The AI-Native Product Value System implements defense-in-depth controls across the Control Plane, Worker/Sandbox plane, and Next.js Web Portal:

- **Identity, RBAC & Multi-Tenancy**:
  - Enterprise OIDC/JWKS (`RS256`/`ES256` with `kid` TTL cache and mandatory `exp`) with Entra ID/Okta group-to-squad mapping.
  - PostgreSQL Row-Level Security (`app.current_tenant` session binding + Alembic `CREATE POLICY` parity across all core Control Plane and Wave 10–12 Product Platform, Delivery, Context Graph & Agentic IDP tables via Migration `013`).
  - Next.js BFF keeps OIDC tokens exclusively inside HMAC-SHA256 signed `HttpOnly` cookies (never exposed to browser JS), enforces Same-Origin CSRF checks on mutating routes, and sets dynamic runtime CSP headers (`frame-ancestors`, `base-uri`, `object-src`, `form-action`).
- **Agentic & Supply-Chain Defenses (OWASP ASI01–ASI10)**:
  - Deterministic Cedar `PolicyEngine` (100% verified parity, optional Rust `cedarpy`) + live `ToolOutputSanitizer` blocking indirect prompt injection and tool poisoning.
  - 4-layer SHA-256 tamper-evident `ContextManager` and HMAC-SHA256 immutable `AuditLogger` with cryptographic integrity verification.
  - Tier-1 dual-approval HITL quorum (`approver` + `appsec`), self-approval prohibition, and least-privilege GitHub App strictly opening **Draft PRs** (`draft=True`, zero merge permissions).
  - Automated CI scanning: Hybrid ML secret detection across backend & `web/src/`, Trivy container scans, `pip-audit`/Snyk, CycloneDX SBOM, CodeQL SAST, and OWASP ASI01–ASI10 red-team tests.
- **Sandbox & Kubernetes Isolation**:
  - Restricted Pod Security Standard (non-root `UID 10001`, `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, `seccompProfile: RuntimeDefault`).
  - Kernel-isolated sandboxes (`gVisor` `runsc`, `Kata` microVMs, `E2B` Firecracker) in a dedicated `pvs-sandboxes` namespace with strict egress `NetworkPolicy` explicitly blocking AWS IMDS (`169.254.169.254/32`) and RFC1918 networks.
  - Redis-backed distributed rate limiting and bounded streaming webhook body readers (`1 MiB` ceiling) with constant-time HMAC signature verification.

See [THREAT_MODEL.md](THREAT_MODEL.md) and [security/vulnerability-management.md](security/vulnerability-management.md) for detailed threat analysis and remediation SLAs.

## Secure Development Checklist

All contributors MUST:
- Run `make security-check` (secret scanning across `src/`, `config/`, `deploy/`, `prompts/`, `.github/`, `web/src/` + security pytest suite)
- Run `make validate-policies` (verify 100% Cedar/Python policy parity)
- Run `make web-test` (verify BFF CSRF, allowlist, and cookie HMAC invariants)
- Never commit API keys, JWT secrets, or private keys — inject secrets via HashiCorp Vault or External Secrets Operator (ESO)

---

**Document Version**: 4.35.0  
**Last Updated**: 2026-12-18
