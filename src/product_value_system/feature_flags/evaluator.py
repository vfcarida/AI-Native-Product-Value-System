"""
Deterministic feature flag targeting and A/B variant evaluation engine (W3-03).

Uses consistent SHA-256 bucketing across 10,000 slots so percentage rollouts
are both deterministic per user and monotonic as rollout weight increases
(0% -> 10% -> 50% -> 100%).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypeGuard

BUCKET_SPACE = 10_000
MAX_REGEX_LENGTH = 200


@dataclass
class FlagContext:
    """User and attribute context supplied at feature flag evaluation time."""

    user_id: str
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class ClientFlagEvaluation:
    """Detailed outcome emitted by the LaunchDarkly-compatible SDK evaluator."""

    flag_key: str
    enabled: bool
    variant: str | None = None
    reason: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def flag_name(self) -> str:
        """Alias matching EVO-015 ``models.FlagEvaluation.flag_name``."""
        return self.flag_key

    def to_dict(self) -> dict[str, Any]:
        """Serialize evaluation outcome to a JSON-compatible dictionary."""
        return {
            "flag_key": self.flag_key,
            "enabled": self.enabled,
            "variant": self.variant,
            "reason": self.reason,
            "metadata": dict(self.metadata),
            "timestamp": self.timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        }


FlagEvaluation = ClientFlagEvaluation


def _is_non_str_sequence(value: Any) -> TypeGuard[Sequence[Any]]:
    """Return True when ``value`` is a ``Sequence`` other than ``str`` or ``bytes``."""
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes))


def _extract_embedded_custom_rules(raw_custom: Any) -> list[dict[str, Any]]:
    """Normalize embedded ``custom_rules`` mapping or sequence into a list of dicts."""
    if isinstance(raw_custom, Mapping):
        return [dict(raw_custom)]
    if _is_non_str_sequence(raw_custom):
        return [dict(r) for r in raw_custom if isinstance(r, Mapping)]
    return []


def _extract_user_ids(payload: Mapping[str, Any]) -> list[str]:
    """Extract user ID strings from ``user_ids``, ``values``, or single ``value`` fields."""
    ids = payload.get("user_ids") or payload.get("values")
    if ids:
        return [str(u) for u in ids]
    if "value" in payload:
        return [str(payload["value"])]
    return []


def _apply_cohort_row(
    payload: Mapping[str, Any],
    cohort_rules: list[dict[str, Any]],
    custom_rules: list[dict[str, Any]],
) -> None:
    """Apply a relational ``cohort`` row to either ``custom_rules`` or ``cohort_rules``."""
    nested = payload.get("rules")
    if _is_non_str_sequence(nested):
        custom_rules.append(
            {
                "logic": str(payload.get("logic", "and")).lower(),
                "rules": [dict(c) for c in nested if isinstance(c, Mapping)],
            }
        )
    elif "attribute" in payload:
        cohort_rules.append(dict(payload))


def _apply_relational_targeting_row(
    row: Mapping[str, Any],
    *,
    whitelist: list[str],
    blacklist: list[str],
    cohort_rules: list[dict[str, Any]],
    custom_rules: list[dict[str, Any]],
) -> None:
    """Merge a single relational ``targeting_rules`` row into normalized buckets."""
    rule_type = str(row.get("rule_type") or row.get("type") or "").strip().lower()
    data = row.get("rule_data")
    payload = data if isinstance(data, Mapping) else row

    if rule_type == "user_whitelist":
        whitelist.extend(_extract_user_ids(payload))
    elif rule_type == "user_blacklist":
        blacklist.extend(_extract_user_ids(payload))
    elif rule_type == "user_id":
        target = blacklist if str(payload.get("operator", "in")).lower() == "not_in" else whitelist
        target.extend(_extract_user_ids(payload))
    elif rule_type == "cohort":
        _apply_cohort_row(payload, cohort_rules, custom_rules)
    elif rule_type == "custom":
        custom_rules.append(dict(payload))


def normalize_targeting(flag: Mapping[str, Any]) -> dict[str, Any]:
    """
    Merge embedded ``targeting`` config and relational ``targeting_rules`` rows
    into a unified dictionary with keys ``user_whitelist``, ``user_blacklist``,
    ``cohort_rules``, ``cohort_logic``, and ``custom_rules``.
    """
    embedded = flag.get("targeting")
    base = embedded if isinstance(embedded, Mapping) else {}

    whitelist: list[str] = [str(u) for u in (base.get("user_whitelist") or ())]
    blacklist: list[str] = [str(u) for u in (base.get("user_blacklist") or ())]
    cohort_rules: list[dict[str, Any]] = [
        dict(r) for r in (base.get("cohort_rules") or ()) if isinstance(r, Mapping)
    ]
    cohort_logic = str(base.get("cohort_logic", "and")).lower()
    custom_rules = _extract_embedded_custom_rules(base.get("custom_rules"))

    raw_rows = flag.get("targeting_rules")
    if _is_non_str_sequence(raw_rows):
        ordered = sorted(
            (r for r in raw_rows if isinstance(r, Mapping)),
            key=lambda item: int(item.get("priority", 0)),
            reverse=True,
        )
        for row in ordered:
            _apply_relational_targeting_row(
                row,
                whitelist=whitelist,
                blacklist=blacklist,
                cohort_rules=cohort_rules,
                custom_rules=custom_rules,
            )

    return {
        "user_whitelist": whitelist,
        "user_blacklist": blacklist,
        "cohort_rules": cohort_rules,
        "cohort_logic": cohort_logic if cohort_logic in {"and", "or"} else "and",
        "custom_rules": custom_rules,
    }


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


def _extract_rollout_percentage(flag: Mapping[str, Any]) -> float:
    rollout = flag.get("rollout")
    if isinstance(rollout, Mapping) and rollout.get("percentage") is not None:
        return float(rollout["percentage"])
    if flag.get("rollout_percentage") is not None:
        return float(flag["rollout_percentage"])
    return 0.0


class FlagEvaluator:
    """
    Stateless evaluator for feature flags supporting:
    1. Soft-delete and global master kill-switch checks
    2. User ID whitelist and blacklist targeting
    3. Cohort attribute rules with AND/OR combination
    4. Nested compound custom targeting rule groups (AND/OR)
    5. Percentage-based gradual rollout via SHA-256 consistent hashing
    6. Weighted consistent-hash A/B variant assignment
    """

    def evaluate(
        self,
        flag: Mapping[str, Any],
        context: FlagContext,
    ) -> ClientFlagEvaluation:
        """Evaluate ``flag`` for ``context`` without mutating either input."""
        flag_key = str(flag.get("key") or flag.get("name") or "")

        if flag.get("deleted_at") is not None:
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=False,
                variant=None,
                reason="flag_deleted",
            )

        if not bool(flag.get("enabled", False)):
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=False,
                variant=None,
                reason="flag_disabled_globally",
            )

        targeting = normalize_targeting(flag)

        if context.user_id in targeting["user_whitelist"]:
            variant, metadata = self._assign_variant_with_metadata(flag, context)
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=True,
                variant=variant,
                reason="user_whitelist_match",
                metadata=metadata,
            )

        if context.user_id in targeting["user_blacklist"]:
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=False,
                variant=None,
                reason="user_blacklist_match",
            )

        cohort_rules: list[dict[str, Any]] = targeting["cohort_rules"]
        if cohort_rules and self._matches_cohort(
            cohort_rules,
            context,
            logic=targeting["cohort_logic"],
        ):
            variant, metadata = self._assign_variant_with_metadata(flag, context)
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=True,
                variant=variant,
                reason="cohort_rule_match",
                metadata=metadata,
            )

        custom_rules: list[dict[str, Any]] = targeting["custom_rules"]
        if custom_rules and any(self._matches_rule_group(group, context) for group in custom_rules):
            variant, metadata = self._assign_variant_with_metadata(flag, context)
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=True,
                variant=variant,
                reason="custom_rule_match",
                metadata=metadata,
            )

        rollout_pct = max(0.0, min(100.0, _extract_rollout_percentage(flag)))
        if self._in_rollout_percentage(flag_key, context.user_id, rollout_pct):
            variant, metadata = self._assign_variant_with_metadata(flag, context)
            pct_label = int(rollout_pct) if rollout_pct.is_integer() else rollout_pct
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=True,
                variant=variant,
                reason=f"rollout_percentage_{pct_label}pct",
                metadata=metadata,
            )

        default_val = bool(flag.get("default_value", False))
        if default_val:
            variant, metadata = self._assign_variant_with_metadata(flag, context)
            return ClientFlagEvaluation(
                flag_key=flag_key,
                enabled=True,
                variant=variant,
                reason="default_value",
                metadata=metadata,
            )

        return ClientFlagEvaluation(
            flag_key=flag_key,
            enabled=False,
            variant=None,
            reason="default_value",
        )

    def _matches_cohort(
        self,
        cohort_rules: Sequence[Mapping[str, Any]],
        context: FlagContext,
        *,
        logic: str = "and",
    ) -> bool:
        """Return ``True`` when non-empty ``cohort_rules`` satisfy ``logic`` (and/or)."""
        if not cohort_rules:
            return False
        results = (self._matches_rule_or_condition(rule, context) for rule in cohort_rules)
        if logic.lower() == "or":
            return any(results)
        return all(results)

    def _matches_rule_group(
        self,
        group: Mapping[str, Any],
        context: FlagContext,
    ) -> bool:
        """Evaluate a possibly nested compound rule group ``{logic: 'and'|'or', rules: [...]}``."""
        if "rules" in group and isinstance(group["rules"], Sequence):
            sub_rules = [r for r in group["rules"] if isinstance(r, Mapping)]
            return self._matches_cohort(
                sub_rules,
                context,
                logic=str(group.get("logic", "and")),
            )
        return self._evaluate_condition(group, context)

    def _matches_rule_or_condition(
        self,
        item: Mapping[str, Any],
        context: FlagContext,
    ) -> bool:
        if "rules" in item:
            return self._matches_rule_group(item, context)
        return self._evaluate_condition(item, context)

    @staticmethod
    def _eval_numeric_operator(operator: str, actual: Any, expected: Any) -> bool:
        """Evaluate ``gt``, ``gte``, ``lt``, or ``lte`` numeric comparisons."""
        left = _to_float(actual)
        right = _to_float(expected)
        if left is None or right is None:
            return False
        comparisons = {
            "gt": left > right,
            "gte": left >= right,
            "lt": left < right,
            "lte": left <= right,
        }
        return comparisons.get(operator, False)

    @staticmethod
    def _eval_string_operator(operator: str, actual: Any, expected: Any) -> bool:
        """Evaluate string containment and prefix/suffix operators."""
        if expected is None:
            return False
        actual_str, expected_str = str(actual), str(expected)
        checks = {
            "contains": expected_str in actual_str,
            "not_contains": expected_str not in actual_str,
            "starts_with": actual_str.startswith(expected_str),
            "ends_with": actual_str.endswith(expected_str),
        }
        return checks.get(operator, False)

    @staticmethod
    def _eval_regex_operator(actual: Any, expected: Any) -> bool:
        """Evaluate bounded regex match safely without raising on invalid syntax."""
        pattern = str(expected) if expected is not None else ""
        if not pattern or len(pattern) > MAX_REGEX_LENGTH:
            return False
        try:
            return re.search(pattern, str(actual)) is not None
        except re.error:
            return False

    def _evaluate_condition(
        self,
        rule: Mapping[str, Any],
        context: FlagContext,
    ) -> bool:
        attribute = str(rule.get("attribute", "")).strip()
        if not attribute:
            return False
        operator = str(rule.get("operator", "equals")).strip().lower()
        expected = rule.get("value")
        present = attribute in context.attributes
        actual = context.attributes.get(attribute)

        if operator == "exists":
            return present is bool(True if expected is None else expected)
        if not present:
            return False
        if operator in {"equals", "eq"}:
            return bool(actual == expected)
        if operator in {"not_equals", "neq"}:
            return bool(actual != expected)
        if operator in {"in", "not_in"}:
            if not _is_non_str_sequence(expected):
                return False
            return (actual in expected) if operator == "in" else (actual not in expected)
        if operator in {"contains", "not_contains", "starts_with", "ends_with"}:
            return self._eval_string_operator(operator, actual, expected)
        if operator in {"gt", "gte", "lt", "lte"}:
            return self._eval_numeric_operator(operator, actual, expected)
        if operator == "regex":
            return self._eval_regex_operator(actual, expected)
        return False

    def _in_rollout_percentage(
        self,
        flag_key: str,
        user_id: str,
        percentage: float,
    ) -> bool:
        """Consistent SHA-256 percentage rollout in [0, 100] with 0.01% precision."""
        if percentage <= 0.0:
            return False
        if percentage >= 100.0:
            return True
        digest = hashlib.sha256(f"{flag_key}:{user_id}".encode()).digest()
        bucket = int.from_bytes(digest[:8], "big") % BUCKET_SPACE
        threshold = int(round(percentage * (BUCKET_SPACE / 100.0)))
        return bucket < threshold

    def _assign_variant(self, flag: Mapping[str, Any], context: FlagContext) -> str:
        """Assign an A/B test variant key deterministically using variant weights."""
        variant, _ = self._assign_variant_with_metadata(flag, context)
        return variant

    @staticmethod
    def _parse_flag_variants(raw_variants: Any) -> list[tuple[str, int, dict[str, Any]]]:
        """Normalize raw flag variant definitions into ``(key, weight, metadata)`` tuples."""
        if not _is_non_str_sequence(raw_variants):
            return []
        parsed: list[tuple[str, int, dict[str, Any]]] = []
        for item in raw_variants:
            if not isinstance(item, Mapping):
                continue
            v_key = str(item.get("key") or item.get("variant_key") or "").strip()
            if not v_key:
                continue
            weight = max(0, int(item.get("weight", 0)))
            meta = item.get("metadata")
            parsed.append((v_key, weight, dict(meta) if isinstance(meta, Mapping) else {}))
        return parsed

    def _assign_variant_with_metadata(
        self,
        flag: Mapping[str, Any],
        context: FlagContext,
    ) -> tuple[str, dict[str, Any]]:
        parsed = self._parse_flag_variants(flag.get("variants"))
        if not parsed:
            return "default", {}

        total_weight = sum(weight for _, weight, _ in parsed)
        if total_weight <= 0:
            return parsed[0][0], parsed[0][2]

        flag_key = str(flag.get("key") or flag.get("name") or "")
        digest = hashlib.sha256(f"{flag_key}:{context.user_id}:variant".encode()).digest()
        bucket = int.from_bytes(digest[:8], "big") % total_weight

        cumulative = 0
        for v_key, weight, v_meta in parsed:
            cumulative += weight
            if bucket < cumulative:
                return v_key, v_meta
        return parsed[0][0], parsed[0][2]


__all__ = [
    "BUCKET_SPACE",
    "ClientFlagEvaluation",
    "FlagContext",
    "FlagEvaluation",
    "FlagEvaluator",
    "MAX_REGEX_LENGTH",
    "normalize_targeting",
]
