#!/usr/bin/env python3
"""
Scan text from stdin for secrets.

Usage:
    cat file.txt | python scripts/scan-text.py
    git log --format=%B | python scripts/scan-text.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from product_value_system.security.hybrid_detector import HybridSecretDetector  # noqa: E402


def main() -> int:
    """Scan stdin for secrets."""
    detector = HybridSecretDetector(use_ml=False)

    text = sys.stdin.read()
    secrets = detector.find_secrets(text)

    if secrets:
        print("Secrets detected:", file=sys.stderr)
        for finding in secrets:
            print(f"  {finding.type}: {finding.snippet[:20]}...", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
