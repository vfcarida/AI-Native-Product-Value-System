"""Offline validation for W3-02 Istio/Flagger Helm templates, dashboard, scripts, and workflows."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CHART_DIR = REPO_ROOT / "deploy" / "helm" / "product-value-system"
TEMPLATES_DIR = CHART_DIR / "templates"
SLO_CONFIG = REPO_ROOT / "config" / "slo" / "slo_definitions.yaml"
DASHBOARD_PATH = REPO_ROOT / "deploy" / "monitoring" / "grafana-canary-dashboard.json"

pytestmark = [pytest.mark.unit]


class _NoDuplicateKeyLoader(yaml.SafeLoader):
    """SafeLoader subclass that fails loudly on duplicate YAML mapping keys."""


def _construct_mapping(
    loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"Duplicate YAML mapping key detected: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_NoDuplicateKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)


def _load_strict_yaml_docs(rendered: str) -> list[dict[str, Any]]:
    docs = list(yaml.load_all(rendered, Loader=_NoDuplicateKeyLoader))
    return [d for d in docs if isinstance(d, dict)]


def _render_w3_02_template(raw: str) -> str:
    """Substitute known Helm expressions in W3-02 templates with default rendered values."""
    replacements = {
        '{{ include "pvs.fullname" . }}': "product-value-system",
        "{{ .Release.Namespace }}": "production",
        '{{- include "pvs.labels" . | nindent 4 }}': "app.kubernetes.io/name: product-value-system",
        "{{ .Values.service.port }}": "8000",
        "{{ .Values.service.targetPort }}": "http",
        "{{ .Values.istio.gateway.host | quote }}": '"product-value.example.com"',
        '{{ .Values.istio.gateway.ingressControllerLabel | default "ingressgateway" }}': (
            "ingressgateway"
        ),
        (
            "{{ .Values.istio.gateway.tlsCredentialName"
            ' | default (printf "%s-tls" (include "pvs.fullname" .)) | quote }}'
        ): '"product-value-system-tls"',
        '{{ .Values.istio.trafficPolicy.tlsMode | default "ISTIO_MUTUAL" }}': "ISTIO_MUTUAL",
        '{{ .Values.istio.trafficPolicy.timeout | default "30s" }}': "30s",
        "{{ .Values.istio.trafficPolicy.retries.attempts | default 3 }}": "3",
        '{{ .Values.istio.trafficPolicy.retries.perTryTimeout | default "5s" }}': "5s",
        (
            "{{ .Values.istio.trafficPolicy.retries.retryOn"
            ' | default "5xx,reset,connect-failure,refused-stream" | quote }}'
        ): '"5xx,reset,connect-failure,refused-stream"',
        "{{ .Values.istio.trafficPolicy.connectionPool.maxConnections | default 100 }}": "100",
        (
            "{{ .Values.istio.trafficPolicy.connectionPool.http1MaxPendingRequests | default 50 }}"
        ): "50",
        "{{ .Values.istio.trafficPolicy.connectionPool.http2MaxRequests | default 100 }}": "100",
        (
            "{{ .Values.istio.trafficPolicy.connectionPool.maxRequestsPerConnection | default 2 }}"
        ): "2",
        ("{{ .Values.istio.trafficPolicy.outlierDetection.consecutiveErrors | default 5 }}"): "5",
        '{{ .Values.istio.trafficPolicy.outlierDetection.interval | default "30s" }}': "30s",
        (
            '{{ .Values.istio.trafficPolicy.outlierDetection.baseEjectionTime | default "30s" }}'
        ): "30s",
        "{{ .Values.istio.trafficPolicy.outlierDetection.maxEjectionPercent | default 50 }}": "50",
        "{{ .Values.istio.trafficPolicy.outlierDetection.minHealthPercent | default 50 }}": "50",
        "{{ .Values.istio.trafficManagement.stableWeight | default 100 }}": "100",
        "{{ .Values.istio.trafficManagement.canaryWeight | default 0 }}": "0",
        "{{ .Values.canary.enabled | quote }}": '"true"',
        "{{ .Values.canary.progressDeadlineSeconds | default 600 }}": "600",
        '{{ .Values.canary.analysis.interval | default "1m" | quote }}': '"1m"',
        '{{ .Values.canary.analysis.metricInterval | default "1m" | quote }}': '"1m"',
        "{{ .Values.canary.analysis.threshold | default 5 }}": "5",
        "{{ .Values.canary.analysis.threshold | default 5 | quote }}": '"5"',
        "{{ .Values.canary.analysis.maxWeight | default 100 }}": "100",
        (
            "{{ toJson (.Values.canary.analysis.stepWeights"
            " | default (list 5 25 50 100)) | quote }}"
        ): '"[5,25,50,100]"',
        "{{ .Values.canary.slo.successRate | default 99 }}": "99",
        "{{ .Values.canary.slo.successRate | default 99 | quote }}": '"99"',
        "{{ .Values.canary.slo.latencyP95Ms | default 5000 }}": "5000",
        "{{ .Values.canary.slo.latencyP95Ms | default 5000 | quote }}": '"5000"',
        "{{ .Values.canary.slo.errorRatePercent | default 1 }}": "1",
        "{{ .Values.canary.slo.errorRatePercent | default 1 | quote }}": '"1"',
        '{{ .Values.canary.alertProvider.severity | default "error" }}': "error",
        (
            "{{ .Values.canary.alertProvider.name"
            ' | default (printf "%s-flagger-alerts" (include "pvs.fullname" .)) }}'
        ): "product-value-system-flagger-alerts",
        "{{ .Values.canary.webhooks.manualGate.url | quote }}": (
            '"https://gate.internal.example/confirm"'
        ),
        "{{ .Values.canary.webhooks.slack.url | quote }}": (
            '"https://relay.internal.example/slack"'
        ),
        "{{ .Values.canary.webhooks.pagerduty.url | quote }}": (
            '"https://events.pagerduty.com/v2/enqueue"'
        ),
        (
            '{{ .Values.prometheus.url | default "http://prometheus.monitoring:9090" | quote }}'
        ): '"http://prometheus.monitoring:9090"',
        '{{ "{{ namespace }}" }}': "{{ namespace }}",
        '{{ "{{ target }}" }}': "{{ target }}",
        '{{ "{{ interval }}" }}': "{{ interval }}",
    }
    lines: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("{{- range (.Values.canary.analysis.stepWeights"):
            lines.extend(["      - 5", "      - 25", "      - 50", "      - 100"])
            continue
        if s == "- {{ . }}":
            continue
        if s.startswith(("{{- if", "{{- else", "{{- end")):
            continue
        rendered_line = line
        for token, val in replacements.items():
            rendered_line = rendered_line.replace(token, val)
        rendered_line = re.sub(r'\{\{\s*"(\{\{[^"]+\}\})"\s*\}\}', r"\1", rendered_line)
        rendered_line = re.sub(r"\{\{\s*`(\{\{[^`]+\}\})`\s*\}\}", r"\1", rendered_line)
        lines.append(rendered_line)
    return "\n".join(lines) + "\n"


def test_helm_values_conform_to_schema_and_safe_defaults() -> None:
    """values.yaml conforms to values.schema.json with canary and istio disabled by default."""
    values = yaml.safe_load((CHART_DIR / "values.yaml").read_text(encoding="utf-8"))
    schema = json.loads((CHART_DIR / "values.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(instance=values, schema=schema)

    assert values["canary"]["enabled"] is False
    assert values["istio"]["enabled"] is False
    assert values["istio"]["trafficManagement"]["enabled"] is False
    assert values["canary"]["analysis"]["stepWeights"] == [5, 25, 50, 100]
    assert values["canary"]["webhooks"]["slack"]["url"] == ""
    assert values["canary"]["webhooks"]["pagerduty"]["url"] == ""
    assert values["service"]["port"] == 8000


def test_flagger_canary_template_valid_single_analysis_and_geometric_weights() -> None:
    """canary.yaml renders cleanly with no duplicate YAML keys and geometric step weights."""
    raw = (TEMPLATES_DIR / "canary.yaml").read_text(encoding="utf-8")
    assert 'include "pvs.fullname"' in raw
    docs = _load_strict_yaml_docs(_render_w3_02_template(raw))
    assert len(docs) == 1
    canary = docs[0]
    assert canary["apiVersion"] == "flagger.app/v1beta1"
    assert canary["kind"] == "Canary"
    assert canary["spec"]["service"]["port"] == 8000
    assert canary["spec"]["revertOnDeletion"] is True

    weights = canary["spec"]["analysis"]["stepWeights"]
    assert weights == [5, 25, 50, 100]
    for i in range(1, len(weights)):
        ratio = weights[i] / weights[i - 1]
        assert 2.0 <= ratio <= 5.0

    metric_names = [m["name"] for m in canary["spec"]["analysis"]["metrics"]]
    assert metric_names == ["request-success-rate", "request-duration-p95", "error-rate"]


def test_canary_slo_thresholds_align_with_w3_01() -> None:
    """Default canary SLO limits align consistently with config/slo/slo_definitions.yaml."""
    values = yaml.safe_load((CHART_DIR / "values.yaml").read_text(encoding="utf-8"))
    slos = {s["id"]: s for s in yaml.safe_load(SLO_CONFIG.read_text(encoding="utf-8"))["slos"]}

    assert values["canary"]["slo"]["successRate"] == pytest.approx(
        slos["slo-availability-per-usecase"]["target"] * 100.0
    )
    assert values["canary"]["slo"]["latencyP95Ms"] == pytest.approx(
        slos["slo-latency-p95"]["target"] * 1000.0
    )
    assert values["canary"]["slo"]["errorRatePercent"] == pytest.approx(
        (1.0 - slos["slo-availability-per-usecase"]["target"]) * 100.0
    )


def test_istio_virtualservice_destinationrule_gateway_and_configmap_valid() -> None:
    """Istio v1beta1 templates and canary ConfigMap parse strictly with expected routing fields."""
    vs = _load_strict_yaml_docs(
        _render_w3_02_template((TEMPLATES_DIR / "istio" / "virtualservice.yaml").read_text("utf-8"))
    )[0]
    assert vs["apiVersion"] == "networking.istio.io/v1beta1"
    assert vs["kind"] == "VirtualService"
    http_rules = vs["spec"]["http"]
    assert http_rules[0]["match"][0]["headers"]["x-canary-test"]["exact"] == "true"
    assert http_rules[0]["route"][0]["destination"]["subset"] == "canary"
    weighted = http_rules[1]["route"]
    assert [r["destination"]["subset"] for r in weighted] == ["stable", "canary"]
    assert sum(r["weight"] for r in weighted) == 100

    dr = _load_strict_yaml_docs(
        _render_w3_02_template(
            (TEMPLATES_DIR / "istio" / "destinationrule.yaml").read_text("utf-8")
        )
    )[0]
    assert dr["kind"] == "DestinationRule"
    assert dr["spec"]["trafficPolicy"]["loadBalancer"]["simple"] == "LEAST_REQUEST"
    assert [s["name"] for s in dr["spec"]["subsets"]] == ["stable", "canary"]

    gw = _load_strict_yaml_docs(
        _render_w3_02_template((TEMPLATES_DIR / "istio" / "gateway.yaml").read_text("utf-8"))
    )[0]
    assert gw["kind"] == "Gateway"
    assert gw["spec"]["servers"][0]["tls"]["minProtocolVersion"] == "TLSV1_2"
    assert gw["spec"]["servers"][1]["tls"]["httpsRedirect"] is True

    cm = _load_strict_yaml_docs(
        _render_w3_02_template((TEMPLATES_DIR / "canary-configmap.yaml").read_text("utf-8"))
    )[0]
    assert cm["kind"] == "ConfigMap"
    assert json.loads(cm["data"]["CANARY_STEP_WEIGHTS"]) == [5, 25, 50, 100]


def test_metric_templates_and_canary_prometheus_rules_valid() -> None:
    """slo-canary-analysis.yaml properly escapes Flagger Go placeholders and emits 3 alerts."""
    raw = (TEMPLATES_DIR / "slo" / "slo-canary-analysis.yaml").read_text(encoding="utf-8")
    assert ".canary.version" not in raw
    assert '{{ "{{ namespace }}" }}' in raw
    docs = _load_strict_yaml_docs(_render_w3_02_template(raw))
    templates = [d for d in docs if d["kind"] == "MetricTemplate"]
    rules = [d for d in docs if d["kind"] == "PrometheusRule"]
    assert len(templates) == 3
    assert len(rules) == 1
    for tmpl in templates:
        assert "{{ namespace }}" in tmpl["spec"]["query"]
        assert "{{ target }}" in tmpl["spec"]["query"]
    alert_names = {r["alert"] for r in rules[0]["spec"]["groups"][0]["rules"]}
    assert alert_names == {
        "CanarySLOBreachErrorRate",
        "CanarySLOBreachLatencyP95",
        "CanaryRolloutFailed",
    }


def test_deployment_and_service_templates_preserve_port_8000_and_rolling_fallback() -> None:
    """Deployment exposes port 8000, has single `env:`, and keeps RollingUpdate when disabled."""
    dep = (TEMPLATES_DIR / "deployment.yaml").read_text(encoding="utf-8")
    svc = (TEMPLATES_DIR / "service.yaml").read_text(encoding="utf-8")
    assert "containerPort: 8000" in dep
    assert "containerPort: 8080" not in dep
    assert "{{- if not (.Values.canary).enabled }}" in dep
    assert "sidecar.istio.io/inject:" in dep
    assert dep.count("\n          env:\n") == 1
    assert "appProtocol: http" in svc


def test_canary_dashboard_and_workflows_valid() -> None:
    """Grafana canary dashboard has valid v39 JSON/gridPos and CI workflows parse cleanly."""
    dash = json.loads(DASHBOARD_PATH.read_text(encoding="utf-8"))
    assert dash["uid"] == "canary-progressive-delivery"
    assert dash["schemaVersion"] >= 39
    assert len(dash["panels"]) == 18
    for p in dash["panels"]:
        gp = p["gridPos"]
        assert 0 <= gp["x"] and gp["w"] > 0 and gp["x"] + gp["w"] <= 24

    for wf in ("progressive-deploy.yml", "test-canary-e2e.yml"):
        raw = (REPO_ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8")
        doc = yaml.safe_load(raw)
        assert isinstance(doc, dict) and doc.get("jobs")
        assert "permissions" in doc
        assert "actions/checkout@b4ffde65f46336ab88eb53be808477a3936bae11" in raw
        assert "@master" not in raw
