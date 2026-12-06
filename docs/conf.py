"""Sphinx configuration for the VeriLeak documentation (Furo theme, MyST Markdown).

Build: uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from verileak import __version__

project = "VeriLeak"
author = "Hamza Ali"
copyright = "Hamza Ali and VeriLeak contributors"
release = __version__
version = __version__

extensions = ["myst_parser", "sphinxcontrib.mermaid", "sphinx_copybutton"]
source_suffix = {".md": "markdown"}
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]
myst_enable_extensions = ["colon_fence", "deflist"]
myst_fence_as_directive = ["mermaid"]
myst_heading_anchors = 3
suppress_warnings = ["myst.header"]

html_theme = "furo"
html_title = "VeriLeak"
html_logo = "assets/verileak-mark.svg"
html_favicon = "assets/verileak-mark.svg"
html_static_path: list[str] = []
html_theme_options = {
    "source_repository": "https://github.com/HamzaAliCoder/verileak/",
    "source_branch": "main",
    "source_directory": "docs/",
    "light_css_variables": {"color-brand-primary": "#0b7285", "color-brand-content": "#0b7285"},
    "dark_css_variables": {"color-brand-primary": "#3bc9db", "color-brand-content": "#3bc9db"},
}
html_show_sphinx = False
html_copy_source = False
