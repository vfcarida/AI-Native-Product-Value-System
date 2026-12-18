#!/usr/bin/env bash
# Product Value System — One-Command Developer Environment Setup (W8-04)
# Usage: ./scripts/setup_dev_env.sh [--skip-venv] [--offline]

set -euo pipefail

SKIP_VENV=false
OFFLINE_MODE=false
for arg in "$@"; do
  case "$arg" in
    --skip-venv) SKIP_VENV=true ;;
    --offline) OFFLINE_MODE=true ;;
    -h|--help)
      echo "Usage: ./scripts/setup_dev_env.sh [--skip-venv] [--offline]"
      exit 0
      ;;
  esac
done

echo "Product Value System — Developer Environment Setup"
echo "=================================================="

# 1. Verify Python 3.12+
PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi
"$PYTHON_BIN" -c "import sys; assert sys.version_info >= (3, 12), f'Python 3.12+ required (found {sys.version})'"
echo "[OK] Python $("$PYTHON_BIN" --version 2>&1)"

# 2. Create & activate virtual environment
if [ "$SKIP_VENV" = false ]; then
  if [ ! -d "venv" ]; then
    echo "[..] Creating virtual environment in ./venv ..."
    "$PYTHON_BIN" -m venv venv
  else
    echo "[OK] Reusing existing ./venv"
  fi
  if [ -f "venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source venv/bin/activate
  elif [ -f "venv/Scripts/activate" ]; then
    # shellcheck disable=SC1091
    source venv/Scripts/activate
  fi
  PYTHON_BIN="python"
fi

# 3. Install editable package with dev, docs, quality, diagnostics, and devx extras
if [ "$OFFLINE_MODE" = false ]; then
  echo "[..] Upgrading pip and installing package extras..."
  "$PYTHON_BIN" -m pip install --upgrade pip --quiet
  "$PYTHON_BIN" -m pip install -e ".[dev,docs,quality,diagnostics,devx]" --quiet
  echo "[OK] Dependencies installed"
fi

# 4. Generate .env template safely without overwriting existing local secrets
if [ ! -f ".env" ]; then
  "$PYTHON_BIN" scripts/generate_api_key_config.py --non-interactive --output .env
  echo "[OK] Created .env template (edit with your keys for live LLM runs; $0 mock mode works immediately)"
else
  echo "[OK] Preserved existing .env file"
fi

# 5. Validate environment readiness
echo "[..] Running developer environment validation..."
"$PYTHON_BIN" scripts/validate_dev_env.py

echo ""
echo "Setup complete! Quick next commands:"
echo "  1. Start interactive REPL:      pvs-repl"
echo "  2. Run diagnostic suite:        pvs-diagnose --category=all --fix"
echo "  3. Run fast unit test suite:    pytest tests/devx/ tests/metrics/ -q"
echo "  4. Read onboarding walkthrough: docs/onboarding/index.md"
