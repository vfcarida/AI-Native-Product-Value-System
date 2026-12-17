"""CLI coverage reporter for OWASP LLM Top 10 (2025) security controls (W7-01)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from product_value_system.security.owasp_complete import OWASPCompleteController

_LABELS: tuple[tuple[str, str, bool], ...] = (
    ("LLM01_prompt_injection", "LLM01 Prompt Injection", False),
    ("LLM02_insecure_output", "LLM02 Insecure Output Handling", False),
    ("LLM03_data_poisoning", "LLM03 Training Data Poisoning", True),
    ("LLM04_model_dos", "LLM04 Model Denial of Service", False),
    ("LLM05_supply_chain", "LLM05 Supply Chain Vulnerabilities", True),
    ("LLM06_data_disclosure", "LLM06 Sensitive Information Disclosure", False),
    ("LLM07_insecure_plugins", "LLM07 Insecure Plugin Design", False),
    ("LLM08_excessive_agency", "LLM08 Excessive Agency", False),
    ("LLM09_misinformation", "LLM09 Misinformation", True),
    ("LLM10_model_theft", "LLM10 Model Theft", True),
)


def format_coverage_report(controller: OWASPCompleteController | None = None) -> str:
    """Format human-readable OWASP LLM Top 10 compliance table."""
    ctrl = controller or OWASPCompleteController()
    report = ctrl.get_coverage_report()
    controls = report["controls"]
    lines = [
        "OWASP LLM Top 10 Coverage Report",
        "================================",
    ]
    for key, label, is_new in _LABELS:
        status = controls.get(key, "missing").upper()
        badge = " [NEW]" if is_new else ""
        mark = "OK" if status == "ACTIVE" else "MISSING"
        lines.append(f"{label:<40s}: {mark} ({status}){badge}")
    lines.append("================================")
    lines.append(
        f"Overall Coverage: {report['coverage_percent']:.0f}% "
        f"({report['active_count']}/{report['total_controls']}) - {report['status']}"
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Execute main.

    Args:
        argv: Input value for argv.

    Returns:
        int: Computed result of ``main``.
    """
    parser = argparse.ArgumentParser(
        prog="python -m product_value_system.security.owasp_coverage_report",
        description="Display OWASP LLM Top 10 coverage status.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON coverage report",
    )
    args = parser.parse_args(argv)
    ctrl = OWASPCompleteController()
    if args.as_json:
        print(json.dumps(ctrl.get_coverage_report(), indent=2))
    else:
        print(format_coverage_report(ctrl))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
