# Governance Model

This document is the canonical open governance model for the **AI-Native Product Value System** (Apache License 2.0 Open Core).

## 1. Community Roles & Contribution Ladder

### Contributors
Anyone who submits issues, pull requests, documentation fixes, benchmarks, security reports, or community answers.

- **Rights**: File issues and PRs, participate in RFC discussions, review open PRs.

### Committers
Contributors with a sustained track record of high-quality contributions and code reviews who receive write access.

- **Rights**: All contributor rights, triage issues/PRs, merge approved PRs, assist with release tagging.
- **Responsibilities**: Enforce quality gates (`ruff`, `mypy`, `interrogate >= 90%`, `CC <= 15`, branch coverage floors, Cedar `25/25`, security scans), review PRs within 72 hours, and mentor first-time contributors.
- **Path to Committer**: `3+ months` of consistent quality contributions, nomination by an existing committer, and consensus approval from committers.

### Maintainers
Committers with long-term stewardship of architecture, security response, releases, and community health.

- **Rights**: All committer rights, repository administration, security advisory coordination, release authority, tie-breaking vote, and governance stewardship.
- **Responsibilities**: Technical roadmap and ADRs (`docs/adr/`), 48-hour security triage SLA, Code of Conduct enforcement, and committer/maintainer mentoring.
- **Path to Maintainer**: `6+ months` as an active committer with demonstrated subsystem ownership, nominated and approved by existing maintainers.

## 2. Decision-Making Processes

### Lazy Consensus (Routine Changes)
Used for bug fixes, documentation updates, diagnostic checks, tests, and non-breaking minor enhancements:

1. Open a Draft or Ready Pull Request with clear scope and passing CI.
2. Allow **72 hours** for community and committer feedback (or merge earlier with explicit maintainer approval and green CI).
3. If no unresolved technical objection exists, a committer merges via squash-and-merge.

### Majority Vote + RFC (Significant / Breaking Changes)
Used for breaking API or security changes (`MAJOR` SemVer bumps), new platform layers, core dependency additions, or Open-Core seam changes (`core/ports.py`):

1. Draft an RFC in GitHub Discussions prefixed with `[RFC]` using [RFC Template](docs/community/rfc_template.md).
2. Hold a **1–2 week** open discussion period.
3. Revise based on community feedback and call a committer majority vote.
4. Maintainers resolve ties and record approved architecture decisions as MADR 4.0 ADRs in [`docs/adr/`](docs/adr/README.md).

### Unanimous Maintainer Consensus (Governance Changes)
Changes to `GOVERNANCE.md`, `.github/GOVERNANCE.md`, or `CODE_OF_CONDUCT.md` require a 2-week public RFC and consensus approval from all maintainers.

## 3. Conflict Resolution

1. **Constructive Technical Dialogue**: Resolve disagreements publicly in PR/issue threads based on empirical evidence, benchmarks, and ADRs.
2. **Maintainer Mediation**: Maintainers facilitate compromise when technical positions diverge.
3. **Formal Vote**: Committers hold a recorded majority vote if consensus cannot be reached.
4. **Conduct Escalation**: Any personal attack or behavioral violation is handled privately under [Code of Conduct Enforcement](docs/community/code_of_conduct_enforcement.md).

## 4. Security Vulnerability Governance

Security reports follow private coordinated disclosure (`48h` initial triage, up to `90-day` coordinated disclosure window). See [SECURITY.md](SECURITY.md) and [Maintainer Security Response](docs/maintainers/security_response.md).

## 5. Community Health Metrics (CHAOSS-Aligned)

Maintainers review quarterly:

- Median time to first response on issues and PRs (target: `< 72 hours`)
- External contributor growth and first-time contributor merge success rate
- Open security findings, OpenSSF Scorecard score, and CVE remediation SLA adherence
- Codebase complexity ratchet (`0` Grade-E/F functions) and mutation testing scores

---

**Governance Version**: 2.0  
**Last Updated**: 2026-12-23  
**Next Scheduled Review**: 2027-06-23
