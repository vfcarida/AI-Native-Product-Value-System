"""CLI Subcommands for Banking-Scale PR Governance (``pvs pr-gov``, Wave 27C).

Provides zero-dependency, CI-friendly subcommands emitting JSON or human output
with semantic exit codes (``0`` = pass, ``6`` = fail-closed governance gate block):
- ``pvs pr-gov triage-sarif <sarif.json> [--vex sbom.cdx.json]``
- ``pvs pr-gov check-readiness --diff <patch> --checks <checks.json>``
- ``pvs pr-gov verify-attestation <bundle.json> --secret-env PVS_AUDIT_SIGNING_KEY``
- ``pvs pr-gov export-shield <shield.json> --format tetragon|falco|envoy|wafv2``
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

EXIT_OK = 0
EXIT_GATE_BLOCKED = 6


def register_pr_gov_subparser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Register ``pvs pr-gov`` and its 4 subcommands."""
    pr_gov = subparsers.add_parser(
        "pr-gov",
        help="Banking-scale PR governance gates (SARIF triage, readiness, attestation, shields)",
    )
    sub = pr_gov.add_subparsers(dest="pr_gov_action", help="PR governance action")

    # 1. triage-sarif
    ts = sub.add_parser("triage-sarif", help="Run Gate 1 SARIF 2.1.0 + CycloneDX VEX funnel")
    ts.add_argument("sarif_file", type=Path, help="Path to SARIF 2.1.0 JSON report")
    ts.add_argument("--repo", required=True, help="Repository slug (e.g. bank/pix-gateway)")
    ts.add_argument("--team", default="platform", help="Owning team slug")
    ts.add_argument("--vex", type=Path, default=None, help="Optional CycloneDX VEX JSON file")
    ts.add_argument("--kev", nargs="*", default=[], help="Known CISA KEV CVE IDs")
    ts.add_argument("--internet-exposed", action="store_true", default=False)
    ts.add_argument("--json", action="store_true", dest="as_json", default=False)

    # 2. check-readiness
    cr = sub.add_parser(
        "check-readiness",
        help="Run fail-closed PR Readiness & Read-Only Test Lock",
    )
    cr.add_argument("--repo", required=True, help="Repository slug")
    cr.add_argument("--commit-sha", required=True, help="Exact candidate head commit SHA")
    cr.add_argument("--diff", type=Path, default=None, help="Optional unified diff file")
    cr.add_argument("--checks", type=Path, required=True, help="JSON file listing CI check signals")
    cr.add_argument("--changed-files", nargs="*", default=[], help="Modified file paths")
    cr.add_argument("--cwe", nargs="*", default=[], help="Associated CWE identifiers")
    cr.add_argument("--mode", choices=["observe_only", "enforced"], default="observe_only")
    cr.add_argument("--pov-verified", action="store_true", default=False)
    cr.add_argument("--json", action="store_true", dest="as_json", default=False)

    # 3. verify-attestation
    va = sub.add_parser(
        "verify-attestation",
        help="Cryptographically verify a 5-link BACEN in-toto/SLSA attestation bundle offline",
    )
    va.add_argument("bundle_file", type=Path, help="Path to attestation JSON bundle")
    va.add_argument(
        "--secret-env",
        default="PVS_AUDIT_SIGNING_KEY",
        help="Environment variable holding HMAC signing key",
    )
    va.add_argument("--json", action="store_true", dest="as_json", default=False)

    # 4. export-shield
    es = sub.add_parser(
        "export-shield",
        help="Compile a runtime shield JSON record into Tetragon/Falco/Envoy/WAFv2 manifest",
    )
    es.add_argument("shield_file", type=Path, help="Path to RuntimeShieldPolicy JSON file")
    es.add_argument(
        "--format",
        dest="manifest_format",
        choices=["tetragon", "falco", "envoy", "wafv2"],
        default="tetragon",
    )
    es.add_argument("--output", type=Path, default=None, help="Optional file to write manifest")
    es.add_argument("--json", action="store_true", dest="as_json", default=False)


def _split_diff_by_file(diff_text: str) -> dict[str, str]:
    """Split a unified diff text into ``{path: patch}`` segments."""
    patches: dict[str, list[str]] = {}
    current: str | None = None
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            parts = line.strip().split()
            if len(parts) >= 4 and parts[3].startswith("b/"):
                current = parts[3][2:]
                patches.setdefault(current, []).append(line)
            else:
                current = None
        elif current is not None:
            patches[current].append(line)
    return {k: "".join(v) for k, v in patches.items()}


def _cmd_triage_sarif(args: argparse.Namespace) -> int:
    from product_value_system.integrations.sarif_ingestor import triage_sarif_document

    sarif_doc = json.loads(Path(args.sarif_file).read_text(encoding="utf-8"))
    vex_doc = (
        json.loads(Path(args.vex).read_text(encoding="utf-8"))
        if getattr(args, "vex", None) is not None
        else None
    )
    report, summary = triage_sarif_document(
        sarif_doc,
        repo=str(args.repo),
        team=str(args.team),
        internet_exposed=bool(args.internet_exposed),
        vex_doc=vex_doc,
        kev_cves=list(args.kev or ()),
    )
    out = {"sarif_report": report.to_dict(), **summary.to_dict()}
    if args.as_json:
        print(json.dumps(out, indent=2))
    else:
        print(
            f"SARIF Triage [{args.repo}]: total={summary.total_findings} "
            f"tier0_deferred={summary.tier0_deferred_count} "
            f"unanalyzed={summary.unanalyzed_count} "
            f"admitted={summary.admitted_count} "
            f"noise_cut={summary.noise_reduction_pct:.1f}%"
        )
    return EXIT_OK


def _load_diff_and_line_count(diff_path: Path | None) -> tuple[dict[str, str], int]:
    """Load unified diff file and return ``(file_patches, changed_line_count)``."""
    if diff_path is None:
        return {}, 0
    raw_diff = Path(diff_path).read_text(encoding="utf-8")
    patches = _split_diff_by_file(raw_diff)
    diff_lines = sum(
        1
        for ln in raw_diff.splitlines()
        if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---"))
    )
    return patches, diff_lines


def _load_cli_check_signals(checks_path: Path, commit_sha: str) -> list[Any]:
    """Parse check signal JSON file into ``CheckRunSignal`` objects."""
    from product_value_system.fabric.pov_and_readiness import CheckRunSignal, CheckStatus

    raw_checks = json.loads(Path(checks_path).read_text(encoding="utf-8"))
    check_list = raw_checks if isinstance(raw_checks, list) else raw_checks.get("checks", [])
    valid_st = {"passed", "failed", "skipped", "pending", "missing"}
    signals: list[CheckRunSignal] = []
    for item in check_list:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        raw_st = str(item.get("status") or "missing").lower()
        status: CheckStatus = raw_st if raw_st in valid_st else "missing"  # type: ignore[assignment]
        collected = item.get("tests_collected")
        signals.append(
            CheckRunSignal(
                name=str(item["name"]),
                status=status,
                commit_sha=str(item.get("commit_sha") or commit_sha),
                tests_collected=int(collected) if collected is not None else None,
                command=str(item.get("command") or ""),
            )
        )
    return signals


def _cmd_check_readiness(args: argparse.Namespace) -> int:
    from product_value_system.fabric.pov_and_readiness import (
        DEFAULT_EXPECTED_CHECKS_BY_TIER,
        PRReadinessGate,
    )
    from product_value_system.fabric.risk_tier_engine import (
        AsymmetricRiskClassifier,
        DeterministicPRFacts,
        ProbabilisticAISignals,
    )
    from product_value_system.fabric.verification_guards import VerificationGuardSuite

    patches, diff_lines = _load_diff_and_line_count(getattr(args, "diff", None))
    changed_files = tuple(args.changed_files or sorted(patches.keys()))
    signals = _load_cli_check_signals(Path(args.checks), str(args.commit_sha))

    guards = VerificationGuardSuite.evaluate_security_pr(patches)
    classifier = AsymmetricRiskClassifier()
    facts = DeterministicPRFacts(
        repo=str(args.repo),
        pr_number=1,
        commit_sha=str(args.commit_sha),
        changed_files=changed_files,
        changed_lines=max(1, diff_lines) if changed_files else diff_lines,
        cwe_ids=tuple(args.cwe or ()),
        pov_verified=bool(args.pov_verified),
        readiness_passed=True,
        test_lock_intact=guards.passed,
        is_security_pr=True,
    )
    prelim = classifier.classify(facts, ai_signals=ProbabilisticAISignals())
    expected = DEFAULT_EXPECTED_CHECKS_BY_TIER.get(
        int(prelim.final_tier), DEFAULT_EXPECTED_CHECKS_BY_TIER[2]
    )
    readiness = PRReadinessGate.evaluate(
        commit_sha=str(args.commit_sha),
        changed_lines=facts.changed_lines,
        expected_checks=expected,
        reported_checks=signals,
    )
    final_facts = DeterministicPRFacts(**{**facts.__dict__, "readiness_passed": readiness.ready})
    classification = classifier.classify(final_facts, ai_signals=ProbabilisticAISignals())
    passed = readiness.ready and guards.passed
    out = {
        "mode": args.mode,
        "passed": passed,
        "classification": classification.to_dict(),
        "readiness": readiness.to_dict(),
        "guards": guards.to_dict(),
        "expected_checks": list(expected),
    }
    if args.as_json:
        print(json.dumps(out, indent=2))
    else:
        print(
            f"PR Readiness [{args.repo}@{args.commit_sha[:8]}] mode={args.mode} "
            f"tier={int(classification.final_tier)} ready={readiness.ready} "
            f"test_lock_ok={guards.passed}"
        )
    return EXIT_OK if (args.mode == "observe_only" or passed) else EXIT_GATE_BLOCKED


def _cmd_verify_attestation(args: argparse.Namespace) -> int:
    from product_value_system.compliance.pr_attestation import (
        PRAttestationBundle,
        PRAttestationIssuer,
    )
    from product_value_system.compliance.signing import AuditSigner

    raw: dict[str, Any] = json.loads(Path(args.bundle_file).read_text(encoding="utf-8"))
    secret = os.environ.get(str(args.secret_env), "").strip()
    if not secret:
        raise RuntimeError(f"Signing secret environment variable '{args.secret_env}' is not set")

    stmt = raw.get("in_toto_statement") or {}
    links = (stmt.get("predicate") or {}).get("links") or {}
    bundle = PRAttestationBundle(
        attestation_id=str(raw["attestation_id"]),
        tenant_id=str(raw["tenant_id"]),
        repo=str(raw["repo"]),
        pr_number=int(raw["pr_number"]),
        commit_sha=str(raw["commit_sha"]),
        link_1_intention=dict(links.get("1_intention") or {}),
        link_2_provenance=dict(links.get("2_provenance") or {}),
        link_3_verification=dict(links.get("3_verification") or {}),
        link_4_approval=dict(links.get("4_approval") or {}),
        link_5_release=dict(links.get("5_release") or {}),
        created_at=str(raw["created_at"]),
        retain_until=str(raw["retain_until"]),
        retention_years=int(raw.get("retention_years", 5)),
        regulatory_frameworks=tuple(raw.get("regulatory_frameworks") or ()),
        bundle_sha256=str(raw.get("bundle_sha256", "")),
        signature_hmac=str(raw.get("signature_hmac", "")),
        key_fingerprint=str(raw.get("key_fingerprint", "")),
    )
    issuer = PRAttestationIssuer(signer=AuditSigner(secret.encode("utf-8")))
    valid, errors = issuer.verify(bundle)
    out = {
        "attestation_id": bundle.attestation_id,
        "repo": bundle.repo,
        "pr_number": bundle.pr_number,
        "commit_sha": bundle.commit_sha,
        "verified": valid,
        "errors": list(errors),
        "retain_until": bundle.retain_until,
    }
    if args.as_json:
        print(json.dumps(out, indent=2))
    else:
        status = "VERIFIED" if valid else "FAILED"
        print(
            f"Attestation [{bundle.attestation_id}] {status} "
            f"(retain_until={bundle.retain_until})"
        )
        for err in errors:
            print(f"  ERROR: {err}")
    return EXIT_OK if valid else EXIT_GATE_BLOCKED


def _cmd_export_shield(args: argparse.Namespace) -> int:
    from product_value_system.fabric.runtime_shield_manifests import render_runtime_shield_manifest

    raw = json.loads(Path(args.shield_file).read_text(encoding="utf-8"))
    rendered = render_runtime_shield_manifest(raw, args.manifest_format)
    if getattr(args, "output", None) is not None:
        Path(args.output).write_text(rendered.content, encoding="utf-8")
    if args.as_json:
        print(json.dumps(rendered.to_dict(), indent=2))
    else:
        print(rendered.content, end="")
    return EXIT_OK


def pr_gov_command(args: argparse.Namespace) -> int:
    """Dispatch ``pvs pr-gov`` subcommands."""
    action = str(getattr(args, "pr_gov_action", None) or "").strip().lower()
    if action == "triage-sarif":
        return _cmd_triage_sarif(args)
    if action == "check-readiness":
        return _cmd_check_readiness(args)
    if action == "verify-attestation":
        return _cmd_verify_attestation(args)
    if action == "export-shield":
        return _cmd_export_shield(args)
    print("Usage: pvs pr-gov {triage-sarif|check-readiness|verify-attestation|export-shield}")
    return 1


__all__ = ["pr_gov_command", "register_pr_gov_subparser"]
