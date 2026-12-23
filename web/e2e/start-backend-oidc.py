"""OIDC-only FastAPI Control Plane launcher for Enterprise SSO Playwright E2E (Wave 15).

Runs with ZERO API keys and ``PVS_ALLOW_ANONYMOUS_DEV=false`` so every authenticated
Control Plane request MUST present a real RS256 JWT verified against the live OIDC JWKS
endpoint.
"""

from __future__ import annotations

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
    """Start FastAPI Control Plane strictly bound to the live E2E OIDC JWKS server."""
    os.chdir(REPO_ROOT)
    api_port = int(os.environ.get("PVS_E2E_OIDC_API_PORT", "8014"))
    oidc_port = int(os.environ.get("PVS_E2E_OIDC_PORT", "8019"))
    issuer = f"http://127.0.0.1:{oidc_port}"
    db_file = Path(tempfile.gettempdir()) / f"pvs-playwright-oidc-{api_port}.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{db_file}{suffix}")
        if candidate.exists():
            candidate.unlink()

    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    os.environ["PVS_REPO_ROOT"] = str(REPO_ROOT)
    os.environ["PVS_ALLOW_ANONYMOUS_DEV"] = "false"
    os.environ["PVS_API_KEYS_JSON"] = "{}"
    os.environ["PVS_JWKS_URL"] = f"{issuer}/jwks.json"
    os.environ["PVS_JWT_ISSUER"] = issuer
    os.environ["PVS_JWT_AUDIENCE"] = os.environ.get("PVS_E2E_OIDC_CLIENT_ID", "pvs-web-portal")
    os.environ["PVS_ENABLE_TRACING"] = "false"
    os.environ["OTEL_SDK_DISABLED"] = "true"
    os.environ["PVS_ENABLE_WORKER"] = "false"
    os.environ["PVS_MODEL_PROVIDER"] = "mock"
    os.environ["PVS_LIVE_LLM_ENABLED"] = "false"
    os.environ["PVS_RATE_LIMIT_PER_MINUTE"] = "1000"
    os.environ["PVS_AUDIT_SIGNING_KEY"] = "dev-local"
    os.environ["PVS_ACTION_WEBHOOK_SECRET"] = "dev-local"
    os.environ["PVS_OCEAN_WEBHOOK_SECRET"] = "dev-local"
    os.environ["PVS_WEBHOOK_ALLOWED_HOSTS"] = "127.0.0.1"

    uvicorn.run(
        "product_value_system.api.app_factory:app",
        host="127.0.0.1",
        port=api_port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
