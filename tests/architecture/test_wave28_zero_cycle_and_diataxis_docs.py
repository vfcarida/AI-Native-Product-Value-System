"""Wave 28 (v7.6.0) architectural excellence & Diataxis documentation verification tests."""

from __future__ import annotations

from pathlib import Path

import yaml

from product_value_system.adr import ADRManager

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_wave28_adrs_0010_and_0011_satisfy_dual_madr_and_adr_manager_contract() -> None:
    """ADR-0010 and ADR-0011 carry valid MADR frontmatter, ADRManager sections, and README index."""
    adr_dir = REPO_ROOT / "docs" / "adr"
    readme = (adr_dir / "README.md").read_text(encoding="utf-8")
    index_rst = (REPO_ROOT / "docs" / "index.rst").read_text(encoding="utf-8")
    mgr = ADRManager(adr_dir=adr_dir)

    expected = (
        ("ADR-0010", "ADR-0010-asymmetric-pr-governance-and-four-role-sod.md"),
        ("ADR-0011", "ADR-0011-three-route-open-outcome-eval-and-blind-calibration.md"),
    )
    for adr_id, filename in expected:
        path = adr_dir / filename
        assert path.is_file(), f"Missing ADR file: {filename}"
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\n"), f"{filename} must start with YAML frontmatter"
        _, fm_raw, body = text.split("---\n", 2)
        fm = yaml.safe_load(fm_raw)
        assert isinstance(fm, dict)
        assert fm.get("status") == "accepted"
        assert fm.get("date")
        assert fm.get("decision-makers")
        assert "## Context" in body and "## Decision" in body
        assert filename in readme
        assert f"adr/{path.stem}" in index_rst

        parsed = mgr.get(adr_id)
        assert parsed is not None
        assert parsed.metadata.id == adr_id
        assert parsed.metadata.status == "accepted"
        assert parsed.context
        assert parsed.decision
        assert len(parsed.alternatives) >= 2
        assert parsed.consequences["positive"]
        assert parsed.validation


def test_wave28_diataxis_how_to_guides_present_and_registered_in_toctree() -> None:
    """Waves 25-27 Diataxis How-To guides exist and are wired into docs/index.rst."""
    index_rst = (REPO_ROOT / "docs" / "index.rst").read_text(encoding="utf-8")
    guides = (
        ("how-to/banking-pr-governance", ("SARIF 2.1.0", "Tetragon", "pvs pr-gov", "ADR-0010")),
        (
            "how-to/everydaybench-measurement-science",
            ("OpenOutcomeEvaluator", "SourceGroundingVerifier", "/calibration", "ADR-0011"),
        ),
    )
    for rel_stem, markers in guides:
        path = REPO_ROOT / "docs" / f"{rel_stem}.md"
        assert path.is_file(), f"Missing Diataxis guide: {path}"
        content = path.read_text(encoding="utf-8")
        for marker in markers:
            assert marker in content, f"{path.name} missing expected content marker: {marker}"
        assert rel_stem in index_rst, f"{rel_stem} missing from docs/index.rst toctree"
