# Detailed Developer Environment Setup

Follow this guide to configure a clean, reproducible local development environment with full IDE autocomplete, type checking, and offline `\$0` test execution.

## 1. Prerequisites

- **Python 3.12+** (`python --version`)
- **Git 2.40+**
- **VSCode** (recommended) or any PEP 561-compatible Python IDE
- *(Optional)* Docker Desktop for full PostgreSQL/Redis/Web stack (`make platform-up`)

## 2. One-Command Setup

### macOS / Linux / WSL / Git Bash
```bash
./scripts/setup_dev_env.sh
```

### Windows PowerShell
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,docs,quality,diagnostics,devx]"
python scripts/generate_api_key_config.py --non-interactive --output .env
python scripts/validate_dev_env.py
```

## 3. Configuring Live LLM API Keys (Optional)

All unit, DevX, diagnostics, metrics, security, and golden-dataset tests run **completely offline at \$0.00** using `MockModelAdapter`. To run opt-in live provider integration tests:

```bash
python scripts/generate_api_key_config.py --force
```

Never commit `.env` (protected by `.gitignore` and `.git/hooks/pre-commit`).

## 4. VSCode IDE Integration

Open the repository folder in VSCode and accept the prompt to install recommended extensions (`.vscode/extensions.json`):

- **Pylance (`ms-python.vscode-pylance`)**: Uses `src/product_value_system/py.typed` and `python.analysis.extraPaths` for `< 100 ms` autocomplete and Google-style docstring hover tooltips.
- **Ruff (`charliermarsh.ruff`)**: Auto-formats and organizes imports on save (`lineLength: 100`).
- **Debug Configurations (`.vscode/launch.json`)**: Launch `pvs-repl`, `pvs-diagnose`, or `pytest` with breakpoints directly from the Run & Debug sidebar.
- **Tasks (`.vscode/tasks.json`)**: Run tests, diagnostics, complexity gates, and Sphinx HTML builds via `Ctrl/Cmd+Shift+P` -> `Tasks: Run Task`.

## 5. Verify Your Setup

```bash
python scripts/validate_dev_env.py
pvs-diagnose --category=all --fix
```

If any check fails, consult [Troubleshooting Hub](../troubleshooting/index.md).

Back to [Onboarding Hub](index.md) · Next: [Architecture Walkthrough](architecture_walkthrough.md).
