"""Export the live FastAPI Control Plane OpenAPI 3.x schema for the web/ portal.

Usage::

    python scripts/export-openapi.py --out web/openapi.json
    python scripts/export-openapi.py --out web/openapi.json --check
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from product_value_system.api.app_factory import ProductionSettings, create_production_app


def build_openapi_schema() -> dict[str, Any]:
    """Instantiate the production ASGI app with ephemeral SQLite and extract OpenAPI."""
    tmp_db = Path(tempfile.gettempdir()) / "pvs-openapi-export.db"
    settings = ProductionSettings(
        database_url=f"sqlite:///{tmp_db}",
        enable_devx=True,
        enable_audit=True,
        enable_tracing=False,
        enable_control_plane=True,
        enable_protocols=True,
        enable_integrations=True,
        enable_platform_catalog=True,
        enable_finops=True,
        enable_worker=False,
        allow_anonymous_dev=True,
    )
    app = create_production_app(settings=settings)
    schema = app.openapi()
    assert isinstance(schema, dict)
    return schema


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export PVS Control Plane OpenAPI JSON schema.")
    parser.add_argument(
        "--out",
        default="web/openapi.json",
        help="Destination path for the exported OpenAPI JSON file.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail with exit code 1 if the on-disk schema differs from the live FastAPI schema.",
    )
    args = parser.parse_args(argv)

    schema = build_openapi_schema()
    rendered = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    out_path = Path(args.out)

    if args.check:
        if not out_path.exists():
            print(f"ERROR: {out_path} does not exist. Run scripts/export-openapi.py first.")
            return 1
        existing = out_path.read_text(encoding="utf-8")
        if existing != rendered:
            print(f"ERROR: {out_path} is out of date with FastAPI OpenAPI schema.")
            return 1
        path_count = len(schema.get("paths", {}))
        print(f"OK: {out_path} matches live FastAPI OpenAPI schema ({path_count} paths).")
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered, encoding="utf-8")
    print(f"Exported OpenAPI schema ({len(schema.get('paths', {}))} paths) to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
