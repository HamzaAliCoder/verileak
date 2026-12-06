"""verileak selftest: real checks, and output that is safe for bug reports."""

from __future__ import annotations

import getpass
import json
import os
import tempfile
from pathlib import Path

import pytest

from verileak import selftest
from verileak.cli import main
from verileak.model import Status

FIXED = "Qwerty Zxcvbnmlk"


def test_all_checks_pass_in_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(selftest, "_canary", lambda: FIXED)
    result = selftest.main("none")
    failed = [c for c in result["checks"] if not c["passed"]]
    assert failed == []
    assert len(result["checks"]) == len(selftest.CHECKS)


def test_cli_selftest_output_is_privacy_safe(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(selftest, "_canary", lambda: FIXED)
    code = main(["selftest", "--format", "json"])
    out = capsys.readouterr().out
    assert code == 0
    doc = json.loads(out)
    assert doc["passed"] is True
    assert doc["environment"]["isolation"] == "process"
    for forbidden in (FIXED, tempfile.gettempdir(), str(Path.home()), getpass.getuser()):
        assert forbidden.casefold() not in out.casefold()
    assert not any(v and v in out for k, v in os.environ.items() if k.upper() in {"PATH", "HOME"})


def test_cli_selftest_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["selftest", "--isolation", "none"])
    out = capsys.readouterr().out
    assert code == 0
    assert "all checks passed" in out
    assert "worker_memory_limit: not used" in out


def test_a_wrong_result_fails_the_selftest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = selftest.CHECKS[0]
    monkeypatch.setattr(
        selftest,
        "CHECKS",
        (selftest.Check(broken.name, broken.filename, lambda v: b"nothing", Status.LEAK_DETECTED),),
    )
    code = main(["selftest", "--isolation", "none"])
    out = capsys.readouterr().out
    assert code == 3
    assert "FAIL" in out
    assert "SOME CHECKS FAILED" in out


def test_leak_without_the_expected_channel_fails() -> None:
    check = selftest.Check("x", "x.txt", lambda v: b"", Status.LEAK_DETECTED, "pdf.rev.info")
    report_ok = selftest.CheckResult("x", "LEAK_DETECTED", "LEAK_DETECTED", True)
    assert report_ok.passed
    from verileak import scan_text

    report = scan_text(FIXED, expected=[FIXED])
    assert selftest._judge(check, report).passed is False
