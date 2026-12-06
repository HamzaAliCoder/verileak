"""Failure and edge paths of adapters, report rendering and the CLI."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from verileak import CoverageState, Policy, Status, scan
from verileak.cli import main
from verileak.model import (
    CoverageRecord,
    EvidenceClass,
    Finding,
    Location,
    Report,
    TargetReport,
    View,
)
from verileak.policy import AllowEntry

import canaries

NAME = canaries.NAME


def states(report: Report) -> set[tuple[str, CoverageState]]:
    return {(c.location.channel, c.state) for t in report.targets for c in t.coverage}


def test_csv_in_unknown_encoding_is_partial_not_success(tmp_path: Path) -> None:
    (tmp_path / "t.csv").write_bytes(b"name,city\nAl\xff,Lahore\n")
    r = scan(str(tmp_path), expected=[NAME])
    assert r.status is Status.INCOMPLETE
    assert ("csv.cell", CoverageState.INSPECTED_PARTIAL) in states(r)
    assert "text.decoded_with_fallback" in {o.id for o in r.targets[0].observations}


def test_csv_in_unknown_encoding_still_reports_leak(tmp_path: Path) -> None:
    (tmp_path / "t.csv").write_bytes(b"name,city\n" + NAME.encode() + b",L\xfcbeck\n")
    r = scan(str(tmp_path), expected=[NAME])
    assert r.status is Status.LEAK_DETECTED


@pytest.mark.parametrize("content", [b"", b"  \n\n "])
def test_empty_csv_is_allowed_and_noted(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "t.csv").write_bytes(content)
    r = scan(str(tmp_path), expected=[NAME])
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert "target.empty" in {o.id for o in r.targets[0].observations}


def test_json_in_unknown_encoding_is_partial(tmp_path: Path) -> None:
    (tmp_path / "t.json").write_bytes(b'{"k": "caf\xe9"}')
    r = scan(str(tmp_path), expected=[NAME])
    assert r.status is Status.INCOMPLETE
    assert ("json.string", CoverageState.INSPECTED_PARTIAL) in states(r)


def test_json_literals_are_not_surfaces(tmp_path: Path) -> None:
    (tmp_path / "t.json").write_text(json.dumps({"a": True, "b": None, "c": [False]}))
    r = scan(str(tmp_path), expected=[NAME])
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE


def test_allowlisted_finding_is_rendered_as_such(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text(f"x {NAME}", encoding="utf-8")
    entry = AllowEntry(reason="public sample", expires=dt.date(2099, 1, 1))
    r = scan(str(tmp_path), expected=[NAME], policy=Policy(allowlist=(entry,)))
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert "allowlisted (allow#0)" in r.to_text()
    assert NAME not in r.to_text()


def test_nested_targets_are_rendered() -> None:
    loc = Location("outer.zip/inner.txt", "text.body")
    child = TargetReport(
        target="outer.zip/inner.txt",
        format="text",
        status=Status.LEAK_DETECTED,
        findings=(
            Finding(
                "expected", EvidenceClass.KNOWN_EXACT, None, loc, View.V0, "expected:a:1", "high"
            ),
        ),
        coverage=(CoverageRecord(loc, CoverageState.INSPECTED),),
    )
    parent = TargetReport(
        target="outer.zip", format="zip", status=Status.LEAK_DETECTED, children=(child,)
    )
    report = Report("0", Status.LEAK_DETECTED, (parent,), "2026-01-01T00:00:00+00:00", 0.0)
    text = report.to_text()
    assert "outer.zip/inner.txt" in text
    assert text.index("outer.zip  [zip]") < text.index("outer.zip/inner.txt")


def test_cli_max_memory_option_reaches_limits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "a.txt").write_text("hello world", encoding="utf-8")
    code = main(["scan", "--format", "json", "--max-memory", "300000000", str(tmp_path)])
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["limits"]["max_worker_memory_bytes"] == 300000000


def test_cli_existing_output_file_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "a.txt").write_text("hello world", encoding="utf-8")
    report = tmp_path / "report.json"
    report.write_text("keep me", encoding="utf-8")
    code = main(["scan", "--isolation", "none", "-o", str(report), str(tmp_path / "a.txt")])
    assert code == 64
    assert report.read_text(encoding="utf-8") == "keep me"
    assert "never overwrites" in capsys.readouterr().err
