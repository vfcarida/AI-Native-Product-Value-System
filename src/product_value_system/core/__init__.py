"""Core stdlib-only domain ports and edition boundaries for AI-Native Product Value System."""

from __future__ import annotations

from product_value_system.core.ports import (
    ENTERPRISE_SEAM_CAPABILITIES,
    OPEN_CORE_CAPABILITIES,
    AuditPort,
    AuthPort,
    EditionConfig,
    EditionType,
    PolicyPort,
    get_edition_capabilities,
)

__all__ = [
    "ENTERPRISE_SEAM_CAPABILITIES",
    "OPEN_CORE_CAPABILITIES",
    "AuditPort",
    "AuthPort",
    "EditionConfig",
    "EditionType",
    "PolicyPort",
    "get_edition_capabilities",
]
