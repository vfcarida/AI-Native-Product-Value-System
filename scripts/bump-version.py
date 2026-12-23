#!/usr/bin/env python3
"""Single-source SemVer 2.0.0 version synchronizer and CI parity checker.

Reads the canonical release version from ``src/product_value_system/__version__.py``
and verifies or updates all tracked release metadata files atomically so release
bumps never drift across Python, Next.js, Helm, Sphinx, and academic citation files.

Usage:
    python scripts/bump-version.py --check
    python scripts/bump-version.py 7.0.0
    python scripts/bump-version.py --repo-root /path/to/repo --check
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
VERSION_PY_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.M)
PYPROJECT_VER_RE = re.compile(r'(?m)^version\s*=\s*"([^"]+)"')
CITATION_VER_RE = re.compile(r'(?m)^(\s*version:\s*)"([^"]+)"')
CHART_VER_RE = re.compile(r"(?m)^(version:\s*)(\S+)")
CHART_APP_RE = re.compile(r'(?m)^(appVersion:\s*)"([^"]+)"')
VALUES_TAG_RE = re.compile(r'(?m)^(\s*tag:\s*)"v([^"]+)"')
CONF_FALLBACK_RE = re.compile(
    r'(get\("version",\s*)"([^"]+)"(\))|(return\s+)"([^"]+)"'
)


def validate_semver(version: str) -> str:
    """Validate and return a strict SemVer 2.0.0 version string."""
    cleaned = version.strip().lstrip("v")
    if not SEMVER_RE.match(cleaned):
        raise ValueError(f"Invalid SemVer 2.0.0 version: {version!r}")
    return cleaned


def read_canonical_version(repo_root: Path) -> str:
    """Read canonical ``__version__`` from ``src/product_value_system/__version__.py``."""
    ver_file = repo_root / "src" / "product_value_system" / "__version__.py"
    if not ver_file.is_file():
        raise FileNotFoundError(f"Canonical version file missing: {ver_file}")
    m = VERSION_PY_RE.search(ver_file.read_text(encoding="utf-8"))
    if not m:
        raise ValueError(f"Could not parse __version__ in {ver_file}")
    return validate_semver(m.group(1))


def _check_json_versions(path: Path, expected: str, *, is_lock: bool = False) -> list[str]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    drifts: list[str] = []
    if data.get("version") != expected:
        drifts.append(f"{path.name}: version={data.get('version')!r} != {expected!r}")
    if is_lock:
        root_pkg = (data.get("packages") or {}).get("")
        if isinstance(root_pkg, dict) and root_pkg.get("version") != expected:
            drifts.append(
                f"{path.name}: packages[''].version={root_pkg.get('version')!r} != {expected!r}"
            )
    return drifts


def _check_regex_versions(
    path: Path, pattern: re.Pattern[str], group_idx: int, expected: str, label: str
) -> list[str]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    matches = list(pattern.finditer(text))
    if not matches:
        return [f"{label}: expected version pattern not found"]
    drifts: list[str] = []
    for match in matches:
        found = match.group(group_idx)
        if found != expected:
            drifts.append(f"{label}: {found!r} != {expected!r}")
    return drifts


def _check_docs_conf_fallback(path: Path, expected: str) -> list[str]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    drifts: list[str] = []
    for match in CONF_FALLBACK_RE.finditer(text):
        found = match.group(2) if match.group(2) is not None else match.group(5)
        if found != expected:
            drifts.append(f"docs/conf.py: fallback {found!r} != {expected!r}")
    return drifts


def check_version_parity(repo_root: Path) -> tuple[str, list[str]]:
    """Compare all tracked release files against canonical ``__version__.py``."""
    expected = read_canonical_version(repo_root)
    drifts: list[str] = []
    drifts.extend(
        _check_regex_versions(
            repo_root / "pyproject.toml", PYPROJECT_VER_RE, 1, expected, "pyproject.toml"
        )
    )
    drifts.extend(_check_json_versions(repo_root / "web" / "package.json", expected))
    drifts.extend(
        _check_json_versions(repo_root / "web" / "package-lock.json", expected, is_lock=True)
    )
    drifts.extend(
        _check_regex_versions(
            repo_root / "CITATION.cff", CITATION_VER_RE, 2, expected, "CITATION.cff"
        )
    )
    chart = repo_root / "deploy" / "helm" / "product-value-system" / "Chart.yaml"
    drifts.extend(_check_regex_versions(chart, CHART_VER_RE, 2, expected, "Chart.yaml:version"))
    drifts.extend(
        _check_regex_versions(chart, CHART_APP_RE, 2, expected, "Chart.yaml:appVersion")
    )
    sec_vals = (
        repo_root / "deploy" / "helm" / "product-value-system" / "values-security-enhanced.yaml"
    )
    drifts.extend(
        _check_regex_versions(
            sec_vals, VALUES_TAG_RE, 2, expected, "values-security-enhanced.yaml:tag"
        )
    )
    drifts.extend(_check_docs_conf_fallback(repo_root / "docs" / "conf.py", expected))
    return expected, drifts


def _update_json_file(path: Path, new_version: str, *, is_lock: bool = False) -> bool:
    if not path.is_file():
        return False
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    data["version"] = new_version
    if is_lock and isinstance(data.get("packages"), dict) and "" in data["packages"]:
        data["packages"][""]["version"] = new_version
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return True


def _update_regex_file(path: Path, pattern: re.Pattern[str], repl: str, *, count: int = 0) -> bool:
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    updated = pattern.sub(repl, text, count=count)
    path.write_text(updated, encoding="utf-8")
    return True


def bump_version(repo_root: Path, raw_version: str) -> list[str]:
    """Atomically synchronize all tracked version files to ``raw_version``."""
    new_version = validate_semver(raw_version)
    updated: list[str] = []

    ver_py = repo_root / "src" / "product_value_system" / "__version__.py"
    if _update_regex_file(ver_py, VERSION_PY_RE, f'__version__ = "{new_version}"', count=1):
        updated.append("src/product_value_system/__version__.py")

    pyproject = repo_root / "pyproject.toml"
    if _update_regex_file(pyproject, PYPROJECT_VER_RE, f'version = "{new_version}"', count=1):
        updated.append("pyproject.toml")

    if _update_json_file(repo_root / "web" / "package.json", new_version):
        updated.append("web/package.json")

    if _update_json_file(repo_root / "web" / "package-lock.json", new_version, is_lock=True):
        updated.append("web/package-lock.json")

    citation = repo_root / "CITATION.cff"
    if _update_regex_file(citation, CITATION_VER_RE, rf'\g<1>"{new_version}"'):
        updated.append("CITATION.cff")

    chart = repo_root / "deploy" / "helm" / "product-value-system" / "Chart.yaml"
    if chart.is_file():
        text = chart.read_text(encoding="utf-8")
        text = CHART_VER_RE.sub(rf"\g<1>{new_version}", text, count=1)
        text = CHART_APP_RE.sub(rf'\g<1>"{new_version}"', text, count=1)
        chart.write_text(text, encoding="utf-8")
        updated.append("deploy/helm/product-value-system/Chart.yaml")

    sec_vals = (
        repo_root / "deploy" / "helm" / "product-value-system" / "values-security-enhanced.yaml"
    )
    if _update_regex_file(sec_vals, VALUES_TAG_RE, rf'\g<1>"v{new_version}"', count=1):
        updated.append("deploy/helm/product-value-system/values-security-enhanced.yaml")

    conf_py = repo_root / "docs" / "conf.py"
    if conf_py.is_file():
        text = conf_py.read_text(encoding="utf-8")

        def _repl_conf(match: re.Match[str]) -> str:
            if match.group(1) is not None:
                return f'{match.group(1)}"{new_version}"{match.group(3)}'
            return f'{match.group(4)}"{new_version}"'

        conf_py.write_text(CONF_FALLBACK_RE.sub(_repl_conf, text), encoding="utf-8")
        updated.append("docs/conf.py")

    return updated


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for single-source SemVer version checks and bumps."""
    parser = argparse.ArgumentParser(description="PVS Single-Source SemVer Version Manager")
    parser.add_argument(
        "version",
        nargs="?",
        help="Target SemVer 2.0.0 version to write across all tracked release files",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify 100%% parity across tracked release files without editing",
    )
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[1]),
        help="Repository root directory",
    )
    args = parser.parse_args(argv)
    repo_root = Path(args.repo_root).resolve()

    if args.check:
        expected, drifts = check_version_parity(repo_root)
        if drifts:
            print(f"[FAIL] Version drift detected (canonical={expected}):", file=sys.stderr)
            for item in drifts:
                print(f"  - {item}", file=sys.stderr)
            return 1
        print(f"[OK] All tracked release files match canonical version {expected}.")
        return 0

    if not args.version:
        parser.error("Provide a SemVer target version or pass --check.")

    updated = bump_version(repo_root, args.version)
    expected, drifts = check_version_parity(repo_root)
    if drifts:
        print(f"[FAIL] Post-bump parity check failed: {drifts}", file=sys.stderr)
        return 1
    print(f"[OK] Synchronized {len(updated)} files to version {expected}:")
    for rel in updated:
        print(f"  - {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
