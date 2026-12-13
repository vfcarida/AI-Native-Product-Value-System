"""Privilege escalation, Linux capabilities, RBAC, and MAC enforcement tests (W7-02)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from product_value_system.sandbox.zero_trust import (
    FalcoRuleEngine,
    MACProfileValidator,
    RuntimeEvent,
    SeccompProfileValidator,
)

CHART_DIR = Path("deploy/helm/product-value-system")


class TestPrivilegeEscalationDefense:
    """Validate least-privilege capabilities, non-root execution, RBAC, and Falco alerts."""

    def test_all_linux_capabilities_dropped_and_none_added(self) -> None:
        values = yaml.safe_load((CHART_DIR / "values-security-enhanced.yaml").read_text("utf-8"))
        caps = values["securityContext"]["capabilities"]
        assert caps["drop"] == ["ALL"]
        assert caps["add"] == []
        assert values["securityContext"]["allowPrivilegeEscalation"] is False

    def test_non_root_nobody_uid_gid_and_selinux_mcs_enforced(self) -> None:
        values = yaml.safe_load((CHART_DIR / "values-security-enhanced.yaml").read_text("utf-8"))
        psc = values["podSecurityContext"]
        assert psc["runAsNonRoot"] is True
        assert psc["runAsUser"] == 65534
        assert psc["runAsGroup"] == 65534
        assert psc["fsGroup"] == 65534
        assert MACProfileValidator.validate_selinux_mcs(psc["seLinuxOptions"]["level"]) is True
        assert MACProfileValidator.validate_selinux_mcs("unconfined") is False

    def test_service_account_disables_token_automount_and_limits_rbac(self) -> None:
        sa_raw = (CHART_DIR / "templates" / "service-account-limited.yaml").read_text("utf-8")
        assert "automountServiceAccountToken: false" in sa_raw
        assert "kind: ClusterRole" not in sa_raw
        assert '"secrets"' not in sa_raw
        assert '"pods/exec"' not in sa_raw
        assert 'verbs: ["get", "list"]' in sa_raw

    def test_host_namespaces_disabled_in_secure_deployment(self) -> None:
        dep_raw = (CHART_DIR / "templates" / "deployment-secure.yaml").read_text("utf-8")
        assert "hostNetwork: false" in dep_raw
        assert "hostPID: false" in dep_raw
        assert "hostIPC: false" in dep_raw
        assert "enableServiceLinks: false" in dep_raw

    @pytest.mark.parametrize(
        "proc_name,cmdline",
        [
            ("sudo", "sudo -s"),
            ("su", "su - root"),
            ("pkexec", "pkexec /bin/sh"),
            ("sh", "sh -c 'setcap cap_sys_admin+ep /tmp/pwn'"),
            ("sh", "sh -c 'chmod +s /tmp/sh'"),
        ],
    )
    def test_falco_detects_all_privilege_escalation_techniques(
        self, proc_name: str, cmdline: str
    ) -> None:
        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        alerts = falco.evaluate_event(
            RuntimeEvent(event_type="spawned_process", proc_name=proc_name, cmdline=cmdline)
        )
        assert any(
            a.rule == "Privilege Escalation Attempt" and a.priority == "CRITICAL" for a in alerts
        )

    def test_apparmor_denies_privileged_capabilities_and_ptrace(self) -> None:
        mac = MACProfileValidator.from_configmap_template(
            CHART_DIR / "templates" / "apparmor-profile-configmap.yaml"
        )
        for cap_rule in (
            "deny capability sys_admin,",
            "deny capability sys_ptrace,",
            "deny capability sys_module,",
            "deny capability setuid,",
            "deny capability setgid,",
            "deny ptrace,",
        ):
            assert cap_rule in mac.apparmor_text

    def test_seccomp_blocks_privilege_and_kernel_module_syscalls(self) -> None:
        seccomp = SeccompProfileValidator.from_configmap_template(
            CHART_DIR / "templates" / "seccomp-profile-configmap.yaml"
        )
        for syscall in ("setuid", "setgid", "capset", "ptrace", "init_module", "finit_module"):
            assert seccomp.is_syscall_allowed(syscall) is False
        # Essential runtime syscalls remain permitted
        for needed in ("read", "write", "socket", "connect", "epoll_wait", "futex"):
            assert seccomp.is_syscall_allowed(needed) is True

    def test_host_events_outside_container_do_not_false_positive_falco(self) -> None:
        falco = FalcoRuleEngine.from_yaml(CHART_DIR / "falco" / "falco-rules-ai-agent.yaml")
        alerts = falco.evaluate_event(
            RuntimeEvent(
                event_type="spawned_process",
                proc_name="sudo",
                cmdline="sudo systemctl status containerd",
                in_container=False,
            )
        )
        assert alerts == []
