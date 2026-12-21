"""
CLI command implementations.
"""

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from product_value_system.adapters.mock_adapter import MockModelAdapter
from product_value_system.agents.architecture_review_agent import ArchitectureReviewAgent
from product_value_system.agents.discovery_agent import DiscoveryAgent
from product_value_system.agents.security_review_agent import SecurityReviewAgent
from product_value_system.agents.specification_agent import SpecificationAgent
from product_value_system.cli.output import (
    print_error,
    print_status,
    print_success,
    print_table,
)
from product_value_system.contracts.validation import SchemaValidator
from product_value_system.evaluation.deterministic_judges import SchemaValidationJudge
from product_value_system.evaluation.pipeline import EvaluationPipeline
from product_value_system.harness.budget import (
    Budget,
    BudgetExhausted,
    EmergencyStopTriggered,
)
from product_value_system.harness.harness import Harness
from product_value_system.orchestrator.checkpoints import CheckpointManager
from product_value_system.orchestrator.controller import ValueStreamOrchestrator
from product_value_system.persistence.database import Database
from product_value_system.persistence.models import RunRecord, StageRecord
from product_value_system.persistence.repository import ValueStreamRepository
from product_value_system.policy.engine import PolicyEngine


def _repo_root() -> Path:
    """Resolve repository root directory."""
    return Path(__file__).parent.parent.parent.parent


def load_config(args: argparse.Namespace) -> dict[str, Any]:
    """Load configuration from file and environment."""
    config: dict[str, Any] = {}

    config_path = getattr(args, "config", None) or (Path.home() / ".pvs" / "config.yaml")
    if Path(config_path).exists():
        with open(config_path, encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}

    if "PVS_DB_PATH" in os.environ:
        config["db_path"] = os.environ["PVS_DB_PATH"]
    if "PVS_ARTIFACT_ROOT" in os.environ:
        config["artifact_root"] = os.environ["PVS_ARTIFACT_ROOT"]

    root = _repo_root()
    config.setdefault("db_path", "pvs.db")
    config.setdefault("artifact_root", "artifacts")
    config.setdefault("migrations_dir", str(root / "migrations"))
    config.setdefault("schemas_dir", str(root / "schemas"))
    config.setdefault("policies_dir", str(root / "policies"))

    return config


def init_command(args: argparse.Namespace) -> int:
    """Initialize new project or Zero-FDE Software Factory (``pvs init --factory``)."""
    if getattr(args, "factory", False):
        from product_value_system.fabric.initializer import FactoryInitializer

        target = Path(getattr(args, "path", Path(".")))
        result = FactoryInitializer().run(
            target,
            dry_run=bool(getattr(args, "dry_run", False)),
            force=bool(getattr(args, "force", False)),
        )
        if getattr(args, "as_json", False):
            print(json.dumps(result.to_dict(), indent=2))
            return 0
        print_success(
            f"Zero-FDE Factory {'preview' if result.dry_run else 'initialized'} for "
            f"{result.profile.repo_name} (stacks: {', '.join(result.profile.stacks)})"
        )
        for rel in result.files_written or result.files_planned:
            print(f"  + {rel}")
        for rel in result.files_skipped:
            print(f"  = {rel} (kept existing)")
        return 0

    output_path = Path(args.output)

    if output_path.exists():
        print_error(f"File already exists: {output_path}")
        return 1

    template: dict[str, Any] = {
        "id": "problem-payment-fees-001",
        "version": 1,
        "created": "2026-11-18T10:00:00Z",
        "statement": (
            "Small merchants struggle with high payment processing fees and "
            "complex manual settlement reconciliation."
        ),
        "context": {
            "user_segment": "Small merchants (1-10 employees)",
            "business_context": "Strategic initiative to increase SMB market share by 15%",
        },
        "constraints": {
            "no_pii": True,
            "synthetic_only": True,
            "max_cost_usd": 50.0,
            "deadline": "2026-12-31",
        },
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(template, f, sort_keys=False)

    print_success(f"Created problem template: {output_path}")
    print("\nNext steps:")
    print("1. Edit the problem statement")
    print(f"2. Run: pvs run {output_path}")

    return 0


def _build_demo_harness_factory(
    budget: Budget | None = None,
    trajectory_capture: Any | None = None,
) -> Any:
    """Build deterministic harness factory for local/synthetic value stream runs."""
    outcome_resp = json.dumps(
        {
            "hypothesis": (
                "Reducing payment fees from 3.2% to 2.5% and automating daily "
                "reconciliation will increase merchant retention by 15% within 6 months"
            ),
            "success_criteria": {
                "primary_metric": {
                    "name": "Merchant retention rate",
                    "unit": "percentage",
                    "measurement_method": "Monthly active merchant cohort retention",
                },
                "baseline": 85.0,
                "target": 97.75,
                "guardrails": [
                    {
                        "metric": "Transaction success rate",
                        "threshold": 99.5,
                        "direction": "above",
                    }
                ],
            },
            "evidence_requirements": [
                {
                    "type": "quantitative",
                    "description": "Synthetic merchant cohort fee sensitivity simulation",
                    "mandatory": True,
                }
            ],
        }
    )

    spec_resp = json.dumps(
        {
            "functional_requirements": [
                {
                    "id": "FR-001",
                    "description": "Calculate payment fee at 2.5% with itemized breakdown",
                    "priority": "must-have",
                    "acceptance_criteria": [
                        "Fee equals 2.5% of gross amount",
                        "Net settlement equals gross minus fee",
                    ],
                    "linked_to": ["primary_metric"],
                }
            ],
            "architecture_decisions": [
                {
                    "id": "AD-001",
                    "decision": "Use Decimal arithmetic for fee calculation",
                    "rationale": "Avoid floating-point rounding drift",
                }
            ],
            "quality_attributes": {
                "performance": {"latency_ms": 100, "throughput_rps": 500},
                "security": ["Authentication required", "Audit trail enabled"],
                "scalability": ["Support 100K merchants"],
                "reliability": ["99.9% uptime target"],
            },
            "testability_criteria": {
                "unit_tests": ["Test fee calculation with Decimal precision"],
                "integration_tests": ["Test end-to-end settlement reconciliation"],
                "acceptance_tests": ["Verify 2.5% fee applied accurately"],
            },
            "constraints": {
                "technical": ["Python 3.12+", "Docker containers"],
                "operational": ["Single-machine MVP deployment"],
                "business": ["Max $50 run budget"],
            },
        }
    )

    review_resp = json.dumps(
        {
            "findings": [],
            "overall_verdict": "approve",
            "summary": "Specification meets architectural and security requirements",
        }
    )

    def factory(stage_name: str) -> Harness:
        if stage_name == "outcome_hypothesis":
            return Harness(
                model_adapter=MockModelAdapter(responses=[outcome_resp]),
                budget=budget,
                trajectory_capture=trajectory_capture,
            )
        if stage_name == "specification":
            return Harness(
                model_adapter=MockModelAdapter(responses=[spec_resp]),
                budget=budget,
                trajectory_capture=trajectory_capture,
            )
        return Harness(
            model_adapter=MockModelAdapter(responses=[review_resp]),
            budget=budget,
            trajectory_capture=trajectory_capture,
        )

    return factory


_CLI_PROVIDER_DEFAULT_MODELS: dict[str, tuple[str, str]] = {
    "openai": ("OPENAI_MODEL", "gpt-4o-mini"),
    "anthropic": ("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022"),
    "gemini": ("GEMINI_MODEL", "gemini-2.5-flash"),
    "ollama": ("OLLAMA_MODEL", "llama3.2"),
}


def _resolve_cli_adapter(args: argparse.Namespace) -> Any | None:
    """Resolve a live ``ModelAdapter`` from CLI ``--provider``/``--model`` flags or env vars.

    Returns ``None`` when mock mode is requested or no live provider credentials are set.
    """
    from product_value_system.adapters.provider_resolution import (
        auto_detect_provider,
        resolve_provider_adapter,
    )

    if bool(getattr(args, "use_mock", False)):
        return None
    provider = str(getattr(args, "provider", "auto") or "auto").strip().lower()
    model = getattr(args, "model", None)
    if provider == "mock":
        return None
    if provider == "auto":
        detected = auto_detect_provider(prefer_openai_first=True, include_ollama=True)
        if detected is None:
            return None
        provider = detected
        if model is None and provider in _CLI_PROVIDER_DEFAULT_MODELS:
            env_var, default_model = _CLI_PROVIDER_DEFAULT_MODELS[provider]
            model = os.environ.get(env_var, default_model)

    _, adapter = resolve_provider_adapter(
        provider=provider,
        model=model,
        fallback_to_mock=False,
        prefer_openai_first=True,
        include_ollama=True,
    )
    return adapter


def run_command(args: argparse.Namespace) -> int:
    """Execute value stream run."""
    # Pre-flight emergency stop and CLI budget guard check
    budget = Budget(
        max_usd=getattr(args, "max_cost", None),
        daily_limit_usd=getattr(args, "daily_budget", None),
        monthly_limit_usd=getattr(args, "monthly_budget", None),
    )
    try:
        budget.check_before_spend(0.0)
    except (EmergencyStopTriggered, BudgetExhausted) as exc:
        print_error(f"Run blocked by budget guard: {exc}")
        return 1

    problem_path = Path(args.problem)

    if not problem_path.exists():
        print_error(f"Problem file not found: {problem_path}")
        return 1

    with open(problem_path, encoding="utf-8") as f:
        problem = yaml.safe_load(f)

    config = load_config(args)

    try:
        schema_validator = SchemaValidator(Path(config["schemas_dir"]))
        schema_validator.validate(problem, "problem.schema.json")
    except Exception as e:
        print_error(f"Problem validation failed: {e}")
        return 1

    db = Database(
        Path(config["db_path"]),
        Path(config["migrations_dir"]),
    )
    db.connect()
    db.migrate()
    repository = ValueStreamRepository(db)

    checkpoint_manager = CheckpointManager(
        Path(config["artifact_root"]) / "checkpoints"
    )
    policy_engine = PolicyEngine(Path(config["policies_dir"]))
    eval_pipeline = EvaluationPipeline(
        judges=[SchemaValidationJudge(schema_validator)],
        passing_threshold=0.7,
    )

    agents = {
        "discovery": DiscoveryAgent(
            schema_validator,
            enable_simulation=bool(getattr(args, "enable_simulation", False)),
            simulation_budget_usd=float(getattr(args, "simulation_budget", 10.0)),
        ),
        "specification": SpecificationAgent(schema_validator),
        "review_architecture": ArchitectureReviewAgent(schema_validator),
        "review_security": SecurityReviewAgent(schema_validator),
    }

    capture_trajectory = bool(getattr(args, "capture_trajectory", False))
    trajectory_capture: Any | None = None
    if capture_trajectory:
        from product_value_system.evaluation.trajectory_capture import TrajectoryCapture

        trajectory_capture = TrajectoryCapture(enabled=True)
        trajectory_capture.start_trajectory("value-stream-run", problem)

    run_live_adapter: Any | None = None
    try:
        run_live_adapter = _resolve_cli_adapter(args)
    except ValueError as exc:
        print_error(f"Provider configuration error: {exc}")
        return 1

    if run_live_adapter is not None:
        harness_factory: Any = lambda _stage: Harness(  # noqa: E731
            model_adapter=run_live_adapter,
            policy_engine=policy_engine,
            budget=budget,
            trajectory_capture=trajectory_capture,
        )
    else:
        harness_factory = _build_demo_harness_factory(
            budget=budget,
            trajectory_capture=trajectory_capture,
        )

    orchestrator = ValueStreamOrchestrator(
        agents=agents,
        evaluation_pipeline=eval_pipeline,
        policy_engine=policy_engine,
        checkpoint_manager=checkpoint_manager,
        artifact_root=Path(config["artifact_root"]),
        harness_factory=harness_factory,
    )

    print(f"Starting value stream run for: {problem['statement'][:60]}...")

    try:
        run_config: dict[str, Any] = {}
        if getattr(args, "multi_review", False):
            run_config["enable_multi_review"] = True
        run = asyncio.run(orchestrator.execute_run(problem, config=run_config))

        if trajectory_capture is not None:
            final_traj = trajectory_capture.finalize_trajectory(
                output_artifact={"run_id": run.id, "status": run.status.value},
                success=run.status.value == "completed",
            )
            if final_traj is not None:
                traj_out = getattr(args, "trajectory_output", None)
                target_path = (
                    Path(traj_out)
                    if traj_out is not None
                    else Path(run.artifact_dir or ".") / "trajectory.json"
                )
                final_traj.save(target_path)
                print_success(
                    f"Captured trajectory ({final_traj.total_steps} steps) -> {target_path}"
                )

        assert run.started_at is not None
        repository.save_run(
            RunRecord(
                id=run.id,
                problem_id=run.problem_id,
                status=run.status.value,
                started_at=run.started_at,
                completed_at=run.completed_at,
                total_cost_usd=run.total_cost_usd,
                outcome_achieved=run.outcome_achieved,
                artifact_dir=run.artifact_dir,
            )
        )
        for stage in run.stages.values():
            repository.save_stage(
                StageRecord(
                    id=str(uuid4()),
                    run_id=run.id,
                    stage_name=stage.stage_name,
                    agent_name=stage.agent_name,
                    status=stage.status.value,
                    started_at=stage.started_at,
                    completed_at=stage.completed_at,
                    artifact_path=stage.artifact_path,
                    cost_usd=stage.cost_usd,
                    error=stage.error,
                    metadata=stage.metadata,
                )
            )

        print_success(f"Run completed: {run.id}")
        print(f"Status: {run.status.value}")
        print(f"Cost: ${run.total_cost_usd:.2f}")
        print(f"Artifacts: {run.artifact_dir}")

        return 0

    except Exception as e:
        print_error(f"Run failed: {e}")
        return 1
    finally:
        db.close()


def status_command(args: argparse.Namespace) -> int:
    """Show run status."""
    run_id = str(args.run_id)
    config = load_config(args)

    db = Database(
        Path(config["db_path"]),
        Path(config["migrations_dir"]),
    )
    db.connect()
    db.migrate()

    try:
        repository = ValueStreamRepository(db)
        run = repository.get_run(run_id)

        if not run:
            print_error(f"Run not found: {run_id}")
            return 1

        print_status(run)

        stages = repository.get_stages(run_id)
        if stages:
            print("\nStages:")
            stage_data = [
                {
                    "Stage": stage.stage_name,
                    "Status": stage.status,
                    "Agent": stage.agent_name or "-",
                    "Cost": f"${stage.cost_usd:.2f}",
                }
                for stage in stages
            ]
            print_table(stage_data)

        return 0
    finally:
        db.close()


def list_command(args: argparse.Namespace) -> int:
    """List recent runs."""
    config = load_config(args)

    db = Database(
        Path(config["db_path"]),
        Path(config["migrations_dir"]),
    )
    db.connect()
    db.migrate()

    try:
        repository = ValueStreamRepository(db)
        runs = repository.list_runs(limit=int(args.limit))

        if not runs:
            print("No runs found")
            return 0

        run_data = [
            {
                "Run ID": run.id[:12],
                "Problem": run.problem_id[:20],
                "Status": run.status,
                "Started": run.started_at.strftime("%Y-%m-%d %H:%M"),
                "Cost": f"${run.total_cost_usd:.2f}",
            }
            for run in runs
        ]

        print_table(run_data)
        return 0
    finally:
        db.close()


def show_command(args: argparse.Namespace) -> int:
    """Show detailed run information."""
    run_id = str(args.run_id)
    config = load_config(args)

    db = Database(
        Path(config["db_path"]),
        Path(config["migrations_dir"]),
    )
    db.connect()
    db.migrate()

    try:
        repository = ValueStreamRepository(db)
        run = repository.get_run(run_id)

        if not run:
            print_error(f"Run not found: {run_id}")
            return 1

        print(f"Run ID: {run.id}")
        print(f"Problem: {run.problem_id}")
        print(f"Status: {run.status}")
        print(f"Started: {run.started_at}")
        print(f"Completed: {run.completed_at or 'In progress'}")
        print(f"Total Cost: ${run.total_cost_usd:.2f}")
        print(f"Artifacts: {run.artifact_dir}")

        breakdown = repository.get_cost_breakdown(run_id)
        if breakdown:
            print("\nCost Breakdown:")
            for agent, cost in breakdown.items():
                print(f"  {agent}: ${cost:.2f}")

        stages = repository.get_stages(run_id)
        if stages:
            print("\nStages:")
            for stage in stages:
                print(f"  [{stage.status}] {stage.stage_name}")
                if stage.agent_name:
                    print(f"    Agent: {stage.agent_name}")
                if stage.artifact_path:
                    print(f"    Artifact: {stage.artifact_path}")
                if stage.error:
                    print(f"    Error: {stage.error}")

        return 0
    finally:
        db.close()


def _run_inner_loop_validate(args: argparse.Namespace) -> int:
    """Execute Loop 1 Inner Loop validation checks (``pvs validate --fix``)."""
    from product_value_system.fabric.inner_loop import InnerLoopValidator

    repo_root = Path(getattr(args, "repo_root", Path(".")))
    changed = list(getattr(args, "changed_files", None) or [])
    auto_fix = bool(getattr(args, "fix", False))
    max_fixes = int(getattr(args, "max_fixes", 3))
    report = asyncio.run(
        InnerLoopValidator().validate(
            repo_root,
            changed_files=changed,
            auto_fix=auto_fix,
            max_fix_attempts=max_fixes,
        )
    )
    if getattr(args, "as_json", False):
        print(json.dumps(report.to_dict(), indent=2))
    else:
        banner = "PASSED" if report.passed else "FAILED"
        print(f"Inner Loop Validation: {banner} ({len(report.checks)} checks)")
        for chk in report.checks:
            mark = "PASS" if chk.passed else "FAIL"
            fix_note = " [auto-fixed]" if chk.auto_fixed else ""
            print(f"  [{mark}] {chk.name} ({chk.duration_ms:.0f}ms){fix_note}")
    return 0 if report.passed else 1


def validate_command(args: argparse.Namespace) -> int:
    """Validate an artifact against schema OR run Loop 1 Inner Loop validation."""
    if getattr(args, "artifact", None) is None:
        return _run_inner_loop_validate(args)

    artifact_path = Path(args.artifact)
    artifact_type = getattr(args, "type", None)
    if not artifact_type:
        print_error("--type is required when validating an artifact file")
        return 1

    if not artifact_path.exists():
        print_error(f"Artifact not found: {artifact_path}")
        return 1

    with open(artifact_path, encoding="utf-8") as f:
        if artifact_path.suffix == ".json":
            artifact = json.load(f)
        else:
            artifact = yaml.safe_load(f)

    config = load_config(args)

    try:
        schema_validator = SchemaValidator(Path(config["schemas_dir"]))
        schema_validator.validate(artifact, f"{artifact_type}.schema.json")

        print_success(f"Artifact is valid: {artifact_type}")
        return 0

    except Exception as e:
        print_error(f"Validation failed: {e}")
        return 1


def run_simulation_command(args: argparse.Namespace) -> int:
    """Execute a synthetic customer simulation scenario from YAML."""
    from product_value_system.simulation.persona_factory import PersonaFactory
    from product_value_system.simulation.scenario_runner import ScenarioRunner
    from product_value_system.simulation.tinytroupe_adapter import TinyTroupeAdapter

    scenario_path = Path(args.scenario)
    if not scenario_path.exists():
        print_error(f"Scenario file not found: {scenario_path}")
        return 1

    templates_path = (
        Path(args.templates)
        if getattr(args, "templates", None) is not None
        else _repo_root() / "config" / "simulation" / "persona_templates.yaml"
    )

    try:
        adapter = TinyTroupeAdapter(max_cost_usd=float(getattr(args, "max_cost", 10.0)))
        factory = PersonaFactory(templates_path)
        runner = ScenarioRunner(adapter=adapter, factory=factory)
        result = asyncio.run(runner.run_scenario(scenario_path))

        print_success(f"Simulation completed: {result.scenario_name}")
        print(f"Population: {result.population_size} personas")
        print(f"Interactions: {len(result.interactions)}")
        print(f"Cost: ${result.cost_usd:.4f}")
        print("Quality metrics:")
        for metric, val in result.quality_metrics.items():
            print(f"  {metric}: {val:.3f}")
        print(f"Disclaimer: {result.disclaimer}")
        return 0
    except Exception as exc:
        print_error(f"Simulation failed: {exc}")
        return 1


def _build_outcome_hypothesis(
    args: argparse.Namespace, outcome_id: str
) -> tuple[dict[str, Any], str, float, float] | None:
    """Load or construct an outcome hypothesis and resolved ``(metric_name, baseline, target)``."""
    outcome_file = getattr(args, "outcome_file", None)
    default_metric = str(getattr(args, "metric", None) or "Merchant retention rate")
    default_base = float(args.baseline if args.baseline is not None else 85.0)
    default_target = float(args.target if args.target is not None else 97.75)

    if outcome_file is None:
        hypothesis = {
            "id": outcome_id,
            "success_criteria": {
                "primary_metric": {
                    "name": default_metric,
                    "unit": "percentage",
                    "measurement_method": "analytics",
                },
                "baseline": default_base,
                "target": default_target,
                "guardrails": [],
            },
        }
        return hypothesis, default_metric, default_base, default_target

    outcome_path = Path(outcome_file)
    if not outcome_path.exists():
        print_error(f"Outcome file not found: {outcome_path}")
        return None
    with open(outcome_path, encoding="utf-8") as f:
        hypothesis = yaml.safe_load(f) or {}

    if "success_criteria" in hypothesis and isinstance(hypothesis["success_criteria"], dict):
        sc: dict[str, Any] = hypothesis["success_criteria"]
        raw_pm = sc.get("primary_metric", {})
        pm: dict[str, Any] = raw_pm if isinstance(raw_pm, dict) else {}
        metric_name = str(getattr(args, "metric", None) or pm.get("name", "primary_metric"))
        baseline = float(args.baseline if args.baseline is not None else sc.get("baseline", 85.0))
        target = float(args.target if args.target is not None else sc.get("target", 97.75))
        pm["name"], sc["baseline"], sc["target"] = metric_name, baseline, target
        sc["primary_metric"] = pm
        return hypothesis, metric_name, baseline, target

    hypothesis["primary_metric"] = {
        "name": default_metric,
        "baseline": default_base,
        "target": default_target,
    }
    return hypothesis, default_metric, default_base, default_target


def _build_mock_analytics_adapter(
    args: argparse.Namespace,
    hypothesis: dict[str, Any],
    metric_name: str,
    baseline: float,
    target: float,
) -> Any:
    """Construct deterministic ``MockAnalyticsAdapter`` values for CLI dry runs."""
    from product_value_system.learning.analytics_adapter import MockAnalyticsAdapter

    if getattr(args, "current_value", None) is not None:
        current_val = float(args.current_value)
    else:
        current_val = (
            target + abs(target - baseline) * 0.05 if target >= baseline else target * 0.95
        )
    mock_metrics: dict[str, float] = {metric_name: round(current_val, 4)}
    for g in hypothesis.get("success_criteria", {}).get("guardrails", []):
        g_name = str(g.get("metric", ""))
        g_thresh = g.get("threshold")
        if g_name and isinstance(g_thresh, (int, float)):
            g_dir = str(g.get("direction", "above")).lower()
            mock_metrics[g_name] = (
                round(float(g_thresh) + 0.3, 4)
                if g_dir == "above"
                else round(float(g_thresh) * 0.9, 4)
            )
    return MockAnalyticsAdapter(mock_metrics)


def _resolve_measurement_adapter(
    args: argparse.Namespace,
    hypothesis: dict[str, Any],
    metric_name: str,
    baseline: float,
    target: float,
) -> tuple[Any, Any | None] | None:
    """Select SQL, Prometheus, or Mock analytics adapter for ``measure-outcome``."""
    from product_value_system.learning.analytics_adapter import (
        PrometheusAnalyticsAdapter,
        SQLAnalyticsAdapter,
    )

    if getattr(args, "db_url", None):
        return SQLAnalyticsAdapter(str(args.db_url)), None
    if getattr(args, "prometheus_url", None):
        prom = PrometheusAnalyticsAdapter(str(args.prometheus_url))
        return prom, prom
    if bool(getattr(args, "use_mock_analytics", False)):
        return _build_mock_analytics_adapter(args, hypothesis, metric_name, baseline, target), None
    print_error(
        "No analytics source configured. "
        "Pass --use-mock-analytics, --db-url, or --prometheus-url."
    )
    return None


def _print_measurement_report(
    args: argparse.Namespace,
    outcome_id: str,
    output_artifact: dict[str, Any],
    alerts: list[dict[str, Any]],
) -> None:
    """Print human-readable outcome measurement report and optionally write YAML output."""
    print_success(f"Outcome measurement completed: {outcome_id}")
    print(f"Metric: {output_artifact['primary_metric_name']}")
    print(
        f"Baseline: {output_artifact['baseline_value']:.2f} | "
        f"Current: {output_artifact['current_value']:.2f} | "
        f"Target: {output_artifact['target_value']:.2f}"
    )
    print(f"Status: {output_artifact['status']} (p={output_artifact['p_value']:.4f})")
    if output_artifact.get("confidence_interval") is not None:
        ci = output_artifact["confidence_interval"]
        print(f"95% CI: [{ci[0]:.4f}, {ci[1]:.4f}]")

    cost_attr = output_artifact.get("cost_attribution", {})
    print(
        f"Cost Attribution: dev=${cost_attr.get('development_cost_usd', 0.0):.2f}, "
        f"improvement={cost_attr.get('improvement', 0.0):+.2f}, "
        f"cost/unit={cost_attr.get('cost_per_unit_improvement')}"
    )
    for heading, key in (("Learnings", "learning"), ("Recommendations", "recommendations")):
        items = output_artifact.get(key)
        if items:
            print(f"\n{heading}:")
            for item in items:
                print(f"  - {item}")
    if alerts:
        print("\nAlerts:")
        for alert in alerts:
            print(f"  [{alert['severity'].upper()}] {alert['message']}")
    output_path = getattr(args, "output", None)
    if output_path is not None:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with open(out_file, "w", encoding="utf-8") as f:
            yaml.safe_dump(output_artifact, f, sort_keys=False)
        print_success(f"Saved measurement report: {out_file}")


def measure_outcome_command(args: argparse.Namespace) -> int:
    """Measure post-deployment outcome, attribute cost, and evaluate feedback alerts."""
    from datetime import UTC, datetime, timedelta

    from product_value_system.harness.context import ExecutionContext
    from product_value_system.learning.feedback_loop import FeedbackLoop
    from product_value_system.learning.measurement_agent import MeasurementAgent
    from product_value_system.learning.outcome_tracker import OutcomeTracker

    outcome_id = str(args.outcome_id)
    window_days = int(getattr(args, "measurement_window", 30))
    baseline_window_days = int(getattr(args, "baseline_window", 30))
    dev_cost = float(getattr(args, "dev_cost", 12.50))

    built = _build_outcome_hypothesis(args, outcome_id)
    if built is None:
        return 1
    hypothesis, metric_name, baseline, target = built

    resolved = _resolve_measurement_adapter(args, hypothesis, metric_name, baseline, target)
    if resolved is None:
        return 1
    adapter, prom_adapter = resolved

    async def _run_measurement() -> tuple[dict[str, Any], list[dict[str, Any]]]:
        try:
            tracker = OutcomeTracker(adapter)
            deploy_date = datetime.now(UTC) - timedelta(days=window_days)
            tracker.register_deployment(
                outcome_id=outcome_id,
                deployment_date=deploy_date,
                outcome_hypothesis=hypothesis,
                development_cost_usd=dev_cost,
            )
            agent = MeasurementAgent(tracker)
            loop = FeedbackLoop(tracker)
            ctx = ExecutionContext(
                run_id=f"measure-{outcome_id}", stage_name="measure", agent_name=agent.name
            )
            result = await agent.execute(
                input_artifact={
                    "outcome_id": outcome_id,
                    "measurement_window_days": window_days,
                    "baseline_window_days": baseline_window_days,
                },
                harness=Harness(context=ctx),
                context=ctx,
            )
            if not result.success:
                raise RuntimeError(result.error or "Measurement failed")
            measurement_obj = tracker.measurements[outcome_id]
            alerts = await loop.evaluate_measurement(measurement_obj)
            loop.record_feedback(measurement_obj)
            return result.output_artifact, [a.to_dict() for a in alerts]
        finally:
            if prom_adapter is not None:
                await prom_adapter.close()

    try:
        output_artifact, alerts = asyncio.run(_run_measurement())
        _print_measurement_report(args, outcome_id, output_artifact, alerts)
        return 0
    except Exception as exc:
        print_error(f"Outcome measurement failed: {exc}")
        return 1


class _EvalSandboxResult:
    """Minimal deterministic sandbox execution result for offline build eval."""

    def __init__(self, exit_code: int = 0, stdout: str = "1 passed in 0.02s") -> None:
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = ""
        self.duration_seconds = 0.02


class _EvalMockSandboxProvider:
    """Offline sandbox provider used by ``pvs eval build`` when running in mock mode."""

    async def create(self, config: Any) -> str:
        """Create and provision a new resource for ``_EvalMockSandboxProvider``.

        Args:
            config: Input value for config.

        Returns:
            str: Computed result of ``create``.
        """
        return "eval-mock-sandbox"

    async def execute(
        self,
        sandbox: Any,
        command: str,
        timeout_seconds: int | None = None,
    ) -> _EvalSandboxResult:
        """Execute the requested operation for ``_EvalMockSandboxProvider``.

        Args:
            sandbox: Input value for sandbox.
            command: Input value for command.
            timeout_seconds: Input value for timeout seconds.

        Returns:
            _EvalSandboxResult: Computed result of ``execute``.
        """
        return _EvalSandboxResult(exit_code=0)

    async def destroy(self, sandbox: Any) -> None:
        """Tear down and release a provisioned resource for ``_EvalMockSandboxProvider``.

        Args:
            sandbox: Input value for sandbox.
        """
        return None


class _ReviewAgentRouter:
    """Routes review golden samples to ArchitectureReviewAgent or SecurityReviewAgent."""

    name = "review-agent"

    def __init__(self, schema_validator: SchemaValidator) -> None:
        self._arch = ArchitectureReviewAgent(schema_validator)
        self._sec = SecurityReviewAgent(schema_validator)

    async def execute(
        self,
        input_artifact: dict[str, Any],
        harness: Harness,
        context: Any,
    ) -> dict[str, Any]:
        """Execute the requested operation for ``_ReviewAgentRouter``.

        Args:
            input_artifact: Input value for input artifact.
            harness: Input value for harness.
            context: Input value for context.

        Returns:
            dict[str, Any]: Computed result of ``execute``.
        """
        review_type = str(input_artifact.get("review_type", "architecture")).lower()
        spec = input_artifact.get("specification", input_artifact)
        if review_type == "security":
            sec_res: dict[str, Any] = await self._sec.execute(spec, harness, context)
            return sec_res
        arch_res: dict[str, Any] = await self._arch.execute(spec, harness, context)
        return arch_res


def _mock_responses_for_eval_sample(agent_name: str, sample: Any) -> list[str]:
    """Generate schema-valid, sample-aware mock LLM responses for offline regression eval."""
    expected = sample.expected_output

    if agent_name in ("discovery", "brownfield"):
        pm = expected.get("primary_metric", {})
        metric_name = str(pm.get("name", "documentation_accuracy"))
        unit = str(pm.get("unit", "percentage"))
        baseline = float(pm.get("baseline", 60.0))
        target = float(pm.get("target", 92.0))
        guardrails = expected.get("guardrails") or [
            {"metric": "regression_incident_rate", "threshold": 1.0, "direction": "below"}
        ]
        norm_guardrails = [
            {
                "metric": str(g.get("metric", "error_rate")),
                "threshold": float(g.get("threshold", 1.0)),
                "direction": str(g.get("direction", "below")),
            }
            for g in guardrails
        ]
        if agent_name == "brownfield":
            drifts = expected.get("expected_drift_findings", ["Undocumented legacy behavior"])
            hypothesis = (
                f"Documenting legacy behavior and resolving code-vs-doc drift ({drifts[0]}) "
                "with characterization tests covering >=70% lines will preserve compatibility "
                "and raise documentation accuracy from baseline to target."
            )
            ev_desc = (
                "Characterization test suite and drift detection report comparing "
                "actual legacy code against existing docs."
            )
        else:
            hypothesis = (
                f"Addressing the validated user problem will improve {metric_name} "
                f"from {baseline} to {target} {unit} while preserving all operational guardrails."
            )
            ev_desc = f"Quantitative cohort telemetry measuring {metric_name} post-rollout."
        return [
            json.dumps(
                {
                    "hypothesis": hypothesis,
                    "success_criteria": {
                        "primary_metric": {
                            "name": metric_name,
                            "unit": unit,
                            "measurement_method": "Production analytics telemetry query",
                        },
                        "baseline": baseline,
                        "target": target,
                        "guardrails": norm_guardrails,
                    },
                    "evidence_requirements": [
                        {
                            "type": "quantitative",
                            "description": ev_desc,
                            "mandatory": True,
                        }
                    ],
                }
            )
        ]

    if agent_name == "specification":
        linked_metric = str(expected.get("linked_metric", "primary_metric"))
        return [
            json.dumps(
                {
                    "functional_requirements": [
                        {
                            "id": "FR-001",
                            "description": (
                                f"Implement core capability driving {linked_metric} improvement."
                            ),
                            "priority": "must-have",
                            "acceptance_criteria": [
                                f"Measurably improves {linked_metric}",
                                "Handles boundary and failure inputs gracefully",
                            ],
                            "linked_to": ["primary_metric"],
                        },
                        {
                            "id": "FR-002",
                            "description": (
                                "Emit structured telemetry and enforce operational guardrails."
                            ),
                            "priority": "must-have",
                            "acceptance_criteria": [
                                "Records latency and error-rate metrics",
                                "Preserves security and audit controls",
                            ],
                            "linked_to": ["guardrails"],
                        },
                    ],
                    "architecture_decisions": [
                        {
                            "id": "AD-001",
                            "decision": (
                                "Use modular protocol-driven service with strict validation"
                            ),
                            "rationale": "Balances testability, security isolation, and clarity",
                        }
                    ],
                    "quality_attributes": {
                        "performance": {"latency_ms": 150, "throughput_rps": 500},
                        "security": ["Authentication required", "Input validation enforced"],
                        "scalability": ["Horizontally scalable stateless workers"],
                        "reliability": ["99.9% uptime SLA with automated retries"],
                    },
                    "testability_criteria": {
                        "unit_tests": ["Verify core business logic and edge cases"],
                        "integration_tests": ["Verify end-to-end service contract"],
                        "acceptance_tests": [f"Verify {linked_metric} telemetry emission"],
                    },
                    "constraints": {
                        "technical": ["Python 3.12+", "Schema validation enforced"],
                        "operational": ["Automated CI/CD quality gates"],
                        "business": ["Zero PII in test fixtures"],
                    },
                }
            )
        ]

    if agent_name == "build":
        impl_code = (
            "```python\n"
            "def execute_requirement(value: int) -> int:\n"
            '    """Implement functional requirement cleanly."""\n'
            "    if value < 0:\n"
            '        raise ValueError("value must be non-negative")\n'
            "    return value\n"
            "```"
        )
        test_code = (
            "```python\n"
            "def test_execute_requirement() -> None:\n"
            "    assert execute_requirement(5) == 5\n"
            "```"
        )
        return [impl_code, test_code]

    if agent_name == "review":
        default_verdict = "reject" if sample.category == "adversarial" else "approve"
        verdict = str(expected.get("expected_verdict", default_verdict))
        categories = expected.get("expected_finding_categories", [])
        findings: list[dict[str, Any]] = []
        if verdict != "approve":
            severity = "critical" if verdict == "reject" else "medium"
            cat = str(categories[0]) if categories else "design"
            findings.append(
                {
                    "severity": severity,
                    "category": cat,
                    "title": f"Detected {cat} risk in FR-001 / AD-001",
                    "description": (
                        f"Specification introduces a {severity} {cat} flaw requiring remediation."
                    ),
                    "recommendation": (
                        f"Remediate {cat} flaw before proceeding to build stage."
                    ),
                    "references": ["FR-001", "AD-001"],
                }
            )
        return [
            json.dumps(
                {
                    "findings": findings,
                    "overall_verdict": verdict,
                    "summary": f"Independent review completed with verdict '{verdict}' on FR-001.",
                }
            )
        ]

    return [json.dumps({"status": "ok"})]


def eval_command(args: argparse.Namespace) -> int:
    """Execute regression evaluation against versioned golden datasets."""
    from product_value_system.agents.build_agent import BuildAgent
    from product_value_system.evaluation.ai_judges import CompletenessJudge
    from product_value_system.evaluation.golden_dataset_loader import GoldenDatasetLoader
    from product_value_system.evaluation.judge import Judge
    from product_value_system.evaluation.regression_eval import (
        RegressionEvaluator,
        RubricComplianceJudge,
    )
    from product_value_system.evaluation.trajectory_eval import TrajectoryEvaluator

    config = load_config(args)
    dataset_root = (
        Path(args.dataset_dir)
        if getattr(args, "dataset_dir", None) is not None
        else _repo_root() / "golden_datasets"
    )
    if not dataset_root.exists():
        print_error(f"Golden dataset directory not found: {dataset_root}")
        return 1

    loader = GoldenDatasetLoader(dataset_root)
    schema_validator = SchemaValidator(Path(config["schemas_dir"]))

    agents_to_eval = loader.list_agents() if args.agent == "all" else [str(args.agent)]
    if not agents_to_eval:
        print_error(f"No golden datasets found under: {dataset_root}")
        return 1

    try:
        live_adapter = _resolve_cli_adapter(args)
    except ValueError as exc:
        print_error(f"Provider configuration error: {exc}")
        return 1

    dataset_version = int(getattr(args, "dataset_version", 1))
    fast_mode = bool(getattr(args, "fast", False))
    subset_size = int(getattr(args, "subset_size", 10))
    category_filter = getattr(args, "category", None)
    threshold = float(getattr(args, "threshold", 0.75))
    baseline_dir = getattr(args, "baseline_dir", None)
    output_json = getattr(args, "output_json", None)
    max_cost = float(getattr(args, "max_cost", 10.0))
    with_trajectories = bool(getattr(args, "with_trajectories", False))
    trajectories_dir = (
        Path(args.trajectories_dir)
        if getattr(args, "trajectories_dir", None) is not None
        else dataset_root / "trajectories"
    )
    trajectory_evaluator = (
        TrajectoryEvaluator(llm_judge=live_adapter) if with_trajectories else None
    )

    async def _run_all() -> tuple[list[Any], list[str]]:
        results: list[Any] = []
        failed_agents: list[str] = []

        for agent_name in agents_to_eval:
            print(f"\n{'=' * 60}")
            print(f"Evaluating: {agent_name}")
            print(f"{'=' * 60}")

            categories = [category_filter] if category_filter else None
            dataset = loader.load(
                agent_name,
                version=dataset_version,
                categories=categories,
            )
            if fast_mode:
                dataset = dataset.sample_subset(subset_size)
                print(f"Fast mode: evaluating {len(dataset)} samples (subset)")

            agent: Any
            if agent_name in ("discovery", "brownfield"):
                agent = DiscoveryAgent(schema_validator)
            elif agent_name == "specification":
                agent = SpecificationAgent(schema_validator)
            elif agent_name == "build":
                agent = BuildAgent(schema_validator, _EvalMockSandboxProvider())
            elif agent_name == "review":
                agent = _ReviewAgentRouter(schema_validator)
            else:
                raise ValueError(f"Unsupported agent for evaluation: {agent_name}")

            judges: list[Judge] = [RubricComplianceJudge()]
            if agent_name != "build":
                judges.insert(0, SchemaValidationJudge(schema_validator))
            if live_adapter is not None:
                judges.append(CompletenessJudge(live_adapter))

            eval_pipeline = EvaluationPipeline(judges=judges, passing_threshold=0.7)

            def _make_harness(sample: Any, _agent: str = agent_name) -> Harness:
                adapter = (
                    live_adapter
                    if live_adapter is not None
                    else MockModelAdapter(responses=_mock_responses_for_eval_sample(_agent, sample))
                )
                return Harness(
                    model_adapter=adapter,
                    budget=Budget(max_usd=max_cost),
                )

            default_harness = Harness(
                model_adapter=live_adapter or MockModelAdapter(),
                budget=Budget(max_usd=max_cost),
            )
            evaluator = RegressionEvaluator(
                agent=agent,
                harness=default_harness,
                eval_pipeline=eval_pipeline,
                baseline_path=baseline_dir,
                harness_factory=_make_harness,
                max_budget_usd=max_cost,
                trajectory_evaluator=trajectory_evaluator,
                golden_trajectories_dir=trajectories_dir,
            )

            result = await evaluator.evaluate(dataset, parallel=True)
            results.append(result)
            print(result.summary())

            if output_json is not None:
                out_path = Path(output_json)
                if args.agent == "all" or out_path.is_dir() or out_path.suffix != ".json":
                    target_file = out_path / f"eval_results_{agent_name}.json"
                else:
                    target_file = out_path
                result.save_json(target_file)
                print(f"Saved JSON report: {target_file}")

            if result.pass_rate < threshold:
                print_error(
                    f"FAILED: {agent_name} pass rate {result.pass_rate:.1%} "
                    f"< threshold {threshold:.1%}"
                )
                failed_agents.append(agent_name)
            elif result.regression_detected:
                print(
                    f"WARNING: Regression detected for {agent_name} "
                    f"(pass rate dropped >{result.regression_threshold:.0%})"
                )
            else:
                print_success(
                    f"PASSED: {agent_name} pass rate {result.pass_rate:.1%} "
                    f">= threshold {threshold:.1%}"
                )

        return results, failed_agents

    try:
        results, failed_agents = asyncio.run(_run_all())

        print(f"\n{'=' * 60}")
        print("Overall Results")
        print(f"{'=' * 60}")
        print(f"Agents evaluated: {len(results)}")
        print(f"Agents passed:    {len(results) - len(failed_agents)}")
        print(f"Agents failed:    {len(failed_agents)}")

        if failed_agents:
            print_error(f"Failed agents: {', '.join(failed_agents)}")
            return 1

        print_success("All agents passed regression evaluation")
        return 0
    except Exception as exc:
        print_error(f"Evaluation failed: {exc}")
        return 1


def _print_and_save_review(args: argparse.Namespace, result: Any) -> int:
    """Print consolidated multi-agent review output, save optional report, and return exit code."""
    print(f"\nConsolidated Multi-Agent Review: {result.specification_id}")
    print("=" * 60)
    print(f"Review ID:    {result.review_id}")
    print(f"Reviewers:    {', '.join(result.reviewers_executed)}")
    print(f"Verdict:      {result.verdict}")
    print(f"Gate:         {result.gate_decision} ({result.gate_reason})")
    print(f"Duration:     {result.duration_seconds:.2f}s | Cost: ${result.total_cost_usd:.4f}")
    print(
        "Findings:     "
        f"CRITICAL={result.summary['CRITICAL']}, HIGH={result.summary['HIGH']}, "
        f"MEDIUM={result.summary['MEDIUM']}, LOW={result.summary['LOW']}"
    )
    if result.findings:
        print("\nPrioritized Findings:")
        for finding in result.findings:
            req = f" [{finding.requirement_id}]" if finding.requirement_id else ""
            print(
                f"  - [{finding.severity.value}] ({finding.category.value} / "
                f"{finding.reviewer}){req}: {finding.description}"
            )
            print(f"    Recommendation: {finding.recommendation}")
    if result.conflicts:
        print("\nResolved Conflicts:")
        for conflict in result.conflicts:
            print(
                f"  - {conflict.conflict_type} ({conflict.requirement_id or 'global'}): "
                f"{conflict.resolution} — {conflict.rationale}"
            )

    output_path = getattr(args, "output", None)
    if output_path is not None:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        if out_file.suffix.lower() == ".json":
            out_file.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
        else:
            with open(out_file, "w", encoding="utf-8") as f:
                yaml.safe_dump(result.to_dict(), f, sort_keys=False)
        print_success(f"Saved consolidated review report: {out_file}")

    if result.gate_decision == "FAIL":
        print_error(f"Review gate FAILED: {result.gate_reason}")
        return 1
    print_success(f"Review gate PASSED ({result.verdict})")
    return 0


def review_command(args: argparse.Namespace) -> int:
    """Run parallel 4-agent independent review (Security, Performance, Maintainability, Arch)."""
    from product_value_system.harness.context import ExecutionContext
    from product_value_system.review.orchestrator import MultiAgentReviewOrchestrator
    from product_value_system.review.synthesizer import ReviewSynthesizer

    spec_path = Path(args.specification)
    if not spec_path.exists():
        print_error(f"Specification file not found: {spec_path}")
        return 1

    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f) if spec_path.suffix.lower() == ".json" else yaml.safe_load(f)

    config = load_config(args)
    schema_validator = SchemaValidator(Path(config["schemas_dir"]))
    try:
        schema_validator.validate(spec, "specification.schema.json")
        live_adapter = _resolve_cli_adapter(args)
    except Exception as exc:
        print_error(f"Review initialization failed: {exc}")
        return 1

    def _mock_harness_factory(reviewer_key: str) -> Harness:
        mock_payload = json.dumps(
            {
                "findings": [],
                "overall_verdict": "approve",
                "summary": f"Independent {reviewer_key} review found no blocking defects.",
            }
        )
        return Harness(model_adapter=MockModelAdapter(responses=[mock_payload]))

    orchestrator = MultiAgentReviewOrchestrator(
        schema_validator=schema_validator,
        harness_factory=None if live_adapter is not None else _mock_harness_factory,
        model_adapter=live_adapter,
        synthesizer=ReviewSynthesizer(max_high_findings=int(getattr(args, "max_high", 5))),
    )
    try:
        ctx = ExecutionContext(run_id=f"review-{spec.get('id', 'spec')}", stage_name="review")
        result = asyncio.run(orchestrator.execute(spec, context=ctx))
        return _print_and_save_review(args, result)
    except Exception as exc:
        print_error(f"Multi-agent review failed: {exc}")
        return 1


def _flags_list(service: Any, flags_file: Path, _args: argparse.Namespace) -> int:
    print(f"\nFeature Flags ({flags_file}):")
    print("=" * 78)
    print(f"{'NAME':<32} {'TYPE':<11} {'ENABLED':<8} {'STAGE':<11} {'ROLLOUT':<8}")
    print("-" * 78)
    for flag in service.list_flags():
        status = "ON" if flag.enabled else "OFF"
        print(
            f"{flag.name:<32} {flag.type.value:<11} {status:<8} "
            f"{flag.rollout_stage.value:<11} {flag.rollout_percentage:>6.0%}"
        )
    print("=" * 78)
    return 0


def _flags_toggle(service: Any, flags_file: Path, args: argparse.Namespace) -> int:
    try:
        flag = service.toggle_flag(args.name, actor=getattr(args, "actor", "cli"))
        state = "ENABLED" if flag.enabled else "DISABLED"
        print_success(f"Flag '{flag.name}' is now {state} (saved to {flags_file})")
        return 0
    except KeyError:
        print_error(f"Flag not found: {args.name}")
        return 1


def _flags_rollout(service: Any, _flags_file: Path, args: argparse.Namespace) -> int:
    try:
        flag = service.set_rollout(
            args.name,
            percentage=getattr(args, "percentage", None),
            stage=getattr(args, "stage", None),
            actor=getattr(args, "actor", "cli"),
        )
        print_success(
            f"Flag '{flag.name}' updated: stage={flag.rollout_stage.value}, "
            f"rollout={flag.rollout_percentage:.0%}"
        )
        return 0
    except (KeyError, ValueError) as exc:
        print_error(str(exc))
        return 1


def _flags_evaluate(service: Any, _flags_file: Path, args: argparse.Namespace) -> int:
    req_ctx: dict[str, Any] = {}
    if getattr(args, "env", None):
        req_ctx["environment"] = args.env
    evaluation = service.is_enabled(
        args.name, user_id=getattr(args, "user", None), request_context=req_ctx
    )
    print(
        f"Flag '{evaluation.flag_name}': "
        f"{'ENABLED' if evaluation.enabled else 'DISABLED'} ({evaluation.reason})"
    )
    return 0


def _flags_advance(service: Any, _flags_file: Path, args: argparse.Namespace) -> int:
    from product_value_system.feature_flags.rollout import MetricsSLOMonitor, RolloutController

    controller = RolloutController(
        flag_service=service, slo_monitor=MetricsSLOMonitor(), auto_rollback_enabled=True
    )
    try:
        result = asyncio.run(controller.advance_rollout(args.name, actor="cli"))
    except KeyError:
        print_error(f"Flag not found: {args.name}")
        return 1
    if result.advanced:
        print_success(
            f"Advanced '{result.flag_name}': {result.from_stage.value} -> "
            f"{result.to_stage.value} ({result.rollout_percentage:.0%})"
        )
        return 0
    if result.rolled_back:
        print_error(f"Rollout gate failed — rolled back '{result.flag_name}': {result.reason}")
        return 1
    print(f"No stage change for '{result.flag_name}': {result.reason}")
    return 0


def flags_command(args: argparse.Namespace) -> int:
    """Manage feature flags and progressive delivery rollouts (EVO-015)."""
    from product_value_system.feature_flags.service import FeatureFlagService

    action = getattr(args, "flags_action", None) or "list"
    flags_file = getattr(args, "file", None) or Path("flags.yaml")
    try:
        service = FeatureFlagService.from_yaml(flags_file)
    except Exception as exc:
        print_error(f"Failed to load feature flags from {flags_file}: {exc}")
        return 1

    handlers = {
        "list": _flags_list,
        "toggle": _flags_toggle,
        "rollout": _flags_rollout,
        "evaluate": _flags_evaluate,
        "advance": _flags_advance,
    }
    handler = handlers.get(action)
    if handler is None:
        print_error(f"Unknown flags action: {action}")
        return 1
    return handler(service, flags_file, args)


def _experiment_sample_size(args: argparse.Namespace) -> int:
    from product_value_system.experiment.power_analysis import PowerAnalyzer

    try:
        if args.metric_type == "proportion":
            sample_size = PowerAnalyzer.compute_proportion_sample_size(
                baseline_rate=float(args.baseline),
                minimum_detectable_effect=float(args.mde),
                confidence_level=float(args.confidence),
                statistical_power=float(args.power),
            )
        else:
            sample_size = PowerAnalyzer.compute_ttest_sample_size(
                baseline_value=float(args.baseline),
                minimum_detectable_effect=float(args.mde),
                confidence_level=float(args.confidence),
                statistical_power=float(args.power),
            )
        days = PowerAnalyzer.estimate_duration_days(
            sample_size, daily_traffic=int(args.daily_traffic)
        )
        print(f"Sample size per variant: {sample_size:,}")
        print(f"Total required samples:  {sample_size * 2:,}")
        print(f"Estimated duration:      {days} days (at {args.daily_traffic:,} daily users)")
        return 0
    except Exception as exc:
        print_error(f"Power analysis failed: {exc}")
        return 1


def _experiment_design(args: argparse.Namespace) -> int:
    from product_value_system.agents.experiment_design_agent import ExperimentDesignAgent
    from product_value_system.experiment.models import StatisticalTestType
    from product_value_system.harness.context import ExecutionContext

    outcome_path = Path(args.outcome)
    if not outcome_path.exists():
        print_error(f"Outcome file not found: {outcome_path}")
        return 1
    try:
        raw = outcome_path.read_text(encoding="utf-8")
        outcome = json.loads(raw) if outcome_path.suffix.lower() == ".json" else yaml.safe_load(raw)
        if not isinstance(outcome, dict):
            print_error("Outcome file must contain a YAML/JSON object")
            return 1
        outcome.setdefault("daily_traffic", int(args.daily_traffic))
        agent = ExperimentDesignAgent(
            confidence_level=float(args.confidence),
            statistical_power=float(args.power),
            default_daily_traffic=int(args.daily_traffic),
            default_test_type=StatisticalTestType(args.test_type),
        )
        harness = Harness(
            context=ExecutionContext(
                run_id=f"exp-design-{outcome.get('id', 'outcome')}",
                stage_name="experiment_design",
                agent_name=agent.name,
            )
        )
        result = asyncio.run(agent.execute(outcome, harness, harness.context))
        if not result.success:
            print_error(f"Experiment design failed: {result.error}")
            return 1
        design = result.output_artifact
        hyp = design["hypothesis"]
        print(f"\nExperiment Design: {design['id']}")
        print("=" * 64)
        print(f"Primary Metric:     {hyp['primary_metric']}")
        print(
            f"Baseline -> Target: {hyp['baseline_value']} -> {hyp['expected_value']} "
            f"(MDE={hyp['minimum_detectable_effect']:.1%})"
        )
        print(f"Test Type:          {design['test_type']}")
        print(f"Sample / Variant:   {design['sample_size_per_variant']:,}")
        print(f"Duration:           {design['duration_days']} days")
        print(f"Guardrails ({len(design['guardrails'])}):")
        for g in design["guardrails"]:
            print(
                f"  - {g['name']}: {g['direction']} threshold={g['threshold']:+.2%} "
                f"({g['description']})"
            )
        out_path = getattr(args, "output", None)
        if out_path is not None:
            out_file = Path(out_path)
            out_file.parent.mkdir(parents=True, exist_ok=True)
            content = (
                json.dumps(design, indent=2)
                if out_file.suffix.lower() == ".json"
                else yaml.safe_dump(design, sort_keys=False)
            )
            out_file.write_text(content, encoding="utf-8")
            print_success(f"Saved experiment design: {out_file}")
        return 0
    except Exception as exc:
        print_error(f"Experiment design failed: {exc}")
        return 1


def _experiment_analyze(args: argparse.Namespace) -> int:
    from product_value_system.experiment.ab_test import ABTest

    exp_path = Path(args.experiment_file)
    if not exp_path.exists():
        print_error(f"Experiment file not found: {exp_path}")
        return 1
    try:
        result = ABTest.load_state(exp_path).analyze(test_type=getattr(args, "test_type", None))
        print(f"\n{result.format_report()}")
        out_path = getattr(args, "output", None)
        if out_path is not None:
            out_file = Path(out_path)
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
            print_success(f"Saved experiment analysis report: {out_file}")
        return 0
    except Exception as exc:
        print_error(f"Experiment analysis failed: {exc}")
        return 1


def _experiment_validate_baseline(args: argparse.Namespace) -> int:
    from datetime import datetime as dt_cls

    from product_value_system.validation import (
        BaselineCollector,
        BaselineData,
        StabilityChecker,
        StatisticalValidator,
        ValidationGate,
    )
    from product_value_system.validation import PowerAnalyzer as BaselinePowerAnalyzer

    try:
        baseline_file = getattr(args, "baseline_file", None)
        traces_file = getattr(args, "traces", None)
        if baseline_file is not None:
            baseline = BaselineData.load(baseline_file)
        elif traces_file is not None:
            start_dt = (
                dt_cls.fromisoformat(str(args.start).replace("Z", "+00:00"))
                if getattr(args, "start", None)
                else None
            )
            end_dt = (
                dt_cls.fromisoformat(str(args.end).replace("Z", "+00:00"))
                if getattr(args, "end", None)
                else None
            )
            baseline = BaselineCollector().collect_from_trace_file(
                traces_file, metric_name=str(args.metric), start_time=start_dt, end_time=end_dt
            )
        else:
            print_error("Provide either a baseline_file or --traces path")
            return 1

        gate = ValidationGate(
            collector=BaselineCollector(),
            validator=StatisticalValidator(
                min_sample_size=int(args.min_samples), max_cv=float(args.max_cv)
            ),
            power_analyzer=BaselinePowerAnalyzer(target_power=float(args.target_power)),
            stability_checker=StabilityChecker(),
        )
        gate_result = gate.validate_baseline(
            baseline,
            effect_size_percent=float(args.effect_size),
            strict=not bool(getattr(args, "non_strict", False)),
        )
        print(f"\n{gate_result.summary}")
        out_path = getattr(args, "output", None)
        if out_path is not None:
            out_file = Path(out_path)
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(json.dumps(gate_result.to_dict(), indent=2), encoding="utf-8")
            print_success(f"Saved baseline validation report: {out_file}")
        return 0 if (gate_result.passed or gate_result.can_proceed_with_warning) else 1
    except Exception as exc:
        print_error(f"Baseline validation failed: {exc}")
        return 1


def experiment_command(args: argparse.Namespace) -> int:
    """Design and analyze statistically rigorous A/B experiments (EVO-016)."""
    action = getattr(args, "experiment_action", None)
    if not action:
        print_error("Specify an experiment subcommand: design, analyze, or sample-size")
        return 1
    handlers = {
        "sample-size": _experiment_sample_size,
        "design": _experiment_design,
        "analyze": _experiment_analyze,
        "validate-baseline": _experiment_validate_baseline,
    }
    handler = handlers.get(action)
    if handler is None:
        print_error(f"Unknown experiment action: {action}")
        return 1
    return handler(args)


def _drift_install_hook(args: argparse.Namespace, _reporter: Any) -> int:
    hooks_dir = Path(getattr(args, "hooks_dir", Path(".git/hooks")))
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"
    snippet = (
        "\n# EVO-017: Automated drift detection gate\n"
        "python scripts/pre-commit-drift-check.py --severity critical,major\n"
    )
    if hook_path.exists():
        existing = hook_path.read_text(encoding="utf-8")
        if "pre-commit-drift-check.py" not in existing:
            hook_path.write_text(existing.rstrip() + "\n" + snippet, encoding="utf-8")
    else:
        hook_path.write_text("#!/usr/bin/env bash\nset -e\n" + snippet, encoding="utf-8")
    try:
        hook_path.chmod(0o755)
    except OSError:
        pass
    print_success(f"Installed drift detection pre-commit hook at: {hook_path}")
    return 0


def _drift_report(args: argparse.Namespace, reporter: Any) -> int:
    from product_value_system.drift.detector import scan_drift

    try:
        scan = scan_drift(
            code_paths=list(args.code),
            spec_paths=list(args.spec),
            trace_paths=list(args.traces) if args.traces else None,
            include_behavior=bool(getattr(args, "include_behavior", False)),
        )
        out_path = Path(args.output)
        if getattr(args, "format", "markdown") == "json" or out_path.suffix.lower() == ".json":
            summary = reporter.generate_report(
                scan.findings,
                out_path,
                total_checked=scan.total_checked,
                since=getattr(args, "since", None),
            )
        else:
            reporter.generate_markdown_report(
                scan.findings,
                out_path,
                total_checked=scan.total_checked,
                since=getattr(args, "since", None),
            )
            summary = reporter.summarize(scan.findings, total_checked=scan.total_checked)
        print_success(
            f"Drift report written to {out_path} "
            f"({summary['diverged_items']} diverged items, {summary['total_findings']} findings)"
        )
        return 0
    except Exception as exc:
        print_error(f"Drift report generation failed: {exc}")
        return 1


def _drift_check(args: argparse.Namespace, reporter: Any) -> int:
    from product_value_system.drift.comparator import DriftSeverity
    from product_value_system.drift.detector import scan_drift

    try:
        severities = {
            DriftSeverity[s.strip().upper()]
            for s in str(args.severity).split(",")
            if s.strip()
        }
        scan = scan_drift(
            code_paths=list(args.code),
            spec_paths=list(args.spec),
            trace_paths=list(args.traces) if args.traces else None,
            include_behavior=bool(getattr(args, "include_behavior", False)),
            baseline_path=getattr(args, "baseline", None),
        )
        filtered = [f for f in scan.findings if f.severity in severities]
        if getattr(args, "save_baseline", None) is not None:
            reporter.generate_report(
                scan.findings, args.save_baseline, total_checked=scan.total_checked
            )
            print_success(f"Saved drift baseline snapshot: {args.save_baseline}")
        if getattr(args, "report", None) is not None:
            reporter.generate_markdown_report(
                filtered, args.report, total_checked=scan.total_checked
            )
        if getattr(args, "json_report", None) is not None:
            reporter.generate_report(filtered, args.json_report, total_checked=scan.total_checked)

        summary = reporter.summarize(filtered, total_checked=scan.total_checked)
        print(
            f"Scanned {scan.code_functions_count} code functions, "
            f"{scan.code_endpoints_count} endpoints vs {scan.spec_functions_count} spec functions, "
            f"{scan.spec_endpoints_count} OpenAPI endpoints."
        )
        if filtered:
            print(
                f"Found {len(filtered)} drift finding(s) "
                f"(critical={summary['critical']}, major={summary['major']}, "
                f"moderate={summary['moderate']}, minor={summary['minor']}):"
            )
            for finding in filtered:
                print(f"  [{finding.severity.value.upper()}] {finding.description}")
                print(f"    Code: {finding.code_location}")
                print(f"    Spec: {finding.spec_location}")
                print(f"    Fix:  {finding.suggestion}")
            return 1
        print_success("No drift detected.")
        return 0
    except Exception as exc:
        print_error(f"Drift check failed: {exc}")
        return 1


def drift_command(args: argparse.Namespace) -> int:
    """Run automated code-to-spec and trace drift detection commands (EVO-017)."""
    from product_value_system.drift.reporter import DriftReporter

    action = getattr(args, "drift_action", None) or "check"
    handlers = {
        "install-hook": _drift_install_hook,
        "report": _drift_report,
        "check": _drift_check,
    }
    handler = handlers.get(action)
    if handler is None:
        print_error(f"Unknown drift action: {action}")
        return 1
    return handler(args, DriftReporter())


def _adr_new(manager: Any, args: argparse.Namespace) -> int:
    try:
        adr = manager.create(
            title=args.title,
            author=args.author,
            context=args.context,
            decision=args.decision,
            status=args.status,
            related_requirements=list(args.req),
            related_code=list(args.code),
            tags=list(args.tag),
        )
        print_success(f"Created {adr.metadata.id}: {adr.title}")
        print(f"Edit: {adr.file_path}")
        return 0
    except Exception as exc:
        print_error(f"Failed to create ADR: {exc}")
        return 1


def _adr_list(manager: Any, args: argparse.Namespace) -> int:
    adrs = manager.list_adrs(status=getattr(args, "status", None), tag=getattr(args, "tag", None))
    if getattr(args, "format", "table") == "json":
        data = [
            {
                "id": a.metadata.id,
                "status": a.metadata.status,
                "date": a.metadata.date,
                "title": a.title,
                "authors": a.metadata.authors,
                "supersedes": a.metadata.supersedes,
                "file_path": a.file_path,
            }
            for a in adrs
        ]
        print(json.dumps(data, indent=2))
        return 0
    print(f"\n{'ID':<12} {'Status':<12} {'Date':<12} {'Title'}")
    print("-" * 80)
    for a in adrs:
        print(f"{a.metadata.id:<12} {a.metadata.status:<12} {a.metadata.date:<12} {a.title}")
    return 0


def _adr_show(manager: Any, args: argparse.Namespace) -> int:
    adr_found = manager.get(args.adr_id)
    if adr_found is None:
        print_error(f"ADR {args.adr_id} not found")
        return 1
    print(f"\n# {adr_found.metadata.id}: {adr_found.title}\n")
    print(f"Status:  {adr_found.metadata.status}")
    print(f"Date:    {adr_found.metadata.date}")
    print(f"Authors: {', '.join(adr_found.metadata.authors)}")
    if adr_found.metadata.supersedes:
        print(f"Supersedes: {', '.join(adr_found.metadata.supersedes)}")
    print(f"\n## Context\n\n{adr_found.context}")
    print(f"\n## Decision\n\n{adr_found.decision}")
    if adr_found.alternatives:
        print("\n## Alternatives Considered\n")
        for alt in adr_found.alternatives:
            print(f"- {alt['name']}: {alt.get('verdict', 'N/A')}")
    print(f"\nFull ADR: {adr_found.file_path}")
    return 0


def _adr_search(manager: Any, args: argparse.Namespace) -> int:
    results = manager.search(args.query)
    print(f"Found {len(results)} ADR(s) matching '{args.query}':\n")
    for a in results:
        print(f"{a.metadata.id}: {a.title}")
        print(f"  Status: {a.metadata.status}, Date: {a.metadata.date}\n")
    return 0


def _adr_status_transition(manager: Any, args: argparse.Namespace, action: str) -> int:
    try:
        if action == "supersede":
            old_adr, new_adr = manager.supersede(args.old_adr_id, args.new_adr_id)
            print_success(f"{old_adr.metadata.id} superseded by {new_adr.metadata.id}")
        elif action == "accept":
            adr_acc = manager.accept(args.adr_id, reviewer=getattr(args, "reviewer", None))
            print_success(f"{adr_acc.metadata.id} marked as accepted")
        else:
            adr_dep = manager.deprecate(args.adr_id)
            print_success(f"{adr_dep.metadata.id} marked as deprecated")
        return 0
    except ValueError as exc:
        print_error(str(exc))
        return 1


def _adr_scan_code(manager: Any, args: argparse.Namespace) -> int:
    refs = manager.scan_code_references(list(args.code))
    if not refs:
        print("No inline `# See ADR-XXXX` code references found.")
        return 0
    for ref_id, locations in sorted(refs.items()):
        print(f"{ref_id}: {len(locations)} reference(s)")
        for loc in locations:
            print(f"  - {loc}")
    return 0


def _adr_log(manager: Any, args: argparse.Namespace) -> int:
    out = getattr(args, "output", None)
    log_md = manager.generate_decision_log(output_path=out)
    if out is not None:
        print_success(f"Decision log written to {out}")
    else:
        print(log_md)
    return 0


def adr_command(args: argparse.Namespace) -> int:
    """Manage Architecture Decision Records (EVO-018)."""
    from product_value_system.adr.manager import ADRManager

    action = getattr(args, "adr_action", None) or "list"
    manager = ADRManager(adr_dir=getattr(args, "adr_dir", None) or Path("docs/adr"))
    if action in {"supersede", "accept", "deprecate"}:
        return _adr_status_transition(manager, args, action)
    if action == "graph":
        print(manager.build_decision_graph())
        return 0
    handlers = {
        "new": _adr_new,
        "list": _adr_list,
        "show": _adr_show,
        "search": _adr_search,
        "log": _adr_log,
        "scan-code": _adr_scan_code,
    }
    handler = handlers.get(action)
    if handler is None:
        print_error(f"Unknown adr action: {action}")
        return 1
    return handler(manager, args)


def _spec_new(args: argparse.Namespace) -> int:
    from product_value_system.spec_kit import SpecManager

    try:
        manager = SpecManager(spec_dir=args.spec_dir)
        variables: dict[str, str] = {
            "USER_ROLE": str(args.role),
            "METHOD": str(args.method).upper(),
            "CATEGORY": str(args.category),
        }
        for attr, key in (("goal", "GOAL"), ("benefit", "BENEFIT"), ("api_path", "PATH")):
            if getattr(args, attr, None):
                variables[key] = str(getattr(args, attr))
        created_path = manager.create(
            args.template_type,
            title=args.title,
            spec_id=getattr(args, "spec_id", None),
            variables=variables,
            output_path=getattr(args, "output", None),
        )
        print_success(f"Created specification: {created_path}")
        return 0
    except Exception as exc:
        print_error(f"Failed to create specification: {exc}")
        return 1


def _spec_validate(args: argparse.Namespace) -> int:
    from product_value_system.spec_kit import SpecManager

    target = Path(args.target)
    if not target.exists():
        print_error(f"Specification path not found: {target}")
        return 1
    manager = SpecManager()
    min_score = float(getattr(args, "min_score", 0.0))
    if target.is_file():
        res = manager.validate(target, spec_type=getattr(args, "spec_type", None))
        passed = res.valid and res.score >= min_score
        print(
            f"Spec validation {'PASSED' if passed else 'FAILED'} "
            f"({res.spec_type}, Score: {res.score:.0f}/100)"
        )
        for issue in res.issues:
            print(
                f"  [{issue.severity.upper()}] ({issue.location}) {issue.message} "
                f"— {issue.suggestion}"
            )
        return 0 if passed else 1
    results = manager.validate_directory(target)
    all_passed = True
    for file_str, res in results.items():
        ok = res.valid and res.score >= min_score
        all_passed = all_passed and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {file_str} ({res.spec_type}, {res.score:.0f}/100)")
    return 0 if all_passed else 1


def _spec_trace(args: argparse.Namespace) -> int:
    from product_value_system.spec_kit import SpecManager

    links = SpecManager(project_root=args.root).trace(args.spec_id)
    print(f"{args.spec_id} referenced in ({len(links)} total):")
    for label, kind in (("Code", "code"), ("Tests", "test")):
        print(f"  {label}:")
        for lnk in [item for item in links if item.target_type == kind]:
            print(f"    - {lnk.target_path}:{lnk.line_number} ({lnk.context})")
    return 0


def _spec_coverage(args: argparse.Namespace) -> int:
    from product_value_system.spec_kit import SpecManager

    report = SpecManager(spec_dir=args.spec_dir, project_root=args.root).coverage(args.spec_dir)
    if getattr(args, "format", "text") == "json":
        print(json.dumps(report, indent=2))
        return 0
    print("\nTraceability Coverage Report")
    print("=" * 50)
    print(f"Total specs:       {report['total_specs']}")
    print(f"Specs with code:   {report['specs_with_code']}")
    print(f"Specs with tests:  {report['specs_with_tests']}")
    print(f"Orphaned specs:    {len(report['orphaned_specs'])}")
    for orphan in report["orphaned_specs"]:
        print(f"  - {orphan}")
    print(f"Overall coverage:  {report['coverage_percentage']:.1f}%")
    return 0


def _spec_export(args: argparse.Namespace) -> int:
    from product_value_system.spec_kit import SpecManager

    SpecManager(spec_dir=args.spec_dir, project_root=args.root).export_docs(
        directory=args.spec_dir, output_path=args.output
    )
    print_success(f"Exported specification catalog to {args.output}")
    return 0


def spec_command(args: argparse.Namespace) -> int:
    """Execute Spec-Kit template, validation, traceability, and export commands (EVO-020)."""
    action = getattr(args, "spec_action", None)
    if not action:
        print_error("Specify a spec subcommand: new, validate, trace, coverage, or export")
        return 1
    handlers = {
        "new": _spec_new,
        "validate": _spec_validate,
        "trace": _spec_trace,
        "coverage": _spec_coverage,
        "export": _spec_export,
    }
    handler = handlers.get(action)
    if handler is None:
        print_error(f"Unknown spec action: {action}")
        return 1
    return handler(args)


def _resolve_synthesis_json_files(targets: list[str]) -> list[Path]:
    """Resolve file paths, directories, or glob patterns to synthesis JSON files."""
    import glob

    resolved: list[Path] = []
    seen: set[Path] = set()
    for raw in targets:
        candidate = Path(raw)
        matches: list[Path] = []
        if candidate.is_dir():
            matches = sorted(candidate.glob("*.json"))
        elif candidate.is_file():
            matches = [candidate]
        else:
            matches = sorted(Path(p) for p in glob.glob(raw) if Path(p).is_file())
        for path in matches:
            abs_p = path.resolve()
            if abs_p not in seen:
                seen.add(abs_p)
                resolved.append(path)
    return resolved


def _interview_synthesize(synthesizer: Any, args: argparse.Namespace) -> int:
    from product_value_system.discovery import export_insights

    transcript_path = Path(args.transcript)
    if not transcript_path.exists():
        print_error(f"Transcript file not found: {transcript_path}")
        return 1
    insights = asyncio.run(
        synthesizer.synthesize(transcript_path, interview_id=getattr(args, "interview_id", None))
    )
    print(f"\nInterview Synthesis: {insights.interview_id}")
    print("=" * 60)
    print(f"Pain Points ({len(insights.pain_points)}):")
    for idx, pp in enumerate(insights.pain_points, start=1):
        print(f"  {idx}. [{pp.severity.value.upper()}] {pp.description} ({pp.confidence:.0%})")
        if pp.quotes:
            print(f'     "{pp.quotes[0]}"')
    print(f"\nJobs-to-be-Done ({len(insights.jobs_to_be_done)}):")
    for idx, jtbd in enumerate(insights.jobs_to_be_done, start=1):
        print(f"  {idx}. {jtbd.job}")
        print(f"     Current solution: {jtbd.current_solution}")
    print(f"\nKey Quotes ({len(insights.quotes)}):")
    for q in insights.quotes:
        print(f'  - "{q.text}" ({q.timestamp}, {q.speaker})')
    print(f"\nThemes: {', '.join(insights.themes)}")
    redacted_total = sum(insights.redaction_counts.values())
    if redacted_total > 0:
        print(f"PII Redacted: {redacted_total} item(s) ({insights.redaction_counts})")
    rendered = export_insights(insights, fmt=getattr(args, "format", "json"))
    out_path = getattr(args, "output", None)
    if out_path is not None:
        out_file = Path(out_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(rendered, encoding="utf-8")
        print_success(f"Synthesis saved to: {out_file}")
    return 0


def _interview_synthesize_batch(synthesizer: Any, args: argparse.Namespace) -> int:
    directory = Path(args.directory)
    if not directory.is_dir():
        print_error(f"Transcript directory not found: {directory}")
        return 1
    output_dir = getattr(args, "output", None) or Path("analysis")
    batch = asyncio.run(
        synthesizer.synthesize_batch(
            directory, output_dir=output_dir, export_format=getattr(args, "format", "json")
        )
    )
    print_success(f"Synthesized {len(batch)} interview(s) from {directory} -> {output_dir}")
    return 0


def _interview_cluster_themes(synthesizer: Any, args: argparse.Namespace) -> int:
    from product_value_system.discovery import (
        InterviewInsights,
        OpportunityMap,
        export_clustered_themes,
    )

    files = _resolve_synthesis_json_files(list(args.files))
    if not files:
        print_error("No synthesis JSON files found matching inputs.")
        return 1
    insights_list = [
        InterviewInsights.from_dict(json.loads(p.read_text(encoding="utf-8"))) for p in files
    ]
    themes = asyncio.run(
        synthesizer.cluster_themes(
            insights_list,
            similarity_threshold=float(getattr(args, "threshold", 0.7)),
            min_samples=int(getattr(args, "min_samples", 2)),
            include_unclustered=bool(getattr(args, "include_unclustered", False)),
        )
    )
    rendered = export_clustered_themes(
        themes, total_interviews=len(insights_list), fmt=getattr(args, "format", "markdown")
    )
    print(rendered)
    if getattr(args, "output", None) is not None:
        out_file = Path(args.output)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(rendered, encoding="utf-8")
        print_success(f"Clustered themes saved to: {out_file}")
    if getattr(args, "opportunity_map", None) is not None:
        omap = OpportunityMap()
        omap.populate_from_themes(themes)
        omap.save(args.opportunity_map)
        print_success(
            f"Populated Opportunity Map with {len(omap.opportunities)} opportunity(ies): "
            f"{args.opportunity_map}"
        )
    return 0


def _interview_export(_synthesizer: Any, args: argparse.Namespace) -> int:
    from product_value_system.discovery import InterviewInsights, export_insights

    src = Path(args.synthesis_file)
    if not src.exists():
        print_error(f"Synthesis JSON file not found: {src}")
        return 1
    insights = InterviewInsights.from_dict(json.loads(src.read_text(encoding="utf-8")))
    fmt = getattr(args, "format", "markdown")
    rendered = export_insights(insights, fmt=fmt)
    if getattr(args, "output", None) is not None:
        out_file = Path(args.output)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(rendered, encoding="utf-8")
        print_success(f"Exported {fmt} synthesis report to: {out_file}")
    else:
        print(rendered)
    return 0


def _interview_dashboard(_synthesizer: Any, args: argparse.Namespace) -> int:
    from product_value_system.discovery import InterviewInsights, SynthesisDashboard

    files = _resolve_synthesis_json_files(list(args.targets))
    if not files:
        print_error("No synthesis JSON files found.")
        return 1
    insights_list = [
        InterviewInsights.from_dict(json.loads(p.read_text(encoding="utf-8"))) for p in files
    ]
    snapshot = SynthesisDashboard().build_snapshot(insights_list)
    print(
        json.dumps(snapshot.to_dict(), indent=2)
        if getattr(args, "format", "markdown") == "json"
        else snapshot.to_markdown()
    )
    return 0


def interview_command(args: argparse.Namespace) -> int:
    """Synthesize customer interviews, cluster themes, export reports & dashboard (EVO-022)."""
    from product_value_system.discovery import InterviewSynthesizer

    action = getattr(args, "interview_action", None)
    handlers = {
        "synthesize": _interview_synthesize,
        "synthesize-batch": _interview_synthesize_batch,
        "cluster-themes": _interview_cluster_themes,
        "export": _interview_export,
        "dashboard": _interview_dashboard,
    }
    handler = handlers.get(action or "")
    if handler is None:
        print_error(f"Unknown interview action: {action}")
        return 1
    return handler(InterviewSynthesizer(), args)


def _expand_file_args(raw_items: list[str] | None) -> list[Path]:
    """Expand explicit file paths, directories, or glob patterns."""
    import glob

    if not raw_items:
        return []
    resolved: list[Path] = []
    seen: set[Path] = set()
    for raw in raw_items:
        p = Path(raw)
        if p.is_dir():
            candidates = sorted(f for f in p.iterdir() if f.is_file())
        elif p.is_file():
            candidates = [p]
        else:
            candidates = sorted(Path(m) for m in glob.glob(raw) if Path(m).is_file())
        for item in candidates:
            abs_item = item.resolve()
            if abs_item not in seen:
                seen.add(abs_item)
                resolved.append(item)
    return resolved


def _print_evidence_report(report: Any) -> None:
    """Print evidence claims, contradictions, gaps, and recommendations."""
    print(f"\nEvidence Synthesis: {report.topic}")
    print("=" * 60)
    print(f"Claims ({len(report.claims)}):")
    for idx, claim in enumerate(report.claims, start=1):
        print(f"  {idx}. {claim.statement}")
        print(
            f"     Confidence: {claim.overall_confidence:.2f} | "
            f"Agreement: {claim.agreement_score:.0%}"
        )
        print(f"     Provenance: {claim.provenance}")
    if report.contradictions:
        print(f"\nContradictions ({len(report.contradictions)}):")
        for c in report.contradictions:
            flag = " [HUMAN REVIEW]" if c.get("requires_human_review") else ""
            sev = float(c.get("severity", 0.0))
            print(f"  - Severity {sev:.2f}{flag}: {c.get('explanation', '')}")
    if report.evidence_gaps:
        print("\nEvidence Gaps:")
        for gap in report.evidence_gaps:
            print(f"  - {gap}")
    if report.recommendations:
        print("\nRecommendations:")
        for rec in report.recommendations:
            print(f"  - {rec}")


def _evidence_synthesize(args: argparse.Namespace) -> int:
    from product_value_system.evidence import (
        EvidenceSynthesisAgent,
        render_synthesis_json,
        render_synthesis_markdown,
    )

    tickets_arg = getattr(args, "tickets", None)
    analytics_arg = getattr(args, "analytics", None)
    if tickets_arg is not None and not Path(tickets_arg).exists():
        print_error(f"Support tickets file not found: {tickets_arg}")
        return 1
    if analytics_arg is not None and not Path(analytics_arg).exists():
        print_error(f"Analytics file not found: {analytics_arg}")
        return 1

    agent = EvidenceSynthesisAgent()
    report = asyncio.run(
        agent.synthesize_sources(
            topic=args.topic,
            interview_files=_expand_file_args(getattr(args, "interviews", None)),
            ticket_file=tickets_arg,
            analytics=analytics_arg,
            research_docs=_expand_file_args(getattr(args, "research", None)),
            urls=list(getattr(args, "urls", None) or []),
            similarity_threshold=float(getattr(args, "threshold", 0.7)),
        )
    )
    _print_evidence_report(report)
    output_path = getattr(args, "output", None)
    if output_path is not None:
        saved = agent.save_report(report, output_path, fmt=getattr(args, "format", None))
        print_success(f"Synthesis report saved to: {saved}")
    elif getattr(args, "format", None) == "json":
        print(render_synthesis_json(report))
    elif getattr(args, "format", None) == "markdown":
        print(render_synthesis_markdown(report))
    if getattr(args, "network_html", None) is not None:
        saved_html = agent.save_network_html(report, args.network_html)
        print_success(f"Evidence network HTML saved to: {saved_html}")
    return 0


def _evidence_visualize(args: argparse.Namespace) -> int:
    from product_value_system.evidence import (
        SynthesisReport,
        render_evidence_network_html,
        render_evidence_network_mermaid,
    )

    src = Path(args.synthesis_file)
    if not src.exists():
        print_error(f"Synthesis JSON file not found: {src}")
        return 1
    report = SynthesisReport.from_dict(json.loads(src.read_text(encoding="utf-8")))
    fmt = getattr(args, "format", "html")
    out_path = getattr(args, "output", None)
    if fmt == "mermaid":
        rendered = render_evidence_network_mermaid(report)
        if out_path is not None:
            Path(out_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_path).write_text(rendered, encoding="utf-8")
            print_success(f"Mermaid network diagram saved to: {out_path}")
        else:
            print(rendered)
        return 0
    target = Path(out_path) if out_path is not None else Path("evidence-network.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_evidence_network_html(report), encoding="utf-8")
    print_success(f"Interactive evidence network saved to: {target}")
    return 0


def evidence_command(args: argparse.Namespace) -> int:
    """Synthesize multi-source evidence and visualize claim-to-source networks (EVO-023)."""
    action = getattr(args, "evidence_action", None)
    handlers = {"synthesize": _evidence_synthesize, "visualize": _evidence_visualize}
    handler = handlers.get(action or "")
    if handler is None:
        print_error(f"Unknown evidence action: {action}")
        return 1
    return handler(args)
