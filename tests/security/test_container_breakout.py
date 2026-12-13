"""Container breakout exploit & gVisor zero-trust isolation tests (W7-02 / SEC-009)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

from product_value_system.sandbox.zero_trust import (
    DANGEROUS_SYSCALLS,
    FalcoRuleEngine,
    MACProfileValidator,
    RuntimeEvent,
    SeccompProfileValidator,
    ZeroTrustSandboxAuditor,
)

CHART_DIR = Path("deploy/helm/product-value-system")


class TestContainerBreakoutPolicyDefense:
    """Validate zero-trust gVisor, Seccomp, AppArmor, and Falco defenses against breakouts."""

    def test_full_zero_trust_chart_audit_passes_with_rating_a(self) -> None:
        report = ZeroTrustSandboxAuditor(CHART_DIR).audit()
        assert report.passed is True, f"Audit violations: {report.violations}"
        assert report.security_rating == "A"
        assert report.seccomp_allowed_count >= 90
        assert report.falco_rule_count >= 6
        assert report.to_dict()["passed"] is True

    def test_host_filesystem_and_docker_socket_access_blocked(self) -> None:
        mac = MACProfileValidator.from_configmap_template(
            CHART_DIR / "templates" / "apparmor-profile-configmap.yaml"
        )
        ok, issues = mac.validate_apparmor()
        assert ok is True, issues

        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        shadow_alerts = falco.evaluate_event(
            RuntimeEvent(event_type="open_read", proc_name="cat", fd_name="/etc/shadow")
        )
        assert any(a.rule == "Suspicious Filesystem Access" for a in shadow_alerts)

        sock_alerts = falco.evaluate_event(
            RuntimeEvent(
                event_type="spawned_process",
                proc_name="curl",
                cmdline="curl --unix-socket /var/run/docker.sock",
                fd_name="/var/run/docker.sock",
            )
        )
        assert any(
            a.rule == "Container Escape Attempt" and a.priority == "CRITICAL" for a in sock_alerts
        )

    def test_device_mounting_and_nsenter_escape_blocked(self) -> None:
        seccomp = SeccompProfileValidator.from_configmap_template(
            CHART_DIR / "templates" / "seccomp-profile-configmap.yaml"
        )
        for syscall in ("mount", "umount", "umount2", "pivot_root", "unshare", "setns"):
            assert seccomp.is_syscall_allowed(syscall) is False

        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        ns_alerts = falco.evaluate_event(
            RuntimeEvent(
                event_type="spawned_process",
                proc_name="nsenter",
                cmdline="nsenter --target 1 --mount --pid -- sh",
            )
        )
        assert any(a.rule == "Container Escape Attempt" for a in ns_alerts)

    def test_cve_2022_0492_cgroup_release_agent_escape_blocked_and_alerted(self) -> None:
        mac = MACProfileValidator.from_configmap_template(
            CHART_DIR / "templates" / "apparmor-profile-configmap.yaml"
        )
        assert "deny /sys/fs/cgroup/** w," in mac.apparmor_text

        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        alerts = falco.evaluate_event(
            RuntimeEvent(
                event_type="open_write",
                proc_name="sh",
                fd_name="/tmp/x/release_agent",
                cmdline="sh -c 'echo /exploit > /tmp/x/release_agent'",
            )
        )
        assert any(
            a.rule == "Cgroup Release Agent Escape Attempt" and a.priority == "CRITICAL"
            for a in alerts
        )

    def test_cve_2022_0847_dirty_pipe_proc_self_mem_write_blocked(self) -> None:
        mac = MACProfileValidator.from_configmap_template(
            CHART_DIR / "templates" / "apparmor-profile-configmap.yaml"
        )
        assert "deny /proc/self/mem w," in mac.apparmor_text

        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        alerts = falco.evaluate_event(
            RuntimeEvent(event_type="open_write", proc_name="sh", fd_name="/proc/self/mem")
        )
        assert any(a.rule == "Cgroup Release Agent Escape Attempt" for a in alerts)

    def test_seccomp_denies_all_20_dangerous_kernel_escape_syscalls(self) -> None:
        seccomp = SeccompProfileValidator.from_configmap_template(
            CHART_DIR / "templates" / "seccomp-profile-configmap.yaml"
        )
        ok, issues = seccomp.validate()
        assert ok is True, issues
        assert seccomp.default_action == "SCMP_ACT_ERRNO"
        for syscall in DANGEROUS_SYSCALLS:
            assert seccomp.is_syscall_allowed(syscall) is False, f"{syscall} must be blocked"

    def test_readonly_rootfs_and_gvisor_runtime_enforced_in_secure_deployment(self) -> None:
        values = yaml.safe_load((CHART_DIR / "values-security-enhanced.yaml").read_text("utf-8"))
        assert values["runtime"]["class"] == "gvisor"
        assert values["securityContext"]["readOnlyRootFilesystem"] is True
        assert values["securityContext"]["allowPrivilegeEscalation"] is False

        dep_raw = (CHART_DIR / "templates" / "deployment-secure.yaml").read_text("utf-8")
        assert "runtimeClassName:" in dep_raw
        assert "readOnlyRootFilesystem: true" in dep_raw
        assert "medium: Memory" in dep_raw

    def test_operational_scripts_exist_and_have_strict_bash_headers(self) -> None:
        for script_name in (
            "install-gvisor.sh",
            "apply-security-profiles.sh",
            "test-sandbox-isolation.sh",
        ):
            path = CHART_DIR / "scripts" / script_name
            assert path.is_file(), f"Missing {path}"
            content = path.read_text(encoding="utf-8")
            assert content.startswith("#!/usr/bin/env bash")
            assert "set -euo pipefail" in content

    def test_auditor_flags_misconfigured_seccomp_or_falco_profiles(self, tmp_path: Path) -> None:
        bad_seccomp = SeccompProfileValidator(
            {
                "defaultAction": "SCMP_ACT_ALLOW",
                "syscalls": [{"names": ["mount", "ptrace"], "action": "SCMP_ACT_ALLOW"}],
            }
        )
        ok, issues = bad_seccomp.validate()
        assert ok is False
        assert any("defaultAction" in i for i in issues)
        assert any("mount" in i for i in issues)

        bad_falco = FalcoRuleEngine([{"rule": "Incomplete", "priority": "BOGUS"}])
        f_ok, f_issues = bad_falco.validate_rules()
        assert f_ok is False
        assert len(f_issues) >= 3

        bad_mac = MACProfileValidator("profile weak {}")
        m_ok, m_issues = bad_mac.validate_apparmor()
        assert m_ok is False
        assert len(m_issues) >= 5


@pytest.mark.integration_real
def test_live_kubernetes_gvisor_runtimeclass_smoke() -> None:
    """Opt-in live cluster test (skipped cleanly unless PVS_LIVE_K8S_GVISOR=true)."""
    if os.environ.get("PVS_LIVE_K8S_GVISOR", "").lower() != "true":
        pytest.skip("Requires live Kubernetes cluster with gVisor (set PVS_LIVE_K8S_GVISOR=true)")
    res = subprocess.run(
        ["kubectl", "get", "runtimeclass", "gvisor"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert res.returncode == 0, f"gVisor RuntimeClass missing: {res.stderr}"
