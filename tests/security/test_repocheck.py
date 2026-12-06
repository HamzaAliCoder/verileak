"""T-27: warn when an expected-values file could be committed."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from verileak import repocheck
from verileak.cli import main

import canaries

NAME = canaries.NAME
GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git not installed")


def _git(repo: Path, *args: str) -> None:
    subprocess.run([GIT or "git", "-C", str(repo), *args], check=True, capture_output=True)  # noqa: S603


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    if GIT is None:
        pytest.skip("git not installed")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    (root / ".gitignore").write_text("secret/\n", encoding="utf-8")
    return root


def _values(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{NAME}\n", encoding="utf-8")
    return path


def test_outside_a_work_tree(tmp_path: Path) -> None:
    f = _values(tmp_path / "plain" / "expected.txt")
    if repocheck._work_tree(f.resolve()) is not None:
        pytest.skip("temporary directory is itself inside a git work tree")
    assert repocheck.exposure(f) == "outside"
    assert repocheck.warning_for("file1", f) is None


@needs_git
def test_not_ignored(repo: Path) -> None:
    assert repocheck.exposure(_values(repo / "expected.txt")) == "not_ignored"


@needs_git
def test_ignored(repo: Path) -> None:
    assert repocheck.exposure(_values(repo / "secret" / "expected.txt")) == "ignored"


@needs_git
def test_tracked(repo: Path) -> None:
    f = _values(repo / "expected.txt")
    _git(repo, "add", "expected.txt")
    assert repocheck.exposure(f) == "tracked"
    assert "tracked by git" in (repocheck.warning_for("file1", f) or "")


@needs_git
def test_ignored_but_tracked_counts_as_tracked(repo: Path) -> None:
    f = _values(repo / "secret" / "expected.txt")
    _git(repo, "add", "-f", "secret/expected.txt")
    assert repocheck.exposure(f) == "tracked"


def test_without_git(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repocheck.shutil, "which", lambda _name: None)
    f = _values(repo / "expected.txt")
    assert repocheck.exposure(f) == "unknown"
    assert "could not check" in (repocheck.warning_for("file1", f) or "")


@needs_git
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell script as fsmonitor")
def test_repository_configured_programs_are_not_run(repo: Path) -> None:
    marker = repo.parent / "fsmonitor-ran"
    hook = repo.parent / "monitor.sh"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    hook.chmod(0o755)
    _git(repo, "config", "core.fsmonitor", str(hook))
    f = _values(repo / "expected.txt")
    _git(repo, "-c", "core.fsmonitor=false", "add", "expected.txt")
    assert repocheck.exposure(f) == "tracked"
    assert not marker.exists()


@needs_git
def test_cli_warns_on_stderr_without_path_or_value(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = _values(repo / "expected.txt")
    doc = repo / "out.txt"
    doc.write_text("nothing here", encoding="utf-8")
    code = main(["verify", str(doc), "--expected-file", str(f), "--format", "json"])
    captured = capsys.readouterr()
    assert code == 0  # advisory: the result is unchanged
    assert "warning: expected-values file file1 is inside a git work tree" in captured.err
    assert str(repo) not in captured.err
    assert "expected.txt" not in captured.err
    assert NAME not in captured.err + captured.out


@needs_git
def test_cli_is_quiet_for_ignored_files(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = _values(repo / "secret" / "expected.txt")
    doc = repo / "out.txt"
    doc.write_text("nothing here", encoding="utf-8")
    main(["verify", str(doc), "--expected-file", str(f)])
    assert "warning" not in capsys.readouterr().err


@needs_git
def test_require_ignored_stops_before_scanning(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = _values(repo / "expected.txt")
    doc = repo / "out.txt"
    doc.write_text(f"leak {NAME}", encoding="utf-8")
    code = main(["verify", str(doc), "--expected-file", str(f), "--require-ignored"])
    captured = capsys.readouterr()
    assert code == 64
    assert "file1 is inside a git work tree and not ignored" in captured.err
    assert "(--require-ignored)" in captured.err
    assert captured.out == ""  # no scan ran
    assert "expected.txt" not in captured.err
    assert NAME not in captured.err


@needs_git
def test_require_ignored_accepts_ignored_files(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = _values(repo / "secret" / "expected.txt")
    doc = repo / "out.txt"
    doc.write_text(f"leak {NAME}", encoding="utf-8")
    code = main(
        ["verify", str(doc), "--expected-file", str(f), "--require-ignored", "--format", "json"]
    )
    assert code == 1  # the scan ran and found the leak
    assert NAME not in capsys.readouterr().out


def test_require_ignored_accepts_files_outside_a_work_tree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = _values(tmp_path / "plain" / "expected.txt")
    if repocheck._work_tree(f.resolve()) is not None:
        pytest.skip("temporary directory is inside a git work tree")
    doc = tmp_path / "out.txt"
    doc.write_text("nothing here", encoding="utf-8")
    code = main(["verify", str(doc), "--expected-file", str(f), "--require-ignored"])
    assert code == 0
    capsys.readouterr()
