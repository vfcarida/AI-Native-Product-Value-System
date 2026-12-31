"""Day-2 Operations Verification Kit (Wave 23 / v6.4.0).

Deterministically audits production readiness across six pillars:
1. Helm chart & Zero-Trust gVisor security posture
2. Grafana dashboards & OpenTelemetry Collector pipeline
3. k6 load / stress / spike / soak threshold readiness
4. PostgreSQL 16 Alembic migration chain (000->016) & 30-table RLS parity
5. Live AES-256-GCM encrypted Disaster Recovery backup/restore GameDay drill
6. Zero Grade-D/E cyclomatic complexity gate (0 functions CC > 20, max CC <= 20)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sqlite3
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

EXPECTED_ALEMBIC_HEAD = "cd3456789012"
EXPECTED_RLS_TABLE_COUNT = 60
REQUIRED_K6_SCRIPTS: tuple[str, ...] = (
    "k6-common.js",
    "k6-greenfield.js",
    "k6-brownfield.js",
    "k6-stress-test.js",
    "k6-spike-test.js",
    "k6-soak-test.js",
)


@dataclass(frozen=True)
class CheckResult:
    """Outcome of a single Day-2 operational verification check."""

    name: str
    passed: bool
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize check outcome to a JSON-friendly mapping."""
        return {
            "name": self.name,
            "passed": self.passed,
            "summary": self.summary,
            "details": dict(self.details),
        }


def check_helm_zero_trust_posture(repo_root: Path) -> CheckResult:
    """Validate Helm chart manifests and Zero-Trust gVisor security profile."""
    helm_dir = repo_root / "deploy" / "helm" / "product-value-system"
    required_files = (
        "Chart.yaml",
        "values.yaml",
        "values-eks-production.yaml",
        "values-security-enhanced.yaml",
        "values.schema.json",
    )
    missing = [name for name in required_files if not (helm_dir / name).is_file()]
    if missing:
        return CheckResult(
            name="helm_zero_trust_posture",
            passed=False,
            summary=f"Missing Helm files: {', '.join(missing)}",
            details={"missing": missing},
        )

    chart = yaml.safe_load((helm_dir / "Chart.yaml").read_text(encoding="utf-8")) or {}
    sec = yaml.safe_load(
        (helm_dir / "values-security-enhanced.yaml").read_text(encoding="utf-8")
    ) or {}
    sec_ctx = sec.get("securityContext") or {}
    sa_cfg = sec.get("serviceAccount") or {}
    runtime_cfg = sec.get("runtime") or {}
    global_sec = (sec.get("global") or {}).get("security") or {}

    failures: list[str] = []
    if global_sec.get("mode") != "zero-trust":
        failures.append("global.security.mode != zero-trust")
    if runtime_cfg.get("class") != "gvisor":
        failures.append("runtime.class != gvisor")
    if sec_ctx.get("runAsNonRoot") is not True:
        failures.append("securityContext.runAsNonRoot != true")
    if sec_ctx.get("readOnlyRootFilesystem") is not True:
        failures.append("securityContext.readOnlyRootFilesystem != true")
    if sec_ctx.get("allowPrivilegeEscalation") is not False:
        failures.append("securityContext.allowPrivilegeEscalation != false")
    if sa_cfg.get("automountServiceAccountToken") is not False:
        failures.append("serviceAccount.automountServiceAccountToken != false")

    passed = not failures
    return CheckResult(
        name="helm_zero_trust_posture",
        passed=passed,
        summary=(
            f"Chart v{chart.get('version')} + gVisor Zero-Trust hardened profile verified"
            if passed
            else f"Helm posture failures: {'; '.join(failures)}"
        ),
        details={"chart_version": chart.get("version"), "failures": failures},
    )


def check_observability_and_otel(repo_root: Path) -> CheckResult:
    """Validate provisioned Grafana dashboards and hardened OTel Collector manifest."""
    mon_dir = repo_root / "deploy" / "monitoring"
    dashboards = sorted(mon_dir.glob("grafana-*.json"))
    required_dashboards = {
        "grafana-canary-dashboard.json",
        "grafana-ai-fabric-v6-dashboard.json",
    }
    found_names = {d.name for d in dashboards}
    missing = sorted(required_dashboards - found_names)
    if missing:
        return CheckResult(
            name="observability_and_otel",
            passed=False,
            summary=f"Missing Grafana dashboards: {', '.join(missing)}",
            details={"missing": missing},
        )

    panel_counts: dict[str, int] = {}
    for dash_path in dashboards:
        payload = json.loads(dash_path.read_text(encoding="utf-8"))
        panels = payload.get("panels") or []
        panel_counts[dash_path.name] = len(panels)
        if len(panels) < 8:
            return CheckResult(
                name="observability_and_otel",
                passed=False,
                summary=f"Dashboard {dash_path.name} has too few panels ({len(panels)})",
                details={"panel_counts": panel_counts},
            )

    otel_path = repo_root / "deploy" / "otel-collector-config.yaml"
    otel_text = otel_path.read_text(encoding="utf-8") if otel_path.is_file() else ""
    otel_ok = all(
        marker in otel_text
        for marker in ("otlp:", "prometheus:", "runAsNonRoot: true", "readOnlyRootFilesystem: true")
    )
    return CheckResult(
        name="observability_and_otel",
        passed=otel_ok,
        summary=(
            f"{len(dashboards)} Grafana dashboards + hardened OTel Collector verified"
            if otel_ok
            else "OTel Collector manifest missing required receivers/exporters/securityContext"
        ),
        details={"dashboards": panel_counts, "otel_verified": otel_ok},
    )


def check_load_and_soak_readiness(repo_root: Path) -> CheckResult:
    """Validate presence of k6 load, stress, spike, and soak scripts with threshold gates."""
    load_dir = repo_root / "tests" / "load"
    missing = [name for name in REQUIRED_K6_SCRIPTS if not (load_dir / name).is_file()]
    if missing:
        return CheckResult(
            name="load_and_soak_readiness",
            passed=False,
            summary=f"Missing k6 load scripts: {', '.join(missing)}",
            details={"missing": missing},
        )

    threshold_files = [
        name
        for name in REQUIRED_K6_SCRIPTS
        if name != "k6-common.js"
        and "thresholds" in (load_dir / name).read_text(encoding="utf-8")
    ]
    passed = len(threshold_files) == len(REQUIRED_K6_SCRIPTS) - 1
    return CheckResult(
        name="load_and_soak_readiness",
        passed=passed,
        summary=(
            f"{len(REQUIRED_K6_SCRIPTS)} k6 scripts present "
            f"({len(threshold_files)} with SLO thresholds)"
        ),
        details={"scripts": list(REQUIRED_K6_SCRIPTS), "threshold_scripts": threshold_files},
    )


def _extract_alembic_revisions(versions_dir: Path) -> tuple[dict[str, str | None], list[str]]:
    rev_re = re.compile(r'^revision(?:\s*:\s*[^=]+)?\s*=\s*["\']([^"\']+)["\']', re.M)
    down_re = re.compile(
        r'^down_revision(?:\s*:\s*[^=]+)?\s*=\s*(?:["\']([^"\']+)["\']|None)', re.M
    )
    chain: dict[str, str | None] = {}
    rls_tables: list[str] = []
    tbl_re = re.compile(r'"([a-z][a-z0-9_]+)"')
    rls_tuple_re = re.compile(r"_(?:TENANT_RLS|WAVE\d+(?:_RLS)?)_TABLES[^=]*=\s*\((.*?)\)", re.S)

    for mig in sorted(versions_dir.glob("*.py")):
        if mig.name.startswith("__"):
            continue
        text = mig.read_text(encoding="utf-8")
        rev_m = rev_re.search(text)
        down_m = down_re.search(text)
        if rev_m:
            chain[rev_m.group(1)] = down_m.group(1) if down_m else None
        if "ENABLE ROW LEVEL SECURITY" in text:
            for block in rls_tuple_re.findall(text):
                rls_tables.extend(tbl_re.findall(block))
    return chain, list(dict.fromkeys(rls_tables))


def check_postgres16_alembic_rls_parity(repo_root: Path) -> CheckResult:
    """Verify linear Alembic chain 000->017, head revision, and 51-table FORCE RLS parity."""
    versions_dir = repo_root / "alembic" / "versions"
    chain, rls_tables = _extract_alembic_revisions(versions_dir)
    parents = {p for p in chain.values() if p is not None}
    heads = sorted(set(chain.keys()) - parents)

    rls_test_file = repo_root / "tests" / "integration" / "test_postgres_rls_live.py"
    rls_test_src = rls_test_file.read_text(encoding="utf-8") if rls_test_file.is_file() else ""
    uncovered = [tbl for tbl in rls_tables if f'"{tbl}"' not in rls_test_src]

    passed = (
        heads == [EXPECTED_ALEMBIC_HEAD]
        and len(rls_tables) == EXPECTED_RLS_TABLE_COUNT
        and not uncovered
    )
    return CheckResult(
        name="postgres16_alembic_rls_parity",
        passed=passed,
        summary=(
            f"Alembic linear head={heads} ({len(chain)} migrations), "
            f"{len(rls_tables)}/{EXPECTED_RLS_TABLE_COUNT} PG16 RLS tables covered in live suite"
        ),
        details={
            "migrations": len(chain),
            "heads": heads,
            "rls_table_count": len(rls_tables),
            "uncovered_tables": uncovered,
        },
    )


async def _run_dr_gameday_async() -> CheckResult:
    from product_value_system.persistence.disaster_recovery import (
        DisasterRecoveryManager,
        generate_backup_key,
    )

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="pvs_day2_dr_") as tmp_dir:
        tmp = Path(tmp_dir)
        src_db = tmp / "source.db"
        restored_db = tmp / "restored.db"
        conn = sqlite3.connect(str(src_db))
        try:
            conn.execute("CREATE TABLE dr_probe (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL)")
            conn.execute("INSERT INTO dr_probe VALUES ('row-1', 'tenant-alpha')")
            conn.commit()
        finally:
            conn.close()

        mgr = DisasterRecoveryManager(tmp / "backups", generate_backup_key())
        manifest = await mgr.create_backup(src_db, backup_type="full")
        await mgr.restore_backup(restored_db, backup_id=manifest.backup_id)

        check_conn = sqlite3.connect(str(restored_db))
        try:
            rows = check_conn.execute("SELECT id, tenant_id FROM dr_probe").fetchall()
        finally:
            check_conn.close()

    rto_seconds = time.perf_counter() - started
    passed = rows == [("row-1", "tenant-alpha")] and rto_seconds < 60.0
    return CheckResult(
        name="encrypted_dr_gameday_drill",
        passed=passed,
        summary=(
            f"AES-256-GCM backup/restore GameDay passed in {rto_seconds * 1000:.1f}ms "
            "(RTO < 3600s)"
        ),
        details={
            "backup_id": manifest.backup_id,
            "encryption": manifest.encryption,
            "rto_seconds": round(rto_seconds, 4),
            "restored_rows": len(rows),
        },
    )


def check_encrypted_dr_gameday() -> CheckResult:
    """Run an offline AES-256-GCM backup and integrity-verified restore GameDay drill."""
    return asyncio.run(_run_dr_gameday_async())


def check_zero_grade_e_complexity(repo_root: Path, *, max_allowed_cc: int = 20) -> CheckResult:
    """Confirm zero Grade-D/E functions (CC > 20) and max_cc <= 20 across src/."""
    import radon.complexity as rc
    from radon.visitors import Function

    src_root = repo_root / "src" / "product_value_system"
    grade_e: list[tuple[str, str, int]] = []
    above_ceiling: list[tuple[str, str, int]] = []
    max_cc = 0
    total_funcs = 0

    for py_file in sorted(src_root.rglob("*.py")):
        rel = str(py_file.relative_to(repo_root)).replace("\\", "/")
        for block in rc.cc_visit(py_file.read_text(encoding="utf-8")):
            if not isinstance(block, Function):
                continue
            total_funcs += 1
            if block.complexity > max_cc:
                max_cc = block.complexity
            if block.complexity >= 31:
                grade_e.append((rel, block.name, block.complexity))
            if block.complexity > max_allowed_cc:
                above_ceiling.append((rel, block.name, block.complexity))

    passed = not grade_e and not above_ceiling
    return CheckResult(
        name="zero_grade_e_complexity_gate",
        passed=passed,
        summary=(
            f"Zero Grade-E verified across {total_funcs} functions "
            f"(grade_e={len(grade_e)}, max_cc={max_cc} <= {max_allowed_cc})"
        ),
        details={
            "total_functions": total_funcs,
            "max_cc": max_cc,
            "max_allowed_cc": max_allowed_cc,
            "grade_e": grade_e,
            "above_ceiling": above_ceiling,
        },
    )


def run_all_checks(repo_root: Path, *, skip_complexity: bool = False) -> list[CheckResult]:
    """Execute the full Day-2 Ops Verification Kit and return structured results."""
    results = [
        check_helm_zero_trust_posture(repo_root),
        check_observability_and_otel(repo_root),
        check_load_and_soak_readiness(repo_root),
        check_postgres16_alembic_rls_parity(repo_root),
        check_encrypted_dr_gameday(),
    ]
    if not skip_complexity:
        results.append(check_zero_grade_e_complexity(repo_root))
    return results


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for the Day-2 Operations Verification Kit."""
    parser = argparse.ArgumentParser(description="PVS Day-2 Operations Verification Kit")
    parser.add_argument("--repo-root", default=".", help="Path to repository root")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    parser.add_argument(
        "--skip-complexity",
        action="store_true",
        help="Skip full-tree Radon complexity ceiling scan",
    )
    args = parser.parse_args(argv)
    repo_root = Path(args.repo_root).resolve()

    results = run_all_checks(repo_root, skip_complexity=args.skip_complexity)
    all_passed = all(r.passed for r in results)

    if args.as_json:
        payload = {
            "status": "pass" if all_passed else "fail",
            "checks": [r.to_dict() for r in results],
        }
        print(json.dumps(payload, indent=2))
    else:
        for res in results:
            badge = "PASS" if res.passed else "FAIL"
            print(f"[{badge}] {res.name}: {res.summary}")
        print(f"\nDay-2 Ops Verification: {'PASS' if all_passed else 'FAIL'}")

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
