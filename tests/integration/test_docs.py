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
    if sys.platform == "darwin":  # macOS adds one note: its memory limit is not enforced
        out = out.replace("  note    worker.memory_limit_unenforced  worker\n", "", 1)
    assert out == _readme_sample()


def test_readme_options_exist(capsys: pytest.CaptureFixture[str]) -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for command in ("scan", "verify", "selftest"):
        main([command, "--help"])
    helptext = capsys.readouterr().out
    for option in set(re.findall(r"`(--[a-z-]+)", text)):
        assert option in helptext, option
