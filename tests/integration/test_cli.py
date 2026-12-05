"""CLI behaviour: exit codes, formats and sensitive-argument restrictions."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from verileak.cli import main

import canaries

NAME = canaries.NAME


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    leak = tmp_path / "leak.txt"
    leak.write_text(f"Dear {NAME}", encoding="utf-8")
    ok = tmp_path / "ok.txt"
    ok.write_text("nothing here", encoding="utf-8")
    expected = tmp_path / "expected.txt"
    expected.write_text(f"# synthetic\n{NAME}\n", encoding="utf-8")
    return {"leak": leak, "ok": ok, "expected": expected, "dir": tmp_path}


def test_verify_leak_json(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "verify",
            str(files["leak"]),
            "--expected-file",
            str(files["expected"]),
            "--format",
            "json",
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    data = json.loads(out)
    assert data["status"] == "LEAK_DETECTED"
    assert data["targets"][0]["findings"][0]["ref"] == "expected:file1:2"


def test_verify_no_findings_text(
    files: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        ["verify", str(files["ok"]), "--expected-file", str(files["expected"]), "--format", "text"]
    )
    assert code == 0
    assert "NO_FINDINGS_WITHIN_SCOPE" in capsys.readouterr().out


def test_verify_stdin(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(NAME + "\n"))
    assert main(["verify", str(files["leak"]), "--expected-stdin", "--format", "json"]) == 1
    assert '"expected:stdin:1"' in capsys.readouterr().out


def test_verify_env(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VERILEAK_EXPECTED_FILE", str(files["expected"]))
    assert main(["verify", str(files["leak"]), "--format", "json"]) == 1
    capsys.readouterr()


def test_verify_without_values_is_usage_error(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("VERILEAK_EXPECTED_FILE", raising=False)
    assert main(["verify", str(files["ok"])]) == 64
    assert "--expected-file" in capsys.readouterr().err


@pytest.mark.parametrize("opt", ["--expected", "--expected=", "--secret", "--term", "--password"])
def test_inline_sensitive_values_refused(opt: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = (
        ["verify", "doc.txt", opt + NAME] if opt.endswith("=") else ["verify", "doc.txt", opt, NAME]
    )
    assert main(args) == 64
    err = capsys.readouterr().err
    assert "not accept sensitive values" in err
    assert NAME not in err


def test_scan_exit_codes(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    (files["dir"] / "blob.bin").write_bytes(b"\x00\x01")
    assert main(["scan", str(files["dir"] / "blob.bin"), "--format", "json"]) == 2
    assert main(["scan", str(files["dir"] / "missing.txt"), "--format", "json"]) == 3
    assert main(["scan", str(files["ok"]), "--format", "json"]) == 0
    capsys.readouterr()


def test_scan_detector_finds_email(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "export.txt"
    f.write_text(f"contact {canaries.EMAIL}", encoding="utf-8")
    assert main(["scan", str(f), "--format", "json"]) == 1
    out = capsys.readouterr().out
    assert canaries.EMAIL not in out
    assert '"rule": "email"' in out


def test_output_file_never_overwritten(
    files: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    out = files["dir"] / "report.json"
    assert main(["scan", str(files["ok"]), "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "NO_FINDINGS_WITHIN_SCOPE"
    assert main(["scan", str(files["ok"]), "-o", str(out)]) == 64
    capsys.readouterr()


def test_usage_errors(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scan"]) == 64
    assert main(["scan", "x", "--format", "xml"]) == 64
    assert main(["bogus"]) == 64
    capsys.readouterr()


def test_options_are_applied(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    key = files["dir"] / "fp.key"
    key.write_bytes(b"k" * 32)
    code = main(
        [
            "scan", str(files["ok"]), "--format", "json", "--detectors", "none",
            "--accept-incomplete", "img.*", "--path-style", "hashed", "--follow-symlinks",
            "--max-file-size", "1000", "--timeout", "5", "--fingerprint-key-file", str(key),
        ]
    )  # fmt: skip
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data["policy"]["accept_incomplete"] == ["img.*"]
    assert data["targets"][0]["target"].startswith("target:")
    assert data["limits"]["max_file_bytes"] == 1000


def test_bad_expected_file_is_config_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    short = tmp_path / "short.txt"
    short.write_text("abc\n", encoding="utf-8")
    assert main(["verify", str(tmp_path), "--expected-file", str(short)]) == 64
    assert "abc" not in capsys.readouterr().err


def test_version_and_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert main(["--version"]) == 0
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "verileak" in out
    assert "pypdf" in out


def test_module_entry_point_and_argv_privacy(files: dict[str, Path]) -> None:
    """PRIV-ARGV: values are read from a file, so no canary appears in argv."""
    args = [sys.executable, "-m", "verileak", "verify", str(files["leak"]),
            "--expected-file", str(files["expected"]), "--format", "json"]  # fmt: skip
    assert all(NAME not in a for a in args)
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", check=False)  # noqa: S603 - fixed argv
    assert proc.returncode == 1
    assert NAME not in proc.stdout + proc.stderr
