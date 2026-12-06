"""The pre-commit hook definitions stay consistent with the CLI."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from verileak.cli import main

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".pre-commit-hooks.yaml"


def _hooks() -> list[dict[str, str]]:
    # A tiny reader for this flat file, so the test needs no YAML library.
    hooks: list[dict[str, str]] = []
    for line in HOOKS.read_text(encoding="utf-8").splitlines():
        if line.startswith("- id:"):
            hooks.append({"id": line.split(":", 1)[1].strip()})
        elif line.startswith("  ") and ":" in line and hooks:
            key, value = line.strip().split(":", 1)
            hooks[-1][key] = value.strip()
    return hooks


def test_hook_ids_and_languages() -> None:
    hooks = _hooks()
    assert [h["id"] for h in hooks] == ["verileak-verify", "verileak-scan"]
    assert all(h["language"] == "python" for h in hooks)


@pytest.mark.parametrize(
    ("name", "matches"),
    [
        ("a.pdf", True),
        ("dir/B.PDF", True),
        ("c.docx", True),
        ("d.doc", False),
        ("e.pdf.txt", False),
    ],
)
def test_file_pattern(name: str, matches: bool) -> None:
    for hook in _hooks():
        assert bool(re.search(hook["files"], name)) is matches


def test_verify_hook_refuses_committable_expected_files() -> None:
    entry = next(h["entry"] for h in _hooks() if h["id"] == "verileak-verify")
    assert "--require-ignored" in shlex.split(entry)


@pytest.mark.parametrize("hook_id", ["verileak-verify", "verileak-scan"])
def test_hook_entries_are_valid_cli_invocations(
    hook_id: str, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = next(h["entry"] for h in _hooks() if h["id"] == hook_id)
    argv = shlex.split(entry)[1:]
    assert argv[0] in ("verify", "scan")
    assert main([*argv, "--help"]) == 0
    capsys.readouterr()
