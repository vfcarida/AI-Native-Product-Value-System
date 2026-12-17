"""Example 37: Run unified OWASP LLM Top 10 checks with OWASPCompleteController."""

from __future__ import annotations

from product_value_system.security.owasp_complete import OWASPCompleteController


def main() -> None:
    """Run unified check_all and inspect 10/10 compliance coverage."""
    controller = OWASPCompleteController()
    result = controller.check_all(
        user_id="example-user",
        query="Recommend 3 experiments to improve day-30 retention.",
        output="Test guided onboarding checklist targeting >=48% 30-day retention.",
        confidence=0.89,
    )
    status = controller.get_coverage_report()
    assert result.passed is True
    assert status["coverage_percent"] == 100.0
    print(f"OWASP coverage={status['coverage_percent']:.0f}% | passed={result.passed}")


if __name__ == "__main__":
    main()
