# Issue & PR Triage Guide

Consistent triaging keeps response times under **72 hours** and makes it easy for new contributors to find impactful work.

## 1. Standard Label Taxonomy

| Category | Labels | Meaning |
| :--- | :--- | :--- |
| **Type** | `bug`, `enhancement`, `documentation`, `performance`, `security`, `rfc` | Nature of the request |
| **Priority** | `P0-critical`, `P1-high`, `P2-medium`, `P3-low` | Urgency and blast radius |
| **Workflow** | `triage`, `needs-repro`, `ready`, `work-in-progress`, `stale`, `pinned` | Lifecycle status |
| **Community** | `good first issue`, `help wanted`, `question` | Contributor onboarding markers |

## 2. Triage Steps (< 72 Hours)

1. **Security Check First**: If a public issue accidentally discloses a live vulnerability or secret, hide/delete the sensitive content immediately, notify the author privately, and move handling to GitHub Security Advisories ([Security Response](security_response.md)).
2. **Verify Completeness**: If required reproduction info is missing, apply `needs-repro` and politely ask for `pvs-diagnose --json` output.
3. **Deduplicate**: Link duplicates cleanly (`Duplicate of #...`) before closing.
4. **Label & Route**: Remove `triage`, assign priority + layer label, and tag approachable issues with `good first issue` + `help wanted`.
5. **Stale Protection**: Apply `pinned` or `security` to long-lived roadmap or security tracking issues so `.github/workflows/stale.yml` never closes them prematurely.

Back to [Maintainer Hub](index.md).
