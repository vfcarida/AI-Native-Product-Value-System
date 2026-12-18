"""Safe AST condition evaluation and N-way decision gate routing (W8-06).

Replaces raw ``eval()`` with a strict, deterministic AST evaluator
(:class:`SafeConditionEvaluator`) that supports comparisons, boolean logic,
membership checks, basic arithmetic, attribute access, and dictionary indexing
while blocking code execution, dunder attribute traversal, and arbitrary calls.
"""

from __future__ import annotations

import ast
import logging
import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

PredicateFn = Callable[[Any], bool]

_COMPARE_OPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.Not: operator.not_,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "bool": bool,
    "float": float,
    "int": int,
    "len": len,
    "max": max,
    "min": min,
    "round": round,
    "str": str,
}


class ConditionEvaluationError(ValueError):
    """Raised when a condition expression is invalid, unsafe, or cannot be evaluated."""


class SafeConditionEvaluator:
    """Zero-``eval`` AST expression evaluator for workflow conditions and decision gates.

    Supports boolean expressions using ``and``, ``or``, ``not``, comparisons
    (``<``, ``<=``, ``>``, ``>=``, ``==``, ``!=``, ``in``, ``not in``, ``is``,
    ``is not``), basic arithmetic, container literals, subscripting, and safe
    public attribute access (with transparent mapping-key fallback so
    ``result.score`` works on both dataclasses and dictionaries).
    """

    MAX_EXPRESSION_LENGTH = 512

    @classmethod
    def validate_expression(cls, expression: str) -> ast.Expression:
        """Parse and validate that ``expression`` uses only whitelisted AST nodes.

        Args:
            expression: Python-like boolean expression string.

        Returns:
            ast.Expression: Validated AST tree ready for evaluation.

        Raises:
            ConditionEvaluationError: If the expression is empty, too long,
                syntactically invalid, or contains disallowed constructs.
        """
        if not isinstance(expression, str) or not expression.strip():
            raise ConditionEvaluationError("Condition expression must be a non-empty string")
        if len(expression) > cls.MAX_EXPRESSION_LENGTH:
            raise ConditionEvaluationError(
                f"Condition expression exceeds maximum length of {cls.MAX_EXPRESSION_LENGTH}"
            )
        try:
            tree = ast.parse(expression.strip(), mode="eval")
        except SyntaxError as exc:
            raise ConditionEvaluationError(f"Invalid condition syntax: {exc.msg}") from exc
        cls._validate_node(tree.body)
        return tree

    @classmethod
    def _validate_node(cls, node: ast.AST) -> None:
        if isinstance(node, (ast.Constant, ast.Name)):
            return
        if isinstance(node, ast.Attribute):
            cls._validate_attribute(node)
            return
        if isinstance(node, ast.Subscript):
            cls._validate_node(node.value)
            cls._validate_node(node.slice)
            return
        if isinstance(node, (ast.BoolOp, ast.UnaryOp, ast.BinOp)):
            cls._validate_operator_node(node)
            return
        if isinstance(node, ast.Compare):
            cls._validate_compare(node)
            return
        if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            cls._validate_container(node)
            return
        if isinstance(node, ast.Call):
            cls._validate_call(node)
            return
        raise ConditionEvaluationError(
            f"Unsupported or unsafe AST node in condition: {type(node).__name__}"
        )

    @classmethod
    def _validate_attribute(cls, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            raise ConditionEvaluationError(
                f"Access to private/dunder attribute '{node.attr}' is forbidden"
            )
        cls._validate_node(node.value)

    @classmethod
    def _validate_operator_node(cls, node: ast.BoolOp | ast.UnaryOp | ast.BinOp) -> None:
        if isinstance(node, ast.BoolOp):
            for value in node.values:
                cls._validate_node(value)
            return
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            cls._validate_node(node.operand)
            return
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            cls._validate_node(node.left)
            cls._validate_node(node.right)
            return
        raise ConditionEvaluationError(f"Unsupported operator in condition: {type(node).__name__}")

    @classmethod
    def _validate_container(cls, node: ast.List | ast.Tuple | ast.Set | ast.Dict) -> None:
        if isinstance(node, ast.Dict):
            cls._validate_dict(node)
            return
        for elt in node.elts:
            cls._validate_node(elt)

    @classmethod
    def _validate_compare(cls, node: ast.Compare) -> None:
        cls._validate_node(node.left)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            if type(op) not in _COMPARE_OPS:
                raise ConditionEvaluationError(
                    f"Unsupported comparison operator: {type(op).__name__}"
                )
            cls._validate_node(comparator)

    @classmethod
    def _validate_dict(cls, node: ast.Dict) -> None:
        for key, value in zip(node.keys, node.values, strict=True):
            if key is None:
                raise ConditionEvaluationError("Dictionary unpacking is not allowed in conditions")
            cls._validate_node(key)
            cls._validate_node(value)

    @classmethod
    def _validate_call(cls, node: ast.Call) -> None:
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCTIONS:
            raise ConditionEvaluationError("Only whitelisted pure functions may be called")
        if node.keywords:
            raise ConditionEvaluationError("Keyword arguments are not supported in conditions")
        for arg in node.args:
            cls._validate_node(arg)

    @classmethod
    def build_namespace(cls, context: Any) -> dict[str, Any]:
        """Build the read-only evaluation namespace from a workflow ``context``.

        Args:
            context: Workflow context object or mapping.

        Returns:
            dict[str, Any]: Variable bindings available to expressions.
        """
        last_result = getattr(context, "last_result", None)
        variables = getattr(context, "variables", {})
        input_data = getattr(context, "input_data", getattr(context, "inputs", {}))
        stage_results = getattr(context, "stage_results", {})
        return {
            "context": context,
            "result": last_result,
            "last_result": last_result,
            "variables": variables,
            "inputs": input_data,
            "input_data": input_data,
            "stage_results": stage_results,
        }

    @classmethod
    def evaluate(
        cls,
        expression: str,
        context: Any,
        *,
        raise_on_error: bool = False,
    ) -> bool:
        """Safely evaluate ``expression`` against ``context`` and return a boolean.

        Args:
            expression: Condition string (for example ``"result.score > 0.5"``).
            context: Current workflow context.
            raise_on_error: When ``True``, propagate :class:`ConditionEvaluationError`
                instead of logging a warning and returning ``False``.

        Returns:
            bool: Boolean evaluation result, or ``False`` on evaluation error when
            ``raise_on_error`` is ``False``.
        """
        try:
            tree = cls.validate_expression(expression)
            namespace = cls.build_namespace(context)
            return bool(cls._eval_node(tree.body, namespace))
        except Exception as exc:
            if raise_on_error:
                if isinstance(exc, ConditionEvaluationError):
                    raise
                raise ConditionEvaluationError(
                    f"Failed evaluating condition {expression!r}: {exc}"
                ) from exc
            logger.warning("workflow.condition.eval_failed expr=%r error=%s", expression, exc)
            return False

    @classmethod
    def _eval_node(cls, node: ast.AST, env: dict[str, Any]) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return cls._eval_name(node, env)
        if isinstance(node, ast.Attribute):
            return cls._eval_attribute(node, env)
        if isinstance(node, ast.Subscript):
            return cls._eval_node(node.value, env)[cls._eval_node(node.slice, env)]
        if isinstance(node, (ast.BoolOp, ast.UnaryOp, ast.BinOp, ast.Compare)):
            return cls._eval_expr_op(node, env)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            return cls._eval_container(node, env)
        if isinstance(node, ast.Call):
            return cls._eval_call(node, env)
        raise ConditionEvaluationError(f"Unsupported AST node: {type(node).__name__}")

    @classmethod
    def _eval_name(cls, node: ast.Name, env: dict[str, Any]) -> Any:
        if node.id not in env:
            raise ConditionEvaluationError(f"Unknown variable '{node.id}' in condition")
        return env[node.id]

    @classmethod
    def _eval_expr_op(
        cls,
        node: ast.BoolOp | ast.UnaryOp | ast.BinOp | ast.Compare,
        env: dict[str, Any],
    ) -> Any:
        if isinstance(node, ast.BoolOp):
            return cls._eval_bool_op(node, env)
        if isinstance(node, ast.UnaryOp):
            return _UNARY_OPS[type(node.op)](cls._eval_node(node.operand, env))
        if isinstance(node, ast.BinOp):
            return _BIN_OPS[type(node.op)](
                cls._eval_node(node.left, env),
                cls._eval_node(node.right, env),
            )
        return cls._eval_compare(node, env)

    @classmethod
    def _eval_container(
        cls,
        node: ast.List | ast.Tuple | ast.Set | ast.Dict,
        env: dict[str, Any],
    ) -> Any:
        if isinstance(node, ast.Dict):
            return {
                cls._eval_node(k, env): cls._eval_node(v, env)
                for k, v in zip(node.keys, node.values, strict=True)
                if k is not None
            }
        return cls._eval_collection(node, env)

    @classmethod
    def _eval_attribute(cls, node: ast.Attribute, env: dict[str, Any]) -> Any:
        if node.attr.startswith("_"):
            raise ConditionEvaluationError(f"Access to '{node.attr}' is forbidden")
        target = cls._eval_node(node.value, env)
        if isinstance(target, Mapping):
            if node.attr in target:
                return target[node.attr]
            raise ConditionEvaluationError(f"Key '{node.attr}' not found in mapping")
        if hasattr(target, node.attr):
            return getattr(target, node.attr)
        raise ConditionEvaluationError(
            f"Attribute '{node.attr}' not found on {type(target).__name__}"
        )

    @classmethod
    def _eval_bool_op(cls, node: ast.BoolOp, env: dict[str, Any]) -> Any:
        if isinstance(node.op, ast.And):
            val: Any = True
            for item in node.values:
                val = cls._eval_node(item, env)
                if not val:
                    return val
            return val
        val = False
        for item in node.values:
            val = cls._eval_node(item, env)
            if val:
                return val
        return val

    @classmethod
    def _eval_compare(cls, node: ast.Compare, env: dict[str, Any]) -> bool:
        left = cls._eval_node(node.left, env)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            right = cls._eval_node(comparator, env)
            if not _COMPARE_OPS[type(op)](left, right):
                return False
            left = right
        return True

    @classmethod
    def _eval_collection(
        cls,
        node: ast.List | ast.Tuple | ast.Set,
        env: dict[str, Any],
    ) -> list[Any] | tuple[Any, ...] | set[Any]:
        items = [cls._eval_node(elt, env) for elt in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(items)
        if isinstance(node, ast.Set):
            return set(items)
        return items

    @classmethod
    def _eval_call(cls, node: ast.Call, env: dict[str, Any]) -> Any:
        assert isinstance(node.func, ast.Name)
        fn = _SAFE_FUNCTIONS[node.func.id]
        args = [cls._eval_node(arg, env) for arg in node.args]
        return fn(*args)


@dataclass(frozen=True, slots=True)
class DecisionRule:
    """A single ordered routing rule inside a :class:`DecisionGate`."""

    condition: str | PredicateFn
    target_stage: str
    label: str = ""

    def describe(self) -> str:
        """Return a human-readable description of this routing rule.

        Returns:
            str: Label or condition expression identifying the rule.
        """
        if self.label:
            return self.label
        if isinstance(self.condition, str):
            return self.condition
        return getattr(self.condition, "__name__", "<callable>")

    def matches(self, context: Any) -> bool:
        """Evaluate this rule safely against ``context``.

        Args:
            context: Workflow execution context.

        Returns:
            bool: ``True`` if this branch should be taken.
        """
        if isinstance(self.condition, str):
            return SafeConditionEvaluator.evaluate(self.condition, context)
        try:
            return bool(self.condition(context))
        except Exception as exc:
            logger.warning(
                "workflow.decision_gate.rule_failed rule=%r error=%s",
                self.describe(),
                exc,
            )
            return False


@dataclass(frozen=True, slots=True)
class DecisionOutcome:
    """Deterministic routing outcome emitted by :meth:`DecisionGate.evaluate`."""

    gate_name: str
    selected_stage: str | None
    matched_rule: str | None
    used_default: bool = False
    evaluated_rules: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize this decision outcome for execution traces.

        Returns:
            dict[str, Any]: JSON-serializable routing audit payload.
        """
        return {
            "gate_name": self.gate_name,
            "selected_stage": self.selected_stage,
            "matched_rule": self.matched_rule,
            "used_default": self.used_default,
            "evaluated_rules": list(self.evaluated_rules),
        }


@dataclass
class DecisionGate:
    """Deterministic N-way branching gate routing workflows by intermediate results.

    Rules are evaluated in registration order; the first matching rule wins.
    When no rule matches, ``default_stage`` is selected if configured.
    """

    name: str
    rules: list[DecisionRule] = field(default_factory=list)
    default_stage: str | None = None

    @classmethod
    def from_branches(
        cls,
        name: str,
        branches: Mapping[str, str],
        *,
        default_stage: str | None = None,
    ) -> DecisionGate:
        """Construct a :class:`DecisionGate` from a ``{condition: target_stage}`` mapping.

        Args:
            name: Unique decision gate identifier.
            branches: Ordered mapping of expression strings (or ``"default"``)
                to target stage names.
            default_stage: Explicit fallback stage overriding ``"default"``.

        Returns:
            DecisionGate: Validated decision gate ready for evaluation.

        Raises:
            ConditionEvaluationError: If any non-default branch expression has
                invalid or unsafe syntax.
        """
        rules: list[DecisionRule] = []
        resolved_default = default_stage
        for condition_key, target in branches.items():
            if condition_key.strip().lower() == "default":
                if resolved_default is None:
                    resolved_default = target
                continue
            SafeConditionEvaluator.validate_expression(condition_key)
            rules.append(DecisionRule(condition=condition_key, target_stage=target))
        return cls(name=name, rules=rules, default_stage=resolved_default)

    def add_rule(
        self,
        condition: str | PredicateFn,
        target_stage: str,
        *,
        label: str = "",
    ) -> DecisionGate:
        """Append a routing rule to this gate.

        Args:
            condition: Safe expression string or callable predicate.
            target_stage: Target stage name when condition matches.
            label: Optional human-readable label for traces.

        Returns:
            DecisionGate: ``self`` for fluent chaining.
        """
        if isinstance(condition, str):
            SafeConditionEvaluator.validate_expression(condition)
        self.rules.append(DecisionRule(condition=condition, target_stage=target_stage, label=label))
        return self

    def target_stages(self) -> list[str]:
        """Return all unique target stage names referenced by this gate.

        Returns:
            list[str]: Ordered deduplicated target stage identifiers.
        """
        targets: list[str] = []
        for rule in self.rules:
            if rule.target_stage not in targets:
                targets.append(rule.target_stage)
        if self.default_stage is not None and self.default_stage not in targets:
            targets.append(self.default_stage)
        return targets

    def evaluate(self, context: Any) -> DecisionOutcome:
        """Evaluate rules deterministically and return the selected route.

        Args:
            context: Workflow execution context.

        Returns:
            DecisionOutcome: Structured routing decision with matched rule details.
        """
        evaluated: list[str] = []
        for rule in self.rules:
            label = rule.describe()
            evaluated.append(label)
            if rule.matches(context):
                return DecisionOutcome(
                    gate_name=self.name,
                    selected_stage=rule.target_stage,
                    matched_rule=label,
                    used_default=False,
                    evaluated_rules=tuple(evaluated),
                )
        return DecisionOutcome(
            gate_name=self.name,
            selected_stage=self.default_stage,
            matched_rule="default" if self.default_stage is not None else None,
            used_default=self.default_stage is not None,
            evaluated_rules=tuple(evaluated),
        )


__all__ = [
    "ConditionEvaluationError",
    "DecisionGate",
    "DecisionOutcome",
    "DecisionRule",
    "PredicateFn",
    "SafeConditionEvaluator",
]
