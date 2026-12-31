"""Deployable GitOps Manifest Generators for Runtime Containment Shields (Wave 27B).

Compiles signed :class:`~product_value_system.fabric.runtime_shield.RuntimeShieldPolicy`
objects into validated, injection-safe manifests ready for ArgoCD/Flux/Terraform:
- ``tetragon``: Cilium Tetragon ``cilium.io/v1alpha1`` ``TracingPolicy`` YAML
- ``falco``: Falco security rule YAML
- ``envoy``: Istio / Envoy ``security.istio.io/v1`` ``AuthorizationPolicy`` YAML
- ``wafv2``: AWS WAFv2 JSON rule specification

Safety invariant:
- In ``draft`` or ``log_and_pass`` stages, manifests strictly emit audit/count actions
  (Tetragon ``Post``, Envoy ``AUDIT``, WAFv2 ``Count``) so production traffic is never
  dropped before shadow validation completes.
- Blocking actions (Tetragon ``Sigkill``/``Override``, Envoy ``DENY``, WAFv2 ``Block``)
  are emitted *only* when ``stage == "enforce"``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from product_value_system.fabric.runtime_shield import RuntimeShieldPolicy

ManifestFormat = Literal["tetragon", "falco", "envoy", "wafv2"]
SUPPORTED_MANIFEST_FORMATS: tuple[ManifestFormat, ...] = (
    "tetragon",
    "falco",
    "envoy",
    "wafv2",
)

_K8S_NAME_RE = re.compile(r"[^a-z0-9-]+")
_SINGLE_LINE_SAFE_RE = re.compile(r"[\r\n\x00-\x1f]+")
_SYSCALL_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe_k8s_name(raw: str, fallback: str = "pvs-shield") -> str:
    """Normalize a string into a valid RFC-1123 Kubernetes DNS label (<= 63 chars)."""
    cleaned = _K8S_NAME_RE.sub("-", raw.strip().lower()).strip("-")
    return (cleaned[:63].rstrip("-")) or fallback


def _safe_text(raw: Any, fallback: str = "") -> str:
    """Strip control characters and newlines to prevent YAML/JSON injection."""
    text = _SINGLE_LINE_SAFE_RE.sub(" ", str(raw if raw is not None else "")).strip()
    return text or fallback


def _safe_yaml_str(raw: Any) -> str:
    """Return a JSON-quoted scalar safe for single-line YAML string fields."""
    return json.dumps(_safe_text(raw), ensure_ascii=True)


def _extract_policy_fields(policy: RuntimeShieldPolicy | Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a ``RuntimeShieldPolicy`` instance or persisted dict to canonical fields."""
    data = policy.to_dict() if isinstance(policy, RuntimeShieldPolicy) else dict(policy)
    rule_raw = data.get("rule_spec")
    rule_spec = dict(rule_raw) if isinstance(rule_raw, Mapping) else {}
    return {
        "shield_id": _safe_text(data.get("shield_id"), "shld_unknown"),
        "tenant_id": _safe_text(data.get("tenant_id"), "default"),
        "finding_id": _safe_text(data.get("finding_id"), "finding-unknown"),
        "repo": _safe_text(data.get("repo"), "unknown/repo"),
        "service_name": _safe_text(data.get("service_name"), "service"),
        "technology": _safe_text(data.get("technology"), "ebpf_tetragon"),
        "stage": _safe_text(data.get("stage"), "log_and_pass").lower(),
        "rule_spec": rule_spec,
        "signature_hmac": _safe_text(data.get("signature_hmac"), ""),
        "key_fingerprint": _safe_text(data.get("key_fingerprint"), ""),
        "retired_by_commit_sha": _safe_text(data.get("retired_by_commit_sha"), ""),
    }


@dataclass(frozen=True)
class RenderedShieldManifest:
    """Compiled deployable manifest paired with its SHA-256 content digest."""

    shield_id: str
    format: ManifestFormat
    content_type: str
    filename: str
    stage: str
    enforce_active: bool
    content: str
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize rendered manifest to a JSON-safe dictionary."""
        return {
            "shield_id": self.shield_id,
            "format": self.format,
            "content_type": self.content_type,
            "filename": self.filename,
            "stage": self.stage,
            "enforce_active": self.enforce_active,
            "content": self.content,
            "sha256": self.sha256,
        }


def _render_tetragon_yaml(fields: dict[str, Any]) -> tuple[str, str, str]:
    """Render a Cilium Tetragon ``TracingPolicy`` CRD YAML manifest."""
    name = _safe_k8s_name(f"pvs-{fields['service_name']}-{fields['shield_id']}")
    stage = fields["stage"]
    rule = fields["rule_spec"]
    raw_syscall = str(rule.get("block_syscall") or "sys_execve")
    syscall = _SYSCALL_SAFE_RE.sub("", raw_syscall) or "sys_execve"
    if not syscall.startswith("sys_") and not syscall.startswith("__x64_sys_"):
        syscall = f"sys_{syscall}"

    enforce_active = stage == "enforce"
    action = "Sigkill" if enforce_active else "Post"
    retired = stage == "retired_after_patch"

    lines = [
        "apiVersion: cilium.io/v1alpha1",
        "kind: TracingPolicy",
        "metadata:",
        f"  name: {name}",
        "  labels:",
        "    app.kubernetes.io/managed-by: product-value-system",
        f"    pvs.io/service: {_safe_k8s_name(fields['service_name'])}",
        "  annotations:",
        f"    pvs.io/shield-id: {_safe_yaml_str(fields['shield_id'])}",
        f"    pvs.io/finding-id: {_safe_yaml_str(fields['finding_id'])}",
        f"    pvs.io/stage: {_safe_yaml_str(stage)}",
        f"    pvs.io/key-fingerprint: {_safe_yaml_str(fields['key_fingerprint'])}",
    ]
    if fields["retired_by_commit_sha"]:
        lines.append(
            f"    pvs.io/retired-by-commit: {_safe_yaml_str(fields['retired_by_commit_sha'])}"
        )
    lines.append("spec:")
    if retired:
        lines.append("  # Retired after verified permanent patch commit")
        lines.append("  kprobes: []")
    else:
        lines.extend(
            [
                "  kprobes:",
                f"    - call: {_safe_yaml_str(syscall)}",
                "      syscall: true",
                "      selectors:",
                "        - matchActions:",
                f"            - action: {action}",
            ]
        )
    content = "\n".join(lines) + "\n"
    return content, "application/yaml", f"{name}.tetragon.yaml"


def _render_falco_yaml(fields: dict[str, Any]) -> tuple[str, str, str]:
    """Render a Falco runtime detection rule YAML manifest."""
    stage = fields["stage"]
    rule = fields["rule_spec"]
    syscall = _SYSCALL_SAFE_RE.sub("", str(rule.get("block_syscall") or "execve")) or "execve"
    rule_name = _safe_text(f"PVS Shield {fields['shield_id']} ({fields['service_name']})")
    enabled = stage != "retired_after_patch"
    priority = "CRITICAL" if stage == "enforce" else "WARNING"
    condition = (
        f"evt.type = {syscall} and k8s.pod.label.app = \"{_safe_k8s_name(fields['service_name'])}\""
    )
    output = (
        f"PVS Runtime Shield triggered (shield={fields['shield_id']} "
        f"finding={fields['finding_id']} stage={stage} proc=%proc.name pod=%k8s.pod.name)"
    )
    lines = [
        f"- rule: {_safe_yaml_str(rule_name)}",
        f"  desc: {_safe_yaml_str('Compensating runtime shield for ' + fields['finding_id'])}",
        f"  condition: {_safe_yaml_str(condition)}",
        f"  output: {_safe_yaml_str(output)}",
        f"  priority: {priority}",
        f"  enabled: {'true' if enabled else 'false'}",
        "  tags:",
        "    - pvs",
        "    - runtime_shield",
        f"    - {_safe_k8s_name(stage, 'staging')}",
    ]
    fname = f"{_safe_k8s_name(fields['shield_id'])}.falco.yaml"
    return "\n".join(lines) + "\n", "application/yaml", fname


def _render_envoy_yaml(fields: dict[str, Any]) -> tuple[str, str, str]:
    """Render an Istio/Envoy ``AuthorizationPolicy`` YAML manifest."""
    name = _safe_k8s_name(f"pvs-envoy-{fields['service_name']}-{fields['shield_id']}")
    stage = fields["stage"]
    rule = fields["rule_spec"]
    path_prefix = _safe_text(rule.get("path_prefix"), "/api/")
    if not path_prefix.startswith("/"):
        path_prefix = f"/{path_prefix}"
    method = _safe_text(rule.get("http_method"), "POST").upper()
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
        method = "POST"
    action = "DENY" if stage == "enforce" else "AUDIT"
    retired = stage == "retired_after_patch"

    lines = [
        "apiVersion: security.istio.io/v1",
        "kind: AuthorizationPolicy",
        "metadata:",
        f"  name: {name}",
        "  annotations:",
        f"    pvs.io/shield-id: {_safe_yaml_str(fields['shield_id'])}",
        f"    pvs.io/finding-id: {_safe_yaml_str(fields['finding_id'])}",
        f"    pvs.io/stage: {_safe_yaml_str(stage)}",
        "spec:",
        "  selector:",
        "    matchLabels:",
        f"      app: {_safe_k8s_name(fields['service_name'])}",
        f"  action: {action}",
    ]
    if retired:
        lines.append("  rules: []")
    else:
        lines.extend(
            [
                "  rules:",
                "    - to:",
                "        - operation:",
                f"            methods: [{_safe_yaml_str(method)}]",
                f"            paths: [{_safe_yaml_str(path_prefix + '*')}]",
            ]
        )
    content = "\n".join(lines) + "\n"
    return content, "application/yaml", f"{name}.envoy.yaml"


def _render_wafv2_json(fields: dict[str, Any]) -> tuple[str, str, str]:
    """Render an AWS WAFv2 JSON rule specification."""
    stage = fields["stage"]
    rule = fields["rule_spec"]
    name = _safe_k8s_name(f"pvs-waf-{fields['service_name']}-{fields['shield_id']}")
    path_prefix = _safe_text(rule.get("path_prefix"), "/api/")
    waf_action: dict[str, Any] = (
        {"Block": {"CustomResponse": {"ResponseCode": 403}}}
        if stage == "enforce"
        else {"Count": {}}
    )
    payload = {
        "Name": name,
        "Priority": int(rule.get("priority", 10)),
        "Action": waf_action,
        "Statement": {
            "AndStatement": {
                "Statements": [
                    {
                        "ByteMatchStatement": {
                            "FieldToMatch": {"UriPath": {}},
                            "PositionalConstraint": "STARTS_WITH",
                            "SearchString": path_prefix,
                            "TextTransformations": [{"Priority": 0, "Type": "LOWERCASE"}],
                        }
                    },
                    {
                        "SqliMatchStatement": {
                            "FieldToMatch": {"AllQueryArguments": {}},
                            "TextTransformations": [{"Priority": 0, "Type": "URL_DECODE"}],
                        }
                    },
                ]
            }
        },
        "VisibilityConfig": {
            "SampledRequestsEnabled": True,
            "CloudWatchMetricsEnabled": True,
            "MetricName": name.replace("-", "_"),
        },
        "Metadata": {
            "shield_id": fields["shield_id"],
            "finding_id": fields["finding_id"],
            "stage": stage,
            "retired_by_commit_sha": fields["retired_by_commit_sha"],
            "key_fingerprint": fields["key_fingerprint"],
        },
    }
    content = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    return content, "application/json", f"{name}.wafv2.json"


def render_runtime_shield_manifest(
    policy: RuntimeShieldPolicy | Mapping[str, Any],
    fmt: ManifestFormat = "tetragon",
) -> RenderedShieldManifest:
    """Compile a signed runtime shield policy into a GitOps-ready manifest."""
    if fmt not in SUPPORTED_MANIFEST_FORMATS:
        raise ValueError(
            f"Unsupported manifest format {fmt!r}; expected one of {SUPPORTED_MANIFEST_FORMATS}"
        )
    fields = _extract_policy_fields(policy)
    if fmt == "tetragon":
        content, ctype, fname = _render_tetragon_yaml(fields)
    elif fmt == "falco":
        content, ctype, fname = _render_falco_yaml(fields)
    elif fmt == "envoy":
        content, ctype, fname = _render_envoy_yaml(fields)
    else:
        content, ctype, fname = _render_wafv2_json(fields)

    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return RenderedShieldManifest(
        shield_id=fields["shield_id"],
        format=fmt,
        content_type=ctype,
        filename=fname,
        stage=fields["stage"],
        enforce_active=(fields["stage"] == "enforce"),
        content=content,
        sha256=digest,
    )


__all__ = [
    "ManifestFormat",
    "RenderedShieldManifest",
    "SUPPORTED_MANIFEST_FORMATS",
    "render_runtime_shield_manifest",
]
