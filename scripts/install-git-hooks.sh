#!/usr/bin/env bash
#
# Install Git hooks for secret detection.
#
# Usage: ./scripts/install-git-hooks.sh

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOOKS_DIR="$REPO_ROOT/.git/hooks"

echo "Installing Git hooks..."

mkdir -p "$HOOKS_DIR"

ln -sf "../../scripts/pre-commit-secret-scan.py" "$HOOKS_DIR/pre-commit"
chmod +x "$HOOKS_DIR/pre-commit" || true
chmod +x "$REPO_ROOT/scripts/pre-commit-secret-scan.py" || true

echo "Pre-commit hook installed: $HOOKS_DIR/pre-commit"
if command -v pre-commit >/dev/null 2>&1 && [ -f "$REPO_ROOT/.pre-commit-config.yaml" ]; then
    echo "Tip: run 'pre-commit install' to also enable ruff, mypy, pvs doctor, and version-parity hooks."
fi

if [ "${1:-}" = "--with-commit-msg" ]; then
    cat > "$HOOKS_DIR/commit-msg" <<'EOF'
#!/usr/bin/env bash
msg_file="$1"
first_line="$(head -n 1 "$msg_file")"
if ! echo "$first_line" | grep -qE '^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([a-zA-Z0-9._/-]+\))?!?: .+'; then
    echo "ERROR: Commit message must follow Conventional Commits 1.0.0 (e.g. 'feat(api): add route')." >&2
    exit 1
fi
EOF
    chmod +x "$HOOKS_DIR/commit-msg" || true
    echo "Conventional Commits hook installed: $HOOKS_DIR/commit-msg"
fi

if [ ! -f "$REPO_ROOT/.secretignore" ]; then
    cat > "$REPO_ROOT/.secretignore" <<'EOF'
# .secretignore - Exempt files from secret scanning
#
# Use this file to exempt false positives or test files.
# Always include a justification comment.

# Test fixtures and security test suites (contain synthetic example secrets)
tests/fixtures/example_secrets.txt  # Example secrets for testing only
tests/security/  # Security unit tests contain synthetic test keys

# Documentation (may reference secret patterns)
docs/SECURITY.md  # Security documentation references patterns
docs/THREAT_MODEL.md  # Threat model references example patterns
docs/SECRET_MANAGEMENT.md  # Secret management guide

# Schema examples
schemas/examples/  # Schema examples may have UUIDs/hashes
EOF
    echo "Created .secretignore template"
fi

echo ""
echo "Git hooks installed successfully!"
