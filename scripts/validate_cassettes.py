#!/usr/bin/env python3
"""Validate VCR.py YAML cassettes for schema integrity, secret hygiene, and hash locks (W2-02).

Checks performed on every ``*.yaml`` file under ``tests/cassettes/``:
1. Valid UTF-8 YAML syntax with VCR.py ``version: 1`` and non-empty ``interactions`` list.
2. Required ``request`` (``method``, ``uri``, ``headers``) and ``response`` (``status.code``,
   ``headers``, ``body``) entries.
3. Sensitive HTTP headers (``authorization``, ``api-key``, ``x-api-key``, ``x-goog-api-key``,
   ``cookie``, ``set-cookie``) strictly sanitized to ``REDACTED``.
4. Zero leaked provider API keys (regex check + W1-02 ``HybridSecretDetector``).
5. Optional cross-OS LF-normalized SHA-256 verification against ``tests/cassettes/.hashes.json``.

Usage:
    python scripts/validate_cassettes.py
    python scripts/validate_cassettes.py --check-hashes --use-ml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from product_value_system.security.hybrid_secret_detector import (  # noqa: E402
    HybridSecretDetector as PresidioHybridSecretDetector,
)

DEFAULT_CASSETTE_DIR = REPO_ROOT / "tests" / "cassettes"
DEFAULT_HASHES_PATH = DEFAULT_CASSETTE_DIR / ".hashes.json"

SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "api-key",
        "x-api-key",
        "x-goog-api-key",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-auth-token",
    }
)

API_KEY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-(?:api03)-[A-Za-z0-9_\-]{24,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)


@dataclass
class CassetteValidationReport:
    """Structured result from validating a VCR cassette directory."""

    cassette_dir: str
    cassette_count: int = 0
    total_interactions: int = 0
    total_bytes: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.errors and self.cassette_count > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "cassette_dir": self.cassette_dir,
            "is_valid": self.is_valid,
            "cassette_count": self.cassette_count,
            "total_interactions": self.total_interactions,
            "total_kb": round(self.total_bytes / 1024.0, 2),
            "errors": self.errors,
        }


def _normalized_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _check_headers_sanitized(
    filename: str,
    idx: int,
    side: str,
    headers: Any,
    errors: list[str],
) -> None:
    if not isinstance(headers, dict):
        errors.append(f"{filename}[{idx}].{side}: headers must be a mapping")
        return
    for key, values in headers.items():
        if str(key).lower() in SENSITIVE_HEADERS:
            items = values if isinstance(values, list) else [values]
            for val in items:
                if str(val).strip() not in {"REDACTED", "Bearer REDACTED"}:
                    errors.append(f"{filename}[{idx}].{side}: unsanitized sensitive header {key!r}")


def validate_cassettes(
    cassette_dir: str | Path = DEFAULT_CASSETTE_DIR,
    *,
    check_hashes: bool = False,
    hashes_path: str | Path = DEFAULT_HASHES_PATH,
    use_ml: bool = False,
) -> CassetteValidationReport:
    """Validate all YAML VCR.py cassettes inside ``cassette_dir``."""
    root = Path(cassette_dir)
    report = CassetteValidationReport(cassette_dir=str(root))
    if not root.is_dir():
        report.errors.append(f"Cassette directory not found: {root}")
        return report

    cassettes = sorted(root.glob("*.yaml"))
    if not cassettes:
        report.errors.append(f"No YAML cassettes found in {root}")
        return report

    report.cassette_count = len(cassettes)
    detector = PresidioHybridSecretDetector(confidence_threshold=0.75, enable_ml=use_ml)

    for cassette in cassettes:
        content = cassette.read_text(encoding="utf-8")
        report.total_bytes += cassette.stat().st_size
        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            report.errors.append(f"{cassette.name}: invalid YAML ({exc})")
            continue

        if not isinstance(data, dict):
            report.errors.append(f"{cassette.name}: root YAML node must be a mapping")
            continue

        if data.get("version") != 1:
            report.errors.append(f"{cassette.name}: expected VCR version 1")

        interactions = data.get("interactions")
        if not isinstance(interactions, list) or not interactions:
            report.errors.append(f"{cassette.name}: missing or empty 'interactions' list")
        else:
            report.total_interactions += len(interactions)
            for idx, entry in enumerate(interactions):
                if not isinstance(entry, dict):
                    report.errors.append(f"{cassette.name}[{idx}]: interaction must be a mapping")
                    continue
                req = entry.get("request")
                resp = entry.get("response")
                if not isinstance(req, dict) or not req.get("method") or not req.get("uri"):
                    report.errors.append(f"{cassette.name}[{idx}]: invalid request block")
                else:
                    _check_headers_sanitized(
                        cassette.name, idx, "request", req.get("headers"), report.errors
                    )
                if not isinstance(resp, dict) or not isinstance(resp.get("status"), dict):
                    report.errors.append(f"{cassette.name}[{idx}]: invalid response block")
                else:
                    if "code" not in resp["status"]:
                        report.errors.append(f"{cassette.name}[{idx}]: missing status.code")
                    _check_headers_sanitized(
                        cassette.name, idx, "response", resp.get("headers"), report.errors
                    )

        for label, pattern in API_KEY_PATTERNS:
            if pattern.search(content):
                report.errors.append(f"{cassette.name}: leaked credential matching {label}")

        findings = detector.detect(content)
        if findings:
            entities = sorted({f.entity_type for f in findings})
            report.errors.append(
                f"{cassette.name}: HybridSecretDetector flagged {', '.join(entities)}"
            )

    if check_hashes:
        hpath = Path(hashes_path)
        if not hpath.is_file():
            report.errors.append(f"Hash lock file not found: {hpath}")
        else:
            expected = json.loads(hpath.read_text(encoding="utf-8"))
            actual = {c.name: _normalized_sha256(c) for c in cassettes}
            for name, digest in actual.items():
                if expected.get(name) != digest:
                    report.errors.append(
                        f"{name}: SHA-256 mismatch "
                        "(run scripts/record_cassettes.py --update-hashes)"
                    )
            missing = sorted(set(expected.keys()) - set(actual.keys()))
            for name in missing:
                report.errors.append(f"{name}: listed in .hashes.json but missing on disk")

    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate VCR.py YAML cassettes (W2-02).")
    parser.add_argument("--cassette-dir", default=str(DEFAULT_CASSETTE_DIR))
    parser.add_argument("--hashes-path", default=str(DEFAULT_HASHES_PATH))
    parser.add_argument("--check-hashes", action="store_true", help="Verify .hashes.json digests")
    parser.add_argument("--use-ml", action="store_true", help="Enable Presidio + spaCy ML scan")
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = validate_cassettes(
        args.cassette_dir,
        check_hashes=args.check_hashes,
        hashes_path=args.hashes_path,
        use_ml=args.use_ml,
    )
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    elif report.is_valid:
        kb = report.total_bytes / 1024.0
        print(
            f"[OK] All {report.cassette_count} cassettes valid "
            f"({report.total_interactions} interactions, {kb:.1f} KB, 0 secrets leaked)"
        )
    else:
        print(
            f"[FAIL] Cassette validation failed with {len(report.errors)} error(s):",
            file=sys.stderr,
        )
        for err in report.errors:
            print(f"  - {err}", file=sys.stderr)
    return 0 if report.is_valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
