"""Docker sandbox network egress filtering facade (backwards-compatible module alias).

Canonical implementation lives in :mod:`product_value_system.runtime.network_filter`
to eliminate the bidirectional ``runtime <-> sandbox`` package import cycle.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.runtime import network_filter as _impl
from product_value_system.runtime.network_filter import (
    _DOMAIN_RE,
    _FORBIDDEN_IPTABLES_META,
    _VALID_PROTOCOLS,
    _WILDCARD_DOMAIN_RE,
    DEFAULT_ALLOWLIST,
    AllowlistEntry,
    DNSResolverFn,
    EgressDecision,
    NetworkFilter,
    NetworkFilterStatus,
    NetworkRule,
    _system_dns_resolve,
    load_allowlist_from_config,
    load_sandbox_network_config,
    logger,
)

__all__ = [
    "_DOMAIN_RE",
    "_FORBIDDEN_IPTABLES_META",
    "_VALID_PROTOCOLS",
    "_WILDCARD_DOMAIN_RE",
    "DEFAULT_ALLOWLIST",
    "AllowlistEntry",
    "DNSResolverFn",
    "EgressDecision",
    "NetworkFilter",
    "NetworkFilterStatus",
    "NetworkRule",
    "_system_dns_resolve",
    "load_allowlist_from_config",
    "load_sandbox_network_config",
    "logger",
]

_sys.modules[__name__] = _impl
