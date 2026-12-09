#!/usr/bin/env python3
"""Deep breaking-change detector comparing old vs. new Pact v3 JSON contracts (W2-03).

Classifies diffs into three severities:
- ``breaking``: removed interaction, HTTP method/path change, response status code change,
  removed required query parameter, newly added required request header, removed required
  response field, type mismatch on request/response fields, ``null`` replacing a non-null
  required response field, or stricter request array cardinality (``min`` increased).
- ``non-breaking``: newly added optional response field or header, relaxed request ``min``,
  removed request field that the consumer no longer requires, updated metadata/provider state,
  or compatible scalar example-value edits guarded by a ``type``/``regex`` matcher.
- ``addition``: brand-new interaction added to the consumer contract.

Usage:
    python tests/contracts/breaking_change_detector.py \
        --old tests/contracts/baselines/ProductValueSystem-OpenAI.json \
        --new tests/contracts/pacts/ProductValueSystem-OpenAI.json \
        --fail-on-breaking
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

ChangeType = Literal["breaking", "non-breaking", "addition"]


@dataclass(frozen=True, slots=True)
class ContractChange:
    """Represents a single classified difference between two Pact contracts."""

    contract_name: str
    change_type: ChangeType
    field_path: str
    old_value: Any
    new_value: Any
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_name": self.contract_name,
            "change_type": self.change_type,
            "field_path": self.field_path,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "description": self.description,
        }


def _json_type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


class BreakingChangeDetector:
    """Detects breaking, non-breaking, and additive differences across Pact v3 contracts."""

    def __init__(self, old_contract_path: str | Path, new_contract_path: str | Path) -> None:
        self.old_contract = self._load_contract(old_contract_path)
        self.new_contract = self._load_contract(new_contract_path)
        consumer = (self.new_contract.get("consumer") or {}).get("name", "Unknown")
        provider = (self.new_contract.get("provider") or {}).get("name", "Unknown")
        self.contract_name = f"{consumer}-{provider}"

    @classmethod
    def from_dicts(
        cls, old_contract: dict[str, Any], new_contract: dict[str, Any]
    ) -> BreakingChangeDetector:
        """Instantiate directly from parsed JSON dictionaries (convenient for testing)."""
        instance = cls.__new__(cls)
        instance.old_contract = old_contract
        instance.new_contract = new_contract
        consumer = (new_contract.get("consumer") or {}).get("name", "Unknown")
        provider = (new_contract.get("provider") or {}).get("name", "Unknown")
        instance.contract_name = f"{consumer}-{provider}"
        return instance

    @staticmethod
    def _load_contract(path: str | Path) -> dict[str, Any]:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "interactions" not in data:
            raise ValueError(f"Invalid Pact contract JSON (missing 'interactions'): {path}")
        return data

    def detect_changes(self) -> list[ContractChange]:
        """Return all classified changes between ``old_contract`` and ``new_contract``."""
        changes: list[ContractChange] = []
        old_map = {str(i["description"]): i for i in self.old_contract.get("interactions", [])}
        new_map = {str(i["description"]): i for i in self.new_contract.get("interactions", [])}

        # Removed interactions -> breaking
        for desc in sorted(set(old_map) - set(new_map)):
            changes.append(
                ContractChange(
                    contract_name=self.contract_name,
                    change_type="breaking",
                    field_path=f"interactions[{desc!r}]",
                    old_value=desc,
                    new_value=None,
                    description=f"Interaction {desc!r} removed",
                )
            )

        # Shared interactions -> inspect request & response structures
        for desc in sorted(set(old_map) & set(new_map)):
            old_i = old_map[desc]
            new_i = new_map[desc]
            changes.extend(self._detect_request_changes(desc, old_i, new_i))
            changes.extend(self._detect_response_changes(desc, old_i, new_i))
            if old_i.get("providerStates") != new_i.get("providerStates"):
                changes.append(
                    ContractChange(
                        contract_name=self.contract_name,
                        change_type="non-breaking",
                        field_path=f"interactions[{desc!r}].providerStates",
                        old_value=old_i.get("providerStates"),
                        new_value=new_i.get("providerStates"),
                        description=f"Provider state description updated for {desc!r}",
                    )
                )

        # Added interactions -> additive (non-breaking)
        for desc in sorted(set(new_map) - set(old_map)):
            changes.append(
                ContractChange(
                    contract_name=self.contract_name,
                    change_type="addition",
                    field_path=f"interactions[{desc!r}]",
                    old_value=None,
                    new_value=desc,
                    description=f"New interaction {desc!r} added",
                )
            )

        # Metadata-only updates -> non-breaking
        old_ver = (self.old_contract.get("metadata") or {}).get("contractVersion")
        new_ver = (self.new_contract.get("metadata") or {}).get("contractVersion")
        if old_ver != new_ver:
            changes.append(
                ContractChange(
                    contract_name=self.contract_name,
                    change_type="non-breaking",
                    field_path="metadata.contractVersion",
                    old_value=old_ver,
                    new_value=new_ver,
                    description=f"Contract version bumped from {old_ver!r} to {new_ver!r}",
                )
            )
        return changes

    def _detect_request_changes(
        self, desc: str, old_i: dict[str, Any], new_i: dict[str, Any]
    ) -> list[ContractChange]:
        changes: list[ContractChange] = []
        old_req = old_i.get("request") or {}
        new_req = new_i.get("request") or {}
        prefix = f"interactions[{desc!r}].request"

        if old_req.get("method") != new_req.get("method"):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "breaking",
                    f"{prefix}.method",
                    old_req.get("method"),
                    new_req.get("method"),
                    f"Request method changed from {old_req.get('method')} "
                    f"to {new_req.get('method')} in {desc!r}",
                )
            )

        if old_req.get("path") != new_req.get("path"):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "breaking",
                    f"{prefix}.path",
                    old_req.get("path"),
                    new_req.get("path"),
                    f"Request path changed from {old_req.get('path')} "
                    f"to {new_req.get('path')} in {desc!r}",
                )
            )

        old_q = old_req.get("query") or {}
        new_q = new_req.get("query") or {}
        for qk in sorted(set(old_q) - set(new_q)):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "breaking",
                    f"{prefix}.query.{qk}",
                    old_q[qk],
                    None,
                    f"Query parameter {qk!r} removed from {desc!r}",
                )
            )
        for qk in sorted(set(new_q) - set(old_q)):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "non-breaking",
                    f"{prefix}.query.{qk}",
                    None,
                    new_q[qk],
                    f"Optional query parameter {qk!r} added to {desc!r}",
                )
            )

        old_h = {k.lower(): v for k, v in (old_req.get("headers") or {}).items()}
        new_h = {k.lower(): v for k, v in (new_req.get("headers") or {}).items()}
        for hk in sorted(set(new_h) - set(old_h)):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "breaking",
                    f"{prefix}.headers.{hk}",
                    None,
                    new_h[hk],
                    f"New required request header {hk!r} added to {desc!r}",
                )
            )
        for hk in sorted(set(old_h) - set(new_h)):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "non-breaking",
                    f"{prefix}.headers.{hk}",
                    old_h[hk],
                    None,
                    f"Request header {hk!r} removed (relaxed) in {desc!r}",
                )
            )

        if "body" in old_req or "body" in new_req:
            old_rules = (old_req.get("matchingRules") or {}).get("body") or {}
            new_rules = (new_req.get("matchingRules") or {}).get("body") or {}
            self._diff_body(
                old_req.get("body"),
                new_req.get("body"),
                f"{prefix}.body",
                "$",
                side="request",
                old_rules=old_rules,
                new_rules=new_rules,
                changes=changes,
            )
            self._diff_min_rules(
                old_rules, new_rules, f"{prefix}.matchingRules", "request", changes
            )
        return changes

    def _detect_response_changes(
        self, desc: str, old_i: dict[str, Any], new_i: dict[str, Any]
    ) -> list[ContractChange]:
        changes: list[ContractChange] = []
        old_resp = old_i.get("response") or {}
        new_resp = new_i.get("response") or {}
        prefix = f"interactions[{desc!r}].response"

        if old_resp.get("status") != new_resp.get("status"):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "breaking",
                    f"{prefix}.status",
                    old_resp.get("status"),
                    new_resp.get("status"),
                    f"Response status changed from {old_resp.get('status')} "
                    f"to {new_resp.get('status')} in {desc!r}",
                )
            )

        old_h = {k.lower(): v for k, v in (old_resp.get("headers") or {}).items()}
        new_h = {k.lower(): v for k, v in (new_resp.get("headers") or {}).items()}
        for hk in sorted(set(new_h) - set(old_h)):
            changes.append(
                ContractChange(
                    self.contract_name,
                    "non-breaking",
                    f"{prefix}.headers.{hk}",
                    None,
                    new_h[hk],
                    f"Response header {hk!r} added in {desc!r}",
                )
            )

        if "body" in old_resp or "body" in new_resp:
            old_rules = (old_resp.get("matchingRules") or {}).get("body") or {}
            new_rules = (new_resp.get("matchingRules") or {}).get("body") or {}
            self._diff_body(
                old_resp.get("body"),
                new_resp.get("body"),
                f"{prefix}.body",
                "$",
                side="response",
                old_rules=old_rules,
                new_rules=new_rules,
                changes=changes,
            )
        return changes

    def _diff_body(
        self,
        old_val: Any,
        new_val: Any,
        display_path: str,
        json_path: str,
        *,
        side: Literal["request", "response"],
        old_rules: dict[str, Any],
        new_rules: dict[str, Any],
        changes: list[ContractChange],
    ) -> None:
        old_type = _json_type_name(old_val)
        new_type = _json_type_name(new_val)
        if old_type != new_type:
            changes.append(
                ContractChange(
                    self.contract_name,
                    "breaking",
                    display_path,
                    old_type,
                    new_type,
                    f"{side.capitalize()} field type changed from {old_type} to {new_type} "
                    f"at {display_path}",
                )
            )
            return

        if isinstance(old_val, dict) and isinstance(new_val, dict):
            for key in sorted(set(old_val) - set(new_val)):
                severity: ChangeType = "breaking" if side == "response" else "non-breaking"
                changes.append(
                    ContractChange(
                        self.contract_name,
                        severity,
                        f"{display_path}.{key}",
                        old_val[key],
                        None,
                        f"{side.capitalize()} field {key!r} removed at {display_path}",
                    )
                )
            for key in sorted(set(new_val) - set(old_val)):
                changes.append(
                    ContractChange(
                        self.contract_name,
                        "non-breaking",
                        f"{display_path}.{key}",
                        None,
                        new_val[key],
                        f"{side.capitalize()} field {key!r} added at {display_path}",
                    )
                )
            for key in sorted(set(old_val) & set(new_val)):
                self._diff_body(
                    old_val[key],
                    new_val[key],
                    f"{display_path}.{key}",
                    f"{json_path}.{key}",
                    side=side,
                    old_rules=old_rules,
                    new_rules=new_rules,
                    changes=changes,
                )
        elif isinstance(old_val, list) and isinstance(new_val, list):
            if old_val and not new_val and side == "response":
                changes.append(
                    ContractChange(
                        self.contract_name,
                        "breaking",
                        display_path,
                        old_val,
                        new_val,
                        f"Response array became empty at {display_path}",
                    )
                )
            elif old_val and new_val:
                self._diff_body(
                    old_val[0],
                    new_val[0],
                    f"{display_path}[0]",
                    f"{json_path}[*]",
                    side=side,
                    old_rules=old_rules,
                    new_rules=new_rules,
                    changes=changes,
                )
        elif old_val != new_val:
            has_matcher = json_path in old_rules or json_path in new_rules
            if has_matcher:
                changes.append(
                    ContractChange(
                        self.contract_name,
                        "non-breaking",
                        display_path,
                        old_val,
                        new_val,
                        f"Matcher-guarded example value updated at {display_path}",
                    )
                )

    def _diff_min_rules(
        self,
        old_rules: dict[str, Any],
        new_rules: dict[str, Any],
        prefix: str,
        side: str,
        changes: list[ContractChange],
    ) -> None:
        for path in sorted(set(old_rules) & set(new_rules)):
            old_mins = [int(m["min"]) for m in old_rules[path].get("matchers", []) if "min" in m]
            new_mins = [int(m["min"]) for m in new_rules[path].get("matchers", []) if "min" in m]
            if old_mins and new_mins and new_mins[0] != old_mins[0]:
                sev: ChangeType = "breaking" if new_mins[0] > old_mins[0] else "non-breaking"
                changes.append(
                    ContractChange(
                        self.contract_name,
                        sev,
                        f"{prefix}.{path}.min",
                        old_mins[0],
                        new_mins[0],
                        f"{side.capitalize()} array min cardinality changed from "
                        f"{old_mins[0]} to {new_mins[0]} at {path}",
                    )
                )

    def has_breaking_changes(self) -> bool:
        """Return True if at least one breaking change is detected."""
        return any(c.change_type == "breaking" for c in self.detect_changes())

    def generate_report(self) -> str:
        """Render a human- and Markdown-friendly summary report of detected changes."""
        changes = self.detect_changes()
        breaking = [c for c in changes if c.change_type == "breaking"]
        non_breaking = [c for c in changes if c.change_type == "non-breaking"]
        additions = [c for c in changes if c.change_type == "addition"]

        lines = [
            f"Contract Change Report — {self.contract_name}",
            "=" * 60,
            f"Breaking: {len(breaking)} | Non-breaking: {len(non_breaking)} "
            f"| Additions: {len(additions)}",
            "",
        ]
        if not changes:
            lines.append("No contract differences detected.")
            return "\n".join(lines) + "\n"

        if breaking:
            lines.append(f"BREAKING CHANGES ({len(breaking)}):")
            for ch in breaking:
                lines.append(f"  - {ch.description}")
                lines.append(f"    Field: {ch.field_path}")
                lines.append(f"    Old:   {ch.old_value!r}")
                lines.append(f"    New:   {ch.new_value!r}")
            lines.append("")
        if non_breaking:
            lines.append(f"Non-Breaking Changes ({len(non_breaking)}):")
            for ch in non_breaking:
                lines.append(f"  - {ch.description} ({ch.field_path})")
            lines.append("")
        if additions:
            lines.append(f"Additions ({len(additions)}):")
            for ch in additions:
                lines.append(f"  - {ch.description}")
            lines.append("")
        return "\n".join(lines)


def detect_breaking_changes_safe(
    old_contract: str | Path, new_contract: str | Path
) -> list[ContractChange]:
    """Fail-safe wrapper (missing baseline -> empty list; corrupt JSON -> breaking alert)."""
    try:
        return BreakingChangeDetector(old_contract, new_contract).detect_changes()
    except FileNotFoundError:
        logger.info("No baseline contract at %s; skipping diff", old_contract)
        return []
    except Exception as exc:
        logger.error("Breaking change detection failed: %s", exc)
        return [
            ContractChange(
                contract_name=Path(new_contract).stem,
                change_type="breaking",
                field_path="$",
                old_value=None,
                new_value=None,
                description=f"Detection error (manual review required): {exc}",
            )
        ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Detect breaking changes between Pact JSON files.")
    parser.add_argument("--old", required=True, help="Baseline Pact contract JSON")
    parser.add_argument("--new", required=True, help="Candidate Pact contract JSON")
    parser.add_argument("--out", default="", help="Optional path to write text report")
    parser.add_argument(
        "--fail-on-breaking",
        action="store_true",
        help="Exit with code 1 when breaking changes are detected",
    )
    args = parser.parse_args(argv)
    detector = BreakingChangeDetector(args.old, args.new)
    report = detector.generate_report()
    print(report)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report, encoding="utf-8", newline="\n")
    return 1 if (args.fail_on_breaking and detector.has_breaking_changes()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
