"""Canonical Specialist Agent Catalog shared across Protocols and Governance.

Defines pure-stdlib immutable descriptors for the platform's specialist agents so
both :mod:`product_value_system.protocols.a2a` (A2A Agent Cards) and
:mod:`product_value_system.compliance.ai_governance` (EU AI Act Annex IV risk
cards) consume a single source of truth without creating a ``compliance <-> protocols``
import cycle.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentSkillDescriptor:
    """Discoverable specialist skill metadata."""

    id: str
    name: str
    description: str
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpecialistAgentDescriptor:
    """Canonical specialist agent descriptor shared across protocols and compliance."""

    name: str
    description: str
    skills: tuple[AgentSkillDescriptor, ...] = ()


DEFAULT_SPECIALIST_AGENTS: tuple[SpecialistAgentDescriptor, ...] = (
    SpecialistAgentDescriptor(
        name="discovery-agent",
        description="Synthesizes product problems, customer evidence, and opportunity maps.",
        skills=(
            AgentSkillDescriptor(
                id="problem-discovery",
                name="Problem Discovery & Evidence Synthesis",
                description=(
                    "Analyze business problems and synthesize structured opportunity trees."
                ),
                tags=("pdlc", "discovery", "evidence"),
            ),
        ),
    ),
    SpecialistAgentDescriptor(
        name="specification-agent",
        description="Authors executable YAML/JSON specifications with acceptance criteria.",
        skills=(
            AgentSkillDescriptor(
                id="executable-spec",
                name="Executable Specification Authoring",
                description="Generate contract-validated specifications and acceptance tests.",
                tags=("sdd", "specification", "contracts"),
            ),
        ),
    ),
    SpecialistAgentDescriptor(
        name="architecture-review-agent",
        description="Reviews system architecture, boundaries, and ADR compliance.",
        skills=(
            AgentSkillDescriptor(
                id="architecture-review",
                name="Architecture & ADR Review",
                description="Evaluate technical designs against ADRs and coupling invariants.",
                tags=("architecture", "review", "adr"),
            ),
        ),
    ),
    SpecialistAgentDescriptor(
        name="security-review-agent",
        description="Performs OWASP, Cedar policy, and secret-hygiene security reviews.",
        skills=(
            AgentSkillDescriptor(
                id="security-review",
                name="Security & Policy Review",
                description="Inspect designs and artifacts for OWASP and policy violations.",
                tags=("security", "owasp", "cedar"),
            ),
        ),
    ),
    SpecialistAgentDescriptor(
        name="build-agent",
        description="Iteratively builds, tests in sandbox, and repairs code with unified diffs.",
        skills=(
            AgentSkillDescriptor(
                id="react-sandbox-build",
                name="Iterative ReAct Sandbox Implementation",
                description="Generate code, execute pytest in sandbox, and iterate until passing.",
                tags=("sdlc", "build", "sandbox", "tdd"),
            ),
        ),
    ),
    SpecialistAgentDescriptor(
        name="brownfield-agent",
        description="Analyzes legacy Git hotspots and generates Strangler Fig plans.",
        skills=(
            AgentSkillDescriptor(
                id="brownfield-modernization",
                name="Brownfield Hotspot & Strangler Fig Analysis",
                description="Identify churn hotspots and safe strangler modernization boundaries.",
                tags=("brownfield", "git", "strangler-fig"),
            ),
        ),
    ),
    SpecialistAgentDescriptor(
        name="measurement-agent",
        description="Measures post-release business outcomes, experiments, and drift.",
        skills=(
            AgentSkillDescriptor(
                id="outcome-measurement",
                name="Outcome & Experiment Measurement",
                description="Track product outcomes and close the PDLC learning loop.",
                tags=("measurement", "experiments", "outcomes"),
            ),
        ),
    ),
)

__all__ = [
    "DEFAULT_SPECIALIST_AGENTS",
    "AgentSkillDescriptor",
    "SpecialistAgentDescriptor",
]
