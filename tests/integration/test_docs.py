"""The README's sample output must be real, current output."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from verileak.cli import main

import pdf_fixtures as fx

ROOT = Path(__file__).resolve().parents[2]


def _readme_sample() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(r"Real output for a synthetic PDF.*?```text\n(.*?)```", text, re.S)
    assert match, "README sample block not found"
    return match.group(1)


def test_readme_sample_output_matches_the_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("redacted.pdf").write_bytes(
        fx.incremental_redaction("Client Zara Testperson", "Client [REDACTED]")
    )
    Path("expected.txt").write_text("Zara Testperson\n", encoding="utf-8")
    code = main(["verify", "redacted.pdf", "--expected-file", "expected.txt", "--format", "text"])
    assert code == 1
    out = capsys.readouterr().out
    if sys.platform == "darwin":  # macOS adds one note: its memory limit is only polled
        out = out.replace("  note    worker.memory_limit_polled  worker\n", "", 1)
    assert out == _readme_sample()


def test_readme_options_exist(capsys: pytest.CaptureFixture[str]) -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for command in ("scan", "verify", "selftest"):
        main([command, "--help"])
    helptext = capsys.readouterr().out
    for option in set(re.findall(r"`(--[a-z-]+)", text)):
        assert option in helptext, option


DOC_FILES = [
    "README.md",
    "ROADMAP.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "GOVERNANCE.md",
    "TRADEMARK.md",
    "COPYRIGHT.md",
    "AUTHORS.md",
    *(str(p.relative_to(ROOT)) for p in sorted((ROOT / "docs").glob("*.md"))),
    *(
        str(p.relative_to(ROOT))
        for p in sorted((ROOT / "benchmarks").rglob("*.md"))
        if "results" not in p.parts
    ),
]


@pytest.mark.parametrize("name", DOC_FILES)
def test_relative_links_resolve(name: str) -> None:
    path = ROOT / name
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", path.read_text(encoding="utf-8")):
        if "://" in target or target.startswith("mailto:"):
            continue
        assert (path.parent / target).exists(), f"{name}: broken link {target}"


def test_sphinx_toctree_lists_every_page() -> None:
    index = (ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    block = index.split("```{toctree}", 1)[1].split("```", 1)[0]
    entries = {line.strip() for line in block.splitlines() if line.strip() and ":" not in line}
    pages = {p.stem for p in (ROOT / "docs").glob("*.md")} - {"index"}
    assert entries == pages


def test_search_console_verification_tag_is_kept() -> None:
    # Removing this tag un-verifies the Google Search Console property for the docs site.
    conf = (ROOT / "docs" / "conf.py").read_text(encoding="utf-8")
    assert '<meta name="google-site-verification" ' in conf
    assert 'content="RiqoXOhVNX-efPKQvbK2r2kjTKi9WVahrc5x122LwjM" />' in conf
