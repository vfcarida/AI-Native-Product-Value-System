"""Tests for the pvs-diagnose CLI, ConsoleReporter, and JSONReporter (W8-02)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from rich.console import Console

from product_value_system.__version__ import __version__
from product_value_system.diagnostics.cli import _compute_exit_code, cli, diagnose, explain
from product_value_system.diagnostics.health_checks.base import (
    HealthCheckCategory,
    HealthCheckResult,
    HealthCheckStatus,
)
from product_value_system.diagnostics.rca_engine import RootCauseAnalyzer
from product_value_system.diagnostics.remediation import RemediationEngine
from product_value_system.diagnostics.reports import ConsoleReporter, JSONReporter

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_compute_exit_code_posix_contract() -> None:
    """Exit code follows 0=all pass/skip, 1=any fail, 2=warnings only."""
    assert _compute_exit_code([HealthCheckStatus.PASSED, HealthCheckStatus.SKIPPED]) == 0
    assert _compute_exit_code([HealthCheckStatus.PASSED, HealthCheckStatus.WARNING]) == 2
    assert (
        _compute_exit_code(
            [HealthCheckStatus.PASSED, HealthCheckStatus.WARNING, HealthCheckStatus.FAILED]
        )
        == 1
    )


def test_json_reporter_payload_and_stream_output() -> None:
    """JSONReporter emits valid schema-versioned JSON with summary and RCA."""
    results = [
        HealthCheckResult(
            name="AdapterAuthenticationCheck",
            category=HealthCheckCategory.ADAPTER,
            status=HealthCheckStatus.FAILED,
            message="401 Unauthorized invalid API key",
            duration_ms=4.5,
        ),
        HealthCheckResult(
            name="PythonVersionCheck",
            category=HealthCheckCategory.DEPENDENCY,
            status=HealthCheckStatus.PASSED,
            message="Python 3.12 ok",
            duration_ms=0.5,
        ),
    ]
    rca = RootCauseAnalyzer()
    causes = rca.analyze(results)
    plans = RemediationEngine(rca).suggest(results, root_causes=causes)

    buf = io.StringIO()
    reporter = JSONReporter(stream=buf)
    rendered = reporter.report(results, root_causes=causes, remediations=plans, version=__version__)
    parsed = json.loads(rendered)
    assert parsed["schema_version"] == "1.0.0"
    assert parsed["overall_status"] == "failed"
    assert parsed["exit_code"] == 1
    assert parsed["summary"]["total"] == 2
    assert parsed["summary"]["passed"] == 1
    assert parsed["summary"]["failed"] == 1
    assert len(parsed["root_causes"]) >= 1
    assert len(parsed["remediations"]) >= 1
    assert json.loads(buf.getvalue())["summary"]["total"] == 2


def test_console_reporter_renders_table_rca_and_fix_panels() -> None:
    """ConsoleReporter outputs check statuses, verbose details, RCA, and remediation steps."""
    results = [
        HealthCheckResult(
            name="AdapterAuthenticationCheck",
            category=HealthCheckCategory.ADAPTER,
            status=HealthCheckStatus.FAILED,
            message="401 Unauthorized",
            details={"provider": "anthropic"},
            remediation_hint="Set ANTHROPIC_API_KEY",
            duration_ms=3.1,
        ),
        HealthCheckResult(
            name="MockAdapterHealthCheck",
            category=HealthCheckCategory.ADAPTER,
            status=HealthCheckStatus.PASSED,
            message="Mock ok",
            duration_ms=0.8,
        ),
    ]
    rca = RootCauseAnalyzer()
    causes = rca.analyze(results)
    plans = RemediationEngine(rca).suggest(results, root_causes=causes)

    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    ConsoleReporter(console=console).report(
        results,
        root_causes=causes,
        remediations=plans,
        verbose=True,
        show_fix=True,
    )
    out = buf.getvalue()
    assert "AdapterAuthenticationCheck" in out
    assert "FAIL" in out
    assert "PASS" in out
    assert "Automated Root Cause Analysis" in out
    assert "Remediation:" in out
    assert "provider" in out


def test_cli_diagnose_category_dependency_json_exits_zero() -> None:
    """Running diagnose --category=dependency --json returns exit code 0 and valid JSON."""
    runner = CliRunner()
    res = runner.invoke(
        diagnose,
        ["--category=dependency", "--json", "--repo-root", str(REPO_ROOT)],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["summary"]["total"] >= 7
    assert data["summary"]["failed"] == 0


def test_cli_diagnose_all_json_has_50_plus_checks_and_zero_failures() -> None:
    """Full diagnose --category=all --json runs >= 50 checks with 0 critical failures."""
    runner = CliRunner()
    res = runner.invoke(
        diagnose,
        ["--category=all", "--json", "--repo-root", str(REPO_ROOT)],
    )
    assert res.exit_code in {0, 2}, res.output
    data = json.loads(res.output)
    assert data["summary"]["total"] >= 50
    assert data["summary"]["failed"] == 0


def test_cli_diagnose_console_verbose_and_fix() -> None:
    """Console output renders cleanly with --verbose and --fix flags."""
    runner = CliRunner()
    res = runner.invoke(
        diagnose,
        ["--category=config", "--verbose", "--fix", "--repo-root", str(REPO_ROOT)],
    )
    assert res.exit_code == 0, res.output
    assert "Summary" in res.output
    assert "ConfigurationValidationCheck" in res.output


def test_cli_group_default_dispatch_and_version() -> None:
    """Top-level `pvs-diagnose` supports --version, --help, and option-first flags."""
    runner = CliRunner()
    ver = runner.invoke(cli, ["--version"])
    assert ver.exit_code == 0
    assert __version__ in ver.output

    hlp = runner.invoke(cli, ["--help"])
    assert hlp.exit_code == 0
    assert "explain" in hlp.output

    direct = runner.invoke(cli, ["--category=dependency", "--json", "--repo-root", str(REPO_ROOT)])
    assert direct.exit_code == 0, direct.output
    assert json.loads(direct.output)["summary"]["total"] >= 7


def test_cli_explain_known_error_and_json_mode() -> None:
    """`pvs-diagnose explain` explains errors in both Rich text and JSON formats."""
    runner = CliRunner()
    res_text = runner.invoke(explain, ["AuthenticationError: 401 Unauthorized"])
    assert res_text.exit_code == 0
    assert "ANTHROPIC_API_KEY" in res_text.output or "Root Cause" in res_text.output

    res_json = runner.invoke(cli, ["explain", "PVS-SEC-001", "--json"])
    assert res_json.exit_code == 0
    data = json.loads(res_json.output)
    assert data["catalog_matches"][0]["code"] == "PVS-SEC-001"


def test_cli_explain_unmatched_error_graceful() -> None:
    """Unmatched error string returns helpful fallback guidance with exit code 0."""
    runner = CliRunner()
    res = runner.invoke(explain, ["zyxwvut_completely_unknown_token_12345"])
    assert res.exit_code == 0
    assert "pvs-diagnose --category=all" in res.output


def test_cli_exit_code_1_on_simulated_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI exits with POSIX code 1 when any health check fails."""
    fake_results = [
        HealthCheckResult(
            name="AnthropicKeyFormatCheck",
            category=HealthCheckCategory.ADAPTER,
            status=HealthCheckStatus.FAILED,
            message="ANTHROPIC_API_KEY malformed",
        )
    ]
    monkeypatch.setattr(
        "product_value_system.diagnostics.cli.run_all_health_checks",
        lambda **_kwargs: fake_results,
    )
    runner = CliRunner()
    res = runner.invoke(diagnose, ["--category=adapter", "--json"])
    assert res.exit_code == 1
    assert json.loads(res.output)["overall_status"] == "failed"


def test_cli_exit_code_2_on_simulated_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI exits with POSIX code 2 when warnings exist without hard failures."""
    fake_results = [
        HealthCheckResult(
            name="AdapterAuthenticationCheck",
            category=HealthCheckCategory.ADAPTER,
            status=HealthCheckStatus.WARNING,
            message="Some credentials missing",
        )
    ]
    monkeypatch.setattr(
        "product_value_system.diagnostics.cli.run_all_health_checks",
        lambda **_kwargs: fake_results,
    )
    runner = CliRunner()
    res = runner.invoke(diagnose, ["--category=adapter", "--fix"])
    assert res.exit_code == 2
    assert "WARN" in res.output
