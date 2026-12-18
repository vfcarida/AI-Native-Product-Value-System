"""Validation tests for CFF 1.2.0 CITATION.cff, .zenodo.json, and README citation (W8-05)."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_citation_cff_complies_with_cff_1_2_0_schema() -> None:
    """CITATION.cff satisfies CFF 1.2.0 required fields, Apache-2.0 license, and real URL."""
    cff_path = REPO_ROOT / "CITATION.cff"
    assert cff_path.exists()
    data = yaml.safe_load(cff_path.read_text(encoding="utf-8"))
    assert data["cff-version"] == "1.2.0"
    assert data["title"] == "AI-Native Product Value System"
    assert data["type"] == "software"
    assert data["license"] == "Apache-2.0"
    assert isinstance(data["authors"], list) and len(data["authors"]) >= 1
    assert "vfcarida/AI-Native-Product-Value-System" in data["repository-code"]
    assert "[org]" not in str(data)
    assert "XXXXXXX" not in str(data)
    assert "preferred-citation" in data
    assert data["preferred-citation"]["year"] == 2026


def test_zenodo_json_is_valid_and_matches_license() -> None:
    """.zenodo.json is valid JSON matching repository Apache-2.0 license and URL."""
    zenodo_path = REPO_ROOT / ".zenodo.json"
    assert zenodo_path.exists()
    data = json.loads(zenodo_path.read_text(encoding="utf-8"))
    assert data["title"] == "AI-Native Product Value System"
    assert data["license"] == "Apache-2.0"
    assert data["upload_type"] == "software"
    assert isinstance(data["creators"], list) and len(data["creators"]) >= 1
    assert "[org]" not in json.dumps(data)


def test_readme_contains_bibtex_apa_and_mla_citation_formats() -> None:
    """README.md exposes BibTeX, APA, and MLA citation blocks referencing CITATION.cff."""
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Citation" in readme
    assert "@software{" in readme
    assert "**BibTeX**" in readme
    assert "**APA**" in readme
    assert "**MLA**" in readme
    assert "CITATION.cff" in readme
