# Maintainer Security Incident Response

Maintainers follow this private workflow whenever a vulnerability is reported via GitHub Security Advisories or discovered by automated scanners.

## 1. Response Timeline

| Phase | Target SLA | Owner |
| :--- | :---: | :--- |
| Private acknowledgement & triage | `< 48 hours` | Security Maintainer |
| Reproduction, CVSS scoring & private fork creation | `< 5 business days` | Security Maintainer |
| Patch, regression tests & security audit | `< 14 days` (Critical) / `< 30 days` (High) | Assigned Maintainer |
| Coordinated public disclosure & CVE publication | Up to `90 days` (or sooner on mutual agreement) | Lead Maintainer |

## 2. Private Patching Workflow

1. Open a **Temporary Private Fork** directly inside the GitHub Security Advisory.
2. Develop the fix and add regression tests under `tests/security/` proving the exploit vector is neutralized.
3. Run full security & quality verification (`pytest tests/security/`, `ruff`, `mypy`, `check_quality_gates.py`, secret scan).
4. Prepare release notes crediting the reporter (unless anonymity was requested).
5. Merge the private advisory PR, publish the patched release tag, and publish the GitHub Security Advisory / CVE simultaneously.

## 3. Related Runbooks

- [Root Security Policy](../../.github/SECURITY.md)
- [Zero-Trust Sandbox Incident Response](../security/incident-response-runbook.md)
- [Emergency Incident Procedures (SEV-1 / P0)](../troubleshooting/emergency_procedures.md)

Back to [Maintainer Hub](index.md).
