"""SARIF 2.1.0 & CycloneDX VEX/SBOM Ingestor for Gate 1 Pre-PR Triage (Wave 27A).

Parses industry-standard static/container/SCA scanner reports (CodeQL, Semgrep,
Trivy, Snyk, Mythos) in SARIF 2.1.0 format, correlates them with CycloneDX VEX
reachability/exploitability statements and optional CISA KEV / EPSS feeds, and
emits :class:`~product_value_system.fabric.remediation_funnel.FindingIntakeRecord`
entries ready for :class:`~product_value_system.fabric.remediation_funnel.PrePRReachabilityFunnel`.

Preserves all banking safety invariants:
- Pure Python stdlib (zero heavy ML imports; Slim ASGI Boot compliant).
- Legacy/dynamic languages (COBOL, dynamic reflection) default to ``unanalyzed``
  so SonarSource's safeguard prevents silent misclassification as Tier-0 safe.
- Accepted SARIF suppressions are counted and omitted without losing auditability.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from product_value_system.fabric.remediation_funnel import (
    CampaignThrottler,
    FindingIntakeRecord,
    FunnelBatchSummary,
    PrePRReachabilityFunnel,
    ReachabilityState,
)

_CWE_RE = re.compile(r"CWE[-_ ]?(\d+)", re.IGNORECASE)
_CVE_RE = re.compile(r"(CVE-\d{4}-\d{4,7})", re.IGNORECASE)

_EXT_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".java": "java",
    ".kt": "kotlin",
    ".go": "go",
    ".rs": "rust",
    ".cs": "csharp",
    ".cbl": "cobol",
    ".cob": "cobol",
    ".cpy": "cobol",
    ".rb": "ruby",
    ".php": "php",
    ".tf": "hcl",
    ".yaml": "yaml",
    ".yml": "yaml",
}

_UNANALYZED_LANGUAGES: frozenset[str] = frozenset({"cobol"})

_SARIF_LEVEL_TO_SEVERITY: dict[str, str] = {
    "error": "high",
    "warning": "medium",
    "note": "low",
    "none": "low",
}


@dataclass(frozen=True)
class VEXStatusRecord:
    """Normalized CycloneDX VEX exploitability statement for one vulnerability ID."""

    vuln_id: str
    state: str  # not_affected | exploitable | in_triage | false_positive | resolved
    justification: str = ""
    affected_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize VEX record to a JSON-safe dictionary."""
        return {
            "vuln_id": self.vuln_id,
            "state": self.state,
            "justification": self.justification,
            "affected_refs": list(self.affected_refs),
        }


@dataclass(frozen=True)
class SARIFParseReport:
    """Audit summary emitted when ingesting a SARIF 2.1.0 + optional CycloneDX VEX document."""

    tool_names: tuple[str, ...]
    raw_result_count: int
    parsed_findings: tuple[FindingIntakeRecord, ...]
    skipped_suppressed: int = 0
    vex_overrides_applied: int = 0
    kev_hits: int = 0
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Serialize SARIF parse summary to a JSON-safe dictionary."""
        return {
            "tool_names": list(self.tool_names),
            "raw_result_count": self.raw_result_count,
            "parsed_count": len(self.parsed_findings),
            "skipped_suppressed": self.skipped_suppressed,
            "vex_overrides_applied": self.vex_overrides_applied,
            "kev_hits": self.kev_hits,
            "warnings": list(self.warnings),
        }


def parse_cyclonedx_vex(vex_doc: Mapping[str, Any] | None) -> dict[str, VEXStatusRecord]:
    """Parse CycloneDX 1.4+ ``vulnerabilities[]`` VEX records keyed by uppercase ID."""
    if not isinstance(vex_doc, Mapping):
        return {}
    raw_vulns = vex_doc.get("vulnerabilities")
    if not isinstance(raw_vulns, list):
        return {}
    out: dict[str, VEXStatusRecord] = {}
    for item in raw_vulns:
        if not isinstance(item, Mapping):
            continue
        vuln_id = str(item.get("id") or "").strip().upper()
        if not vuln_id:
            continue
        analysis = item.get("analysis")
        analysis_map = analysis if isinstance(analysis, Mapping) else {}
        state = str(analysis_map.get("state") or "in_triage").strip().lower()
        justification = str(analysis_map.get("justification") or "").strip()
        affects = item.get("affects")
        refs = tuple(
            str(entry.get("ref") or "")
            for entry in (affects if isinstance(affects, list) else [])
            if isinstance(entry, Mapping) and entry.get("ref")
        )
        out[vuln_id] = VEXStatusRecord(
            vuln_id=vuln_id,
            state=state,
            justification=justification,
            affected_refs=refs,
        )
    return out


def _index_rules(run: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """Build ``rule_id -> rule_metadata`` dictionary from a SARIF run's tool driver."""
    tool = run.get("tool")
    driver = tool.get("driver") if isinstance(tool, Mapping) else None
    rules = driver.get("rules") if isinstance(driver, Mapping) else None
    if not isinstance(rules, list):
        return {}
    return {
        str(rule["id"]): rule
        for rule in rules
        if isinstance(rule, Mapping) and rule.get("id")
    }


def _collect_metadata_tokens(src: Mapping[str, Any]) -> list[str]:
    """Collect rule/result text tokens from ``properties``, ``message``, and ``taxa``."""
    tokens: list[str] = []
    props = src.get("properties")
    if isinstance(props, Mapping):
        tags = props.get("tags")
        if isinstance(tags, list):
            tokens.extend(str(t) for t in tags)
        tokens.extend(str(props[k]) for k in ("cwe", "cve", "problem.severity") if props.get(k))
    msg = src.get("message")
    if isinstance(msg, Mapping) and msg.get("text"):
        tokens.append(str(msg["text"]))
    tokens.extend(
        str(tax["id"])
        for tax in (src.get("taxa") or ())
        if isinstance(tax, Mapping) and tax.get("id")
    )
    return tokens


def _extract_cwe_and_cve(
    result: Mapping[str, Any],
    rule_meta: Mapping[str, Any] | None,
) -> tuple[str, str]:
    """Extract normalized ``(CWE-NNN, CVE-YYYY-NNNNN)`` from SARIF rule & result metadata."""
    tokens: list[str] = [str(result.get("ruleId") or "")]
    tokens.extend(_collect_metadata_tokens(result))
    if rule_meta:
        tokens.extend(_collect_metadata_tokens(rule_meta))

    blob = " ".join(tokens)
    cwe_match = _CWE_RE.search(blob)
    cve_match = _CVE_RE.search(blob)
    cwe_id = f"CWE-{cwe_match.group(1)}" if cwe_match else ""
    cve_id = cve_match.group(1).upper() if cve_match else ""
    return cwe_id, cve_id


def _extract_location(result: Mapping[str, Any]) -> tuple[str, int]:
    """Return ``(artifact_uri, start_line)`` from the primary SARIF result location."""
    locs = result.get("locations")
    if not isinstance(locs, list) or not locs:
        return "", 0
    first = locs[0] if isinstance(locs[0], Mapping) else {}
    phys = first.get("physicalLocation")
    if not isinstance(phys, Mapping):
        return "", 0
    art = phys.get("artifactLocation")
    uri = str(art.get("uri") or "").strip() if isinstance(art, Mapping) else ""
    region = phys.get("region")
    line = int(region.get("startLine") or 0) if isinstance(region, Mapping) else 0
    return uri.lstrip("./"), line


def _resolve_severity(
    result: Mapping[str, Any],
    rule_meta: Mapping[str, Any] | None,
) -> str:
    """Resolve PVS severity (critical/high/medium/low) from CVSS score or SARIF level."""
    for src in (result, rule_meta or {}):
        props = src.get("properties")
        if not isinstance(props, Mapping):
            continue
        sec_sev = props.get("security-severity")
        if sec_sev is not None:
            try:
                score = float(sec_sev)
                if score >= 9.0:
                    return "critical"
                if score >= 7.0:
                    return "high"
                if score >= 4.0:
                    return "medium"
                return "low"
            except (TypeError, ValueError):
                pass
    level = str(result.get("level") or "").strip().lower()
    if not level and isinstance(rule_meta, Mapping):
        cfg = rule_meta.get("defaultConfiguration")
        if isinstance(cfg, Mapping):
            level = str(cfg.get("level") or "").strip().lower()
    return _SARIF_LEVEL_TO_SEVERITY.get(level, "medium")


def _is_suppressed(result: Mapping[str, Any]) -> bool:
    """Return True when SARIF result carries an accepted suppression."""
    suppressions = result.get("suppressions")
    if not isinstance(suppressions, list) or not suppressions:
        return False
    return any(
        isinstance(s, Mapping) and str(s.get("status") or "accepted").lower() == "accepted"
        for s in suppressions
    )


def _stable_finding_id(
    tool_name: str,
    rule_id: str,
    uri: str,
    line: int,
    result: Mapping[str, Any],
) -> str:
    """Compute stable deterministic finding ID from SARIF fingerprints or location hash."""
    for field_name in ("partialFingerprints", "fingerprints"):
        fp_map = result.get(field_name)
        if isinstance(fp_map, Mapping) and fp_map:
            first_val = next((str(v).strip() for v in fp_map.values() if v), "")
            if first_val:
                digest = hashlib.sha256(first_val.encode("utf-8")).hexdigest()[:12]
                return f"sarif-{digest}"
    raw = f"{tool_name}:{rule_id}:{uri}:{line}"
    return f"sarif-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]}"


def _detect_language(uri: str, fallback: str = "python") -> str:
    """Infer source language from file extension."""
    ext = Path(uri).suffix.lower() if uri else ""
    return _EXT_TO_LANGUAGE.get(ext, fallback)


def _resolve_reachability(
    *,
    result: Mapping[str, Any],
    language: str,
    vex_record: VEXStatusRecord | None,
    runtime_loaded: bool,
    default_reachability: ReachabilityState,
) -> tuple[ReachabilityState, bool, bool]:
    """Determine ``(reachability_state, static_reachable, vex_applied)`` safely."""
    if vex_record is not None:
        if vex_record.state in {"not_affected", "false_positive", "resolved"}:
            return "unreachable", False, True
        if vex_record.state == "exploitable":
            return "reachable", True, True
        if vex_record.state == "in_triage" and language in _UNANALYZED_LANGUAGES:
            return "unanalyzed", False, True

    props = result.get("properties")
    prop_reach = (
        str(props.get("reachability") or "").strip().lower()
        if isinstance(props, Mapping)
        else ""
    )
    if prop_reach in {"reachable", "unreachable", "unanalyzed"}:
        return prop_reach, (prop_reach == "reachable"), False  # type: ignore[return-value]

    if language in _UNANALYZED_LANGUAGES and not runtime_loaded:
        return "unanalyzed", False, False
    return default_reachability, (default_reachability == "reachable"), False


def _build_finding_from_result(
    *,
    result: Mapping[str, Any],
    tool_name: str,
    rule_index: Mapping[str, Mapping[str, Any]],
    repo: str,
    team: str,
    campaign_id: str,
    campaign_owner: str,
    service_tier: str,
    internet_exposed: bool,
    default_reachability: ReachabilityState,
    vex_index: Mapping[str, VEXStatusRecord],
    kev_set: frozenset[str],
    epss_map: Mapping[str, float],
    runtime_paths: frozenset[str],
) -> tuple[FindingIntakeRecord, bool, bool]:
    """Convert one SARIF result into ``(FindingIntakeRecord, vex_applied, kev_hit)``."""
    rule_id = str(result.get("ruleId") or "unknown-rule")
    rule_meta = rule_index.get(rule_id)
    cwe_id, cve_id = _extract_cwe_and_cve(result, rule_meta)
    uri, line = _extract_location(result)
    language = _detect_language(uri)
    runtime_loaded = bool(uri and uri in runtime_paths)
    vex_rec = vex_index.get(cve_id) or vex_index.get(rule_id.upper())
    reach_state, static_reach, vex_applied = _resolve_reachability(
        result=result,
        language=language,
        vex_record=vex_rec,
        runtime_loaded=runtime_loaded,
        default_reachability=default_reachability,
    )
    in_kev = bool(cve_id and cve_id in kev_set)
    epss = float(epss_map.get(cve_id, 0.0)) if cve_id else 0.0
    msg_obj = result.get("message")
    msg_text = str(msg_obj.get("text") or "") if isinstance(msg_obj, Mapping) else ""
    finding = FindingIntakeRecord(
        finding_id=_stable_finding_id(tool_name, rule_id, uri, line, result),
        scanner=tool_name,
        repo=repo,
        team=team,
        campaign_id=campaign_id,
        campaign_owner=campaign_owner,
        severity=_resolve_severity(result, rule_meta),
        cwe_id=cwe_id,
        cve_id=cve_id,
        epss_score=max(0.0, min(1.0, epss)),
        in_cisa_kev=in_kev,
        internet_exposed=internet_exposed,
        static_reachable=static_reach,
        runtime_ebpf_loaded=runtime_loaded,
        reachability_state=reach_state,
        service_tier=service_tier,
        language=language,
        affected_path=uri,
        summary=(msg_text or f"{rule_id} in {uri}:{line}")[:480],
    )
    return finding, vex_applied, in_kev


def _parse_single_run(
    run: Mapping[str, Any],
    *,
    repo: str,
    team: str,
    campaign_id: str,
    campaign_owner: str,
    service_tier: str,
    internet_exposed: bool,
    default_reachability: ReachabilityState,
    vex_index: Mapping[str, VEXStatusRecord],
    kev_set: frozenset[str],
    epss_map: Mapping[str, float],
    runtime_paths: frozenset[str],
) -> tuple[str, list[FindingIntakeRecord], int, int, int, int]:
    """Parse one SARIF run and return ``(tool, findings, raw, skipped, vex, kev)``."""
    tool = run.get("tool")
    driver = tool.get("driver") if isinstance(tool, Mapping) else {}
    tool_name = str(
        (driver.get("name") if isinstance(driver, Mapping) else None) or "sarif-scanner"
    )
    rule_index = _index_rules(run)
    results = run.get("results")
    if not isinstance(results, list):
        return tool_name, [], 0, 0, 0, 0

    parsed: list[FindingIntakeRecord] = []
    raw_count = skipped = vex_count = kev_count = 0
    for res in results:
        if not isinstance(res, Mapping):
            continue
        raw_count += 1
        if _is_suppressed(res):
            skipped += 1
            continue
        rec, vex_used, is_kev = _build_finding_from_result(
            result=res,
            tool_name=tool_name,
            rule_index=rule_index,
            repo=repo,
            team=team,
            campaign_id=campaign_id,
            campaign_owner=campaign_owner,
            service_tier=service_tier,
            internet_exposed=internet_exposed,
            default_reachability=default_reachability,
            vex_index=vex_index,
            kev_set=kev_set,
            epss_map=epss_map,
            runtime_paths=runtime_paths,
        )
        parsed.append(rec)
        vex_count += int(vex_used)
        kev_count += int(is_kev)
    return tool_name, parsed, raw_count, skipped, vex_count, kev_count


def parse_sarif_to_findings(
    sarif_doc: Mapping[str, Any],
    *,
    repo: str,
    team: str = "platform",
    campaign_id: str = "camp-sarif",
    campaign_owner: str = "appsec-lead@bank.com",
    service_tier: str = "tier-2",
    internet_exposed: bool = False,
    default_reachability: ReachabilityState = "reachable",
    vex_doc: Mapping[str, Any] | None = None,
    kev_cves: Collection[str] = (),
    epss_scores: Mapping[str, float] | None = None,
    runtime_loaded_paths: Collection[str] = (),
) -> SARIFParseReport:
    """Parse a SARIF 2.1.0 report with optional CycloneDX VEX and KEV/EPSS enrichment."""
    runs = sarif_doc.get("runs")
    if not isinstance(runs, list):
        raise ValueError("Invalid SARIF document: missing 'runs' array")

    vex_index = parse_cyclonedx_vex(vex_doc)
    kev_set = frozenset(str(c).strip().upper() for c in kev_cves if str(c).strip())
    epss_map = {str(k).strip().upper(): float(v) for k, v in (epss_scores or {}).items()}
    runtime_paths = frozenset(str(p).lstrip("./") for p in runtime_loaded_paths)

    tool_names: list[str] = []
    findings: list[FindingIntakeRecord] = []
    warnings: list[str] = []
    raw_count = skipped = vex_applied_count = kev_hits = 0

    for idx, run in enumerate(runs):
        if not isinstance(run, Mapping):
            warnings.append(f"Skipped non-object SARIF run at index {idx}")
            continue
        tname, r_find, r_raw, r_skip, r_vex, r_kev = _parse_single_run(
            run,
            repo=repo,
            team=team,
            campaign_id=campaign_id,
            campaign_owner=campaign_owner,
            service_tier=service_tier,
            internet_exposed=internet_exposed,
            default_reachability=default_reachability,
            vex_index=vex_index,
            kev_set=kev_set,
            epss_map=epss_map,
            runtime_paths=runtime_paths,
        )
        tool_names.append(tname)
        findings.extend(r_find)
        raw_count += r_raw
        skipped += r_skip
        vex_applied_count += r_vex
        kev_hits += r_kev

    return SARIFParseReport(
        tool_names=tuple(dict.fromkeys(tool_names)),
        raw_result_count=raw_count,
        parsed_findings=tuple(findings),
        skipped_suppressed=skipped,
        vex_overrides_applied=vex_applied_count,
        kev_hits=kev_hits,
        warnings=tuple(warnings),
    )


def triage_sarif_document(
    sarif_doc: Mapping[str, Any],
    *,
    repo: str,
    team: str = "platform",
    campaign_id: str = "camp-sarif",
    campaign_owner: str = "appsec-lead@bank.com",
    service_tier: str = "tier-2",
    internet_exposed: bool = False,
    default_reachability: ReachabilityState = "reachable",
    vex_doc: Mapping[str, Any] | None = None,
    kev_cves: Collection[str] = (),
    epss_scores: Mapping[str, float] | None = None,
    runtime_loaded_paths: Collection[str] = (),
    max_open_prs_per_team: int = 5,
    max_weekly_campaign_prs: int = 20,
    epss_defer_threshold: float = 0.10,
) -> tuple[SARIFParseReport, FunnelBatchSummary]:
    """Parse SARIF 2.1.0 + CycloneDX VEX and execute Gate 1 Pre-PR Reachability Funnel."""
    report = parse_sarif_to_findings(
        sarif_doc,
        repo=repo,
        team=team,
        campaign_id=campaign_id,
        campaign_owner=campaign_owner,
        service_tier=service_tier,
        internet_exposed=internet_exposed,
        default_reachability=default_reachability,
        vex_doc=vex_doc,
        kev_cves=kev_cves,
        epss_scores=epss_scores,
        runtime_loaded_paths=runtime_loaded_paths,
    )
    throttler = CampaignThrottler(
        max_open_prs_per_team=max_open_prs_per_team,
        max_weekly_campaign_prs=max_weekly_campaign_prs,
    )
    funnel = PrePRReachabilityFunnel(
        epss_defer_threshold=epss_defer_threshold,
        throttler=throttler,
    )
    summary = funnel.triage_batch(report.parsed_findings)
    return report, summary


__all__ = [
    "SARIFParseReport",
    "VEXStatusRecord",
    "parse_cyclonedx_vex",
    "parse_sarif_to_findings",
    "triage_sarif_document",
]
