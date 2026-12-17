"""CLI utility for managing W6-03 multi-tier prompt caches (clear, stats)."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence

from product_value_system.caching.optimized_cache import OptimizedCache


def main(argv: Sequence[str] | None = None) -> int:
    """Execute main.

    Args:
        argv: Input value for argv.

    Returns:
        int: Computed result of ``main``.
    """
    parser = argparse.ArgumentParser(
        prog="python -m product_value_system.caching",
        description="Manage W6-03 multi-tier prompt caches (clear, stats).",
    )
    parser.add_argument("command", choices=["clear", "stats"], help="Action to execute")
    parser.add_argument(
        "--config",
        default="config/caching.yaml",
        help="Path to caching YAML configuration file",
    )
    parser.add_argument(
        "--disk-path",
        default=None,
        help="Override L2 disk cache directory path",
    )
    parser.add_argument(
        "--tier",
        choices=["L1", "L2", "L3", "L4", "all"],
        default="all",
        help="Specific cache tier to clear (default: all)",
    )
    args = parser.parse_args(argv)

    async def _run() -> int:
        cache = OptimizedCache(
            l1_enabled=True,
            l2_enabled=True,
            l3_enabled=False,
            l4_enabled=False,
            config_path=args.config,
            disk_cache_path=args.disk_path,
        )
        if args.command == "clear":
            if args.tier == "all":
                removed = await cache.clear()
            else:
                removed = await cache.invalidator.clear_tier(args.tier)
            print(json.dumps({"command": "clear", "tier": args.tier, "removed": removed}))
            return 0
        metrics = await cache.metrics()
        print(json.dumps({"command": "stats", "metrics": metrics.to_dict()}, indent=2))
        return 0

    return asyncio.run(_run())


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
