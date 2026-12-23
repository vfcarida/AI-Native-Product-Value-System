"""AI Fabric & Nested Factory Loops package (Wave 9.3 / Wave 10 — v5.0.0).

Provides lazy PEP 562 exports for Factory Config as Code, Inner Loop validation,
Autonomous Build Blueprints, Self-Healing CI, Read-Only AI Review Harness,
Risk-Gated Green Lane approval, and Merge Queue traffic shaping without adding
eager startup overhead to slim ASGI containers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system._lazy import resolve_lazy_export

if TYPE_CHECKING:
    from product_value_system.fabric.blueprint import (
        AutonomousBuildBlueprint,
        BlueprintNodeKind,
        BlueprintStepResult,
        BuildBlueprintResult,
    )
    from product_value_system.fabric.chatops_hitl import (
        ChatOpsDecisionEvent,
        ChatOpsNotificationReceipt,
        build_chatops_hitl_card,
        dispatch_chatops_notification,
        parse_chatops_command,
        verify_chatops_signature,
    )
    from product_value_system.fabric.config_as_code import (
        FactoryConfigLoader,
        FactoryRepoConfig,
        ResolvedFactoryContext,
        ReviewRuleConfig,
        SkillDefinition,
        SubdirectoryRule,
        ValidationCheckConfig,
    )
    from product_value_system.fabric.context_xray import (
        ContextXRayBuilder,
        ContextXRayReport,
        CostPerPRBreakdown,
        compute_cost_per_pr,
    )
    from product_value_system.fabric.green_lane import (
        GreenLaneDecision,
        GreenLaneEngine,
        GreenLaneInput,
        GreenLanePolicy,
    )
    from product_value_system.fabric.harness_federation import (
        BUILTIN_HARNESSES,
        FederatedExecRequest,
        FederatedExecResult,
        FederatedHarnessExecutor,
        HandoffBundle,
        HarnessDescriptor,
    )
    from product_value_system.fabric.initializer import (
        AI_PLAYBOOKS_CATALOG,
        FactoryInitializer,
        InitFactoryResult,
        RepoStackProfile,
        load_or_synthesize_factory_blueprint,
    )
    from product_value_system.fabric.inner_loop import (
        InnerLoopReport,
        InnerLoopValidator,
        ValidationCheckResult,
    )
    from product_value_system.fabric.live_connectors import (
        LiveDispatchReceipt,
        LiveRuleWriter,
        LiveSREConnector,
        LiveWorktreeHarnessRunner,
        RuleApplyResult,
        WorktreeExecOutput,
    )
    from product_value_system.fabric.merge_queue import (
        MergeQueueDecision,
        MergeQueueTrafficController,
        PRSizeClass,
        QueueAction,
        VerifiedMainState,
    )
    from product_value_system.fabric.mission_collab import (
        MissionCollaborationHub,
        MissionStreamEvent,
        PresenceParticipant,
    )
    from product_value_system.fabric.missions import (
        MissionRecord,
        PostgresMissionStore,
        SQLiteMissionStore,
    )
    from product_value_system.fabric.readiness import (
        PillarScore,
        ReadinessReport,
        RepositoryReadinessGrader,
    )
    from product_value_system.fabric.retrospective_engine import (
        PostgresRetrospectiveStore,
        RetrospectiveEngine,
        RuleProposalRecord,
        SQLiteRetrospectiveStore,
    )
    from product_value_system.fabric.review_harness import (
        ReadOnlyCodeToolBox,
        ReadOnlyReviewHarness,
        ReviewFeedbackRecord,
        ReviewHarnessBudget,
        ReviewHarnessFinding,
        ReviewHarnessReport,
    )
    from product_value_system.fabric.self_healing_ci import (
        CIFailureClassifier,
        FailureCategory,
        SelfHealingAttemptResult,
        SelfHealingCIController,
        SelfHealingInvariants,
        SelfHealingResult,
    )
    from product_value_system.fabric.shadow_middleware import (
        ShadowReplayMiddleware,
        invoke_live_shadow_probe,
        redact_shadow_payload,
    )
    from product_value_system.fabric.shadow_verifier import (
        MismatchCluster,
        PostgresShadowParityStore,
        ShadowDifferentialVerifier,
        ShadowParityReport,
        ShadowSampleInput,
        SQLiteShadowParityStore,
    )
    from product_value_system.fabric.skill_registry import (
        PostgresSkillRegistryStore,
        SkillEvalRunRecord,
        SkillTileRecord,
        SQLiteSkillRegistryStore,
        TileLintReport,
        TileSecurityScanReport,
        discover_repo_tiles,
        install_tile_to_repo,
        lint_skill_tile,
        scan_skill_tile_security,
    )
    from product_value_system.fabric.sre_agent import (
        AutonomousSREAgent,
        CVEAdvisoryInput,
        PostgresSREIncidentStore,
        SLOIncidentInput,
        SQLiteSREIncidentStore,
        SREIncidentRunRecord,
    )
    from product_value_system.fabric.verification_guards import (
        AntiShortcutGuard,
        AssertionIntegrityGuard,
        GuardViolation,
        VerificationGuardReport,
        VerificationGuardSuite,
    )
    from product_value_system.fabric.visual_proof import (
        VisualEvidenceBundler,
        VisualProofBundle,
        attach_visual_proof_to_milestone,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AutonomousBuildBlueprint": (
        "product_value_system.fabric.blueprint",
        "AutonomousBuildBlueprint",
    ),
    "BlueprintNodeKind": ("product_value_system.fabric.blueprint", "BlueprintNodeKind"),
    "BlueprintStepResult": ("product_value_system.fabric.blueprint", "BlueprintStepResult"),
    "BuildBlueprintResult": ("product_value_system.fabric.blueprint", "BuildBlueprintResult"),
    "CIFailureClassifier": ("product_value_system.fabric.self_healing_ci", "CIFailureClassifier"),
    "FactoryConfigLoader": ("product_value_system.fabric.config_as_code", "FactoryConfigLoader"),
    "FactoryRepoConfig": ("product_value_system.fabric.config_as_code", "FactoryRepoConfig"),
    "FailureCategory": ("product_value_system.fabric.self_healing_ci", "FailureCategory"),
    "GreenLaneDecision": ("product_value_system.fabric.green_lane", "GreenLaneDecision"),
    "GreenLaneEngine": ("product_value_system.fabric.green_lane", "GreenLaneEngine"),
    "GreenLaneInput": ("product_value_system.fabric.green_lane", "GreenLaneInput"),
    "GreenLanePolicy": ("product_value_system.fabric.green_lane", "GreenLanePolicy"),
    "InnerLoopReport": ("product_value_system.fabric.inner_loop", "InnerLoopReport"),
    "InnerLoopValidator": ("product_value_system.fabric.inner_loop", "InnerLoopValidator"),
    "MergeQueueDecision": ("product_value_system.fabric.merge_queue", "MergeQueueDecision"),
    "MergeQueueTrafficController": (
        "product_value_system.fabric.merge_queue",
        "MergeQueueTrafficController",
    ),
    "PRSizeClass": ("product_value_system.fabric.merge_queue", "PRSizeClass"),
    "QueueAction": ("product_value_system.fabric.merge_queue", "QueueAction"),
    "ReadOnlyCodeToolBox": ("product_value_system.fabric.review_harness", "ReadOnlyCodeToolBox"),
    "ReadOnlyReviewHarness": (
        "product_value_system.fabric.review_harness",
        "ReadOnlyReviewHarness",
    ),
    "ResolvedFactoryContext": (
        "product_value_system.fabric.config_as_code",
        "ResolvedFactoryContext",
    ),
    "ReviewFeedbackRecord": (
        "product_value_system.fabric.review_harness",
        "ReviewFeedbackRecord",
    ),
    "ReviewHarnessBudget": ("product_value_system.fabric.review_harness", "ReviewHarnessBudget"),
    "ReviewHarnessFinding": ("product_value_system.fabric.review_harness", "ReviewHarnessFinding"),
    "ReviewHarnessReport": ("product_value_system.fabric.review_harness", "ReviewHarnessReport"),
    "ReviewRuleConfig": ("product_value_system.fabric.config_as_code", "ReviewRuleConfig"),
    "SelfHealingAttemptResult": (
        "product_value_system.fabric.self_healing_ci",
        "SelfHealingAttemptResult",
    ),
    "SelfHealingCIController": (
        "product_value_system.fabric.self_healing_ci",
        "SelfHealingCIController",
    ),
    "SelfHealingInvariants": (
        "product_value_system.fabric.self_healing_ci",
        "SelfHealingInvariants",
    ),
    "SelfHealingResult": ("product_value_system.fabric.self_healing_ci", "SelfHealingResult"),
    "SkillDefinition": ("product_value_system.fabric.config_as_code", "SkillDefinition"),
    "SubdirectoryRule": ("product_value_system.fabric.config_as_code", "SubdirectoryRule"),
    "ValidationCheckConfig": (
        "product_value_system.fabric.config_as_code",
        "ValidationCheckConfig",
    ),
    "ValidationCheckResult": ("product_value_system.fabric.inner_loop", "ValidationCheckResult"),
    "VerifiedMainState": ("product_value_system.fabric.merge_queue", "VerifiedMainState"),
    "AI_PLAYBOOKS_CATALOG": ("product_value_system.fabric.initializer", "AI_PLAYBOOKS_CATALOG"),
    "ContextXRayBuilder": ("product_value_system.fabric.context_xray", "ContextXRayBuilder"),
    "ContextXRayReport": ("product_value_system.fabric.context_xray", "ContextXRayReport"),
    "CostPerPRBreakdown": ("product_value_system.fabric.context_xray", "CostPerPRBreakdown"),
    "FactoryInitializer": ("product_value_system.fabric.initializer", "FactoryInitializer"),
    "InitFactoryResult": ("product_value_system.fabric.initializer", "InitFactoryResult"),
    "PillarScore": ("product_value_system.fabric.readiness", "PillarScore"),
    "ReadinessReport": ("product_value_system.fabric.readiness", "ReadinessReport"),
    "RepoStackProfile": ("product_value_system.fabric.initializer", "RepoStackProfile"),
    "RepositoryReadinessGrader": (
        "product_value_system.fabric.readiness",
        "RepositoryReadinessGrader",
    ),
    "compute_cost_per_pr": ("product_value_system.fabric.context_xray", "compute_cost_per_pr"),
    "load_or_synthesize_factory_blueprint": (
        "product_value_system.fabric.initializer",
        "load_or_synthesize_factory_blueprint",
    ),
    "PostgresSkillRegistryStore": (
        "product_value_system.fabric.skill_registry",
        "PostgresSkillRegistryStore",
    ),
    "SQLiteSkillRegistryStore": (
        "product_value_system.fabric.skill_registry",
        "SQLiteSkillRegistryStore",
    ),
    "SkillEvalRunRecord": ("product_value_system.fabric.skill_registry", "SkillEvalRunRecord"),
    "SkillTileRecord": ("product_value_system.fabric.skill_registry", "SkillTileRecord"),
    "TileLintReport": ("product_value_system.fabric.skill_registry", "TileLintReport"),
    "TileSecurityScanReport": (
        "product_value_system.fabric.skill_registry",
        "TileSecurityScanReport",
    ),
    "discover_repo_tiles": ("product_value_system.fabric.skill_registry", "discover_repo_tiles"),
    "install_tile_to_repo": ("product_value_system.fabric.skill_registry", "install_tile_to_repo"),
    "lint_skill_tile": ("product_value_system.fabric.skill_registry", "lint_skill_tile"),
    "scan_skill_tile_security": (
        "product_value_system.fabric.skill_registry",
        "scan_skill_tile_security",
    ),
    "AntiShortcutGuard": (
        "product_value_system.fabric.verification_guards",
        "AntiShortcutGuard",
    ),
    "AssertionIntegrityGuard": (
        "product_value_system.fabric.verification_guards",
        "AssertionIntegrityGuard",
    ),
    "GuardViolation": ("product_value_system.fabric.verification_guards", "GuardViolation"),
    "VerificationGuardReport": (
        "product_value_system.fabric.verification_guards",
        "VerificationGuardReport",
    ),
    "VerificationGuardSuite": (
        "product_value_system.fabric.verification_guards",
        "VerificationGuardSuite",
    ),
    "MismatchCluster": ("product_value_system.fabric.shadow_verifier", "MismatchCluster"),
    "PostgresShadowParityStore": (
        "product_value_system.fabric.shadow_verifier",
        "PostgresShadowParityStore",
    ),
    "SQLiteShadowParityStore": (
        "product_value_system.fabric.shadow_verifier",
        "SQLiteShadowParityStore",
    ),
    "ShadowDifferentialVerifier": (
        "product_value_system.fabric.shadow_verifier",
        "ShadowDifferentialVerifier",
    ),
    "ShadowParityReport": ("product_value_system.fabric.shadow_verifier", "ShadowParityReport"),
    "ShadowSampleInput": ("product_value_system.fabric.shadow_verifier", "ShadowSampleInput"),
    "MissionRecord": ("product_value_system.fabric.missions", "MissionRecord"),
    "PostgresMissionStore": ("product_value_system.fabric.missions", "PostgresMissionStore"),
    "SQLiteMissionStore": ("product_value_system.fabric.missions", "SQLiteMissionStore"),
    "RetrospectiveEngine": (
        "product_value_system.fabric.retrospective_engine",
        "RetrospectiveEngine",
    ),
    "RuleProposalRecord": (
        "product_value_system.fabric.retrospective_engine",
        "RuleProposalRecord",
    ),
    "SQLiteRetrospectiveStore": (
        "product_value_system.fabric.retrospective_engine",
        "SQLiteRetrospectiveStore",
    ),
    "PostgresRetrospectiveStore": (
        "product_value_system.fabric.retrospective_engine",
        "PostgresRetrospectiveStore",
    ),
    "AutonomousSREAgent": ("product_value_system.fabric.sre_agent", "AutonomousSREAgent"),
    "CVEAdvisoryInput": ("product_value_system.fabric.sre_agent", "CVEAdvisoryInput"),
    "SLOIncidentInput": ("product_value_system.fabric.sre_agent", "SLOIncidentInput"),
    "SREIncidentRunRecord": ("product_value_system.fabric.sre_agent", "SREIncidentRunRecord"),
    "SQLiteSREIncidentStore": ("product_value_system.fabric.sre_agent", "SQLiteSREIncidentStore"),
    "PostgresSREIncidentStore": (
        "product_value_system.fabric.sre_agent",
        "PostgresSREIncidentStore",
    ),
    "BUILTIN_HARNESSES": ("product_value_system.fabric.harness_federation", "BUILTIN_HARNESSES"),
    "FederatedExecRequest": (
        "product_value_system.fabric.harness_federation",
        "FederatedExecRequest",
    ),
    "FederatedExecResult": (
        "product_value_system.fabric.harness_federation",
        "FederatedExecResult",
    ),
    "FederatedHarnessExecutor": (
        "product_value_system.fabric.harness_federation",
        "FederatedHarnessExecutor",
    ),
    "HandoffBundle": ("product_value_system.fabric.harness_federation", "HandoffBundle"),
    "HarnessDescriptor": ("product_value_system.fabric.harness_federation", "HarnessDescriptor"),
    "LiveDispatchReceipt": (
        "product_value_system.fabric.live_connectors",
        "LiveDispatchReceipt",
    ),
    "LiveRuleWriter": ("product_value_system.fabric.live_connectors", "LiveRuleWriter"),
    "LiveSREConnector": ("product_value_system.fabric.live_connectors", "LiveSREConnector"),
    "LiveWorktreeHarnessRunner": (
        "product_value_system.fabric.live_connectors",
        "LiveWorktreeHarnessRunner",
    ),
    "RuleApplyResult": ("product_value_system.fabric.live_connectors", "RuleApplyResult"),
    "WorktreeExecOutput": ("product_value_system.fabric.live_connectors", "WorktreeExecOutput"),
    "ShadowReplayMiddleware": (
        "product_value_system.fabric.shadow_middleware",
        "ShadowReplayMiddleware",
    ),
    "invoke_live_shadow_probe": (
        "product_value_system.fabric.shadow_middleware",
        "invoke_live_shadow_probe",
    ),
    "redact_shadow_payload": (
        "product_value_system.fabric.shadow_middleware",
        "redact_shadow_payload",
    ),
    "ChatOpsDecisionEvent": (
        "product_value_system.fabric.chatops_hitl",
        "ChatOpsDecisionEvent",
    ),
    "ChatOpsNotificationReceipt": (
        "product_value_system.fabric.chatops_hitl",
        "ChatOpsNotificationReceipt",
    ),
    "build_chatops_hitl_card": (
        "product_value_system.fabric.chatops_hitl",
        "build_chatops_hitl_card",
    ),
    "dispatch_chatops_notification": (
        "product_value_system.fabric.chatops_hitl",
        "dispatch_chatops_notification",
    ),
    "parse_chatops_command": (
        "product_value_system.fabric.chatops_hitl",
        "parse_chatops_command",
    ),
    "verify_chatops_signature": (
        "product_value_system.fabric.chatops_hitl",
        "verify_chatops_signature",
    ),
    "MissionCollaborationHub": (
        "product_value_system.fabric.mission_collab",
        "MissionCollaborationHub",
    ),
    "MissionStreamEvent": (
        "product_value_system.fabric.mission_collab",
        "MissionStreamEvent",
    ),
    "PresenceParticipant": (
        "product_value_system.fabric.mission_collab",
        "PresenceParticipant",
    ),
    "VisualEvidenceBundler": (
        "product_value_system.fabric.visual_proof",
        "VisualEvidenceBundler",
    ),
    "VisualProofBundle": (
        "product_value_system.fabric.visual_proof",
        "VisualProofBundle",
    ),
    "attach_visual_proof_to_milestone": (
        "product_value_system.fabric.visual_proof",
        "attach_visual_proof_to_milestone",
    ),
}


def __getattr__(name: str) -> Any:
    """Resolve exported AI Fabric symbols lazily on first attribute access."""
    return resolve_lazy_export(__name__, name, _LAZY_EXPORTS, globals())


def __dir__() -> list[str]:
    """Return sorted public AI Fabric exports for introspection and autocomplete."""
    return sorted(_LAZY_EXPORTS)


__all__ = [
    "AI_PLAYBOOKS_CATALOG",
    "AntiShortcutGuard",
    "AssertionIntegrityGuard",
    "AutonomousBuildBlueprint",
    "AutonomousSREAgent",
    "BUILTIN_HARNESSES",
    "BlueprintNodeKind",
    "BlueprintStepResult",
    "BuildBlueprintResult",
    "CIFailureClassifier",
    "CVEAdvisoryInput",
    "ChatOpsDecisionEvent",
    "ChatOpsNotificationReceipt",
    "ContextXRayBuilder",
    "ContextXRayReport",
    "CostPerPRBreakdown",
    "FactoryConfigLoader",
    "FactoryInitializer",
    "FactoryRepoConfig",
    "FailureCategory",
    "FederatedExecRequest",
    "FederatedExecResult",
    "FederatedHarnessExecutor",
    "GreenLaneDecision",
    "GreenLaneEngine",
    "GreenLaneInput",
    "GreenLanePolicy",
    "GuardViolation",
    "HandoffBundle",
    "HarnessDescriptor",
    "InitFactoryResult",
    "InnerLoopReport",
    "InnerLoopValidator",
    "LiveDispatchReceipt",
    "LiveRuleWriter",
    "LiveSREConnector",
    "LiveWorktreeHarnessRunner",
    "MergeQueueDecision",
    "MergeQueueTrafficController",
    "MismatchCluster",
    "MissionCollaborationHub",
    "MissionRecord",
    "MissionStreamEvent",
    "PRSizeClass",
    "PillarScore",
    "PostgresMissionStore",
    "PostgresRetrospectiveStore",
    "PostgresSREIncidentStore",
    "PostgresShadowParityStore",
    "PostgresSkillRegistryStore",
    "PresenceParticipant",
    "QueueAction",
    "ReadOnlyCodeToolBox",
    "ReadOnlyReviewHarness",
    "ReadinessReport",
    "RepoStackProfile",
    "RepositoryReadinessGrader",
    "ResolvedFactoryContext",
    "RetrospectiveEngine",
    "ReviewFeedbackRecord",
    "ReviewHarnessBudget",
    "ReviewHarnessFinding",
    "ReviewHarnessReport",
    "ReviewRuleConfig",
    "RuleApplyResult",
    "RuleProposalRecord",
    "SLOIncidentInput",
    "SQLiteMissionStore",
    "SQLiteRetrospectiveStore",
    "SQLiteSREIncidentStore",
    "SQLiteShadowParityStore",
    "SQLiteSkillRegistryStore",
    "SREIncidentRunRecord",
    "SelfHealingAttemptResult",
    "SelfHealingCIController",
    "SelfHealingInvariants",
    "SelfHealingResult",
    "ShadowDifferentialVerifier",
    "ShadowParityReport",
    "ShadowReplayMiddleware",
    "ShadowSampleInput",
    "SkillDefinition",
    "SkillEvalRunRecord",
    "SkillTileRecord",
    "SubdirectoryRule",
    "TileLintReport",
    "TileSecurityScanReport",
    "ValidationCheckConfig",
    "ValidationCheckResult",
    "VerificationGuardReport",
    "VerificationGuardSuite",
    "VerifiedMainState",
    "VisualEvidenceBundler",
    "VisualProofBundle",
    "WorktreeExecOutput",
    "attach_visual_proof_to_milestone",
    "build_chatops_hitl_card",
    "compute_cost_per_pr",
    "discover_repo_tiles",
    "dispatch_chatops_notification",
    "install_tile_to_repo",
    "invoke_live_shadow_probe",
    "lint_skill_tile",
    "load_or_synthesize_factory_blueprint",
    "parse_chatops_command",
    "redact_shadow_payload",
    "scan_skill_tile_security",
    "verify_chatops_signature",
]
