# New Maintainer Onboarding Guide

Welcome to the committer/maintainer team! Complete this checklist when transitioning into a committer or maintainer role per [.github/GOVERNANCE.md](../../.github/GOVERNANCE.md).

## Access & Security Setup

- [ ] Enable hardware-key or TOTP **2FA** on your GitHub account.
- [ ] Configure **GPG or SSH commit signing** for verified commits and release tags.
- [ ] Verify team membership, branch-protection permissions (`.github/branch-protection.json`), and `.github/CODEOWNERS` entry.
- [ ] Verify access to GitHub Security Advisories notifications.

## Operational Readiness

- [ ] Read [Code Review Guidelines](review_guidelines.md) and [Issue & PR Triage Guide](triage_guide.md).
- [ ] Read [Release Process & Zenodo DOI](release_process.md) and [Security Incident Response](security_response.md).
- [ ] Read [Code of Conduct Enforcement](../community/code_of_conduct_enforcement.md).
- [ ] Shadow 2 PR reviews and 1 tagged release with an existing maintainer before performing solo releases.

## Quarterly Maintainer Rituals

- Review CHAOSS community health metrics (median response time, contributor diversity, merge rate).
- Audit quarterly maintainer access list and update `CODEOWNERS` when subsystem ownership shifts.
- Refresh `good first issue` backlog before community announcements.

Back to [Maintainer Hub](index.md).
