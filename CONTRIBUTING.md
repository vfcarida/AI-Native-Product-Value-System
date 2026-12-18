# Contributing to AI-Native Product Value System

Thank you for considering contributing to the **AI-Native Product Value System**! This document outlines the end-to-end contribution workflow, local setup, quality gates, commit conventions, and community expectations.

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started (< 5 Minutes)](#getting-started--5-minutes)
- [How to Contribute](#how-to-contribute)
- [Development Setup](#development-setup)
- [Quality Standards & Automated Gates](#quality-standards--automated-gates)
- [Commit Guidelines](#commit-guidelines)
- [Pull Request Process](#pull-request-process)
- [Issue Reporting & Security](#issue-reporting--security)
- [How to Extend the System](#how-to-extend-the-system)
- [Community & Recognition](#community--recognition)
- [License](#license)

---

## Code of Conduct

This project adheres to the [Contributor Covenant 2.1 Code of Conduct](CODE_OF_CONDUCT.md). By participating, you agree to uphold a welcoming, respectful, harassment-free environment across all project spaces. See [Enforcement Guidelines](docs/community/code_of_conduct_enforcement.md) for reporting procedures.

---

## Getting Started (< 5 Minutes)

1. **Fork the repository** on GitHub.
2. **Clone your fork**:
   ```bash
   git clone https://github.com/YOUR_USERNAME/AI-Native-Product-Value-System.git
   cd AI-Native-Product-Value-System
   ```
3. **Bootstrap your environment** (works offline at **\$0.00 external API cost**):
   ```bash
   ./scripts/setup_dev_env.sh
   ```
4. **Explore the codebase**: Follow the [Developer Onboarding Hub](docs/onboarding/index.md) and [First Contribution Tutorial](docs/onboarding/first_contribution.md).
5. **Create a feature branch**:
   ```bash
   git checkout -b feat/your-feature-name
   ```
6. **Verify local checks**, commit using Conventional Commits, push to your fork, and open a Pull Request.

---

## How to Contribute

- **Report bugs**: Open a [Bug Report](.github/ISSUE_TEMPLATE/bug_report.yml) with reproduction steps and `pvs-diagnose` output.
- **Suggest features**: Open a [Feature Request](.github/ISSUE_TEMPLATE/feature_request.yml) (or start an `[RFC]` discussion for architectural changes per [GOVERNANCE.md](.github/GOVERNANCE.md)).
- **Report performance regressions**: Use the [Performance Issue Template](.github/ISSUE_TEMPLATE/performance.yml).
- **Improve documentation**: Use the [Documentation Template](.github/ISSUE_TEMPLATE/documentation.yml).
- **Start with starter issues**: Look for [`good first issue`](https://github.com/vfcarida/AI-Native-Product-Value-System/labels/good%20first%20issue) and [`help wanted`](https://github.com/vfcarida/AI-Native-Product-Value-System/labels/help%20wanted) labels.
- **Review Pull Requests**: Follow our [Maintainer Review Guidelines](docs/maintainers/review_guidelines.md).

---

## Development Setup

### Prerequisites

- **Python**: `3.12+`
- **Git**: `2.40+`
- **Node.js**: `24+` *(optional — required only for the `web/` Next.js Internal Engineering Portal)*
- **Docker**: *(optional — required only for `make platform-up` full stack or live container sandbox tests)*

### One-Command Setup (Recommended)

```bash
./scripts/setup_dev_env.sh
```

On Windows PowerShell (native):

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,docs,quality,diagnostics,devx]"
python scripts/generate_api_key_config.py --non-interactive --output .env
python scripts/validate_dev_env.py
```

For full VSCode Pylance/Ruff integration, `pvs-repl`, and `pvs-diagnose` workflows, see [Developer Environment Setup](docs/onboarding/dev_environment_setup.md).

Run `make help` for additional shortcuts (`make dev-setup`, `make test`, `make test-platform`, `make lint`, `make validate-policies`, `make openapi-check`, `make web-test`, `make platform-up`).

---

## Quality Standards & Automated Gates

Every pull request must satisfy these automated checks before merge:

1. **Linting & Formatting (`ruff`, line-length `100`)**:
   ```bash
   ruff check --line-length 100 src/product_value_system/ tests/ scripts/
   ```
2. **Strict Type Checking (`mypy`, `0` errors)**:
   ```bash
   mypy src/product_value_system/
   ```
3. **Code Complexity & Trend Ratchet (`CC <= 15` on changed files)**:
   ```bash
   python scripts/check_quality_gates.py --baseline config/quality_baseline.json
   ```
4. **Tests & Coverage (`>= 85%` on new modules, `>= 75%` mutation score on critical modules)**:
   ```bash
   pytest tests/ -v -m "not integration_real"
   ```
5. **Docstrings (`interrogate >= 90%`) & Strict Sphinx API Build (`-W`, `0` warnings)**:
   ```bash
   interrogate src/product_value_system/ -c pyproject.toml --fail-under=90
   python -m sphinx -W --keep-going -b html docs docs/_build/html
   ```
6. **Secret Scanning, Policy Parity & Lockfile Check**:
   ```bash
   python -m product_value_system.security.detect_secrets src/ config/ deploy/ prompts/ .github/ web/src/
   python scripts/generate-lockfile.py --check
   make validate-policies
   make openapi-check
   ```
7. **Web Portal Gates (`web/`, when modifying frontend files)**:
   ```bash
   make web-typecheck && make web-lint && make web-test && make web-build
   ```

---

## Commit Guidelines

We follow [Conventional Commits](https://www.conventionalcommits.org/):

```text
<type>(<scope>): <concise imperative summary>

<optional body explaining WHY, not just WHAT>

Closes #<issue-number>
```

Allowed types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`.

- Keep commits atomic (one logical change per commit).
- Never bypass `.git/hooks/pre-commit` (`--no-verify` is prohibited).

---

## Pull Request Process

1. Rebase onto the latest `main` branch (`git fetch origin && git rebase origin/main`).
2. Fill out every section of the [Pull Request Template](.github/PULL_REQUEST_TEMPLATE.md) and link related issues (`Closes #123`).
3. Add an entry under `## [Unreleased]` (or the target version) in [CHANGELOG.md](CHANGELOG.md).
4. **Review SLA**: A maintainer will provide initial triage/review within **72 hours**.
5. **Merge Strategy**: Squash and merge after at least 1 maintainer approval and green CI gates.

---

## Issue Reporting & Security

- **Bugs, Features, Docs, Performance**: Choose the matching template on GitHub Issues (`/issues/new/choose`).
- **Questions & Ideas**: Use [GitHub Discussions](https://github.com/vfcarida/AI-Native-Product-Value-System/discussions) rather than filing blank issues.
- **Security Vulnerabilities**: **Never open a public issue for a security vulnerability.** Report privately via [GitHub Security Advisories](https://github.com/vfcarida/AI-Native-Product-Value-System/security/advisories/new) following [SECURITY.md](SECURITY.md) and [.github/SECURITY.md](.github/SECURITY.md).

---

## How to Extend the System

Follow our task-oriented [How-To Guides](docs/howto/README.md):

- [Create a Custom Agent](docs/howto/create-custom-agent.md)
- [Define Cedar Policies](docs/howto/define-policies.md)
- [Write Calibrated Evaluations](docs/howto/write-evaluations.md)
- [Integrate a New Model Provider](docs/howto/integrate-model-provider.md)
- [Extend the Policy Engine](docs/howto/extend-policy-engine.md)

---

## Community & Recognition

- [Community Overview](docs/community/index.md) · [Communication Channels](docs/community/communication.md) · [FAQ](docs/community/faq.md) · [Contributor Recognition](docs/community/recognition.md)
- [Governance Model](.github/GOVERNANCE.md) · [Maintainer Guides](docs/maintainers/index.md)

---

## License

By contributing to this repository, you agree that your contributions will be licensed under the [Apache License 2.0](LICENSE).
