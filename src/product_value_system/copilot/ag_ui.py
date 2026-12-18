"""AG-UI Protocol event definitions and Server-Sent Events (SSE) serializer (Wave 11.1).

Implements lightweight, open Agent-User Interaction (AG-UI) streaming frames over
SSE so the Next.js portal can render live token deltas, tool-call indicators,
Memory proposals, Canvas artifact patches, and inline Generative UI cards.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


class AGUIEventType(str, Enum):
    """Typed AG-UI event names streamed over SSE to the web Co-Pilot."""

    RUN_STARTED = "run.started"
    CONTEXT_SNAPSHOT = "context.snapshot"
    TOOL_CALL_START = "tool.call.start"
    TOOL_CALL_RESULT = "tool.call.result"
    TEXT_DELTA = "text.delta"
    GENUI_CARD = "genui.card"
    ARTIFACT_PATCH = "artifact.patch"
    MEMORY_PROPOSAL = "memory.proposal"
    RUN_FINISHED = "run.finished"
    RUN_ERROR = "run.error"


@dataclass(frozen=True)
class AGUIEvent:
    """Single typed AG-UI streaming frame."""

    event_type: AGUIEventType
    payload: dict[str, Any] = field(default_factory=dict)
    seq: int = 0
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_sse(self) -> str:
        """Encode this event as an RFC 8895 Server-Sent Event frame."""
        envelope = {
            "type": self.event_type.value,
            "seq": self.seq,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }
        return f"event: {self.event_type.value}\ndata: {json.dumps(envelope, default=str)}\n\n"


def format_agui_sse(event_type: AGUIEventType, payload: dict[str, Any], seq: int = 0) -> str:
    """Convenience helper to format an AG-UI SSE frame in one call."""
    return AGUIEvent(event_type=event_type, payload=payload, seq=seq).to_sse()


__all__ = [
    "AGUIEvent",
    "AGUIEventType",
    "format_agui_sse",
]
