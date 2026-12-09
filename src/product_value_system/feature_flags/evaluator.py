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
from typing import Any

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
    custom_rules: list[dict[str, Any]] = []
    raw_custom = base.get("custom_rules")
    if isinstance(raw_custom, Mapping):
        custom_rules.append(dict(raw_custom))
    elif isinstance(raw_custom, Sequence) and not isinstance(raw_custom, (str, bytes)):
        custom_rules.extend(dict(r) for r in raw_custom if isinstance(r, Mapping))

    raw_rows = flag.get("targeting_rules")
    if isinstance(raw_rows, Sequence) and not isinstance(raw_rows, (str, bytes)):
        ordered = sorted(
            (r for r in raw_rows if isinstance(r, Mapping)),
            key=lambda item: int(item.get("priority", 0)),
            reverse=True,
        )
        for row in ordered:
            rule_type = str(row.get("rule_type") or row.get("type") or "").strip().lower()
            data = row.get("rule_data")
            payload = data if isinstance(data, Mapping) else row
            if rule_type == "user_whitelist":
                ids = payload.get("user_ids") or payload.get("values") or ()
                whitelist.extend(str(u) for u in ids)
            elif rule_type == "user_blacklist":
                ids = payload.get("user_ids") or payload.get("values") or ()
                blacklist.extend(str(u) for u in ids)
            elif rule_type == "user_id":
                operator = str(payload.get("operator", "in")).lower()
                ids = payload.get("values") or ([payload["value"]] if "value" in payload else ())
                if operator == "not_in":
                    blacklist.extend(str(u) for u in ids)
                else:
                    whitelist.extend(str(u) for u in ids)
            elif rule_type == "cohort":
                if isinstance(payload.get("rules"), Sequence) and not isinstance(
                    payload.get("rules"), (str, bytes)
                ):
                    group_logic = str(payload.get("logic", "and")).lower()
                    custom_rules.append(
                        {
                            "logic": group_logic,
                            "rules": [dict(c) for c in payload["rules"] if isinstance(c, Mapping)],
                        }
                    )
                elif "attribute" in payload:
                    cohort_rules.append(dict(payload))
            elif rule_type == "custom":
                custom_rules.append(dict(payload))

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
        if operator == "in":
            if isinstance(expected, Sequence) and not isinstance(expected, (str, bytes)):
                return actual in expected
            return False
        if operator == "not_in":
            if isinstance(expected, Sequence) and not isinstance(expected, (str, bytes)):
                return actual not in expected
            return False
        if operator == "contains":
            return expected is not None and str(expected) in str(actual)
        if operator == "not_contains":
            return expected is not None and str(expected) not in str(actual)
        if operator == "starts_with":
            return expected is not None and str(actual).startswith(str(expected))
        if operator == "ends_with":
            return expected is not None and str(actual).endswith(str(expected))
        if operator in {"gt", "gte", "lt", "lte"}:
            left = _to_float(actual)
            right = _to_float(expected)
            if left is None or right is None:
                return False
            if operator == "gt":
                return left > right
            if operator == "gte":
                return left >= right
            if operator == "lt":
                return left < right
            return left <= right
        if operator == "regex":
            pattern = str(expected) if expected is not None else ""
            if not pattern or len(pattern) > MAX_REGEX_LENGTH:
                return False
            try:
                return re.search(pattern, str(actual)) is not None
            except re.error:
                return False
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

    def _assign_variant_with_metadata(
        self,
        flag: Mapping[str, Any],
        context: FlagContext,
    ) -> tuple[str, dict[str, Any]]:
        raw_variants = flag.get("variants")
        parsed: list[tuple[str, int, dict[str, Any]]] = []
        if isinstance(raw_variants, Sequence) and not isinstance(raw_variants, (str, bytes)):
            for item in raw_variants:
                if not isinstance(item, Mapping):
                    continue
                v_key = str(item.get("key") or item.get("variant_key") or "").strip()
                weight = max(0, int(item.get("weight", 0)))
                meta = item.get("metadata")
                v_meta = dict(meta) if isinstance(meta, Mapping) else {}
                if v_key:
                    parsed.append((v_key, weight, v_meta))

        if not parsed:
            return "default", {}

        total_weight = sum(weight for _, weight, _ in parsed)
        if total_weight <= 0:
            first_key, _, first_meta = parsed[0]
            return first_key, first_meta

        flag_key = str(flag.get("key") or flag.get("name") or "")
        digest = hashlib.sha256(f"{flag_key}:{context.user_id}:variant".encode()).digest()
        bucket = int.from_bytes(digest[:8], "big") % total_weight

        cumulative = 0
        for v_key, weight, v_meta in parsed:
            cumulative += weight
            if bucket < cumulative:
                return v_key, v_meta

        first_key, _, first_meta = parsed[0]
        return first_key, first_meta


__all__ = [
    "BUCKET_SPACE",
    "ClientFlagEvaluation",
    "FlagContext",
    "FlagEvaluation",
    "FlagEvaluator",
    "MAX_REGEX_LENGTH",
    "normalize_targeting",
]
