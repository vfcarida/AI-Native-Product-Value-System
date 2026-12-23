"""CaMeL-inspired provenance & capability guard breaking the Lethal Trifecta (OWASP ASI 2026).

Tracks whether an execution session has ingested untrusted external content
(``UNTRUSTED_EXTERNAL``) and blocks external write/exfiltration sinks unless an
independent human approver (non-self-approval) authorizes the action via HITL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ProvenanceLevel(str, Enum):
    """Data provenance tier attached to an agent or control-plane session."""

    TRUSTED_USER = "trusted_user"
    TRUSTED_SYSTEM = "trusted_system"
    UNTRUSTED_EXTERNAL = "untrusted_external"


class ExternalWriteSink(str, Enum):
    """High-impact external write or exfiltration sinks protected by the capability guard."""

    WEBHOOK_DISPATCH = "webhook_dispatch"
    GITHUB_PR_DISPATCH = "github_pr_dispatch"
    FLAGGER_ROLLBACK = "flagger_rollback"
    CHATOPS_NOTIFY = "chatops_notify"
    WORKSPACE_WRITE = "workspace_write"


@dataclass(frozen=True)
class TaintContext:
    """Immutable provenance & taint record carried across an agent session."""

    session_id: str
    initiator: str
    provenance: ProvenanceLevel = ProvenanceLevel.TRUSTED_USER
    tainted_sources: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_tainted(self) -> bool:
        """Return True when the session carries untrusted external provenance."""
        return (
            self.provenance == ProvenanceLevel.UNTRUSTED_EXTERNAL
            or len(self.tainted_sources) > 0
        )

    def mark_tainted(self, *, source: str, detail: str = "") -> TaintContext:
        """Return a new tainted ``TaintContext`` recording an untrusted external source."""
        label = f"{source}:{detail}" if detail else source
        return TaintContext(
            session_id=self.session_id,
            initiator=self.initiator,
            provenance=ProvenanceLevel.UNTRUSTED_EXTERNAL,
            tainted_sources=(*self.tainted_sources, label),
        )


@dataclass(frozen=True)
class CapabilityDecision:
    """Authorization decision returned by :class:`CapabilityGuard`."""

    allowed: bool
    reason: str
    sink: ExternalWriteSink
    provenance: ProvenanceLevel


class CapabilityGuard:
    """Runtime capability barrier enforcing provenance separation on external write sinks."""

    def authorize_sink(
        self,
        context: TaintContext,
        sink: ExternalWriteSink,
        *,
        hitl_approved: bool = False,
        hitl_approver: str = "",
    ) -> CapabilityDecision:
        """Evaluate whether ``context`` is permitted to invoke ``sink``.

        Untrusted-tainted sessions MUST present an explicit HITL approval from a
        distinct human approver (``hitl_approver != context.initiator``) before
        executing external write/exfiltration sinks.
        """
        if not context.is_tainted:
            return CapabilityDecision(
                allowed=True,
                reason="Trusted provenance permitted for sink execution",
                sink=sink,
                provenance=context.provenance,
            )

        if not hitl_approved:
            sources = ", ".join(context.tainted_sources[:3]) or "untrusted_external"
            return CapabilityDecision(
                allowed=False,
                reason=(
                    f"Blocked tainted session ({sources}) from invoking external write sink "
                    f"'{sink.value}' without explicit HITL approval"
                ),
                sink=sink,
                provenance=ProvenanceLevel.UNTRUSTED_EXTERNAL,
            )

        approver_norm = hitl_approver.strip().lower()
        initiator_norm = context.initiator.strip().lower()
        if not approver_norm or approver_norm == initiator_norm:
            return CapabilityDecision(
                allowed=False,
                reason=(
                    f"Blocked tainted sink '{sink.value}': self-approval or anonymous HITL "
                    "cannot clear UNTRUSTED_EXTERNAL provenance"
                ),
                sink=sink,
                provenance=ProvenanceLevel.UNTRUSTED_EXTERNAL,
            )

        return CapabilityDecision(
            allowed=True,
            reason=f"Tainted sink '{sink.value}' cleared by independent HITL approver",
            sink=sink,
            provenance=ProvenanceLevel.UNTRUSTED_EXTERNAL,
        )


__all__ = [
    "CapabilityDecision",
    "CapabilityGuard",
    "ExternalWriteSink",
    "ProvenanceLevel",
    "TaintContext",
]
