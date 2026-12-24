"""Zero-Trust Sandbox Policy Verifier: gVisor, Seccomp, AppArmor/SELinux, NetPol & Falco (W7-02)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_CSafeLoader = getattr(yaml, "CSafeLoader", None)


def _yaml_load(content: str) -> Any:
    if _CSafeLoader is not None:
        loader = _CSafeLoader(content)
        try:
            return loader.get_single_data()
        finally:
            loader.dispose()
    return yaml.safe_load(content)


def _yaml_load_all(content: str) -> list[Any]:
    if _CSafeLoader is not None:
        loader = _CSafeLoader(content)
        try:
            docs: list[Any] = []
            while loader.check_data():
                docs.append(loader.get_data())
            return docs
        finally:
            loader.dispose()
    return list(yaml.safe_load_all(content))

DANGEROUS_SYSCALLS: frozenset[str] = frozenset(
    {
        "mount",
        "umount",
        "umount2",
        "reboot",
        "swapon",
        "swapoff",
        "pivot_root",
        "settimeofday",
        "acct",
        "ptrace",
        "unshare",
        "setns",
        "bpf",
        "kexec_load",
        "init_module",
        "finit_module",
        "userfaultfd",
        "keyctl",
        "add_key",
        "io_uring_setup",
    }
)

REQUIRED_APPARMOR_DENIES: tuple[str, ...] = (
    "deny mount,",
    "deny ptrace,",
    "deny capability sys_admin,",
    "deny /etc/shadow rwx,",
    "deny /var/run/docker.sock rwx,",
    "deny /proc/self/mem w,",
    "deny /sys/kernel/** rwx,",
    "deny /sys/fs/cgroup/** w,",
)

_SECCOMP_EXTRACT_RE = re.compile(
    r"ai-agent-strict\.json:\s*\|\n(.*?)(?:\n\{\{- end \}\}|\Z)", re.DOTALL
)
_APPARMOR_EXTRACT_RE = re.compile(
    r"ai-agent-strict:\s*\|\n(.*?)(?:\n\{\{- end \}\}|\Z)", re.DOTALL
)
_SELINUX_MCS_RE = re.compile(r"^s0:c\d+(?:,c\d+)*$")


@dataclass(frozen=True)
class RuntimeEvent:
    """Simulated or observed container syscall/process event evaluated by Falco rules."""

    event_type: str  # spawned_process, open_read, open_write, outbound
    proc_name: str = ""
    cmdline: str = ""
    fd_name: str = ""
    dest_ip: str = ""
    dest_port: int = 0
    in_container: bool = True


@dataclass(frozen=True)
class FalcoMatch:
    """Matched Falco runtime security alert."""

    rule: str
    priority: str
    tags: tuple[str, ...]
    description: str


@dataclass
class ZeroTrustAuditReport:
    """Comprehensive CIS / NIST SP 800-190 audit report for the W7-02 zero-trust chart."""

    passed: bool
    checks_passed: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    seccomp_allowed_count: int = 0
    falco_rule_count: int = 0
    security_rating: str = "A"

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ZeroTrustAuditReport`` instance to a plain dictionary.

        Returns:
            dict[str, Any]: Computed result of ``to_dict``.
        """
        return {
            "passed": self.passed,
            "checks_passed": list(self.checks_passed),
            "violations": list(self.violations),
            "seccomp_allowed_count": self.seccomp_allowed_count,
            "falco_rule_count": self.falco_rule_count,
            "security_rating": self.security_rating,
        }


class SeccompProfileValidator:
    """Load and validate OCI/Kubernetes seccomp JSON profiles (W7-02)."""

    def __init__(self, profile: Mapping[str, Any]) -> None:
        self.profile: dict[str, Any] = dict(profile)
        self.default_action: str = str(self.profile.get("defaultAction", ""))
        self.allowed_syscalls: set[str] = set()
        for block in self.profile.get("syscalls", []):
            if isinstance(block, Mapping) and block.get("action") == "SCMP_ACT_ALLOW":
                for name in block.get("names", []):
                    self.allowed_syscalls.add(str(name))

    @classmethod
    def from_configmap_template(cls, template_path: str | Path) -> SeccompProfileValidator:
        """Execute from configmap template for ``SeccompProfileValidator``.

        Args:
            template_path: Input value for template path.

        Returns:
            SeccompProfileValidator: Computed result of ``from_configmap_template``.
        """
        raw = Path(template_path).read_text(encoding="utf-8")
        match = _SECCOMP_EXTRACT_RE.search(raw)
        if not match:
            raise ValueError(f"Could not extract ai-agent-strict.json from {template_path}")
        lines = [
            line[4:] if line.startswith("    ") else line
            for line in match.group(1).splitlines()
        ]
        data = json.loads("\n".join(lines).strip())
        if not isinstance(data, dict):
            raise ValueError("Seccomp profile JSON must be an object")
        return cls(data)

    def is_syscall_allowed(self, syscall_name: str) -> bool:
        """Return ``True`` iff ``syscall_name`` is explicitly permitted by this profile."""
        if syscall_name in self.allowed_syscalls:
            return True
        return self.default_action == "SCMP_ACT_ALLOW"

    def validate(self) -> tuple[bool, list[str]]:
        """Validate strict deny-by-default posture and ensure zero dangerous syscalls allowed."""
        issues: list[str] = []
        if self.default_action not in {"SCMP_ACT_ERRNO", "SCMP_ACT_KILL", "SCMP_ACT_KILL_PROCESS"}:
            issues.append(
                f"Seccomp defaultAction must deny by default, got {self.default_action!r}"
            )

        arch_map = self.profile.get("archMap") or self.profile.get("architectures")
        if not arch_map:
            issues.append("Seccomp profile missing archMap/architectures declaration")

        if not self.allowed_syscalls:
            issues.append("Seccomp profile has empty syscall allowlist")

        leaked = sorted(self.allowed_syscalls & DANGEROUS_SYSCALLS)
        if leaked:
            issues.append(f"Dangerous syscalls permitted in seccomp profile: {', '.join(leaked)}")

        return len(issues) == 0, issues


class MACProfileValidator:
    """Validate AppArmor profiles and SELinux MCS labels for mandatory access control (W7-02)."""

    def __init__(self, apparmor_text: str) -> None:
        self.apparmor_text = apparmor_text

    @classmethod
    def from_configmap_template(cls, template_path: str | Path) -> MACProfileValidator:
        """Execute from configmap template for ``MACProfileValidator``.

        Args:
            template_path: Input value for template path.

        Returns:
            MACProfileValidator: Computed result of ``from_configmap_template``.
        """
        raw = Path(template_path).read_text(encoding="utf-8")
        match = _APPARMOR_EXTRACT_RE.search(raw)
        if not match:
            raise ValueError(f"Could not extract AppArmor profile from {template_path}")
        lines = [
            line[4:] if line.startswith("    ") else line
            for line in match.group(1).splitlines()
        ]
        return cls("\n".join(lines).strip())

    def validate_apparmor(self) -> tuple[bool, list[str]]:
        """Validate apparmor for ``MACProfileValidator``.

        Returns:
            tuple[bool, list[str]]: Computed result of ``validate_apparmor``.
        """
        issues: list[str] = []
        if "profile ai-agent-strict" not in self.apparmor_text:
            issues.append("AppArmor profile 'ai-agent-strict' declaration missing")
        for req in REQUIRED_APPARMOR_DENIES:
            if req not in self.apparmor_text:
                issues.append(f"AppArmor profile missing mandatory rule: {req}")
        return len(issues) == 0, issues

    @staticmethod
    def validate_selinux_mcs(level: str) -> bool:
        """Verify SELinux Multi-Category Security isolation label (e.g. ``s0:c123,c456``)."""
        return bool(_SELINUX_MCS_RE.match((level or "").strip()))


class FalcoRuleEngine:
    """Parse, validate, and evaluate AI-specific Falco runtime detection rules (W7-02)."""

    def __init__(self, documents: Sequence[Mapping[str, Any]]) -> None:
        self.lists: dict[str, set[Any]] = {}
        self.rules: list[dict[str, Any]] = []
        for item in documents:
            if "list" in item and "items" in item:
                self.lists[str(item["list"])] = set(item["items"])
            elif "rule" in item:
                self.rules.append(dict(item))

    @classmethod
    def from_yaml(cls, rules_path: str | Path) -> FalcoRuleEngine:
        """Execute from yaml for ``FalcoRuleEngine``.

        Args:
            rules_path: Input value for rules path.

        Returns:
            FalcoRuleEngine: Computed result of ``from_yaml``.
        """
        raw = _yaml_load(Path(rules_path).read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError(f"Expected YAML list of Falco items in {rules_path}")
        return cls(raw)

    def validate_rules(self) -> tuple[bool, list[str]]:
        """Verify all rules include required Falco fields and valid priorities."""
        issues: list[str] = []
        valid_priorities = {
            "EMERGENCY",
            "ALERT",
            "CRITICAL",
            "ERROR",
            "WARNING",
            "NOTICE",
            "INFO",
            "DEBUG",
        }
        if len(self.rules) < 4:
            issues.append(f"Expected at least 4 AI Falco rules, found {len(self.rules)}")
        for r in self.rules:
            name = r.get("rule", "<unnamed>")
            for req_field in ("rule", "desc", "condition", "output", "priority", "tags"):
                if not r.get(req_field):
                    issues.append(f"Falco rule {name!r} missing required field {req_field!r}")
            prio = str(r.get("priority", "")).upper()
            if prio not in valid_priorities:
                issues.append(f"Falco rule {name!r} has invalid priority {prio!r}")
        return len(issues) == 0, issues

    def evaluate_event(self, event: RuntimeEvent) -> list[FalcoMatch]:
        """Evaluate a simulated container runtime event against loaded Falco rules."""
        if not event.in_container:
            return []

        escape_bins = {str(x) for x in self.lists.get("escape_binaries", set())}
        priv_bins = {str(x) for x in self.lists.get("privilege_escalation_binaries", set())}
        allowed_ports = {
            int(x) for x in self.lists.get("allowed_ai_egress_ports", {53, 443, 9090})
        }

        matches: list[FalcoMatch] = []
        for rule in self.rules:
            name = str(rule["rule"])
            if self._rule_matches(name, event, escape_bins, priv_bins, allowed_ports):
                matches.append(
                    FalcoMatch(
                        rule=name,
                        priority=str(rule["priority"]),
                        tags=tuple(str(t) for t in rule.get("tags", [])),
                        description=str(rule.get("desc", "")),
                    )
                )
        return matches

    @staticmethod
    def _is_container_escape(event: RuntimeEvent, escape_bins: set[str]) -> bool:
        return event.event_type == "spawned_process" and (
            event.proc_name in escape_bins
            or "nsenter" in event.cmdline
            or "unshare" in event.cmdline
            or event.fd_name.startswith("/var/run/docker.sock")
            or event.fd_name.startswith("/run/containerd")
        )

    @staticmethod
    def _is_suspicious_fs(event: RuntimeEvent) -> bool:
        prefixes = (
            "/proc/kcore",
            "/proc/sysrq-trigger",
            "/sys/kernel",
            "/etc/shadow",
            "/etc/passwd",
        )
        return event.event_type in {"open_read", "open_write"} and any(
            event.fd_name.startswith(prefix) for prefix in prefixes
        )

    @staticmethod
    def _is_privilege_escalation(event: RuntimeEvent, priv_bins: set[str]) -> bool:
        return event.event_type == "spawned_process" and (
            event.proc_name in priv_bins
            or "setuid" in event.cmdline
            or "setcap" in event.cmdline
            or "chmod +s" in event.cmdline
        )

    @staticmethod
    def _is_cgroup_escape(event: RuntimeEvent) -> bool:
        return event.event_type == "open_write" and (
            event.fd_name.endswith("release_agent")
            or event.fd_name.endswith("notify_on_release")
            or event.fd_name == "/proc/self/mem"
        )

    def _rule_matches(
        self,
        name: str,
        event: RuntimeEvent,
        escape_bins: set[str],
        priv_bins: set[str],
        allowed_ports: set[int],
    ) -> bool:
        evaluators = {
            "Container Escape Attempt": lambda: self._is_container_escape(event, escape_bins),
            "Suspicious Filesystem Access": lambda: self._is_suspicious_fs(event),
            "Unexpected Network Connection": lambda: (
                event.event_type == "outbound"
                and event.dest_port > 0
                and event.dest_port not in allowed_ports
            ),
            "Privilege Escalation Attempt": lambda: self._is_privilege_escalation(event, priv_bins),
            "AWS IMDS Metadata Exfiltration Attempt": lambda: (
                event.event_type == "outbound" and event.dest_ip == "169.254.169.254"
            ),
            "Cgroup Release Agent Escape Attempt": lambda: self._is_cgroup_escape(event),
        }
        fn = evaluators.get(name)
        return fn() if fn is not None else False


class ZeroTrustSandboxAuditor:
    """
    Static & behavioral policy auditor validating all W7-02 zero-trust sandbox artifacts
    (Helm values, gVisor RuntimeClass, deployment spec, ServiceAccount, NetworkPolicy,
    Seccomp, AppArmor/SELinux, and Falco DaemonSet/rules).
    """

    def __init__(self, chart_dir: str | Path = "deploy/helm/product-value-system") -> None:
        self.chart_dir = Path(chart_dir)

    def audit(self) -> ZeroTrustAuditReport:
        """Execute audit for ``ZeroTrustSandboxAuditor``.

        Returns:
            ZeroTrustAuditReport: Computed result of ``audit``.
        """
        checks_passed: list[str] = []
        violations: list[str] = []

        self._audit_helm_values(checks_passed, violations)
        self._audit_k8s_templates(checks_passed, violations)
        seccomp_count, falco_count = self._audit_profiles_and_falco(checks_passed, violations)

        passed = len(violations) == 0
        rating = "A" if passed else ("B" if len(violations) <= 2 else "C")
        return ZeroTrustAuditReport(
            passed=passed,
            checks_passed=checks_passed,
            violations=violations,
            seccomp_allowed_count=seccomp_count,
            falco_rule_count=falco_count,
            security_rating=rating,
        )

    @staticmethod
    def _record_check(
        condition: bool,
        passed_label: str,
        violation_msg: str,
        checks_passed: list[str],
        violations: list[str],
    ) -> None:
        if condition:
            checks_passed.append(passed_label)
        else:
            violations.append(violation_msg)

    def _audit_helm_values(self, checks_passed: list[str], violations: list[str]) -> None:
        values = _yaml_load(
            (self.chart_dir / "values-security-enhanced.yaml").read_text(encoding="utf-8")
        )
        pod_sc = values.get("podSecurityContext", {})
        cont_sc = values.get("securityContext", {})
        caps = cont_sc.get("capabilities", {})
        selinux_level = str(pod_sc.get("seLinuxOptions", {}).get("level", ""))

        self._record_check(
            values.get("global", {}).get("security", {}).get("mode") == "zero-trust",
            "helm_values_zero_trust_mode",
            "values-security-enhanced.yaml missing global.security.mode=zero-trust",
            checks_passed,
            violations,
        )
        self._record_check(
            values.get("runtime", {}).get("class") == "gvisor",
            "gvisor_runtime_configured",
            "values-security-enhanced.yaml runtime.class != gvisor",
            checks_passed,
            violations,
        )
        self._record_check(
            pod_sc.get("runAsNonRoot") is True and int(pod_sc.get("runAsUser", 0)) >= 1000,
            "pod_non_root_enforced",
            "Pod securityContext must enforce runAsNonRoot=true and UID>=1000",
            checks_passed,
            violations,
        )
        self._record_check(
            cont_sc.get("allowPrivilegeEscalation") is False
            and cont_sc.get("readOnlyRootFilesystem") is True
            and caps.get("drop") == ["ALL"]
            and caps.get("add") == [],
            "container_least_privilege_capabilities_dropped",
            "Container securityContext does not enforce drop ALL + ro rootfs",
            checks_passed,
            violations,
        )
        self._record_check(
            values.get("serviceAccount", {}).get("automountServiceAccountToken") is False,
            "service_account_token_automount_disabled",
            "automountServiceAccountToken must be false",
            checks_passed,
            violations,
        )
        self._record_check(
            MACProfileValidator.validate_selinux_mcs(selinux_level),
            "selinux_mcs_isolation_configured",
            f"Invalid SELinux MCS level: {selinux_level!r}",
            checks_passed,
            violations,
        )

    def _audit_k8s_templates(self, checks_passed: list[str], violations: list[str]) -> None:
        rc_text = (self.chart_dir / "templates" / "gvisor-runtime-class.yaml").read_text(
            encoding="utf-8"
        )
        self._record_check(
            "kind: RuntimeClass" in rc_text and "handler: runsc" in rc_text,
            "gvisor_runtimeclass_handler_runsc",
            "gvisor-runtime-class.yaml missing RuntimeClass with handler: runsc",
            checks_passed,
            violations,
        )

        dep_text = (self.chart_dir / "templates" / "deployment-secure.yaml").read_text(
            encoding="utf-8"
        )
        for marker, label in (
            ("hostNetwork: false", "host_network_disabled"),
            ("hostPID: false", "host_pid_disabled"),
            ("hostIPC: false", "host_ipc_disabled"),
            ("runtimeClassName:", "deployment_uses_gvisor_runtimeclass"),
        ):
            self._record_check(
                marker in dep_text,
                label,
                f"deployment-secure.yaml missing {marker!r}",
                checks_passed,
                violations,
            )

        has_apparmor = (
            "appArmorProfile:" in dep_text
            or "container.apparmor.security.beta.kubernetes.io/agent" in dep_text
        )
        self._record_check(
            has_apparmor,
            "apparmor_profile_present",
            "deployment-secure.yaml missing K8s 1.30+ GA appArmorProfile or AppArmor annotation",
            checks_passed,
            violations,
        )

        np_text = (self.chart_dir / "templates" / "network-policy-zero-trust.yaml").read_text(
            encoding="utf-8"
        )
        imds_blocked = "169.254.0.0/16" in np_text or "169.254.169.254/32" in np_text
        self._record_check(
            imds_blocked and "mode: STRICT" in np_text,
            "zero_trust_netpol_imds_blocked_and_strict_mtls",
            "network-policy-zero-trust.yaml missing IMDS block or STRICT mTLS",
            checks_passed,
            violations,
        )

    def _audit_profiles_and_falco(
        self, checks_passed: list[str], violations: list[str]
    ) -> tuple[int, int]:
        seccomp = SeccompProfileValidator.from_configmap_template(
            self.chart_dir / "templates" / "seccomp-profile-configmap.yaml"
        )
        sc_ok, sc_issues = seccomp.validate()
        if sc_ok:
            checks_passed.append("seccomp_strict_profile_valid")
        else:
            violations.extend(sc_issues)

        mac = MACProfileValidator.from_configmap_template(
            self.chart_dir / "templates" / "apparmor-profile-configmap.yaml"
        )
        aa_ok, aa_issues = mac.validate_apparmor()
        if aa_ok:
            checks_passed.append("apparmor_strict_profile_valid")
        else:
            violations.extend(aa_issues)

        falco_engine = FalcoRuleEngine.from_yaml(
            self.chart_dir / "falco" / "falco-rules-ai-agent.yaml"
        )
        fr_ok, fr_issues = falco_engine.validate_rules()
        if fr_ok:
            checks_passed.append("falco_ai_rules_valid")
        else:
            violations.extend(fr_issues)

        falco_cfg = _yaml_load(
            (self.chart_dir / "falco" / "falco-config.yaml").read_text(encoding="utf-8")
        )
        self._record_check(
            falco_cfg.get("json_output") is True and bool(falco_cfg.get("engine", {}).get("kind")),
            "falco_config_valid",
            "falco-config.yaml missing json_output or engine configuration",
            checks_passed,
            violations,
        )

        falco_ds_docs = _yaml_load_all(
            (self.chart_dir / "falco" / "falco-daemonset.yaml").read_text(encoding="utf-8")
        )
        self._record_check(
            any(isinstance(d, dict) and d.get("kind") == "DaemonSet" for d in falco_ds_docs),
            "falco_daemonset_valid",
            "falco-daemonset.yaml missing DaemonSet manifest",
            checks_passed,
            violations,
        )
        return len(seccomp.allowed_syscalls), len(falco_engine.rules)


__all__ = [
    "DANGEROUS_SYSCALLS",
    "FalcoMatch",
    "FalcoRuleEngine",
    "MACProfileValidator",
    "REQUIRED_APPARMOR_DENIES",
    "RuntimeEvent",
    "SeccompProfileValidator",
    "ZeroTrustAuditReport",
    "ZeroTrustSandboxAuditor",
]
