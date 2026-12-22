"""
Modular Phase-2 & Diagnostics CLI subcommands following clig.dev guidelines (Round 13):
- ``pvs doctor``: Environment, 12 YAML config contracts, Cedar policy & schema health checks
- ``pvs route``: Complexity-aware LLM model routing decision inspector (EVO-026)
- ``pvs brownfield``: Git history hotspots + optional Strangler Fig boundary plan (EVO-030/031)
- ``pvs devx``: Privacy-preserving SPACE / DORA DevX configuration & snapshot inspector (EVO-032)

All subcommands support ``--json`` machine-readable stdout output and semantic exit codes:
  0 = success, 1 = general error, 6 = health/diagnostic check failure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.brownfield import BoundaryAnalyzer, GitAnalyzer
from product_value_system.metrics import DevXTracker, SPACECalculator
from product_value_system.observability.structured_logging import run_system_diagnostics
from product_value_system.routing import ModelRouter

EXIT_OK = 0
EXIT_HEALTH_FAILURE = 6


def register_p2_subparsers(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``doctor``, ``route``, ``brownfield``, and ``devx`` subcommands."""
    # 1. pvs doctor
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Run environment, YAML config, Cedar policy, and JSON schema diagnostics",
    )
    doctor_parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path("."),
        help="Repository root directory to inspect (default: current directory)",
    )
    doctor_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON diagnostics to stdout",
    )

    # 2. pvs route
    route_parser = subparsers.add_parser(
        "route",
        help="Classify prompt complexity and inspect FinOps model routing decision (EVO-026)",
    )
    route_parser.add_argument("--prompt", required=True, help="Prompt text to classify and route")
    route_parser.add_argument(
        "--task-type",
        default=None,
        help="Optional task type hint (e.g. format_conversion, code_review, architecture_design)",
    )
    route_parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/routing.yaml"),
        help="Path to routing YAML configuration",
    )
    route_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON routing decision",
    )

    # 3. pvs brownfield
    bf_parser = subparsers.add_parser(
        "brownfield",
        help="Analyze git hotspots & optional Strangler Fig boundaries (EVO-030/031)",
    )
    bf_parser.add_argument(
        "--repo",
        type=Path,
        default=Path("."),
        help="Path to git repository to analyze (default: current directory)",
    )
    bf_parser.add_argument(
        "--days",
        type=int,
        default=90,
        help="Git history lookback window in days (default: 90)",
    )
    bf_parser.add_argument(
        "--strangler",
        action="store_true",
        help="Include Strangler Fig module boundary & modularity Q analysis",
    )
    bf_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON report",
    )

    # 4. pvs devx
    devx_parser = subparsers.add_parser(
        "devx",
        help="Inspect SPACE/DORA DevX tracking configuration & privacy posture (EVO-032)",
    )
    devx_parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/metrics.yaml"),
        help="Path to DevX metrics YAML configuration",
    )
    devx_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON snapshot",
    )

    # 5. pvs serve (Production ASGI Control Plane server — EVO-P3-01)
    serve_parser = subparsers.add_parser(
        "serve",
        help="Run the production ASGI Control Plane, Health, Metrics, Audit & DevX API server",
    )
    serve_parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    serve_parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    serve_parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Number of Uvicorn worker processes (default: 1)",
    )
    serve_parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload for local development",
    )

    # 5b. pvs worker (Dedicated Durable / Temporal Worker — v3.3.0)
    worker_parser = subparsers.add_parser(
        "worker",
        help="Run a dedicated Value Stream background worker (Temporal.io or local DB queue)",
    )
    worker_parser.add_argument(
        "--engine",
        choices=["local", "temporal"],
        default=None,
        help="Workflow engine backend (default: PVS_WORKFLOW_ENGINE or 'local')",
    )
    worker_parser.add_argument(
        "--executor",
        choices=["mock", "live", "orchestrated"],
        default=None,
        help="Stage executor mode (default: PVS_WORKER_EXECUTOR or 'orchestrated')",
    )
    worker_parser.add_argument(
        "--provider",
        default=None,
        help="LLM provider (auto, bedrock, anthropic, openai, gemini, mock)",
    )
    worker_parser.add_argument(
        "--temporal-address",
        default=None,
        help="Temporal server gRPC target host (default: TEMPORAL_ADDRESS or localhost:7233)",
    )
    worker_parser.add_argument(
        "--temporal-namespace",
        default=None,
        help="Temporal namespace (default: TEMPORAL_NAMESPACE or 'default')",
    )
    worker_parser.add_argument(
        "--task-queue",
        default=None,
        help="Temporal task queue name (default: TEMPORAL_TASK_QUEUE or 'pvs-value-stream')",
    )
    worker_parser.add_argument(
        "--once",
        action="store_true",
        help="Process at most one pending local job and exit (useful for CronJobs/testing)",
    )

    # 6. pvs governance export (EU AI Act + NIST AI RMF Governance Pack — EVO-P3-20)
    gov_parser = subparsers.add_parser(
        "governance",
        help="Generate EU AI Act + NIST AI RMF compliance & risk audit packs (EVO-P3-20)",
    )
    gov_sub = gov_parser.add_subparsers(dest="governance_action")
    gov_export = gov_sub.add_parser(
        "export",
        help="Export quarterly AI Governance Audit Pack (JSON or Markdown)",
    )
    gov_export.add_argument(
        "--format",
        choices=["json", "markdown"],
        default="json",
        help="Output format (default: json)",
    )
    gov_export.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional file path to write the governance pack (defaults to stdout)",
    )
    gov_export.add_argument(
        "--repo-root",
        type=Path,
        default=Path("."),
        help="Repository root directory to inspect (default: current directory)",
    )
    gov_export.add_argument(
        "--include-redteam",
        action="store_true",
        help="Execute live OWASP ASI01-ASI10 red-team gate and embed results",
    )

    # 7. pvs ops (Executable PROD-015 GameDay, DR Drill & DORA AI Baseline — v3.0)
    ops_parser = subparsers.add_parser(
        "ops",
        help="Run executable PROD-015 Chaos GameDays, DR drills, and DORA AI baselines",
    )
    ops_sub = ops_parser.add_subparsers(dest="ops_action")

    gd_parser = ops_sub.add_parser(
        "gameday",
        help="Execute automated Chaos Engineering GameDay scenarios (GAMEDAY-001..004)",
    )
    gd_parser.add_argument(
        "--scenario",
        action="append",
        default=None,
        help="Specific GameDay scenario ID(s) to execute (defaults to all)",
    )
    gd_parser.add_argument(
        "--format",
        choices=["json", "markdown"],
        default="json",
        help="Report format (default: json)",
    )
    gd_parser.add_argument("--output", type=Path, default=None, help="Optional output file path")

    dr_parser = ops_sub.add_parser(
        "dr-drill",
        help="Execute non-destructive backup/restore & HMAC audit integrity DR drill",
    )
    dr_parser.add_argument(
        "--format",
        choices=["json", "markdown"],
        default="json",
        help="Report format (default: json)",
    )
    dr_parser.add_argument("--output", type=Path, default=None, help="Optional output file path")

    dora_parser = ops_sub.add_parser(
        "dora-baseline",
        help="Collect aggregate-only DORA AI 7-Capabilities & SPACE baseline snapshot",
    )
    dora_parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/metrics.yaml"),
        help="Path to DevX metrics YAML configuration",
    )
    dora_parser.add_argument(
        "--format",
        choices=["json", "markdown"],
        default="json",
        help="Report format (default: json)",
    )
    dora_parser.add_argument("--output", type=Path, default=None, help="Optional output file path")

    # 9. pvs mcp-serve (W10-02 — Omni MCP Gateway stdio / HTTP server)
    mcp_parser = subparsers.add_parser(
        "mcp-serve",
        help="Run the Cedar-governed Enterprise MCP Gateway over stdio or Streamable HTTP",
    )
    mcp_parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport mode (default: stdio)",
    )
    mcp_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind host for HTTP transport (default: 127.0.0.1)",
    )
    mcp_parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Bind port for HTTP transport (default: 8000)",
    )
    mcp_parser.add_argument(
        "--agent-name",
        default="discovery",
        help="Default Cedar agent principal for stdio MCP calls (default: discovery)",
    )
    mcp_parser.add_argument(
        "--tenant-id",
        default="default",
        help="Tenant ID bound to stdio MCP calls (default: default)",
    )
    mcp_parser.add_argument(
        "--progressive-only",
        action="store_true",
        help="Expose only Progressive Discovery meta-tools on tools/list",
    )

    # 10. pvs readiness (Wave 16 — 7-Pillar Repository Agent Readiness Grader)
    readiness_parser = subparsers.add_parser(
        "readiness",
        help="Grade repository across 7 Agent Readiness pillars (Levels 1-4)",
    )
    readiness_parser.add_argument(
        "--path",
        type=Path,
        default=Path("."),
        help="Repository root directory to scan (default: .)",
    )
    readiness_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        default=False,
        help="Emit machine-readable JSON readiness report",
    )

    # 11. pvs skill (Wave 17 — Versioned Skills & Context Tiles Registry CLI)
    skill_parser = subparsers.add_parser(
        "skill",
        help="Manage, lint, security-scan, eval, and install versioned Skills & Context Tiles",
    )
    skill_sub = skill_parser.add_subparsers(dest="skill_action")
    for act, desc in (
        ("list", "List in-repo & built-in Context Tiles"),
        ("lint", "Validate tile.json / SKILL.md structure, semver, and token budget"),
        ("scan", "Run OWASP prompt-injection, exfiltration, and secret scan on tiles"),
        ("eval", "Run empirical Baseline vs. With-Skill Task Eval on a tile"),
        ("install", "Install a curated Context Tile into .pvs/skills/ and pvs-skills.lock"),
    ):
        sp = skill_sub.add_parser(act, help=desc)
        if act in {"eval", "install"}:
            sp.add_argument("tile_name", help="Target tile slug name (e.g. fastapi-async-patterns)")
        if act == "install":
            sp.add_argument("--dry-run", action="store_true", dest="dry_run", default=False)
        sp.add_argument("--path", type=Path, default=Path("."), help="Repository root (default: .)")
        sp.add_argument("--json", action="store_true", dest="as_json", default=False)

    # 12. pvs exec (Wave 19 — Governed Headless CI & Multi-Harness BYO Agent Execution)
    exec_parser = subparsers.add_parser(
        "exec",
        help="Run a governed headless task via PVS Native or BYO coding agent harness",
    )
    exec_parser.add_argument(
        "--harness",
        default="pvs-native",
        choices=["pvs-native", "claude-code", "codex", "cursor-cli", "antigravity"],
        help="Target federated agent harness (default: pvs-native)",
    )
    exec_parser.add_argument("--task", required=True, help="Task prompt/objective to execute")
    exec_parser.add_argument(
        "--paths",
        nargs="*",
        default=[],
        help="Optional target repository paths for Context X-Ray scoping",
    )
    exec_parser.add_argument(
        "--budget-usd",
        type=float,
        default=1.0,
        dest="budget_usd",
        help="Hard FinOps budget ceiling in USD (default: 1.0)",
    )
    exec_parser.add_argument(
        "--env",
        default="local_worktree",
        choices=["local_worktree", "cloud_microvm"],
        dest="environment",
        help="Execution isolation environment (default: local_worktree)",
    )
    exec_parser.add_argument(
        "--dry-run",
        action="store_true",
        dest="dry_run",
        default=False,
        help="Evaluate Cedar, FinOps & Context X-Ray without executing external mutations",
    )
    exec_parser.add_argument(
        "--path",
        type=Path,
        default=Path("."),
        help="Repository root directory (default: .)",
    )
    exec_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        default=False,
        help="Emit machine-readable JSON execution report",
    )


def doctor_command(args: argparse.Namespace) -> int:
    """Execute ``pvs doctor`` diagnostics."""
    report = run_system_diagnostics(args.repo_root)
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        status_banner = "HEALTHY" if report["healthy"] else "UNHEALTHY"
        print(f"PVS Doctor v{report['version']} — {status_banner}")
        for chk in report["checks"]:
            mark = "[OK]" if chk["ok"] else "[FAIL]"
            print(f"  {mark} {chk['name']}: {chk['detail']}")
    return EXIT_OK if report["healthy"] else EXIT_HEALTH_FAILURE


def route_command(args: argparse.Namespace) -> int:
    """Execute ``pvs route`` complexity classification & model selection."""
    cfg_path: Path = args.config
    router = ModelRouter.from_yaml(cfg_path) if cfg_path.is_file() else ModelRouter()
    messages = [Message(role=Role.USER, content=args.prompt)]
    decision = router.route(messages, task_type=args.task_type)
    payload = decision.to_dict()

    if args.as_json:
        print(json.dumps(payload, indent=2))
    else:
        tier = payload["complexity_level"]
        score = payload["complexity_score"]
        print(f"Complexity Tier : {tier} (score={score})")
        print(f"Selected Model  : {payload['provider']}/{payload['model']}")
        print(f"Est. Cost / 1K  : ${payload['estimated_cost_per_1k_tokens']:.6f}")
        print(f"Fallback Chain  : {', '.join(payload['fallback_models']) or 'none'}")
        print(f"Reasoning       : {payload['reasoning']}")
    return EXIT_OK


def brownfield_command(args: argparse.Namespace) -> int:
    """Execute ``pvs brownfield`` git hotspot & optional Strangler Fig analysis."""
    repo_path = Path(args.repo).resolve()
    lookback = max(1, int(args.days))
    analyzer = GitAnalyzer({"lookback_days": lookback, "max_commits_analyzed": 500})
    insights = asyncio.run(analyzer.analyze(repo_path))

    payload: dict[str, Any] = {
        "repo_path": str(repo_path),
        "days": lookback,
        "commits_analyzed": insights.total_commits,
        "analyzed_files": insights.analyzed_files,
        "hotspots": [h.to_dict() for h in insights.hotspots[:10]],
        "couplings": [c.to_dict() for c in insights.couplings[:10]],
    }

    if args.strangler:
        py_files = [
            p
            for p in repo_path.rglob("*.py")
            if ".git" not in p.parts and "__pycache__" not in p.parts
        ]
        code_structure: dict[str, dict[str, Any]] = {}
        for py_file in py_files[:500]:
            rel = py_file.relative_to(repo_path).as_posix()
            loc = len(py_file.read_text(encoding="utf-8", errors="ignore").splitlines())
            code_structure[rel] = {"loc": loc, "complexity": 3.0}
        boundary_analyzer = BoundaryAnalyzer()
        modules = boundary_analyzer.identify_modules(code_structure, repo_path=repo_path)
        payload["strangler_modules"] = [
            {
                "name": m.name,
                "file_count": len(m.file_paths),
                "lines_of_code": m.lines_of_code,
                "coupling_score": m.coupling_score,
                "complexity_score": m.complexity_score,
            }
            for m in modules[:10]
        ]

    if args.as_json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Brownfield Analysis: {repo_path} (last {lookback} days)")
        print(f"  Commits analyzed : {payload['commits_analyzed']}")
        print(f"  Files analyzed   : {payload['analyzed_files']}")
        print(f"  Hotspots found   : {len(payload['hotspots'])}")
        for item in payload["hotspots"][:5]:
            print(
                f"    - {item['file_path']} (score={item['hotspot_score']:.2f}, "
                f"commits={item['commit_count']})"
            )
        if args.strangler:
            print(f"  Identified modules: {len(payload.get('strangler_modules', []))}")
            for mod in payload.get("strangler_modules", [])[:5]:
                print(
                    f"    - {mod['name']} ({mod['file_count']} files, "
                    f"coupling={mod['coupling_score']:.2f})"
                )
    return EXIT_OK


def devx_command(args: argparse.Namespace) -> int:
    """Execute ``pvs devx`` privacy-preserving SPACE/DORA snapshot."""
    from prometheus_client import CollectorRegistry

    cfg_path: Path = args.config
    reg = CollectorRegistry()
    tracker = (
        DevXTracker.from_yaml(cfg_path, registry=reg)
        if cfg_path.is_file()
        else DevXTracker({"enabled": True}, registry=reg)
    )
    calc = SPACECalculator(tracker=tracker)
    space_scores = asyncio.run(calc.compute_space_scores())
    dora_dict = tracker.get_dora_metrics().to_dict()
    payload: dict[str, Any] = {
        "enabled": tracker.enabled,
        "aggregate_only": tracker.aggregate_only,
        "anonymize": tracker.anonymize,
        "space_scores": space_scores,
        "dora_metrics": dora_dict,
        "ai_effectiveness": tracker.get_ai_effectiveness(),
    }

    if args.as_json:
        print(json.dumps(payload, indent=2))
    else:
        print("DevX SPACE & DORA Posture (Non-Punitive Aggregate Telemetry)")
        print(f"  Enabled        : {payload['enabled']}")
        print(f"  Aggregate Only : {payload['aggregate_only']}")
        print(f"  Anonymize PII  : {payload['anonymize']}")
        print(f"  SPACE Overall  : {space_scores.get('overall', 0.0):.2f}")
        print(f"  DORA Tier      : {dora_dict.get('performance_tier', 'unknown')}")
    return EXIT_OK


def serve_command(args: argparse.Namespace) -> int:
    """Execute ``pvs serve`` to launch the production ASGI Control Plane server."""
    import sys

    try:
        import uvicorn
    except ImportError:
        print(
            "ERROR: uvicorn is required to run 'pvs serve'. "
            "Install with: pip install 'product-value-system[monitoring]'",
            file=sys.stderr,
        )
        return 1

    uvicorn.run(
        "product_value_system.api.app_factory:app",
        host=args.host,
        port=args.port,
        workers=args.workers,
        reload=args.reload,
    )
    return EXIT_OK


def worker_command(args: argparse.Namespace) -> int:
    """Execute ``pvs worker`` to run a dedicated durable Value Stream worker."""
    import os
    import sys

    engine = (
        (getattr(args, "engine", None) or os.environ.get("PVS_WORKFLOW_ENGINE", "local"))
        .strip()
        .lower()
    )
    executor_mode = (
        (getattr(args, "executor", None) or os.environ.get("PVS_WORKER_EXECUTOR", "orchestrated"))
        .strip()
        .lower()
    )
    provider = (
        (getattr(args, "provider", None) or os.environ.get("PVS_MODEL_PROVIDER", "auto"))
        .strip()
        .lower()
    )
    temporal_address = (
        getattr(args, "temporal_address", None)
        or os.environ.get("TEMPORAL_ADDRESS", "localhost:7233")
    ).strip()
    temporal_namespace = (
        getattr(args, "temporal_namespace", None) or os.environ.get("TEMPORAL_NAMESPACE", "default")
    ).strip()
    task_queue = (
        getattr(args, "task_queue", None)
        or os.environ.get("TEMPORAL_TASK_QUEUE", "pvs-value-stream")
    ).strip()
    once = bool(getattr(args, "once", False))

    from product_value_system.api.app_factory import (
        ProductionSettings,
        _build_finops_ledger_store,
        _build_job_queue,
        _build_platform_store,
        _build_run_store,
    )
    from product_value_system.api.worker import (
        DurableRunWorker,
        LiveAgentStageExecutor,
        RunEventBus,
        StageExecutor,
    )
    from product_value_system.finops.distributed_budget import DistributedFinOpsBudget
    from product_value_system.workflows.stage_runner import OrchestratedStageRunner

    cfg = ProductionSettings.from_env()
    store = _build_run_store(cfg.database_url)
    platform_store = _build_platform_store(cfg.database_url, store)
    job_queue = _build_job_queue(cfg.database_url, store)
    event_bus = RunEventBus(job_queue)
    finops = DistributedFinOpsBudget(
        ledger_store=_build_finops_ledger_store(cfg.database_url, store),
        platform_store=platform_store,
    )
    stage_exec: StageExecutor | None = None
    if executor_mode == "orchestrated":
        stage_exec = OrchestratedStageRunner(provider=provider)
    elif executor_mode == "live":
        stage_exec = LiveAgentStageExecutor(provider=provider)

    if engine == "temporal":
        try:
            from temporalio.client import Client
            from temporalio.worker import Worker
        except ImportError:
            print(
                "ERROR: temporalio is required to run 'pvs worker --engine temporal'. "
                "Install with: pip install 'product-value-system[temporal]'",
                file=sys.stderr,
            )
            return 1

        from product_value_system.workflows.activities import (
            ValueStreamActivities,
            bind_temporal_activities,
        )
        from product_value_system.workflows.value_stream_workflow import (
            build_temporal_workflow_class,
        )

        async def _run_temporal_worker() -> None:
            await store.initialize()
            await platform_store.initialize()
            await finops.initialize()
            await job_queue.initialize()
            try:
                api_key = os.environ.get("TEMPORAL_API_KEY") or None
                connect_kwargs: dict[str, Any] = {
                    "namespace": temporal_namespace,
                    "tls": bool(api_key),
                }
                if api_key:
                    connect_kwargs["api_key"] = api_key
                client = await Client.connect(temporal_address, **connect_kwargs)
                activities = ValueStreamActivities(
                    run_store=store,
                    event_bus=event_bus,
                    stage_executor=stage_exec,
                    finops_budget=finops,
                )
                wf_cls = build_temporal_workflow_class()
                worker_inst = Worker(
                    client,
                    task_queue=task_queue,
                    workflows=[wf_cls],
                    activities=bind_temporal_activities(activities),
                )
                print(
                    f"PVS Temporal worker listening on {temporal_address} "
                    f"(namespace={temporal_namespace}, task_queue={task_queue}, "
                    f"executor={executor_mode})"
                )
                await worker_inst.run()
            finally:
                await job_queue.close()
                await finops.close()
                await platform_store.close()
                await store.close()

        asyncio.run(_run_temporal_worker())
        return EXIT_OK

    async def _run_local_worker() -> None:
        await store.initialize()
        await platform_store.initialize()
        await finops.initialize()
        await job_queue.initialize()
        worker_inst = DurableRunWorker(
            run_store=store,
            job_queue=job_queue,
            event_bus=event_bus,
            stage_executor=stage_exec,
            finops_budget=finops,
        )
        try:
            if once:
                processed = await worker_inst.process_once()
                print(
                    json.dumps(
                        {
                            "engine": "local",
                            "executor": executor_mode,
                            "processed": processed,
                        }
                    )
                )
                return
            worker_inst.start()
            print(
                f"PVS local durable worker started (executor={executor_mode}, provider={provider})"
            )
            await asyncio.Event().wait()
        finally:
            await worker_inst.stop()
            await job_queue.close()
            await finops.close()
            await platform_store.close()
            await store.close()

    asyncio.run(_run_local_worker())
    return EXIT_OK


def governance_command(args: argparse.Namespace) -> int:
    """Execute ``pvs governance export`` for EU AI Act & NIST AI RMF packs."""
    import sys

    action = getattr(args, "governance_action", None)
    if action != "export":
        print(
            "Usage: pvs governance export [--format json|markdown] [--output PATH]",
            file=sys.stderr,
        )
        return 1

    from product_value_system.compliance.ai_governance import (
        EnterpriseGovernancePackGenerator,
    )
    from product_value_system.security.agentic_guardrails import AgenticRedTeamRunner

    async def _run() -> str:
        rt_report = (
            await AgenticRedTeamRunner().run_all()
            if getattr(args, "include_redteam", False)
            else None
        )
        gen = EnterpriseGovernancePackGenerator(repo_root=args.repo_root)
        pack = await gen.generate(redteam_report=rt_report)
        if args.format == "markdown":
            return pack.render_markdown()
        return json.dumps(pack.to_dict(), indent=2)

    rendered = asyncio.run(_run())
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"Governance audit pack written to {args.output}")
    else:
        print(rendered)
    return EXIT_OK


def ops_command(args: argparse.Namespace) -> int:
    """Execute ``pvs ops {gameday|dr-drill|dora-baseline}`` operational readiness drills."""
    import sys

    action = getattr(args, "ops_action", None)
    if action not in {"gameday", "dr-drill", "dora-baseline"}:
        print(
            "Usage: pvs ops {gameday|dr-drill|dora-baseline} [--format json|markdown]",
            file=sys.stderr,
        )
        return 1

    from product_value_system.operations.gameday_runner import (
        DORAAIBaselineCollector,
        DRDrillVerifier,
        GameDayScenarioRunner,
    )

    async def _execute() -> tuple[bool, str]:
        fmt = getattr(args, "format", "json")
        if action == "gameday":
            runner = GameDayScenarioRunner()
            gd_report = await runner.run_suite(scenario_ids=getattr(args, "scenario", None))
            text = (
                gd_report.render_markdown()
                if fmt == "markdown"
                else json.dumps(gd_report.to_dict(), indent=2)
            )
            return gd_report.overall_passed, text
        if action == "dr-drill":
            dr_report = await DRDrillVerifier().execute_drill()
            text = (
                dr_report.render_markdown()
                if fmt == "markdown"
                else json.dumps(dr_report.to_dict(), indent=2)
            )
            return dr_report.passed, text
        dora_report = await DORAAIBaselineCollector().collect(
            config_path=getattr(args, "config", None)
        )
        text = (
            dora_report.render_markdown()
            if fmt == "markdown"
            else json.dumps(dora_report.to_dict(), indent=2)
        )
        return True, text

    passed, rendered = asyncio.run(_execute())
    output_path: Path | None = getattr(args, "output", None)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered, encoding="utf-8")
        print(f"Operational drill report written to {output_path}")
    else:
        print(rendered)
    return EXIT_OK if passed else EXIT_HEALTH_FAILURE


def mcp_serve_command(args: argparse.Namespace) -> int:
    """Execute ``pvs mcp-serve`` over stdio or HTTP using the Enterprise ``MCPGateway``."""
    import sys

    transport = str(getattr(args, "transport", "stdio")).strip().lower()
    if transport == "http":
        import uvicorn

        uvicorn.run(
            "product_value_system.api.app_factory:create_production_app",
            host=str(getattr(args, "host", "127.0.0.1")),
            port=int(getattr(args, "port", 8000)),
            factory=True,
        )
        return EXIT_OK

    from product_value_system.harness.tools import ToolRegistry
    from product_value_system.policy.engine import PolicyEngine
    from product_value_system.protocols.mcp_gateway import MCPGateway

    registry = ToolRegistry(PolicyEngine())
    gateway = MCPGateway(
        registry,
        progressive_discovery_only=bool(getattr(args, "progressive_only", False)),
    )
    asyncio.run(
        gateway.serve_stdio(
            sys.stdin,
            sys.stdout,
            agent_name=str(getattr(args, "agent_name", "discovery")),
            tenant_id=str(getattr(args, "tenant_id", "default")),
        )
    )
    return EXIT_OK


def readiness_command(args: argparse.Namespace) -> int:
    """Execute ``pvs readiness`` 7-pillar Agent Readiness repository grader."""
    from product_value_system.fabric.readiness import RepositoryReadinessGrader

    target = Path(getattr(args, "path", Path(".")))
    report = RepositoryReadinessGrader().grade(target)
    if getattr(args, "as_json", False):
        print(json.dumps(report.to_dict(), indent=2))
        return EXIT_OK

    print(
        f"Agent Readiness [{report.repo_name}]: {report.overall_score}/100 "
        f"({report.maturity_label})"
    )
    for pillar in report.pillars:
        print(f"  - {pillar.title}: {pillar.score}/100 [{pillar.status}]")
    return EXIT_OK


def _collect_cli_tiles(repo_root: Path) -> list[Any]:
    """Merge discovered repo-local tiles with curated built-in Registry tiles."""
    from product_value_system.fabric.skill_registry import discover_repo_tiles, seed_default_tiles

    by_name = {t.name: t for t in seed_default_tiles("local")}
    for local_tile in discover_repo_tiles(repo_root, tenant_id="local"):
        by_name[local_tile.name] = local_tile
    return sorted(by_name.values(), key=lambda t: t.name)


def _skill_eval_or_install(args: argparse.Namespace, action: str, tiles: list[Any]) -> int:
    """Handle ``pvs skill eval <name>`` and ``pvs skill install <name>``."""
    from product_value_system.evaluation.skill_eval import SkillTaskEvaluator
    from product_value_system.fabric.skill_registry import install_tile_to_repo

    target_name = str(getattr(args, "tile_name", "")).strip().lower()
    tile = next((t for t in tiles if t.name == target_name), None)
    if tile is None:
        print(f"ERROR: Unknown tile '{target_name}'.")
        return 1

    if action == "eval":
        ev = SkillTaskEvaluator().evaluate(tile)
        if getattr(args, "as_json", False):
            print(json.dumps(ev.to_dict(), indent=2))
        else:
            print(
                f"Skill Eval [{tile.name} v{tile.version}]: baseline={ev.baseline_pass_rate:.1f}% "
                f"-> with_skill={ev.with_skill_pass_rate:.1f}% "
                f"(delta={ev.delta_success_pct:+.1f}%, verdict={ev.verdict})"
            )
        return EXIT_OK if ev.verdict == "approved" else EXIT_HEALTH_FAILURE

    res = install_tile_to_repo(
        tile, Path(getattr(args, "path", Path("."))), dry_run=bool(getattr(args, "dry_run", False))
    )
    if getattr(args, "as_json", False):
        print(json.dumps(res, indent=2))
    else:
        mode = "Preview" if res["dry_run"] else "Installed"
        print(f"{mode}: {tile.name}@{tile.version} -> {', '.join(res['files'])}")
    return EXIT_OK


def _skill_lint(tiles: list[Any], *, as_json: bool) -> int:
    """Handle ``pvs skill lint``."""
    from product_value_system.fabric.skill_registry import lint_skill_tile

    reports = [lint_skill_tile(t).to_dict() for t in tiles]
    all_ok = all(r["valid"] for r in reports)
    if as_json:
        print(json.dumps({"all_valid": all_ok, "reports": reports}, indent=2))
    else:
        for r in reports:
            print(f"  [{'OK' if r['valid'] else 'FAIL'}] {r['tile_name']}: {r['score']}/100")
    return EXIT_OK if all_ok else EXIT_HEALTH_FAILURE


def _skill_scan(tiles: list[Any], *, as_json: bool) -> int:
    """Handle ``pvs skill scan``."""
    from product_value_system.fabric.skill_registry import scan_skill_tile_security

    scans = [scan_skill_tile_security(t.instructions, tile_name=t.name).to_dict() for t in tiles]
    all_clean = all(s["clean"] for s in scans)
    if as_json:
        print(json.dumps({"all_clean": all_clean, "scans": scans}, indent=2))
    else:
        for s in scans:
            print(
                f"  [{'CLEAN' if s['clean'] else 'RISK'}] {s['tile_name']} "
                f"(risk={s['risk_level']}, findings={len(s['findings'])})"
            )
    return EXIT_OK if all_clean else EXIT_HEALTH_FAILURE


def skill_command(args: argparse.Namespace) -> int:
    """Execute ``pvs skill {list,lint,scan,eval,install}`` (Wave 17)."""
    action = str(getattr(args, "skill_action", None) or "list").strip().lower()
    tiles = _collect_cli_tiles(Path(getattr(args, "path", Path("."))))
    as_json = bool(getattr(args, "as_json", False))

    if action in {"eval", "install"}:
        return _skill_eval_or_install(args, action, tiles)
    if action == "lint":
        return _skill_lint(tiles, as_json=as_json)
    if action == "scan":
        return _skill_scan(tiles, as_json=as_json)

    if as_json:
        print(json.dumps({"count": len(tiles), "tiles": [t.to_dict() for t in tiles]}, indent=2))
    else:
        print(f"Context & Skills Registry ({len(tiles)} tiles):")
        for t in tiles:
            print(f"  - {t.name}@{t.version} [{t.kind}] ({t.status}) — {t.description[:72]}")
    return EXIT_OK


def exec_command(args: argparse.Namespace) -> int:
    """Execute ``pvs exec`` governed headless CI / BYO Agent harness runner (Wave 19)."""
    from product_value_system.fabric.harness_federation import (
        FederatedExecRequest,
        FederatedHarnessExecutor,
    )

    executor = FederatedHarnessExecutor()
    req = FederatedExecRequest(
        harness_id=str(getattr(args, "harness", "pvs-native")),
        task=str(getattr(args, "task", "")),
        target_paths=tuple(getattr(args, "paths", ()) or ()),
        budget_usd=float(getattr(args, "budget_usd", 1.0)),
        environment=str(getattr(args, "environment", "local_worktree")),
        dry_run=bool(getattr(args, "dry_run", False)),
    )
    result = asyncio.run(executor.execute(req, repo_root=Path(getattr(args, "path", Path(".")))))
    if getattr(args, "as_json", False):
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(
            f"pvs exec [{result.harness_id}] status={result.status} "
            f"cost=${result.estimated_cost_usd:.4f}/${result.budget_usd:.4f} "
            f"handoff={result.handoff_bundle.handoff_id} "
            f"({result.handoff_bundle.source_env} -> {result.handoff_bundle.target_env})"
        )
        for reason in result.blocking_reasons:
            print(f"  BLOCKED: {reason}")
    return int(result.exit_code)
