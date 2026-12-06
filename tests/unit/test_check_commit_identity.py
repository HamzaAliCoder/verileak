"""Tests for scripts/check_commit_identity.py (maintainer commit identity guard)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_commit_identity.py"
_OTHER = "".join(["someone", "@", "example.org"])
_GITHUB = "".join(["noreply", "@", "github.com"])


@pytest.fixture(scope="module")
def ident() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_commit_identity", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _commit(repo: Path, name: str, email: str, committer: tuple[str, str] | None = None) -> None:
    c_name, c_email = committer or (name, email)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": c_name,
        "GIT_COMMITTER_EMAIL": c_email,
    }
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "x"],  # noqa: S607
        cwd=repo,
        env=env,
        check=True,
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607 - fixed argv
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_maintainer_with_noreply_passes(ident: ModuleType, repo: Path) -> None:
    _commit(repo, "Hamza Ali", ident.MAINTAINER_EMAIL)
    assert ident.problems_in("HEAD") == []


def test_maintainer_name_with_other_address_fails_without_printing_it(
    ident: ModuleType, repo: Path
) -> None:
    _commit(repo, "Hamza Ali", _OTHER)
    problems = ident.problems_in("HEAD")
    assert len(problems) == 2  # author and committer
    assert all(_OTHER not in p for p in problems)


def test_web_merge_committer_with_maintainer_author_is_checked(
    ident: ModuleType, repo: Path
) -> None:
    _commit(repo, "Hamza Ali", _OTHER, committer=("GitHub", _GITHUB))
    assert [p.split(": ")[1].split(" ")[0] for p in ident.problems_in("HEAD")] == ["author"]


def test_other_contributors_are_not_restricted(ident: ModuleType, repo: Path) -> None:
    _commit(repo, "Another Person", _OTHER)
    assert ident.problems_in("HEAD") == []


def test_pre_push_stdin_parsing(ident: ModuleType) -> None:
    zero = ident.ZERO_SHA
    a, b = "a" * 40, "b" * 40
    stdin = f"refs/heads/x {a} refs/heads/x {b}\nrefs/heads/new {a} refs/heads/new {zero}\n"
    stdin += f"(delete) {zero} refs/heads/old {b}\n"
    assert ident.pre_push_rev_args(stdin) == [[f"{b}..{a}"], [a, "--not", "--remotes"]]


def test_main_reports_ok(ident: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _commit(repo, "Hamza Ali", ident.MAINTAINER_EMAIL)
    assert ident.main(["HEAD"]) == 0
    assert "commit identity: ok" in capsys.readouterr().out
