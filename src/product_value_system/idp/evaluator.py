"""Deterministic evaluation engines for the Agentic IDP Context Lake (Wave 12 / v5.3.0).

Implements Port.io-inspired runtime semantics without arbitrary code execution:
- Mirror, Calculation, and Aggregation computed properties on Catalog Entities
- Maturity Scorecard rule evaluation (Basic -> Bronze -> Silver -> Gold + Team Matrix)
- Time-bound Engineering Campaign progress & Squad Leaderboards
- Blueprint RBAC & field-level sensitive property hiding Simulator
- Safe dot-path / JQ-style Ocean Exporter ingestion mapping with validation errors
- Natural-language AI Dashboard Widget generator
"""

from __future__ import annotations

import ast
import operator
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

import yaml

from product_value_system.persistence.idp_models import (
    BlueprintRecord,
    CampaignRecord,
    CatalogEntityRecord,
    ScorecardRecord,
    new_idp_id,
)

_SAFE_BINOPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_SAFE_CMPOPS: dict[type[ast.cmpop], Any] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _eval_binop(node: ast.BinOp, env: dict[str, Any]) -> Any:
    op_fn = _SAFE_BINOPS.get(type(node.op))
    if op_fn is None:
        return None
    left = _eval_ast_node(node.left, env)
    right = _eval_ast_node(node.right, env)
    if left is None or right is None or (isinstance(node.op, ast.Div) and right == 0):
        return None
    res = op_fn(left, right)
    return round(res, 2) if isinstance(res, float) else res


def _eval_compare(node: ast.Compare, env: dict[str, Any]) -> Any:
    if len(node.ops) != 1 or len(node.comparators) != 1:
        return None
    op_fn = _SAFE_CMPOPS.get(type(node.ops[0]))
    if op_fn is None:
        return None
    left = _eval_ast_node(node.left, env)
    right = _eval_ast_node(node.comparators[0], env)
    return op_fn(left, right) if left is not None and right is not None else False


def _eval_ast_node(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.BinOp):
        return _eval_binop(node, env)
    if isinstance(node, ast.BoolOp):
        vals = [_eval_ast_node(v, env) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        return _eval_compare(node, env)
    return None


def _safe_calc(expression: str, props: dict[str, Any]) -> Any:
    """Safely evaluate simple arithmetic and boolean calculation expressions."""
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError:
        return None
    return _eval_ast_node(tree.body, props)


def _compute_mirror_props(
    entity: CatalogEntityRecord,
    blueprint: BlueprintRecord,
    by_bp_id: dict[tuple[str, str], CatalogEntityRecord],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, spec in blueprint.mirror_properties.items():
        rel_name = str(spec.get("relation", ""))
        prop_name = str(spec.get("property", ""))
        target_bp = str(blueprint.relations.get(rel_name, {}).get("target", ""))
        target_ref = entity.relations.get(rel_name)
        ref_id = target_ref[0] if isinstance(target_ref, list) and target_ref else target_ref
        target_ent = by_bp_id.get((target_bp, str(ref_id))) if ref_id else None
        out[key] = {
            "kind": "mirror",
            "title": spec.get("title", key),
            "value": target_ent.properties.get(prop_name) if target_ent else None,
        }
    return out


def _is_ttl_expired(ttl_expires_at: str | None) -> bool:
    if not ttl_expires_at:
        return False
    try:
        exp = datetime.fromisoformat(ttl_expires_at.replace("Z", "+00:00"))
        return exp < datetime.now(UTC)
    except ValueError:
        return False


def enrich_entity(
    entity: CatalogEntityRecord,
    blueprint: BlueprintRecord | None,
    all_entities: list[CatalogEntityRecord],
) -> dict[str, Any]:
    """Return an entity dict augmented with Mirror, Calculation, and Aggregation properties."""
    data = entity.to_dict()
    if blueprint is None:
        data["computed_properties"] = {}
        data["ttl_expired"] = _is_ttl_expired(entity.ttl_expires_at)
        return data

    by_bp_id = {(e.blueprint_id, e.identifier): e for e in all_entities}
    computed = _compute_mirror_props(entity, blueprint, by_bp_id)

    for key, spec in blueprint.calculation_properties.items():
        computed[key] = {
            "kind": "calculation",
            "title": spec.get("title", key),
            "value": _safe_calc(str(spec.get("expression", "")), entity.properties),
            "unit": spec.get("unit", ""),
        }

    for key, spec in blueprint.aggregation_properties.items():
        raw_rel = entity.relations.get(str(spec.get("relation", "")))
        refs = raw_rel if isinstance(raw_rel, list) else ([raw_rel] if raw_rel else [])
        computed[key] = {
            "kind": "aggregation",
            "title": spec.get("title", key),
            "value": sum(1 for r in refs if r),
        }

    data["computed_properties"] = computed
    data["ttl_expired"] = _is_ttl_expired(entity.ttl_expires_at)
    return data


def _eval_rule_operator(actual: Any, op: str, expected: Any) -> bool:
    if op == "exists":
        return actual is not None and actual != ""
    if op == "equals":
        return bool(actual == expected)
    if op == "not_equals":
        return bool(actual != expected)
    if op == "in":
        return isinstance(expected, list) and actual in expected
    if op == "contains":
        return expected in actual if isinstance(actual, (str, list)) else False
    if actual is None or expected is None:
        return False
    try:
        a_num, e_num = float(actual), float(expected)
    except (TypeError, ValueError):
        return False
    if op == "gte":
        return a_num >= e_num
    if op == "lte":
        return a_num <= e_num
    return False


def _compute_entity_level(
    levels: list[dict[str, Any]],
    rule_results: list[dict[str, Any]],
) -> str:
    level_names = [str(lv.get("name", "Basic")) for lv in levels] or [
        "Basic",
        "Bronze",
        "Silver",
        "Gold",
    ]
    achieved = level_names[0]
    for lv_name in level_names[1:]:
        lv_rules = [r for r in rule_results if r["level"] == lv_name]
        if lv_rules and all(r["passed"] for r in lv_rules):
            achieved = lv_name
        else:
            break
    return achieved


def _evaluate_entity_checks(
    ent: CatalogEntityRecord,
    rules: list[dict[str, Any]],
    rule_totals: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    checks: list[dict[str, Any]] = []
    passed_count = 0
    for rule in rules:
        rid = str(rule["id"])
        actual = ent.properties.get(str(rule.get("property", "")))
        passed = _eval_rule_operator(actual, str(rule.get("operator", "equals")), rule.get("value"))
        if passed:
            passed_count += 1
            rule_totals[rid]["passed"] += 1
        else:
            rule_totals[rid]["failed"] += 1
        checks.append(
            {
                "rule_id": rid,
                "title": str(rule.get("title", rid)),
                "level": str(rule.get("level", "Bronze")),
                "passed": passed,
                "actual": actual,
            }
        )
    return checks, passed_count


def evaluate_scorecard(
    scorecard: ScorecardRecord,
    entities: list[CatalogEntityRecord],
) -> dict[str, Any]:
    """Evaluate a Maturity Scorecard across all matching entities and build team matrix."""
    scoped = [e for e in entities if e.blueprint_id == scorecard.blueprint_id]
    level_names = [str(lv.get("name", "Basic")) for lv in scorecard.levels] or [
        "Basic",
        "Bronze",
        "Silver",
        "Gold",
    ]
    level_counts: dict[str, int] = {name: 0 for name in level_names}
    rule_totals: dict[str, dict[str, Any]] = {
        str(r["id"]): {
            "id": str(r["id"]),
            "title": str(r.get("title", r["id"])),
            "level": str(r.get("level", "Bronze")),
            "passed": 0,
            "failed": 0,
        }
        for r in scorecard.rules
    }
    team_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"team": "", "entities": 0, "rules_passed": 0, "rules_total": 0}
    )
    entity_results: list[dict[str, Any]] = []
    total_checks = 0
    total_passed = 0

    for ent in scoped:
        team_name = ent.team or "unassigned"
        checks, ent_passed = _evaluate_entity_checks(ent, scorecard.rules, rule_totals)
        total_checks += len(checks)
        total_passed += ent_passed
        team_stats[team_name]["team"] = team_name
        team_stats[team_name]["entities"] += 1
        team_stats[team_name]["rules_total"] += len(checks)
        team_stats[team_name]["rules_passed"] += ent_passed
        achieved = _compute_entity_level(scorecard.levels, checks)
        level_counts[achieved] = level_counts.get(achieved, 0) + 1
        entity_results.append(
            {
                "identifier": ent.identifier,
                "title": ent.title,
                "team": team_name,
                "level": achieved,
                "passed_count": ent_passed,
                "total_rules": len(checks),
                "checks": checks,
            }
        )

    by_team = [
        {
            **t,
            "pass_rate_pct": (
                round((t["rules_passed"] / t["rules_total"]) * 100.0, 1)
                if t["rules_total"]
                else 0.0
            ),
        }
        for t in sorted(team_stats.values(), key=lambda x: x["team"])
    ]
    return {
        "scorecard": scorecard.to_dict(),
        "entity_count": len(scoped),
        "rules_tested": total_checks,
        "rules_passed": total_passed,
        "pass_rate_pct": round((total_passed / total_checks) * 100.0, 1) if total_checks else 0.0,
        "level_distribution": level_counts,
        "rule_summary": list(rule_totals.values()),
        "rule_results_by_team": by_team,
        "entities": entity_results,
    }


def evaluate_campaign(
    campaign: CampaignRecord,
    scorecard: ScorecardRecord | None,
    entities: list[CatalogEntityRecord],
) -> dict[str, Any]:
    """Compute time-bound Engineering Campaign compliance %, days left, and Team Leaderboard."""
    if scorecard is None:
        return {
            "campaign": campaign.to_dict(),
            "days_remaining": 0,
            "total_entities": 0,
            "compliant_entities": 0,
            "compliance_pct": 0.0,
            "leaderboard": [],
            "failing_entities": [],
        }

    eval_data = evaluate_scorecard(scorecard, entities)
    level_order = [str(lv.get("name", "Basic")) for lv in scorecard.levels] or [
        "Basic",
        "Bronze",
        "Silver",
        "Gold",
    ]
    target_idx = (
        level_order.index(campaign.target_level)
        if campaign.target_level in level_order
        else len(level_order) - 1
    )

    team_board: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"team": "", "compliant": 0, "total": 0}
    )
    compliant = 0
    failing: list[dict[str, Any]] = []

    for ent in eval_data["entities"]:
        lv_idx = level_order.index(ent["level"]) if ent["level"] in level_order else 0
        team_name = ent["team"]
        team_board[team_name]["team"] = team_name
        team_board[team_name]["total"] += 1
        if lv_idx >= target_idx:
            compliant += 1
            team_board[team_name]["compliant"] += 1
        else:
            missing = [c["title"] for c in ent["checks"] if not c["passed"]]
            failing.append(
                {
                    "identifier": ent["identifier"],
                    "title": ent["title"],
                    "team": team_name,
                    "current_level": ent["level"],
                    "missing_rules": missing,
                }
            )

    days_left = 0
    if campaign.due_date:
        try:
            days_left = (date.fromisoformat(campaign.due_date[:10]) - datetime.now(UTC).date()).days
        except ValueError:
            days_left = 0

    leaderboard = sorted(
        [
            {
                **row,
                "compliance_pct": (
                    round((row["compliant"] / row["total"]) * 100.0, 1) if row["total"] else 0.0
                ),
            }
            for row in team_board.values()
        ],
        key=lambda x: (-x["compliance_pct"], x["team"]),
    )
    total = eval_data["entity_count"]
    return {
        "campaign": campaign.to_dict(),
        "days_remaining": days_left,
        "total_entities": total,
        "compliant_entities": compliant,
        "compliance_pct": round((compliant / total) * 100.0, 1) if total else 0.0,
        "leaderboard": leaderboard,
        "failing_entities": failing,
    }


def simulate_blueprint_permissions(
    blueprint: BlueprintRecord,
    *,
    role: str,
    operation: str,
) -> dict[str, Any]:
    """Evaluate Blueprint-level RBAC and field-level hidden sensitive properties."""
    perms = blueprint.permissions or {}
    allowed_roles = perms.get(operation)
    if not isinstance(allowed_roles, list) or not allowed_roles:
        default_map = {
            "read": ["viewer", "developer", "approver", "appsec", "admin", "platform_admin"],
            "write": ["developer", "approver", "appsec", "admin", "platform_admin"],
            "delete": ["admin", "platform_admin"],
        }
        allowed_roles = default_map.get(operation, ["platform_admin"])

    allowed = role in allowed_roles
    hidden_map = perms.get("hidden_properties_by_role", {})
    hidden_props = list(hidden_map.get(role, [])) if isinstance(hidden_map, dict) else []
    visible_props = [k for k in blueprint.schema.get("properties", {}) if k not in hidden_props]
    reason = (
        f"Role '{role}' is permitted to '{operation}' on blueprint '{blueprint.blueprint_id}'."
        if allowed
        else f"Role '{role}' lacks '{operation}' permission on '{blueprint.blueprint_id}'."
    )
    return {
        "blueprint_id": blueprint.blueprint_id,
        "role": role,
        "operation": operation,
        "allowed": allowed,
        "reason": reason,
        "hidden_properties": hidden_props,
        "visible_properties": visible_props,
    }


def _extract_dot_path(payload: dict[str, Any], expr: Any) -> Any:
    if not isinstance(expr, str) or not expr.startswith("."):
        return expr
    cur: Any = payload
    for part in expr.lstrip(".").split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def apply_integration_mapping(
    mapping_yaml: str,
    sample_payload: dict[str, Any],
    *,
    target_blueprint_id: str,
) -> dict[str, Any]:
    """Safely map raw exporter JSON items into preview Catalog Entities with validation errors."""
    errors: list[dict[str, Any]] = []
    try:
        mapping = yaml.safe_load(mapping_yaml) or {}
    except yaml.YAMLError as exc:
        return {"valid": False, "errors": [{"line": 1, "message": str(exc)}], "entities": []}

    if not isinstance(mapping, dict):
        return {
            "valid": False,
            "errors": [{"line": 1, "message": "Mapping YAML must be a key-value mapping."}],
            "entities": [],
        }

    if "identifier" not in mapping:
        errors.append({"line": 1, "message": "Missing required mapping key 'identifier'."})

    raw_items = sample_payload.get("items")
    items = raw_items if isinstance(raw_items, list) else [sample_payload]
    mapped_entities: list[dict[str, Any]] = []

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        ident = _extract_dot_path(item, mapping.get("identifier"))
        if not ident:
            errors.append(
                {
                    "line": idx + 1,
                    "message": f"Item #{idx + 1} resolved empty identifier from mapping.",
                }
            )
            continue
        title = _extract_dot_path(item, mapping.get("title")) or str(ident)
        team = _extract_dot_path(item, mapping.get("team")) or ""
        prop_spec = mapping.get("properties", {})
        props: dict[str, Any] = {}
        if isinstance(prop_spec, dict):
            for k, v in prop_spec.items():
                val = _extract_dot_path(item, v)
                if val is not None:
                    props[str(k)] = val
        mapped_entities.append(
            {
                "blueprint_id": target_blueprint_id,
                "identifier": str(ident),
                "title": str(title),
                "team": str(team),
                "properties": props,
            }
        )

    return {"valid": len(errors) == 0, "errors": errors, "entities": mapped_entities}


_WIDGET_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("scorecard_donut", ("pie", "donut", "pizza", "tier", "scorecard", "readiness")),
    ("scorecard_bar", ("team", "time", "squad", "bar", "barra", "matrix")),
    ("entity_table", ("table", "tabela", "list", "agent", "service", "env")),
    ("number_alert", ("ttl", "expir", "stale", "stuck", "approval", "pendente")),
)


def _match_widget_kind(lower: str) -> str:
    for kind, words in _WIDGET_KEYWORDS:
        if any(w in lower for w in words):
            return kind
    return "markdown"


def _pick_table_blueprint(lower: str) -> str:
    if "agent" in lower:
        return "ai_agent"
    if "env" in lower:
        return "environment"
    return "service"


def generate_ai_dashboard_widget(prompt: str) -> dict[str, Any]:
    """Generate a structured Dashboard Widget config from a natural-language user prompt."""
    clean = prompt.strip()
    lower = clean.lower()
    wid = new_idp_id("w")
    kind = _match_widget_kind(lower)

    if kind == "scorecard_donut":
        return {
            "id": wid,
            "type": kind,
            "title": clean[:60] or "Scorecard Distribution",
            "scorecard_id": "ai-agent-governance" if "agent" in lower else "prod-readiness",
        }
    if kind == "scorecard_bar":
        return {
            "id": wid,
            "type": kind,
            "title": clean[:60] or "Compliance by Team",
            "scorecard_id": "prod-readiness",
        }
    if kind == "entity_table":
        bp = _pick_table_blueprint(lower)
        return {
            "id": wid,
            "type": kind,
            "title": clean[:60] or f"Catalog ({bp})",
            "blueprint_id": bp,
        }
    if kind == "number_alert":
        is_ttl = any(w in lower for w in ("ttl", "expir", "stale"))
        return {
            "id": wid,
            "type": kind,
            "title": clean[:60] or "Operational Alert",
            "metric": "expired_ttls" if is_ttl else "pending_approvals",
            "tone": "rose" if is_ttl else "amber",
        }
    return {
        "id": wid,
        "type": "markdown",
        "title": "AI Generated Summary",
        "content": f"Generated widget for: **{clean}**",
    }


def preview_scorecard_rules(
    *,
    blueprint_id: str,
    title: str,
    levels: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    entities: list[CatalogEntityRecord],
    existing_scorecard: ScorecardRecord | None = None,
) -> dict[str, Any]:
    """Dry-run draft Scorecard rules against live Catalog entities and compute level diffs."""
    draft = ScorecardRecord(
        scorecard_id=existing_scorecard.scorecard_id if existing_scorecard else "preview-draft",
        tenant_id=existing_scorecard.tenant_id if existing_scorecard else "preview",
        blueprint_id=blueprint_id,
        title=title or "Draft Scorecard Preview",
        levels=levels
        or [
            {"name": "Basic", "color": "slate"},
            {"name": "Bronze", "color": "amber"},
            {"name": "Silver", "color": "sky"},
            {"name": "Gold", "color": "emerald"},
        ],
        rules=rules,
    )
    after_eval = evaluate_scorecard(draft, entities)
    before_levels: dict[str, str] = {}
    if existing_scorecard is not None:
        before_eval = evaluate_scorecard(existing_scorecard, entities)
        before_levels = {e["identifier"]: str(e["level"]) for e in before_eval["entities"]}

    diffs: list[dict[str, Any]] = []
    for ent_res in after_eval["entities"]:
        ident = str(ent_res["identifier"])
        before_lv = before_levels.get(ident)
        after_lv = str(ent_res["level"])
        diffs.append(
            {
                "identifier": ident,
                "title": str(ent_res["title"]),
                "before_level": before_lv,
                "after_level": after_lv,
                "changed": before_lv is not None and before_lv != after_lv,
            }
        )
    return {
        **after_eval,
        "dry_run": True,
        "changed_count": sum(1 for d in diffs if d["changed"]),
        "diffs": diffs,
    }


def matches_automation_condition(
    entity: CatalogEntityRecord,
    condition: dict[str, Any],
) -> bool:
    """Evaluate a declarative Automation condition against a Catalog entity."""
    if not condition:
        return True
    prop = str(condition.get("property", "")).strip()
    if not prop:
        return True
    actual = entity.properties.get(prop)
    if "operator" in condition:
        return _eval_rule_operator(actual, str(condition["operator"]), condition.get("value"))
    if "equals" in condition:
        return _eval_rule_operator(actual, "equals", condition["equals"])
    return _eval_rule_operator(actual, "exists", True)


def build_default_automation_dag(
    *,
    title: str,
    trigger_type: str,
    trigger_blueprint_id: str | None,
    condition: dict[str, Any],
    action_config: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Synthesize visual ReactFlow DAG nodes and edges from a declarative Automation rule."""
    bp_label = trigger_blueprint_id or "any"
    prop = str(condition.get("property", "")).strip()
    cond_label = (
        f"Check: {prop} {condition.get('operator', 'equals')} "
        f"{condition.get('value', condition.get('equals', '*'))}"
        if prop
        else "Condition: Always Match"
    )
    op = str(action_config.get("operation", "notify_event"))
    action_label = str(action_config.get("label") or f"Action: {op}")
    nodes: list[dict[str, Any]] = [
        {
            "id": "n1",
            "type": "trigger",
            "label": f"Trigger: {trigger_type} ({bp_label})",
            "x": 30,
            "y": 110,
        },
        {"id": "n2", "type": "condition", "label": cond_label, "x": 280, "y": 110},
        {
            "id": "n3",
            "type": "action",
            "label": f"{action_label}\n({title[:28]})",
            "x": 540,
            "y": 110,
        },
    ]
    edges: list[dict[str, Any]] = [
        {"id": "e1-2", "source": "n1", "target": "n2", "label": "event"},
        {"id": "e2-3", "source": "n2", "target": "n3", "label": "matched"},
    ]
    return nodes, edges


__all__ = [
    "apply_integration_mapping",
    "build_default_automation_dag",
    "enrich_entity",
    "evaluate_campaign",
    "evaluate_scorecard",
    "generate_ai_dashboard_widget",
    "matches_automation_condition",
    "preview_scorecard_rules",
    "simulate_blueprint_permissions",
]
