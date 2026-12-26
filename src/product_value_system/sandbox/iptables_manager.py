"""Safe iptables chain management facade (backwards-compatible module alias).

Canonical implementation lives in :mod:`product_value_system.runtime.iptables_manager`
to eliminate the bidirectional ``runtime <-> sandbox`` package import cycle.
"""

from __future__ import annotations

import sys as _sys

from product_value_system.runtime import iptables_manager as _impl
from product_value_system.runtime.iptables_manager import (
    _CHAIN_NAME_RE,
    _SAFE_ARG_RE,
    CommandResult,
    CommandRunner,
    IptablesError,
    IptablesManager,
    _default_subprocess_runner,
    logger,
    sanitize_chain_name,
    validate_chain_name,
)

__all__ = [
    "_CHAIN_NAME_RE",
    "_SAFE_ARG_RE",
    "CommandResult",
    "CommandRunner",
    "IptablesError",
    "IptablesManager",
    "_default_subprocess_runner",
    "logger",
    "sanitize_chain_name",
    "validate_chain_name",
]

_sys.modules[__name__] = _impl
