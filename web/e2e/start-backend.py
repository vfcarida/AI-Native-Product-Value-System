"""Ephemeral FastAPI Control Plane launcher for Playwright real-browser E2E tests (Wave 13)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def main() -> None:
    """Start an isolated SQLite-backed FastAPI Control Plane for Playwright E2E."""
    os.chdir(REPO_ROOT)
    port = int(os.environ.get("PVS_E2E_API_PORT", "8013"))
    api_key = os.environ.get("PVS_E2E_API_KEY", "pvs-e2e-test-key")
    db_file = Path(tempfile.gettempdir()) / f"pvs-playwright-e2e-{port}.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{db_file}{suffix}")
        if candidate.exists():
            candidate.unlink()

    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    os.environ["PVS_REPO_ROOT"] = str(REPO_ROOT)
    os.environ["PVS_ALLOW_ANONYMOUS_DEV"] = "false"
    os.environ["PVS_ENABLE_TRACING"] = "false"
    os.environ["OTEL_SDK_DISABLED"] = "true"
    os.environ["PVS_ENABLE_WORKER"] = "false"
    os.environ["PVS_MODEL_PROVIDER"] = "mock"
    os.environ["PVS_LIVE_LLM_ENABLED"] = "false"
    os.environ["PVS_RATE_LIMIT_PER_MINUTE"] = "1000"
    os.environ["PVS_AUDIT_SIGNING_KEY"] = "pvs-e2e-audit-signing-key-local"
    os.environ["PVS_API_KEYS_JSON"] = json.dumps(
        {
            api_key: {
                "tenant_id": "payments-core",
                "user_id": "tech-lead-1",
                "role": "platform_admin",
            }
        }
    )

    uvicorn.run(
        "product_value_system.api.app_factory:app",
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
