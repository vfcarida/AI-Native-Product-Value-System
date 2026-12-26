"""Sphinx documentation builder configuration for AI-Native Product Value System (W8-01)."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _read_project_version() -> str:
    pyproject = ROOT_DIR / "pyproject.toml"
    if pyproject.exists():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        return str(data.get("project", {}).get("version", "7.0.10"))
    return "7.0.10"


# -- Project information -----------------------------------------------------
project = "AI-Native Product Value System"
copyright = "2026, AI-Native Product Value System Contributors"
author = "AI-Native Product Value System Contributors"
release = _read_project_version()
version = ".".join(release.split(".")[:2])

# -- General configuration ---------------------------------------------------
extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
    "sphinx.ext.autosummary",
    "sphinx.ext.coverage",
    "sphinx_autodoc_typehints",
    "sphinx_copybutton",
    "myst_parser",
]

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

root_doc = "index"
templates_path = ["_templates"]
exclude_patterns = [
    "_build",
    "Thumbs.db",
    ".DS_Store",
    # Exclude legacy standalone markdown guides outside the Sphinx toctree so
    # strict `-W` builds remain focused on the Sphinx + Diátaxis hierarchy.
    "adr/ADR-0001-*.md",
    "adr/ADR-0002-*.md",
    "adr/ADR-0003-*.md",
    "adr/ADR-0004-*.md",
    "adr/ADR-0005-*.md",
    "adr/ADR-0006-*.md",
    "adr/README.md",
    "adapters/**",
    "agents/**",
    "architecture/**",
    "community/**",
    "compliance/**",
    "deployment/**",
    "developer/**",
    "evaluation/**",
    "feature_flags/**",
    "howto/**",
    "maintainers/**",
    "metrics/**",
    "monitoring/**",
    "onboarding/**",
    "operations/**",
    "orchestration/**",
    "orchestrator/**",
    "performance/**",
    "product/**",
    "reference/README.md",
    "reference/api/**",
    "reference/configuration/**",
    "reference/schemas/**",
    "routing/**",
    "runbooks/**",
    "security/**",
    "simulation/**",
    "testing/**",
    "troubleshooting/**",
    "*.md",
]

# Mock optional third-party extras so autodoc succeeds in minimal build envs
autodoc_mock_imports = [
    "aiofiles",
    "aiosqlite",
    "alembic",
    "anthropic",
    "asyncpg",
    "boto3",
    "botocore",
    "cedarpy",
    "click",
    "docker",
    "matplotlib",
    "mutmut",
    "prompt_toolkit",
    "radon",
    "git",
    "hvac",
    "inquirer",
    "mlflow",
    "openai",
    "presidio_analyzer",
    "presidio_anonymizer",
    "psycopg",
    "pyroute2",
    "redis",
    "spacy",
    "sqlalchemy",
    "temporalio",
    "tenacity",
    "tiktoken",
    "tinytroupe",
    "websockets",
    "xxhash",
]

# -- Napoleon (Google style docstrings) --------------------------------------
napoleon_google_docstring = True
napoleon_numpy_docstring = False
napoleon_include_init_with_doc = True
napoleon_include_private_with_doc = False
napoleon_include_special_with_doc = False
napoleon_use_admonition_for_examples = True
napoleon_use_admonition_for_notes = True
napoleon_use_admonition_for_references = True

# -- Autodoc & Typehints -----------------------------------------------------
autodoc_default_options = {
    "members": True,
    "member-order": "bysource",
    "undoc-members": False,
    "show-inheritance": True,
    "exclude-members": "__weakref__,model_config,model_fields,model_computed_fields",
}
autodoc_typehints = "description"
autodoc_typehints_description_target = "documented"
typehints_fully_qualified = False
always_use_bars_union = True
suppress_warnings = [
    "autodoc.import_object",
    "sphinx_autodoc_typehints.forward_reference",
    "sphinx_autodoc_typehints.guarded_import",
]

# -- Autosummary -------------------------------------------------------------
autosummary_generate = False
autosummary_imported_members = False

# -- Intersphinx -------------------------------------------------------------
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}
intersphinx_timeout = 5

# -- HTML Output (Sphinx RTD Theme) ------------------------------------------
html_theme = "sphinx_rtd_theme"
html_theme_options = {
    "navigation_depth": 4,
    "collapse_navigation": False,
    "sticky_navigation": True,
    "includehidden": True,
    "titles_only": False,
}
html_title = f"{project} v{release}"
html_static_path = ["_static"]
html_search_language = "en"
html_search_options = {"type": "default"}

# -- Copybutton --------------------------------------------------------------
copybutton_prompt_text = r">>> |\.\.\. |\$ "
copybutton_prompt_is_regexp = True

# -- Linkcheck ---------------------------------------------------------------
linkcheck_timeout = 5
linkcheck_retries = 1
linkcheck_ignore = [
    r"http://localhost.*",
    r"http://127\.0\.0\.1.*",
    r"https://.*\.example\.(com|invalid).*",
]
