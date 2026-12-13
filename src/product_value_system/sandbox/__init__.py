"""
Sandbox security controls: network egress filtering, iptables chain management,
and DockerSandboxProvider facade (EVO-029).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from product_value_system.runtime.sandbox import (
    ExecutionResult,
    Sandbox,
    SandboxConfig,
    SandboxError,
    SandboxProvider,
    SandboxStatus,
)
from product_value_system.sandbox.iptables_manager import (
    CommandResult,
    IptablesError,
    IptablesManager,
    sanitize_chain_name,
    validate_chain_name,
)
from product_value_system.sandbox.network_filter import (
    DEFAULT_ALLOWLIST,
    AllowlistEntry,
    EgressDecision,
    NetworkFilter,
    NetworkFilterStatus,
    NetworkRule,
    load_allowlist_from_config,
    load_sandbox_network_config,
)
from product_value_system.sandbox.zero_trust import (
    DANGEROUS_SYSCALLS,
    REQUIRED_APPARMOR_DENIES,
    FalcoMatch,
    FalcoRuleEngine,
    MACProfileValidator,
    RuntimeEvent,
    SeccompProfileValidator,
    ZeroTrustAuditReport,
    ZeroTrustSandboxAuditor,
)

if TYPE_CHECKING:
    from product_value_system.runtime.docker_sandbox import DockerSandboxProvider
    from product_value_system.sandbox.docker_sandbox import DockerSandbox


def __getattr__(name: str) -> Any:
    if name == "DockerSandboxProvider":
        from product_value_system.runtime.docker_sandbox import DockerSandboxProvider

        return DockerSandboxProvider
    if name == "DockerSandbox":
        from product_value_system.sandbox.docker_sandbox import DockerSandbox

        return DockerSandbox
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DANGEROUS_SYSCALLS",
    "DEFAULT_ALLOWLIST",
    "AllowlistEntry",
    "CommandResult",
    "DockerSandbox",
    "DockerSandboxProvider",
    "EgressDecision",
    "ExecutionResult",
    "FalcoMatch",
    "FalcoRuleEngine",
    "IptablesError",
    "IptablesManager",
    "MACProfileValidator",
    "NetworkFilter",
    "NetworkFilterStatus",
    "NetworkRule",
    "REQUIRED_APPARMOR_DENIES",
    "RuntimeEvent",
    "Sandbox",
    "SandboxConfig",
    "SandboxError",
    "SandboxProvider",
    "SandboxStatus",
    "SeccompProfileValidator",
    "ZeroTrustAuditReport",
    "ZeroTrustSandboxAuditor",
    "load_allowlist_from_config",
    "load_sandbox_network_config",
    "sanitize_chain_name",
    "validate_chain_name",
]
