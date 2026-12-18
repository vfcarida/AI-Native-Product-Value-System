"""Shared PEP 562 lazy package export helper (Wave 9.1 / P0-1).

Prevents subpackage ``__init__.py`` files from eagerly importing optional or
heavy third-party dependencies (``numpy``, ``scipy``, ``sklearn``, ``pandas``,
``hypothesis``, ``radon``, ``msgpack``, ``jinja2``) during slim CLI/ASGI boot.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from typing import Any


def resolve_lazy_export(
    package_name: str,
    attr_name: str,
    exports: Mapping[str, tuple[str, str]],
    package_globals: dict[str, Any],
) -> Any:
    """Resolve and cache a lazily exported attribute from ``exports``.

    Args:
        package_name: Fully qualified package name for error messages.
        attr_name: Attribute name requested via PEP 562 ``__getattr__``.
        exports: Mapping of ``public_name -> (module_path, symbol_name)``.
        package_globals: Calling package's ``globals()`` dictionary for caching.

    Returns:
        Any: Resolved attribute object.

    Raises:
        AttributeError: If ``attr_name`` is not registered in ``exports``.
    """
    spec = exports.get(attr_name)
    if spec is None:
        raise AttributeError(f"module {package_name!r} has no attribute {attr_name!r}")
    module_path, symbol_name = spec
    module = importlib.import_module(module_path)
    value = getattr(module, symbol_name)
    package_globals[attr_name] = value
    return value


__all__ = ["resolve_lazy_export"]
