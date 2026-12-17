"""Reusable parameterized workflow templates, composition, and registry (W5-02)."""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from product_value_system.orchestrator.dynamic_stage_manager import DynamicStageManager
from product_value_system.orchestrator.parallel_executor import ParallelExecutionConfig
from product_value_system.orchestrator.retry_policy import BackoffStrategy, RetryPolicy
from product_value_system.orchestrator.stage import Stage
from product_value_system.orchestrator.workflow_result import WorkflowContext

logger = logging.getLogger(__name__)


class TemplateValidationError(ValueError):
    """Raised when template parameters or resulting stages fail schema validation."""


class TemplateCompositionError(ValueError):
    """Raised when composing templates encounters duplicate stage names or empty inputs."""


@dataclass(frozen=True, slots=True)
class TemplateParameter:
    """Declarative parameter definition attached to a :class:`WorkflowTemplate`."""

    name: str
    type: type[Any]
    default: Any
    description: str
    required: bool = False


def _default_stage_executor(
    stage_name: str, phase: str
) -> Callable[[WorkflowContext], dict[str, str]]:
    def _run(context: WorkflowContext) -> dict[str, str]:
        context.set_metadata(f"completed:{stage_name}", True)
        return {"stage": stage_name, "phase": phase, "status": "ok"}

    return _run


def _make_stage(
    name: str,
    phase: str,
    *,
    depends_on: Sequence[str] = (),
    tags: Sequence[str] = (),
    executors: Mapping[str, Callable[..., Any]] | None = None,
    parallel_config: ParallelExecutionConfig | None = None,
    retry_policy: RetryPolicy | None = None,
    priority: str = "normal",
    estimated_duration: float = 0.01,
    description: str = "",
) -> Stage:
    fn = (
        executors[name] if executors and name in executors else _default_stage_executor(name, phase)
    )
    return Stage(
        name=name,
        executor=fn,
        depends_on=list(depends_on),
        tags=set(tags) | {phase},
        parallel_config=parallel_config,
        retry_policy=retry_policy,
        priority=priority,
        estimated_duration=estimated_duration,
        description=description or f"{phase} stage: {name}",
    )


def _matches_type(value: Any, expected: type[Any]) -> bool:
    if expected is bool:
        return isinstance(value, bool)
    if expected is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, expected)


class WorkflowTemplate(ABC):
    """Abstract base class for declarative, validated, composable workflow templates."""

    @abstractmethod
    def name(self) -> str:
        """Return the canonical template registry identifier."""

    @abstractmethod
    def parameters(self) -> list[TemplateParameter]:
        """Return the schema describing accepted customization parameters."""

    @abstractmethod
    def build_workflow(self, **params: Any) -> list[Stage]:
        """Construct and return the validated list of :class:`Stage` instances."""

    def required_stages(self) -> set[str]:
        """Return stage names that every built workflow from this template must contain."""
        return set()

    def parameter_schema_summary(self) -> str:
        """Format human-readable parameter schema details for validation error messages."""
        parts = [
            f"{p.name}: {p.type.__name__} (default={p.default!r}) - {p.description}"
            for p in self.parameters()
        ]
        return "; ".join(parts)

    def resolve_parameters(self, **params: Any) -> dict[str, Any]:
        """Merge caller overrides onto defaults while validating names and runtime types."""
        specs = {p.name: p for p in self.parameters()}
        unknown = sorted(k for k in params if k not in specs and k != "executors")
        if unknown:
            raise TemplateValidationError(
                f"Template '{self.name()}' received unknown parameter(s): {', '.join(unknown)}. "
                f"Expected schema: {self.parameter_schema_summary()}"
            )
        resolved: dict[str, Any] = {}
        for spec in self.parameters():
            if spec.name in params:
                val = params[spec.name]
                if not _matches_type(val, spec.type):
                    raise TemplateValidationError(
                        f"Template '{self.name()}' parameter '{spec.name}' expected "
                        f"{spec.type.__name__}, got {type(val).__name__}. "
                        f"Expected schema: {self.parameter_schema_summary()}"
                    )
                resolved[spec.name] = val
            elif spec.required:
                raise TemplateValidationError(
                    f"Template '{self.name()}' missing required parameter '{spec.name}'. "
                    f"Expected schema: {self.parameter_schema_summary()}"
                )
            else:
                resolved[spec.name] = spec.default
        if "executors" in params:
            raw_exec = params["executors"]
            if raw_exec is not None and not isinstance(raw_exec, Mapping):
                raise TemplateValidationError(
                    f"Template '{self.name()}' parameter 'executors' must be a mapping"
                )
            resolved["executors"] = raw_exec
        else:
            resolved["executors"] = None
        return resolved

    def validate_workflow_stages(self, stages: Sequence[Stage]) -> list[Stage]:
        """Verify built workflow stages are non-empty, acyclic, and satisfy ``required_stages``."""
        stage_list = list(stages)
        if not stage_list:
            raise TemplateValidationError(f"Template '{self.name()}' produced an empty workflow")
        names = {s.name for s in stage_list}
        missing = sorted(self.required_stages() - names)
        if missing:
            raise TemplateValidationError(
                f"Template '{self.name()}' missing required stage(s): {', '.join(missing)}"
            )
        report = DynamicStageManager(stage_list).validate_workflow()
        if not report.is_valid:
            raise TemplateValidationError(
                f"Template '{self.name()}' produced invalid workflow graph: {report.error_message}"
            )
        return stage_list


class PrototypeWorkflow(WorkflowTemplate):
    """Fast discovery template skipping unit tests and security review by default."""

    def name(self) -> str:
        """Execute name for ``PrototypeWorkflow``.

        Returns:
            str: Computed result of ``name``.
        """
        return "prototype"

    def required_stages(self) -> set[str]:
        """Execute required stages for ``PrototypeWorkflow``.

        Returns:
            set[str]: Computed result of ``required_stages``.
        """
        return {"requirements_gathering", "prototyping"}

    def parameters(self) -> list[TemplateParameter]:
        """Execute parameters for ``PrototypeWorkflow``.

        Returns:
            list[TemplateParameter]: Computed result of ``parameters``.
        """
        return [
            TemplateParameter("skip_tests", bool, True, "Omit unit_tests for rapid iteration"),
            TemplateParameter(
                "skip_security_review",
                bool,
                True,
                "Omit security_review for non-production mockups",
            ),
            TemplateParameter(
                "parallel_research",
                bool,
                True,
                "Run market_research and competitor_analysis concurrently",
            ),
        ]

    def build_workflow(self, **params: Any) -> list[Stage]:
        """Build a new workflow for ``PrototypeWorkflow``.

        Args:
            params: Input value for params.

        Returns:
            list[Stage]: Computed result of ``build_workflow``.
        """
        cfg = self.resolve_parameters(**params)
        executors: Mapping[str, Callable[..., Any]] | None = cfg["executors"]
        par_cfg = ParallelExecutionConfig(max_concurrency=2) if cfg["parallel_research"] else None
        comp_deps = ["requirements_gathering"] if cfg["parallel_research"] else ["market_research"]
        proto_deps = (
            ["market_research", "competitor_analysis"]
            if cfg["parallel_research"]
            else ["competitor_analysis"]
        )
        stages = [
            _make_stage("requirements_gathering", "prototype", tags=("core",), executors=executors),
            _make_stage(
                "market_research",
                "prototype",
                depends_on=["requirements_gathering"],
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "competitor_analysis",
                "prototype",
                depends_on=comp_deps,
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "prototyping",
                "prototype",
                depends_on=proto_deps,
                tags=("core", "build"),
                executors=executors,
            ),
        ]
        prev = ["prototyping"]
        if not cfg["skip_tests"]:
            stages.append(
                _make_stage(
                    "unit_tests",
                    "prototype",
                    depends_on=prev,
                    tags=("quality",),
                    executors=executors,
                )
            )
            prev = ["unit_tests"]
        if not cfg["skip_security_review"]:
            stages.append(
                _make_stage(
                    "security_review",
                    "prototype",
                    depends_on=prev,
                    tags=("security",),
                    executors=executors,
                )
            )
            prev = ["security_review"]
        stages.append(
            _make_stage(
                "demo_feedback",
                "prototype",
                depends_on=prev,
                tags=("release",),
                executors=executors,
            )
        )
        return self.validate_workflow_stages(stages)


class MVPWorkflow(WorkflowTemplate):
    """Balanced template pairing parallel discovery research with core quality gates."""

    def name(self) -> str:
        """Execute name for ``MVPWorkflow``.

        Returns:
            str: Computed result of ``name``.
        """
        return "mvp"

    def required_stages(self) -> set[str]:
        """Execute required stages for ``MVPWorkflow``.

        Returns:
            set[str]: Computed result of ``required_stages``.
        """
        return {"requirements_gathering", "architecture_design", "implementation", "mvp_release"}

    def parameters(self) -> list[TemplateParameter]:
        """Execute parameters for ``MVPWorkflow``.

        Returns:
            list[TemplateParameter]: Computed result of ``parameters``.
        """
        return [
            TemplateParameter("skip_tests", bool, False, "Skip unit_tests stage when disabled"),
            TemplateParameter(
                "skip_security_review",
                bool,
                False,
                "Skip security_review stage when explicitly waived",
            ),
            TemplateParameter(
                "parallel_research",
                bool,
                True,
                "Run discovery research streams in parallel",
            ),
            TemplateParameter(
                "include_analytics",
                bool,
                True,
                "Include product telemetry instrumentation stage",
            ),
        ]

    def build_workflow(self, **params: Any) -> list[Stage]:
        """Build a new workflow for ``MVPWorkflow``.

        Args:
            params: Input value for params.

        Returns:
            list[Stage]: Computed result of ``build_workflow``.
        """
        cfg = self.resolve_parameters(**params)
        executors: Mapping[str, Callable[..., Any]] | None = cfg["executors"]
        parallel = bool(cfg["parallel_research"])
        par_cfg = ParallelExecutionConfig(max_concurrency=3) if parallel else None
        stages = [
            _make_stage("requirements_gathering", "mvp", tags=("core",), executors=executors),
            _make_stage(
                "market_research",
                "mvp",
                depends_on=["requirements_gathering"],
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "competitor_analysis",
                "mvp",
                depends_on=["requirements_gathering"] if parallel else ["market_research"],
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "user_research",
                "mvp",
                depends_on=["requirements_gathering"] if parallel else ["competitor_analysis"],
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "architecture_design",
                "mvp",
                depends_on=(
                    ["market_research", "competitor_analysis", "user_research"]
                    if parallel
                    else ["user_research"]
                ),
                tags=("core", "design"),
                executors=executors,
            ),
            _make_stage(
                "implementation",
                "mvp",
                depends_on=["architecture_design"],
                tags=("core", "build"),
                executors=executors,
            ),
        ]
        gate_deps: list[str] = []
        if not cfg["skip_tests"]:
            stages.append(
                _make_stage(
                    "unit_tests",
                    "mvp",
                    depends_on=["implementation"],
                    tags=("quality",),
                    executors=executors,
                )
            )
            gate_deps.append("unit_tests")
        if not cfg["skip_security_review"]:
            stages.append(
                _make_stage(
                    "security_review",
                    "mvp",
                    depends_on=["implementation"],
                    tags=("security",),
                    executors=executors,
                )
            )
            gate_deps.append("security_review")
        if cfg["include_analytics"]:
            stages.append(
                _make_stage(
                    "analytics_instrumentation",
                    "mvp",
                    depends_on=["implementation"],
                    tags=("observability",),
                    priority="low",
                    executors=executors,
                )
            )
            gate_deps.append("analytics_instrumentation")
        stages.append(
            _make_stage(
                "mvp_release",
                "mvp",
                depends_on=gate_deps or ["implementation"],
                tags=("core", "release"),
                executors=executors,
            )
        )
        return self.validate_workflow_stages(stages)


class ProductionWorkflow(WorkflowTemplate):
    """Full-rigor template covering parallel discovery, testing, security, and compliance."""

    def name(self) -> str:
        """Execute name for ``ProductionWorkflow``.

        Returns:
            str: Computed result of ``name``.
        """
        return "production"

    def required_stages(self) -> set[str]:
        """Execute required stages for ``ProductionWorkflow``.

        Returns:
            set[str]: Computed result of ``required_stages``.
        """
        return {
            "requirements_gathering",
            "architecture_design",
            "implementation",
            "production_release",
        }

    def parameters(self) -> list[TemplateParameter]:
        """Execute parameters for ``ProductionWorkflow``.

        Returns:
            list[TemplateParameter]: Computed result of ``parameters``.
        """
        return [
            TemplateParameter("skip_tests", bool, False, "Skip unit and integration tests"),
            TemplateParameter("skip_security_review", bool, False, "Skip security review stage"),
            TemplateParameter(
                "parallel_research",
                bool,
                True,
                "Execute market, competitor, and user research concurrently",
            ),
            TemplateParameter(
                "full_validation",
                bool,
                True,
                "Include compliance_check and performance_validation stages",
            ),
            TemplateParameter(
                "enable_canary",
                bool,
                True,
                "Include progressive canary_rollout before production_release",
            ),
        ]

    def build_workflow(self, **params: Any) -> list[Stage]:
        """Build a new workflow for ``ProductionWorkflow``.

        Args:
            params: Input value for params.

        Returns:
            list[Stage]: Computed result of ``build_workflow``.
        """
        cfg = self.resolve_parameters(**params)
        executors: Mapping[str, Callable[..., Any]] | None = cfg["executors"]
        parallel = bool(cfg["parallel_research"])
        par_cfg = ParallelExecutionConfig(max_concurrency=3) if parallel else None
        resilient_retry = RetryPolicy(
            max_attempts=3,
            backoff_strategy=BackoffStrategy.EXPONENTIAL_JITTER,
            base_delay_seconds=0.05,
            max_delay_seconds=1.0,
        )
        stages = [
            _make_stage(
                "requirements_gathering", "production", tags=("core",), executors=executors
            ),
            _make_stage(
                "market_research",
                "production",
                depends_on=["requirements_gathering"],
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "competitor_analysis",
                "production",
                depends_on=["requirements_gathering"] if parallel else ["market_research"],
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "user_research",
                "production",
                depends_on=["requirements_gathering"] if parallel else ["competitor_analysis"],
                tags=("research",),
                parallel_config=par_cfg,
                executors=executors,
            ),
            _make_stage(
                "architecture_design",
                "production",
                depends_on=(
                    ["market_research", "competitor_analysis", "user_research"]
                    if parallel
                    else ["user_research"]
                ),
                tags=("core", "design"),
                executors=executors,
            ),
            _make_stage(
                "implementation",
                "production",
                depends_on=["architecture_design"],
                tags=("core", "build"),
                executors=executors,
            ),
        ]
        gates: list[str] = []
        if not cfg["skip_tests"]:
            stages.append(
                _make_stage(
                    "unit_tests",
                    "production",
                    depends_on=["implementation"],
                    tags=("quality",),
                    retry_policy=resilient_retry,
                    executors=executors,
                )
            )
            stages.append(
                _make_stage(
                    "integration_tests",
                    "production",
                    depends_on=["unit_tests"],
                    tags=("quality",),
                    retry_policy=resilient_retry,
                    executors=executors,
                )
            )
            gates.append("integration_tests")
        if not cfg["skip_security_review"]:
            stages.append(
                _make_stage(
                    "security_review",
                    "production",
                    depends_on=["implementation"],
                    tags=("security",),
                    executors=executors,
                )
            )
            gates.append("security_review")
        if cfg["full_validation"]:
            stages.append(
                _make_stage(
                    "compliance_check",
                    "production",
                    depends_on=["implementation"],
                    tags=("compliance",),
                    executors=executors,
                )
            )
            stages.append(
                _make_stage(
                    "performance_validation",
                    "production",
                    depends_on=["implementation"],
                    tags=("performance",),
                    executors=executors,
                )
            )
            gates.extend(["compliance_check", "performance_validation"])
        release_deps = gates or ["implementation"]
        if cfg["enable_canary"]:
            stages.append(
                _make_stage(
                    "canary_rollout",
                    "production",
                    depends_on=release_deps,
                    tags=("release", "canary"),
                    executors=executors,
                )
            )
            release_deps = ["canary_rollout"]
        stages.append(
            _make_stage(
                "production_release",
                "production",
                depends_on=release_deps,
                tags=("core", "release"),
                executors=executors,
            )
        )
        return self.validate_workflow_stages(stages)


def compose_templates(
    entries: Sequence[WorkflowTemplate | tuple[WorkflowTemplate, Mapping[str, Any]]],
    *,
    chain_sequentially: bool = True,
) -> list[Stage]:
    """Compose multiple workflow templates into a single conflict-free stage list (FR-6.4)."""
    if not entries:
        raise TemplateCompositionError("compose_templates requires at least one template")
    combined: list[Stage] = []
    seen_names: set[str] = set()
    previous_leaves: list[str] = []

    for entry in entries:
        if isinstance(entry, tuple):
            template, params = entry
            built = template.build_workflow(**dict(params))
        else:
            template = entry
            built = template.build_workflow()
        built_names = {s.name for s in built}
        duplicates = sorted(seen_names & built_names)
        if duplicates:
            raise TemplateCompositionError(
                f"Template composition conflict while adding '{template.name()}': "
                f"duplicate stage name(s): {', '.join(duplicates)}"
            )
        if chain_sequentially and previous_leaves:
            for stage in built:
                if not stage.depends_on:
                    stage.depends_on = list(previous_leaves)
        referenced = {dep for s in built for dep in s.depends_on if dep in built_names}
        previous_leaves = [s.name for s in built if s.name not in referenced]
        seen_names.update(built_names)
        combined.extend(built)

    return combined


class TemplateRegistry:
    """Thread-safe discovery registry mapping canonical names to workflow templates."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._templates: dict[str, WorkflowTemplate] = {}

    def register(self, template: WorkflowTemplate, *, overwrite: bool = True) -> None:
        """Register ``template`` under its normalized ``name()``."""
        key = template.name().strip().lower()
        if not key:
            raise TemplateValidationError("Template name must be a non-empty string")
        with self._lock:
            if not overwrite and key in self._templates:
                raise TemplateValidationError(f"Template '{key}' is already registered")
            self._templates[key] = template
            logger.debug("workflow.template.registered name=%s", key)

    def unregister(self, name: str) -> bool:
        """Remove a template by name; return ``True`` if it existed."""
        with self._lock:
            return self._templates.pop(name.strip().lower(), None) is not None

    def has_template(self, name: str) -> bool:
        """Return ``True`` when a template named ``name`` is registered."""
        with self._lock:
            return name.strip().lower() in self._templates

    def get_template(self, name: str) -> WorkflowTemplate:
        """Return the registered template for ``name`` or raise ``KeyError`` with catalog."""
        key = name.strip().lower()
        with self._lock:
            tpl = self._templates.get(key)
            if tpl is None:
                available = ", ".join(sorted(self._templates.keys())) or "<none>"
                raise KeyError(f"Workflow template '{name}' not found. Available: {available}")
            return tpl

    def list_templates(self) -> list[str]:
        """Return sorted names of all registered templates."""
        with self._lock:
            return sorted(self._templates.keys())


def default_template_registry() -> TemplateRegistry:
    """Create a :class:`TemplateRegistry` populated with Prototype, MVP, and Production."""
    registry = TemplateRegistry()
    registry.register(PrototypeWorkflow())
    registry.register(MVPWorkflow())
    registry.register(ProductionWorkflow())
    return registry


__all__ = [
    "MVPWorkflow",
    "ProductionWorkflow",
    "PrototypeWorkflow",
    "TemplateCompositionError",
    "TemplateParameter",
    "TemplateRegistry",
    "TemplateValidationError",
    "WorkflowTemplate",
    "compose_templates",
    "default_template_registry",
]
