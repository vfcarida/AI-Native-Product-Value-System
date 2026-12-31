"""Pure-Python Cedar 2.4+ policy parser and instrumented evaluator for testing (W5-03).

Provides deterministic forbid-overrides-permit, default-deny evaluation with atomic condition
callbacks so ``PolicyCoverageAnalyzer`` and ``PolicyVersionManager`` operate without invoking
``eval()`` or requiring external Rust bindings on developer workstations.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from product_value_system.policy.engine import AuthorizationDecision, Decision
from product_value_system.policy.entities import Agent, AgentRole, AuthorizationContext, Tool

VERSION_COMMENT_RE = re.compile(r"^\s*//\s*@version\s+([0-9]+\.[0-9]+\.[0-9]+)\s*$", re.MULTILINE)
_POLICY_HEADER_RE = re.compile(
    r'(?:@id\(\s*"([^"]+)"\s*\)\s*)?\b(permit|forbid)\s*\(([^)]*)\)',
    re.DOTALL,
)
_UID_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_:]*)?::"([^"]*)"')
_QUOTED_RE = re.compile(r'"((?:\\.|[^"\\])*)"')
_TOKEN_RE = re.compile(
    r"""
    \s*(
        && | \|\| | == | != | <= | >= | < | > | ! | \( | \) | \[ | \] | , |
        "(?:\\.|[^"\\])*" |
        '(?:\\.|[^'\\])*' |
        -?\d+(?:\.\d+)? |
        [A-Za-z_][A-Za-z0-9_.:]*(?:::"(?:\\.|[^"\\])*")?
    )
    """,
    re.VERBOSE,
)

CoverageCallback = Callable[[str, str, bool], None]


@dataclass(frozen=True, slots=True)
class EntityRef:
    """Normalized representation of a Cedar principal or resource entity."""

    type: str
    id: str
    attributes: dict[str, Any] = field(default_factory=dict)
    parents: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``EntityRef`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        payload: dict[str, Any] = {
            "type": self.type,
            "id": self.id,
            "attributes": dict(self.attributes),
        }
        if self.parents:
            payload["parents"] = list(self.parents)
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | str, *, default_type: str = "Agent") -> EntityRef:
        """Construct a ``EntityRef`` instance from a serialized dictionary.

        Args:
            data: Input value for data.
            default_type: Input value for default type.

        Returns:
            EntityRef: Computed result of ``from_dict``.
        """
        if isinstance(data, str):
            return cls(type=default_type, id=data)
        raw_attrs = data.get("attributes")
        if raw_attrs is None:
            raw_attrs = data.get("attrs") or {}
        attrs = dict(raw_attrs)
        for key, val in data.items():
            if key not in {"type", "id", "attributes", "attrs", "parents"} and key not in attrs:
                attrs[key] = val
        raw_parents = tuple(str(p) for p in (data.get("parents") or ()))
        return cls(
            type=str(data.get("type", default_type)),
            id=str(data.get("id", data.get("name", "unknown"))),
            attributes=attrs,
            parents=raw_parents,
        )


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    """Concrete authorization query consumable by both ``CedarPolicyEvaluator`` and helpers."""

    principal: EntityRef
    action: str
    resource: EntityRef
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``AuthorizationRequest`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "principal": self.principal.to_dict(),
            "action": self.action,
            "resource": self.resource.to_dict(),
            "context": dict(self.context),
        }

    def to_engine_kwargs(self) -> dict[str, Any]:
        """Convert into keyword arguments accepted by :meth:`PolicyEngine.authorize`."""
        attrs = dict(self.principal.attributes)
        role_val = attrs.get("role", self.principal.id)
        if isinstance(role_val, Mapping):
            role_id = str(role_val.get("id", self.principal.id))
        else:
            role_id = str(role_val)
        short_p_type = self.principal.type.split("::")[-1] or "Agent"
        short_r_type = self.resource.type.split("::")[-1] or "Tool"
        principal_dict: dict[str, Any] = {
            "type": short_p_type,
            "id": self.principal.id,
            "name": self.principal.id,
            "role": role_id,
            "trustLevel": attrs.get("trustLevel", "low"),
            "costBudget": attrs.get("costBudget", 100.0),
        }
        resource_dict: dict[str, Any] = {
            "type": short_r_type,
            "id": self.resource.id,
            "name": self.resource.id,
            "attrs": dict(self.resource.attributes),
        }
        return {
            "principal": principal_dict,
            "action": self.action,
            "resource": resource_dict,
            "context": dict(self.context),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AuthorizationRequest:
        """Construct a ``AuthorizationRequest`` instance from a serialized dictionary.

        Args:
            data: Input value for data.

        Returns:
            AuthorizationRequest: Computed result of ``from_dict``.
        """
        raw_action = data.get("action", "")
        action = (
            str(raw_action.get("id", raw_action.get("type", "")))
            if isinstance(raw_action, Mapping)
            else str(raw_action)
        )
        return cls(
            principal=EntityRef.from_dict(data["principal"], default_type="Agent"),
            action=action,
            resource=EntityRef.from_dict(data["resource"], default_type="Tool"),
            context=dict(data.get("context") or {}),
        )

    @classmethod
    def from_entities(
        cls,
        principal: Agent | AgentRole | EntityRef | Mapping[str, Any] | str,
        action: str,
        resource: Tool | EntityRef | Mapping[str, Any] | str,
        context: AuthorizationContext | Mapping[str, Any],
    ) -> AuthorizationRequest:
        """Execute from entities for ``AuthorizationRequest``.

        Args:
            principal: Input value for principal.
            action: Input value for action.
            resource: Input value for resource.
            context: Input value for context.

        Returns:
            AuthorizationRequest: Computed result of ``from_entities``.
        """
        if isinstance(principal, EntityRef):
            p_ref = principal
        elif isinstance(principal, (Agent, AgentRole)):
            p_ref = EntityRef.from_dict(principal.to_cedar_entity())
        else:
            p_ref = EntityRef.from_dict(principal, default_type="Agent")

        if isinstance(resource, EntityRef):
            r_ref = resource
        elif isinstance(resource, Tool):
            r_ref = EntityRef.from_dict(resource.to_cedar_entity())
        else:
            r_ref = EntityRef.from_dict(resource, default_type="Tool")

        ctx = (
            context.to_cedar_context()
            if isinstance(context, AuthorizationContext)
            else dict(context)
        )
        return cls(principal=p_ref, action=action, resource=r_ref, context=ctx)


@dataclass(frozen=True, slots=True)
class ParsedCondition:
    """Single atomic predicate extracted from a Cedar ``when`` or ``unless`` clause."""

    expression: str
    line_number: int
    clause_kind: Literal["when", "unless"]


@dataclass(frozen=True, slots=True)
class _ScopeConstraint:
    variable: str
    op: Literal["any", "eq", "in"]
    targets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ParsedPolicy:
    """Structured representation of a single Cedar ``permit`` or ``forbid`` statement."""

    policy_id: str
    effect: Literal["permit", "forbid"]
    principal_clause: str
    action_clause: str
    resource_clause: str
    principal_scope: _ScopeConstraint
    action_scope: _ScopeConstraint
    resource_scope: _ScopeConstraint
    conditions: list[ParsedCondition]
    raw_when: str | None = None
    raw_unless: str | None = None
    start_line: int = 1
    end_line: int = 1
    source_file: str | None = None


def extract_policy_version(policy_text: str) -> str:
    """Extract SemVer from ``// @version X.Y.Z`` or return ``'0.0.0'`` when absent (EH-3.1)."""
    match = VERSION_COMMENT_RE.search(policy_text)
    return match.group(1) if match else "0.0.0"


def _strip_comments_preserve_lines(text: str) -> str:
    out: list[str] = []
    i = 0
    length = len(text)
    in_quote: str | None = None
    while i < length:
        ch = text[i]
        if in_quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < length:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in {'"', "'"}:
            in_quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < length and text[i + 1] == "/":
            while i < length and text[i] != "\n":
                out.append(" ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _find_matching_brace(text: str, open_pos: int) -> int:
    depth = 0
    in_quote: str | None = None
    i = open_pos
    while i < len(text):
        ch = text[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < len(text):
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
        elif ch in {'"', "'"}:
            in_quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError(f"Unclosed '{{' starting at character offset {open_pos}")


def _split_top_level(text: str, delimiter: str = ",") -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_quote: str | None = None
    i = 0
    while i < len(text):
        ch = text[i]
        if in_quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < len(text):
                buf.append(text[i + 1])
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
        elif ch in {'"', "'"}:
            in_quote = ch
            buf.append(ch)
        elif ch in "([{":
            depth += 1
            buf.append(ch)
        elif ch in ")]}":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == delimiter and depth == 0:
            segment = "".join(buf).strip()
            if segment:
                parts.append(segment)
            buf.clear()
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_scope_clause(raw: str, expected_var: str) -> _ScopeConstraint:
    cleaned = " ".join(raw.strip().split())
    if cleaned == expected_var or not cleaned:
        return _ScopeConstraint(variable=expected_var, op="any", targets=())
    if cleaned.startswith(f"{expected_var} =="):
        rhs = cleaned[len(expected_var) + 3 :].strip()
        ids = _extract_entity_ids(rhs)
        return _ScopeConstraint(variable=expected_var, op="eq", targets=tuple(ids))
    if cleaned.startswith(f"{expected_var} in "):
        rhs = cleaned[len(expected_var) + 4 :].strip()
        ids = _extract_entity_ids(rhs)
        return _ScopeConstraint(variable=expected_var, op="in", targets=tuple(ids))
    # Support optional type constraint syntax `principal is Type` gracefully.
    return _ScopeConstraint(variable=expected_var, op="any", targets=())


def _extract_entity_ids(rhs: str) -> list[str]:
    uids = [m.group(2) for m in _UID_RE.finditer(rhs)]
    if uids:
        return uids
    return [m.group(1) for m in _QUOTED_RE.finditer(rhs)]


def _normalize_expr(expr: str) -> str:
    collapsed = " ".join(expr.strip().split())
    collapsed = re.sub(r"\s*([,\])])", r"\1", collapsed)
    collapsed = re.sub(r"([(\[])\s*", r"\1", collapsed)
    collapsed = re.sub(r",(\S)", r", \1", collapsed)
    return collapsed


def _extract_atomic_conditions(
    body: str,
    body_start_offset: int,
    full_text: str,
    clause_kind: Literal["when", "unless"],
) -> list[ParsedCondition]:
    """Split a guard clause on top-level ``&&`` / ``||`` into normalized atomic predicates."""
    results: list[ParsedCondition] = []
    i = 0
    seg_start = 0
    depth = 0
    in_quote: str | None = None
    length = len(body)

    def _emit(start: int, end: int) -> None:
        raw_seg = body[start:end]
        stripped = raw_seg.strip()
        if not stripped:
            return
        lead_ws = len(raw_seg) - len(raw_seg.lstrip())
        abs_offset = body_start_offset + start + lead_ws
        # Unwrap enclosing outer parentheses wrapping the entire segment.
        while stripped.startswith("(") and stripped.endswith(")"):
            inner_depth = 0
            balanced_wrap = True
            for pos, ch in enumerate(stripped):
                if ch == "(":
                    inner_depth += 1
                elif ch == ")":
                    inner_depth -= 1
                    if inner_depth == 0 and pos < len(stripped) - 1:
                        balanced_wrap = False
                        break
            if not balanced_wrap:
                break
            inner_results = _extract_atomic_conditions(
                stripped[1:-1], abs_offset + 1, full_text, clause_kind
            )
            results.extend(inner_results)
            return
        if stripped.startswith("!"):
            inner_raw = stripped[1:].lstrip()
            if inner_raw.startswith("(") and inner_raw.endswith(")"):
                results.extend(
                    _extract_atomic_conditions(
                        inner_raw[1:-1], abs_offset + 2, full_text, clause_kind
                    )
                )
                return
        line_no = full_text.count("\n", 0, abs_offset) + 1
        results.append(
            ParsedCondition(
                expression=_normalize_expr(stripped),
                line_number=line_no,
                clause_kind=clause_kind,
            )
        )

    while i < length:
        ch = body[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < length:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in {'"', "'"}:
            in_quote = ch
            i += 1
            continue
        if ch in "([":
            depth += 1
            i += 1
            continue
        if ch in ")]":
            depth = max(0, depth - 1)
            i += 1
            continue
        if depth == 0 and body[i : i + 2] in {"&&", "||"}:
            _emit(seg_start, i)
            i += 2
            seg_start = i
            continue
        i += 1
    _emit(seg_start, length)
    return results


def _parse_policy_clauses(
    cleaned: str, start_pos: int
) -> tuple[int, list[str], list[str], list[ParsedCondition]]:
    """Scan ``when { ... }`` and ``unless { ... }`` blocks up to the terminating ``;``."""
    pos = start_pos
    when_blocks: list[str] = []
    unless_blocks: list[str] = []
    conditions: list[ParsedCondition] = []
    while pos < len(cleaned):
        ws_match = re.match(r"\s*", cleaned[pos:])
        if ws_match:
            pos += ws_match.end()
        if pos >= len(cleaned):
            break
        if cleaned[pos] == ";":
            return pos + 1, when_blocks, unless_blocks, conditions
        clause_match = re.match(r"\b(when|unless)\s*\{", cleaned[pos:])
        if clause_match is None:
            raise ValueError(
                f"Expected 'when', 'unless', or ';' near: {cleaned[pos : pos + 40]!r}"
            )
        clause_kind: Literal["when", "unless"] = (
            "when" if clause_match.group(1) == "when" else "unless"
        )
        brace_open = pos + clause_match.end() - 1
        brace_close = _find_matching_brace(cleaned, brace_open)
        body = cleaned[brace_open + 1 : brace_close]
        conditions.extend(_extract_atomic_conditions(body, brace_open + 1, cleaned, clause_kind))
        norm_body = _normalize_expr(body)
        if norm_body:
            (when_blocks if clause_kind == "when" else unless_blocks).append(f"({norm_body})")
        pos = brace_close + 1
    raise ValueError("Unterminated Cedar policy statement (missing ';')")


def parse_cedar_policies(
    policy_text: str,
    *,
    source_name: str = "policy",
    source_file: str | None = None,
) -> list[ParsedPolicy]:
    """Parse all ``permit`` and ``forbid`` statements in a Cedar policy document."""
    cleaned = _strip_comments_preserve_lines(policy_text)
    policies: list[ParsedPolicy] = []
    cursor = 0
    index = 0

    while cursor < len(cleaned):
        match = _POLICY_HEADER_RE.search(cleaned, cursor)
        if match is None:
            leftover = cleaned[cursor:].strip()
            if leftover:
                raise ValueError(f"Unexpected trailing Cedar syntax: {leftover[:60]!r}")
            break
        prefix = cleaned[cursor : match.start()].strip()
        if prefix:
            raise ValueError(f"Unexpected Cedar token before policy header: {prefix[:60]!r}")

        effect: Literal["permit", "forbid"] = "permit" if match.group(2) == "permit" else "forbid"
        head_parts = _split_top_level(match.group(3), ",")
        p_raw, a_raw, r_raw = (
            head_parts[0] if len(head_parts) > 0 else "principal",
            head_parts[1] if len(head_parts) > 1 else "action",
            head_parts[2] if len(head_parts) > 2 else "resource",
        )
        pos, when_blocks, unless_blocks, conditions = _parse_policy_clauses(cleaned, match.end())
        start_line = cleaned.count("\n", 0, match.start()) + 1
        end_line = cleaned.count("\n", 0, max(match.start(), pos - 1)) + 1
        policies.append(
            ParsedPolicy(
                policy_id=match.group(1) or f"{source_name}_policy_{index}",
                effect=effect,
                principal_clause=_normalize_expr(p_raw),
                action_clause=_normalize_expr(a_raw),
                resource_clause=_normalize_expr(r_raw),
                principal_scope=_parse_scope_clause(p_raw, "principal"),
                action_scope=_parse_scope_clause(a_raw, "action"),
                resource_scope=_parse_scope_clause(r_raw, "resource"),
                conditions=conditions,
                raw_when=" && ".join(when_blocks) if when_blocks else None,
                raw_unless=" && ".join(unless_blocks) if unless_blocks else None,
                start_line=start_line,
                end_line=end_line,
                source_file=source_file,
            )
        )
        index += 1
        cursor = pos

    return policies


def _tokenize(expr: str) -> list[str]:
    tokens: list[str] = []
    pos = 0
    while pos < len(expr):
        if expr[pos].isspace():
            pos += 1
            continue
        match = _TOKEN_RE.match(expr, pos)
        if match is None:
            raise ValueError(f"Unsupported Cedar expression token near: {expr[pos : pos + 20]!r}")
        tokens.append(match.group(1))
        pos = match.end()
    return tokens


def _lookup_path(path: str, request: AuthorizationRequest) -> Any:
    parts = path.split(".")
    root = parts[0]
    if root == "context":
        current: Any = request.context
    elif root == "principal":
        attrs = dict(request.principal.attributes)
        role_val = attrs.get("role")
        if isinstance(role_val, Mapping) and "id" in role_val:
            attrs["role"] = role_val["id"]
        attrs.setdefault("id", request.principal.id)
        current = attrs
    elif root == "resource":
        attrs = dict(request.resource.attributes)
        attrs.setdefault("id", request.resource.id)
        current = attrs
    else:
        return None
    for segment in parts[1:]:
        if isinstance(current, Mapping):
            current = current.get(segment)
        else:
            return None
    if isinstance(current, Decimal):
        return float(current)
    return current


class _ExprEvaluator:
    """Safe recursive-descent evaluator for Cedar boolean guard clauses."""

    def __init__(
        self,
        tokens: list[str],
        request: AuthorizationRequest,
        policy_id: str,
        callback: CoverageCallback | None,
    ) -> None:
        self._tokens = tokens
        self._pos = 0
        self._request = request
        self._policy_id = policy_id
        self._callback = callback

    def _peek(self) -> str | None:
        return self._tokens[self._pos] if self._pos < len(self._tokens) else None

    def _consume(self, expected: str | None = None) -> str:
        tok = self._peek()
        if tok is None:
            raise ValueError("Unexpected end of Cedar expression")
        if expected is not None and tok != expected:
            raise ValueError(f"Expected {expected!r}, found {tok!r}")
        self._pos += 1
        return tok

    def parse_or(self) -> bool:
        """Execute parse or for ``_ExprEvaluator``.

        Returns:
            bool: Computed result of ``parse_or``.
        """
        left = self.parse_and()
        while self._peek() == "||":
            self._consume("||")
            # Evaluate both operands when coverage tracking is attached so pure right-hand
            # predicates still emit accurate true/false observations.
            if self._callback is not None:
                right = self.parse_and()
                left = left or right
            else:
                right = self.parse_and() if not left else self._skip_and()
                left = left or right
        return left

    def _skip_and(self) -> bool:
        _ = self.parse_and()
        return False

    def parse_and(self) -> bool:
        """Execute parse and for ``_ExprEvaluator``.

        Returns:
            bool: Computed result of ``parse_and``.
        """
        left = self.parse_not()
        while self._peek() == "&&":
            self._consume("&&")
            right = self.parse_not()
            left = left and right
        return left

    def parse_not(self) -> bool:
        """Execute parse not for ``_ExprEvaluator``.

        Returns:
            bool: Computed result of ``parse_not``.
        """
        if self._peek() == "!":
            self._consume("!")
            return not self.parse_not()
        if self._peek() == "(":
            self._consume("(")
            val = self.parse_or()
            self._consume(")")
            return val
        return self.parse_comparison()

    def parse_comparison(self) -> bool:
        """Execute parse comparison for ``_ExprEvaluator``.

        Returns:
            bool: Computed result of ``parse_comparison``.
        """
        start_idx = self._pos
        left_val = self._parse_atom()
        op = self._peek()
        if op in {"==", "!=", "<", "<=", ">", ">=", "in"}:
            self._consume(op)
            right_val = self._parse_atom()
            expr_text = _normalize_expr(" ".join(self._tokens[start_idx : self._pos]))
            outcome = self._apply_op(op, left_val, right_val)
            if self._callback is not None:
                self._callback(self._policy_id, expr_text, outcome)
            return outcome
        expr_text = _normalize_expr(" ".join(self._tokens[start_idx : self._pos]))
        outcome = bool(left_val)
        if self._callback is not None:
            self._callback(self._policy_id, expr_text, outcome)
        return outcome

    @staticmethod
    def _is_finite_number(value: Any) -> bool:
        """Return True when ``value`` is a non-boolean finite int or float."""
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
        )

    @staticmethod
    def _apply_membership(left: Any, right: Any) -> bool:
        """Evaluate Cedar ``in`` membership or fallback equality safely."""
        if isinstance(right, (list, tuple, set, frozenset, str)):
            try:
                return left in right
            except TypeError:
                return False
        return bool(left == right)

    def _apply_op(self, op: str, left: Any, right: Any) -> bool:
        if op in {"==", "!="}:
            bool_mismatch = isinstance(left, bool) != isinstance(right, bool)
            if bool_mismatch:
                return op == "!="
            return bool(left == right) if op == "==" else bool(left != right)
        if op == "in":
            return self._apply_membership(left, right)
        if not (self._is_finite_number(left) and self._is_finite_number(right)):
            return False
        comparators = {
            "<": left < right,
            "<=": left <= right,
            ">": left > right,
            ">=": left >= right,
        }
        return bool(comparators.get(op, left >= right))

    def _parse_atom(self) -> Any:
        tok = self._consume()
        if tok == "true":
            return True
        if tok == "false":
            return False
        if tok == "[":
            items: list[Any] = []
            while self._peek() != "]":
                items.append(self._parse_atom())
                if self._peek() == ",":
                    self._consume(",")
            self._consume("]")
            return items
        if (tok.startswith('"') and tok.endswith('"')) or (
            tok.startswith("'") and tok.endswith("'")
        ):
            return tok[1:-1]
        uid_match = _UID_RE.search(tok)
        if uid_match:
            return uid_match.group(2)
        if re.fullmatch(r"-?\d+", tok):
            return int(tok)
        if re.fullmatch(r"-?\d+\.\d+", tok):
            return float(tok)
        return _lookup_path(tok, self._request)


def _scope_matches_principal(scope: _ScopeConstraint, principal: EntityRef) -> bool:
    if scope.op == "any":
        return True
    candidates = {principal.id, *principal.parents}
    role_val = principal.attributes.get("role")
    if isinstance(role_val, Mapping) and "id" in role_val:
        candidates.add(str(role_val["id"]))
    elif isinstance(role_val, str) and role_val:
        candidates.add(role_val)
    team_val = principal.attributes.get("team")
    if isinstance(team_val, str) and team_val:
        candidates.add(team_val)
    return any(target in candidates for target in scope.targets)


def _scope_matches_action(scope: _ScopeConstraint, action: str) -> bool:
    if scope.op == "any":
        return True
    return action in scope.targets


def _scope_matches_resource(scope: _ScopeConstraint, resource: EntityRef) -> bool:
    if scope.op == "any":
        return True
    candidates = {resource.id, *resource.parents}
    domain = resource.attributes.get("domain")
    if isinstance(domain, str) and domain:
        candidates.add(domain)
    return any(target in candidates for target in scope.targets)


def _validate_numeric_fail_closed(request: AuthorizationRequest) -> AuthorizationDecision | None:
    cost_raw = request.context.get("cost_so_far", 0.0)
    cost = float(cost_raw) if isinstance(cost_raw, Decimal) else cost_raw
    if (
        not isinstance(cost, (int, float))
        or isinstance(cost, bool)
        or not math.isfinite(cost)
        or cost < 0
    ):
        return AuthorizationDecision(
            decision=Decision.DENY,
            reason="Invalid or non-finite cost_so_far in authorization context",
            policies_matched=["policy_forbid_invalid_context"],
            timestamp=datetime.now(UTC),
        )
    iter_raw = request.context.get("iteration_count", 0)
    if not isinstance(iter_raw, int) or isinstance(iter_raw, bool) or iter_raw < 0:
        return AuthorizationDecision(
            decision=Decision.DENY,
            reason="Invalid negative iteration_count in authorization context",
            policies_matched=["policy_forbid_invalid_context"],
            timestamp=datetime.now(UTC),
        )
    budget_raw = request.principal.attributes.get("costBudget")
    if budget_raw is not None:
        budget = float(budget_raw) if isinstance(budget_raw, Decimal) else budget_raw
        if (
            not isinstance(budget, (int, float))
            or isinstance(budget, bool)
            or not math.isfinite(budget)
            or budget <= 0
        ):
            return AuthorizationDecision(
                decision=Decision.DENY,
                reason="Invalid or non-finite costBudget for principal",
                policies_matched=["policy_forbid_cost_budget"],
                timestamp=datetime.now(UTC),
            )
    return None


class CedarPolicyEvaluator:
    """Evaluates parsed Cedar policy text with optional atomic condition coverage callback."""

    def __init__(
        self,
        policy_text: str,
        *,
        source_name: str = "policy",
        source_file: str | None = None,
        coverage_callback: CoverageCallback | None = None,
        enforce_numeric_guards: bool = True,
    ) -> None:
        self.policy_text = policy_text
        self.version = extract_policy_version(policy_text)
        self.policies = parse_cedar_policies(
            policy_text, source_name=source_name, source_file=source_file
        )
        self.coverage_callback = coverage_callback
        self.enforce_numeric_guards = enforce_numeric_guards

    def evaluate_policies(
        self,
        request: AuthorizationRequest,
        *,
        coverage_callback: CoverageCallback | None = None,
    ) -> AuthorizationDecision:
        """Evaluate ``request`` applying Cedar forbid-overrides-permit and default-deny rules."""
        if self.enforce_numeric_guards:
            denial = _validate_numeric_fail_closed(request)
            if denial is not None:
                return denial

        cb = coverage_callback if coverage_callback is not None else self.coverage_callback
        matched_permits: list[str] = []
        matched_forbids: list[str] = []

        for policy in self.policies:
            if not (
                _scope_matches_principal(policy.principal_scope, request.principal)
                and _scope_matches_action(policy.action_scope, request.action)
                and _scope_matches_resource(policy.resource_scope, request.resource)
            ):
                continue

            satisfied = True
            if policy.raw_when is not None:
                tokens = _tokenize(policy.raw_when)
                when_ok = _ExprEvaluator(tokens, request, policy.policy_id, cb).parse_or()
                satisfied = satisfied and when_ok
            if policy.raw_unless is not None:
                tokens = _tokenize(policy.raw_unless)
                unless_ok = _ExprEvaluator(tokens, request, policy.policy_id, cb).parse_or()
                satisfied = satisfied and (not unless_ok)

            if satisfied:
                if policy.effect == "forbid":
                    matched_forbids.append(policy.policy_id)
                else:
                    matched_permits.append(policy.policy_id)

        if matched_forbids:
            return AuthorizationDecision(
                decision=Decision.DENY,
                reason=f"Explicitly forbidden by {', '.join(matched_forbids)}",
                policies_matched=matched_forbids,
                timestamp=datetime.now(UTC),
            )
        if matched_permits:
            return AuthorizationDecision(
                decision=Decision.ALLOW,
                reason=f"Permitted by {', '.join(matched_permits)}",
                policies_matched=matched_permits,
                timestamp=datetime.now(UTC),
            )
        return AuthorizationDecision(
            decision=Decision.DENY,
            reason="No policy matched (deny by default)",
            policies_matched=[],
            timestamp=datetime.now(UTC),
        )

    def is_authorized(
        self,
        request: AuthorizationRequest,
        *,
        coverage_callback: CoverageCallback | None = None,
    ) -> AuthorizationDecision:
        """Alias matching Cedar authorizer naming conventions."""
        return self.evaluate_policies(request, coverage_callback=coverage_callback)


def format_list_preview(items: Sequence[str], limit: int = 5) -> str:
    """Render a compact summary list for diagnostics."""
    if len(items) <= limit:
        return ", ".join(items)
    return ", ".join(items[:limit]) + f" (+{len(items) - limit} more)"


__all__ = [
    "AuthorizationRequest",
    "CedarPolicyEvaluator",
    "CoverageCallback",
    "EntityRef",
    "ParsedCondition",
    "ParsedPolicy",
    "VERSION_COMMENT_RE",
    "extract_policy_version",
    "format_list_preview",
    "parse_cedar_policies",
]
