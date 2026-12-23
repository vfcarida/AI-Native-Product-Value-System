# Security Policy

## Supported Versions

Security updates and CVE patches are actively maintained for the latest major release line and the immediate previous major release line:

| Version | Supported | Notes |
| :--- | :---: | :--- |
| `7.x` (current `main`) | Yes | Active security & feature maintenance (AEAD sessions, 51-table FORCE RLS, CaMeL taint guard) |
| `6.x` | Security fixes only | Backports for Critical/High vulnerabilities for 6 months |
| `< 6.0` | No | Upgrade to `7.x` (see `CHANGELOG.md` migration guide) |

## Reporting a Vulnerability (Private Disclosure)

**Do NOT open a public GitHub issue or pull request for security vulnerabilities.**

Report vulnerabilities privately through **GitHub Security Advisories**:

- https://github.com/vfcarida/AI-Native-Product-Value-System/security/advisories/new

Include:
- Affected component (`api`, `persistence`, `policy`, `sandbox`, `web/` BFF, Helm chart, or Terraform modules)
- Minimal reproduction steps or proof-of-concept
- Estimated impact and suggested remediation (if available)

### Response SLAs

- **Acknowledgement & Triage**: Within **48 hours**
- **Severity Assessment & Fix Plan**: Within **5 business days**
- **Fix Target**: **7 days** (Critical), **30 days** (High)
- **Coordinated Disclosure Window**: Standard **90 days** (expedited for actively exploited critical vulnerabilities)

## Defense-in-Depth Architecture

- **Web Portal Zero-Token BFF (`web/`)**: AES-256-GCM AEAD encrypted `HttpOnly` session cookies (`HKDF-SHA256` derived key), fail-closed `/api/proxy/*` upstream authentication, strict Same-Origin CSRF validation on mutating routes, dynamic runtime CSP, and OIDC PKCE `RS256`/`ES256` JWKS signature verification.
- **Multi-Tenant Isolation (`alembic/` & `persistence/`)**: Fail-closed PostgreSQL 16 `ENABLE` + `FORCE ROW LEVEL SECURITY` with `NULLIF(current_setting('app.current_tenant', true), '')` across all 51 multi-tenant tables, verified live in CI under a `NOSUPERUSER NOBYPASSRLS` role.
- **Least-Agency AI Controls (`policy/` & `security/`)**: Deterministic Cedar authorization (`25/25` verified parity) across MCP/A2A/harness execution, CaMeL runtime taint guard blocking untrusted data from mutating sinks, HITL separation of duties (prohibiting self-approval), and OWASP LLM 10/10 + ASI01–ASI10 red-team suites.
- **Supply-Chain & Zero-Trust Infrastructure**: OpenSSF Scorecard, 100% 40-char SHA-pinned GitHub Actions, read-only default workflow `GITHUB_TOKEN` permissions, CodeQL (`python` + `javascript-typescript`), Trivy container scans, `pip-audit`, `npm audit`, CycloneDX/SPDX SBOMs, gVisor (`runsc`) sandbox isolation, and IMDS/RFC1918 egress blocking.

## Related Security Documentation

- [OWASP LLM & Agentic Threat Model](docs/THREAT_MODEL.md)
- [Complete OWASP LLM Top 10 Controls (10/10)](docs/security/owasp-llm-top-10-complete.md)
- [Zero-Trust Sandbox Architecture (gVisor & Falco)](docs/security/zero-trust-sandbox-architecture.md)
- [Vulnerability Management & SBOM](docs/security/vulnerability-management.md)
- [Maintainer Security Incident Response](docs/maintainers/security_response.md)
