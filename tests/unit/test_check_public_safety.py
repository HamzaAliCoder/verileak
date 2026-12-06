"""Tests for the repository public-safety guard (scripts/check_public_safety.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_public_safety.py"


@pytest.fixture(scope="module")
def guard() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_public_safety", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Credential-shaped samples are assembled at runtime so that no literal token
# shape is ever committed (it would trip secret scanners and push protection).
def _j(*parts: str) -> str:
    return "".join(parts)


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        (_j("gh", "p_", "A" * 36), "github_token"),
        (_j("AK", "IA", "Q" * 16), "aws_access_key"),
        (_j("-----BEGIN ", "RSA PRIVATE ", "KEY-----"), "private_key_block"),
        (_j("C:", "/", "Users", "/", "someone", "/x"), "local_user_path"),
        (_j("person", "@", "gmail.com"), "email_address"),
        (_j("see ", "OWNER_", "DIRECTIVE", "_S001"), "private_marker"),
    ],
)
def test_flags_sensitive_content(guard: ModuleType, text: str, rule: str) -> None:
    findings = guard.scan([("docs/x.md", text.encode())])
    assert (rule, "docs/x.md", 1) in findings


@pytest.mark.parametrize(
    "text",
    [
        "contact: zara.testperson@example.com",
        "Hamza Ali <207353521+HamzaAliCoder@users.noreply.github.com>",
        "committer: GitHub <noreply@github.com>",
        "ordinary prose without anything sensitive",
    ],
)
def test_allows_public_content(guard: ModuleType, text: str) -> None:
    assert guard.scan([("README.md", text.encode())]) == []


def test_other_github_addresses_are_still_flagged(guard: ModuleType) -> None:
    text = "".join(["someone", "@", "github.com"])
    assert ("email_address", "README.md", 1) in guard.scan([("README.md", text.encode())])


@pytest.mark.parametrize(
    "path",
    [
        _j("track", "ing/STATUS.md"),
        _j("priv", "ate/notes.md"),
        _j("CLA", "UDE.md"),
        _j("x/", "OWNER_", "DIRECTIVE", "_S9.md"),
    ],
)
def test_flags_forbidden_paths(guard: ModuleType, path: str) -> None:
    assert ("forbidden_path", path, 0) in guard.scan([(path, b"")])


def test_binary_checked_by_path_only(guard: ModuleType) -> None:
    data = b"\x00\x01" + _j("AK", "IA", "Q" * 16).encode()
    assert guard.scan([("fixtures/a.pdf", data)]) == []


def test_main_reports_without_printing_value(
    guard: ModuleType, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _j("gh", "p_", "B" * 36)
    monkeypatch.setattr(guard, "_staged", lambda: iter([("a.txt", secret.encode())]))
    assert guard.main([]) == 1
    captured = capsys.readouterr()
    assert "github_token | a.txt | 1" in captured.out
    assert secret not in captured.out + captured.err


def test_main_clean_exit_zero(guard: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guard, "_staged", lambda: iter([("a.txt", b"hello")]))
    assert guard.main([]) == 0
