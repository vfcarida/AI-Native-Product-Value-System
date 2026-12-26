"""Contract tests for Passo 3 Staging Stack configs, Dockerfile PEP 639, and OIDC mapping."""

from __future__ import annotations

from pathlib import Path

import yaml

from product_value_system.api.app_factory import ProductionSettings, create_production_app

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_staging_otel_and_prometheus_configs_are_valid_standalone_yaml() -> None:
    """Staging OTel Collector and Prometheus configs must be valid standalone YAML manifests."""
    otel_path = REPO_ROOT / "deploy" / "otel-collector-staging.yaml"
    prom_path = REPO_ROOT / "config" / "prometheus" / "prometheus-staging.yml"
    assert otel_path.is_file()
    assert prom_path.is_file()

    otel_cfg = yaml.safe_load(otel_path.read_text(encoding="utf-8"))
    assert "receivers" in otel_cfg and "otlp" in otel_cfg["receivers"]
    assert "health_check" in otel_cfg.get("extensions", {})
    assert "prometheus" in otel_cfg.get("exporters", {})
    assert otel_cfg["service"]["pipelines"]["traces"]["receivers"] == ["otlp"]

    prom_cfg = yaml.safe_load(prom_path.read_text(encoding="utf-8"))
    job_names = {job["job_name"] for job in prom_cfg.get("scrape_configs", [])}
    assert {"pvs-api", "otel-collector", "prometheus"}.issubset(job_names)


def test_docker_compose_staging_hardening_invariants() -> None:
    """Verify docker-compose.yml staging OTel gRPC, Grafana provisioning, Dex & worker health."""
    compose_path = REPO_ROOT / "docker-compose.yml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose["services"]

    pvs_api_env = services["pvs-api"]["environment"]
    assert "OTEL_EXPORTER_OTLP_ENDPOINT" in pvs_api_env
    assert ":4317" in str(pvs_api_env["OTEL_EXPORTER_OTLP_ENDPOINT"])
    assert "true" in str(pvs_api_env.get("OTEL_EXPORTER_OTLP_INSECURE", "")).lower()
    assert "PVS_OIDC_DEFAULT_SQUAD" in pvs_api_env
    assert "PVS_WEBHOOK_ALLOWED_HOSTS" in pvs_api_env
    assert "PVS_CHATOPS_SECRET" in pvs_api_env

    dex_env = services["dex"]["environment"]
    assert "DEX_CLIENT_SECRET" in dex_env
    assert "DEX_USER_HASH" in dex_env

    otel_vols = " ".join(str(v) for v in services["otel-collector"].get("volumes", []))
    assert "otel-collector-staging.yaml" in otel_vols

    prom_vols = " ".join(str(v) for v in services["prometheus"].get("volumes", []))
    assert "prometheus-staging.yml" in prom_vols

    grafana_vols = " ".join(str(v) for v in services["grafana"].get("volumes", []))
    assert "monitoring/grafana/datasources.yml" in grafana_vols
    assert "monitoring/grafana/dashboards" in grafana_vols

    assert "healthcheck" in services["pvs-worker"]


def test_dockerfile_copies_license_for_pep639_metadata() -> None:
    """Dockerfile must copy LICENSE alongside pyproject.toml for PEP 639 wheel builds."""
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY pyproject.toml README.md LICENSE ./" in dockerfile


def test_oidc_default_squad_defaults_fail_closed_and_wires_when_configured(
    tmp_path: Path,
) -> None:
    """PVS_OIDC_DEFAULT_SQUAD must default empty (fail-closed) and propagate when set."""
    default_settings = ProductionSettings(
        database_url=f"sqlite:///{(tmp_path / 'default_oidc.db').as_posix()}",
        enable_worker=False,
        enable_tracing=False,
        enable_idp_scheduler=False,
    )
    assert default_settings.oidc_default_squad == ""

    configured = ProductionSettings(
        database_url=f"sqlite:///{(tmp_path / 'mapped_oidc.db').as_posix()}",
        oidc_default_squad="squad-staging",
        enable_worker=False,
        enable_tracing=False,
        enable_idp_scheduler=False,
    )
    app = create_production_app(settings=configured)
    mapper = app.state.authenticator._oidc_group_mapping
    assert mapper is not None
    assert mapper.default_squad == "squad-staging"
