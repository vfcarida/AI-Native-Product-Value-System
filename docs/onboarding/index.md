# Developer Onboarding Hub (< 1 Day to First Contribution)

Welcome to the **AI-Native Product Value System**! This onboarding path takes you from a fresh `git clone` to a verified local environment, interactive debugging session (`pvs-repl`), and your first merged pull request at **\$0.00 external API cost**.

## 5-Minute Bootstrap

```bash
# macOS / Linux / Windows Git Bash / WSL
./scripts/setup_dev_env.sh

# Windows PowerShell (native)
python -m pip install -e ".[dev,docs,quality,diagnostics,devx]"
python scripts/generate_api_key_config.py --non-interactive --output .env
python scripts/validate_dev_env.py
```

## Day-1 Onboarding Journey

| Step | Guide | Target Time | Outcome |
| :---: | :--- | :---: | :--- |
| 1 | [Developer Environment Setup](dev_environment_setup.md) | 15 min | Verified Python 3.12+, `.env`, VSCode Pylance/Ruff, `pvs-repl`, and `pvs-diagnose` |
| 2 | [Architecture Walkthrough](architecture_walkthrough.md) | 45 min | Clear mental map of all 8 platform layers, control plane, and data flows |
| 3 | [First Contribution Tutorial](first_contribution.md) | 90 min | Hands-on practice adding a test/check, running quality gates, and opening a clean PR |
| 4 | [Day-1 Onboarding Checklist](checklist.md) | 15 min | Self-verification checklist and quarterly DevX feedback loop |

## Everyday DevX Tools

```bash
pvs-repl                                       # Interactive debugging REPL (12 commands)
pvs-diagnose --category=all --fix              # 54 automated health checks + RCA + remediation
pvs-diagnose explain "<error message>"         # Instant root-cause & runbook lookup
python scripts/check_quality_gates.py          # Verify CC <= 15 and zero trend regressions
python tools/pvs-dev validate                  # Unified local DevX helper
```

## Related Hubs

- [Documentation Hub](../README.md)
- [Troubleshooting Hub (20 SRE Runbooks)](../troubleshooting/index.md)
- [Code Complexity & Mutation Testing Hub](../metrics/index.md)
- [Sphinx Auto-Generated API Portal](../index.rst)
