"""Build verified GitHub Release notes from CHANGELOG.md and container digests."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def extract_changelog_section(changelog_text: str, version: str) -> str:
    """Extract the Keep a Changelog section matching ``version`` (without leading ``v``).

    Args:
        changelog_text: Full contents of ``CHANGELOG.md``.
        version: Semantic version string (with or without leading ``v``).

    Returns:
        str: Extracted markdown body for the version, or a fallback heading if absent.
    """
    clean_version = version.lstrip("v").strip()
    header_re = re.compile(
        rf"^##\s+\[{re.escape(clean_version)}\][^\n]*\n(.*?)(?=^##\s+\[|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = header_re.search(changelog_text)
    if match:
        body = match.group(1).strip()
        if body:
            return body
    return f"Automated signed release for `v{clean_version}`."


def build_verification_section(
    tag: str,
    repository: str,
    digests: list[str],
) -> str:
    """Render supply-chain verification instructions for Cosign and SLSA attestations.

    Args:
        tag: Git release tag (e.g., ``v7.1.0``).
        repository: GitHub ``owner/repo`` slug.
        digests: List of immutable ``ghcr.io/.../image@sha256:...`` references.

    Returns:
        str: Markdown verification section with copy-paste verification commands.
    """
    owner_lower = repository.split("/")[0].lower()
    workflow_identity = (
        f"https://github.com/{repository}/.github/workflows/release.yml@refs/tags/{tag}"
    )
    digest_block = (
        "\n".join(f"- `{item}`" for item in sorted(digests))
        if digests
        else "- _Dry-run build (no container digests published)_"
    )
    primary_image = (
        sorted(digests)[0]
        if digests
        else f"ghcr.io/{owner_lower}/product-value-system:{tag.lstrip('v')}"
    )

    return "\n".join(
        [
            "## Published Container Images (GHCR — Zero-CVE Trivy Verified)",
            "",
            digest_block,
            "",
            "## Supply-Chain Verification (Cosign Keyless + SLSA Build Provenance)",
            "",
            "All Python distributions, container images, CycloneDX/SPDX SBOMs, and",
            "`SHA256SUMS.txt` are signed keylessly via Sigstore Cosign OIDC and",
            "attested with SLSA Build Provenance.",
            "",
            "```bash",
            "# 1. Verify release checksums manifest with Sigstore Cosign",
            "cosign verify-blob \\",
            "  --bundle SHA256SUMS.txt.sigstore.json \\",
            f"  --certificate-identity {workflow_identity} \\",
            "  --certificate-oidc-issuer https://token.actions.githubusercontent.com \\",
            "  SHA256SUMS.txt",
            "sha256sum -c SHA256SUMS.txt --ignore-missing",
            "",
            "# 2. Verify SLSA Build Provenance with GitHub CLI",
            f"gh attestation verify product_value_system-{tag.lstrip('v')}-py3-none-any.whl \\",
            f"  --repo {repository}",
            "",
            "# 3. Verify signed GHCR container image digest",
            "cosign verify \\",
            f"  --certificate-identity {workflow_identity} \\",
            "  --certificate-oidc-issuer https://token.actions.githubusercontent.com \\",
            f"  {primary_image}",
            "```",
        ]
    )


def render_release_notes(
    *,
    tag: str,
    repository: str,
    changelog_path: Path,
    digests_path: Path | None = None,
) -> str:
    """Assemble full markdown release notes for a tagged release.

    Args:
        tag: Git release tag (e.g., ``v7.1.0``).
        repository: GitHub ``owner/repo`` slug.
        changelog_path: Path to ``CHANGELOG.md``.
        digests_path: Optional path to newline-delimited container image digests.

    Returns:
        str: Complete markdown document suitable for ``gh release create`` / ``action-gh-release``.
    """
    changelog_text = changelog_path.read_text(encoding="utf-8") if changelog_path.exists() else ""
    changelog_body = extract_changelog_section(changelog_text, tag)
    digests: list[str] = []
    if digests_path is not None and digests_path.exists():
        digests = [
            line.strip()
            for line in digests_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
    verification = build_verification_section(tag=tag, repository=repository, digests=digests)
    return f"# Release {tag}\n\n{changelog_body}\n\n{verification}\n"


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for generating signed release notes.

    Args:
        argv: Optional CLI argument list.

    Returns:
        int: Zero on success.
    """
    parser = argparse.ArgumentParser(description="Build GitHub Release notes from CHANGELOG.md")
    parser.add_argument("--tag", required=True, help="Release tag (e.g., v7.1.0)")
    parser.add_argument(
        "--repo",
        default="vfcarida/AI-Native-Product-Value-System",
        help="GitHub owner/repo slug",
    )
    parser.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    parser.add_argument("--digests", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    notes = render_release_notes(
        tag=args.tag,
        repository=args.repo,
        changelog_path=args.changelog,
        digests_path=args.digests,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(notes, encoding="utf-8")
    print(f"[OK] Wrote release notes for {args.tag} to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
