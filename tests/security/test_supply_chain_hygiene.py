"""Task 05 TDD tests: OpenSSF supply chain hygiene, SHA-pinned Actions, IaC, and SECURITY.md."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"


def test_all_github_actions_are_sha_pinned_and_top_level_read_only() -> None:
    """100% of external uses: refs are 40-char commit SHAs and top-level permissions are read."""
    uses_re = re.compile(r"uses:\s*([^\s#]+)")
    sha_re = re.compile(r"@[0-9a-f]{40}$")
    unpinned: list[str] = []
    write_top_perms: list[str] = []
    prt_files: list[str] = []

    for wf in sorted(WORKFLOWS_DIR.glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        if "pull_request_target" in text:
            prt_files.append(wf.name)
        for match in uses_re.finditer(text):
            ref = match.group(1)
            if ref.startswith("./"):
                continue
            if not sha_re.search(ref):
                unpinned.append(f"{wf.name}: {ref}")

        doc = yaml.safe_load(text) or {}
        top_perms = doc.get("permissions")
        assert isinstance(top_perms, dict), f"{wf.name} missing explicit top-level permissions:"
        for scope, level in top_perms.items():
            if level != "read":
                write_top_perms.append(f"{wf.name}: {scope}={level}")

    assert unpinned == [], f"Unpinned external GitHub Actions found: {unpinned}"
    assert write_top_perms == [], f"Top-level write permissions found: {write_top_perms}"
    assert prt_files == [], f"Unsafe pull_request_target found: {prt_files}"


def test_workflows_have_no_illegal_github_expressions() -> None:
    """Reject illegal `secrets.*` in `if:`, double quotes in `${{ }}`, dup keys & job `env.*`."""

    class _DupKeyLoader(yaml.SafeLoader):
        pass

    def _construct_no_dup(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict[object, object]:
        mapping: dict[object, object] = {}
        for k_node, v_node in node.value:
            key = loader.construct_object(k_node, deep=False)
            if key in mapping:
                raise ValueError(f"duplicate YAML key {key!r} at line {k_node.start_mark.line + 1}")
            mapping[key] = loader.construct_object(v_node, deep=False)
        return mapping

    _DupKeyLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_no_dup
    )

    bad_exprs: list[str] = []
    for wf in sorted(WORKFLOWS_DIR.glob("*.yml")):
        raw = wf.read_text(encoding="utf-8")
        try:
            doc = yaml.load(raw, Loader=_DupKeyLoader) or {}  # noqa: S506
        except ValueError as exc:
            bad_exprs.append(f"{wf.name}: {exc}")
            continue
        for lineno, line in enumerate(raw.splitlines(), start=1):
            if re.search(r"\bif:\s*.*secrets\.", line):
                bad_exprs.append(f"{wf.name}:{lineno}: secrets in if condition")
            for expr in re.findall(r"\$\{\{(.*?)\}\}", line):
                if '"' in expr:
                    bad_exprs.append(f"{wf.name}:{lineno}: double-quoted literal in expression")
        for jname, job in (doc.get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            j_display = str(job.get("name") or "")
            if "env." in j_display:
                bad_exprs.append(f"{wf.name}:{jname}: env.* not valid in job name")
            env_cfg = job.get("environment")
            env_name = env_cfg.get("name", "") if isinstance(env_cfg, dict) else str(env_cfg or "")
            if "env." in str(env_name):
                bad_exprs.append(f"{wf.name}:{jname}: env.* not valid in job environment")
    assert bad_exprs == [], f"Illegal GitHub Actions syntax/expressions found: {bad_exprs}"


def test_workflows_have_no_curl_pipes_or_raw_input_shell_injections() -> None:
    """Zero unverified curl|sh/curl|tar pipes and zero raw input shell interpolations."""
    curl_pipe_re = re.compile(
        r"curl\b[^|\n]*\|\s*(?:[A-Z0-9_]+=[^\s]+\s+)*(?:ba)?sh\b|curl\b[^|\n]*\|\s*tar\b"
    )
    raw_inj_re = re.compile(
        r"\$\{\{\s*(?:github\.event\.inputs\.[^}]+|steps\.changed\.outputs\.files[^}]*)\s*\}\}"
    )
    bad_pipes: list[str] = []
    bad_injs: list[str] = []

    for wf in sorted(WORKFLOWS_DIR.glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        if curl_pipe_re.search(text):
            bad_pipes.append(wf.name)
        doc = yaml.safe_load(text) or {}
        for job_name, job in (doc.get("jobs") or {}).items():
            for step in (job or {}).get("steps") or []:
                run_cmd = str((step or {}).get("run") or "")
                if raw_inj_re.search(run_cmd):
                    bad_injs.append(f"{wf.name}:{job_name}")
                for danger in ("inputs.reason", "inputs.hotfix_reason", "inputs.test_filter"):
                    if f"${{{{ {danger}" in run_cmd:
                        bad_injs.append(f"{wf.name}:{job_name}:{danger}")

    assert bad_pipes == [], f"Unverified curl pipe downloads found: {bad_pipes}"
    assert bad_injs == [], f"Raw shell expression injections found: {bad_injs}"


def test_scorecard_codeql_secret_scan_and_dependabot_coverage() -> None:
    """OpenSSF Scorecard, CodeQL JS/TS, web Trivy/npm audit, expanded secret scan & Dependabot."""
    scorecard = WORKFLOWS_DIR / "scorecard.yml"
    assert scorecard.is_file(), ".github/workflows/scorecard.yml missing"
    assert "ossf/scorecard-action@" in scorecard.read_text(encoding="utf-8")

    sec_scan = (WORKFLOWS_DIR / "security-scan.yml").read_text(encoding="utf-8")
    assert "javascript-typescript" in sec_scan
    assert "web/Dockerfile" in sec_scan or "./web" in sec_scan
    assert "npm audit --audit-level=high" in sec_scan

    secret_scan = (WORKFLOWS_DIR / "secret-scan.yml").read_text(encoding="utf-8")
    for path_tok in ("web/src/", "deploy/", ".github/", "scripts/"):
        assert path_tok in secret_scan, f"secret-scan.yml missing {path_tok}"

    dep = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    ecosystems = {(u["package-ecosystem"], u["directory"]) for u in dep["updates"]}
    assert ("npm", "/web") in ecosystems
    assert ("docker", "/web") in ecosystems
    assert ("terraform", "/deploy/terraform/environments/eks-production") in ecosystems
    gha = [u for u in dep["updates"] if u["package-ecosystem"] == "github-actions"][0]
    assert gha["schedule"]["interval"] == "weekly"


def test_iac_helm_compose_terraform_and_sandbox_dockerfiles_hardened() -> None:
    """Helm zero-trust CIDRs + web secretKeyRef, hardened Compose staging, read-only TF PR role."""
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "POSTGRES_HOST_AUTH_METHOD: trust" not in compose
    assert "PVS_ALLOW_ANONYMOUS_DEV: ${PVS_ALLOW_ANONYMOUS_DEV:-true}" not in compose
    assert "PVS_ALLOW_DEV_LOGIN: ${PVS_ALLOW_DEV_LOGIN:-true}" not in compose
    assert 'GF_AUTH_ANONYMOUS_ENABLED: "true"' not in compose

    sec_vals = yaml.safe_load(
        (
            REPO_ROOT
            / "deploy"
            / "helm"
            / "product-value-system"
            / "values-security-enhanced.yaml"
        ).read_text(encoding="utf-8")
    )
    egress = sec_vals["networkPolicy"]["egress"]
    assert "allowedEndpoints" not in egress
    assert "allowedCidrs" in egress and isinstance(egress["allowedCidrs"], list)

    netpol_zt = (
        REPO_ROOT
        / "deploy"
        / "helm"
        / "product-value-system"
        / "templates"
        / "network-policy-zero-trust.yaml"
    ).read_text(encoding="utf-8")
    assert "169.254.0.0/16" in netpol_zt

    web_dep = (
        REPO_ROOT
        / "deploy"
        / "helm"
        / "product-value-system"
        / "templates"
        / "web-deployment.yaml"
    ).read_text(encoding="utf-8")
    assert "envFrom:" not in web_dep
    assert "secretKeyRef:" in web_dep
    assert "PVS_WEB_SESSION_SECRET" in web_dep

    tf_oidc = (
        REPO_ROOT / "deploy" / "terraform" / "modules" / "github-oidc" / "main.tf"
    ).read_text(encoding="utf-8")
    assert "tf_state_read" in tf_oidc
    assert "policy_arn = aws_iam_policy.tf_state_read.arn" in tf_oidc

    py_sbx = (REPO_ROOT / "deploy" / "docker" / "Dockerfile.sandbox-python").read_text(
        encoding="utf-8"
    )
    ts_sbx = (REPO_ROOT / "deploy" / "docker" / "Dockerfile.sandbox-typescript").read_text(
        encoding="utf-8"
    )
    assert "requests==" in py_sbx and "httpx==" in py_sbx
    assert "typescript@" in ts_sbx and "ts-node@" in ts_sbx


def test_canonical_root_security_md_without_conflicting_tables() -> None:
    """Root SECURITY.md is canonical (6.x/7.x) and .github/docs SECURITY.md point to it cleanly."""
    root_sec = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "7.x" in root_sec and "6.x" in root_sec
    assert "advisories/new" in root_sec

    gh_sec = (REPO_ROOT / ".github" / "SECURITY.md").read_text(encoding="utf-8")
    doc_sec = (REPO_ROOT / "docs" / "SECURITY.md").read_text(encoding="utf-8")
    assert "../SECURITY.md" in gh_sec
    assert "../SECURITY.md" in doc_sec
    assert "| `4.x`" not in gh_sec
    assert "| 5.x" not in doc_sec
