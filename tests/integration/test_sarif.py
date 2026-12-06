"""SARIF 2.1.0 output."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from verileak import Policy, Status, scan
from verileak.cli import main
from verileak.errors import OutputGuardError
from verileak.model import CoverageRecord, CoverageState, Location, Report, TargetReport
from verileak.policy import AllowEntry
from verileak.sarif import _uri, to_sarif_dict

import canaries
import docx_fixtures as dx
import pdf_fixtures as fx

NAME = canaries.NAME


def sarif(report: Report) -> dict[str, Any]:
    text = report.to_sarif()
    assert NAME not in text
    assert NAME.casefold() not in text.casefold()
    data: dict[str, Any] = json.loads(text)
    return data


def run_of(report: Report) -> dict[str, Any]:
    data = sarif(report)
    assert data["version"] == "2.1.0"
    (run,) = data["runs"]
    return dict(run)


def test_finding_becomes_result(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text(f"Dear {NAME},", encoding="utf-8")
    run = run_of(scan(str(tmp_path), expected=[NAME]))
    (result,) = run["results"]
    assert result["ruleId"] == "known-value"
    assert result["level"] == "error"
    assert result["message"]["text"] == "expected:list1:1 found in channel text.body."
    (loc,) = result["locations"]
    assert loc["physicalLocation"]["artifactLocation"]["uri"].endswith("/a.txt")
    assert loc["logicalLocations"][0]["name"] == "text.body"
    assert len(result["partialFingerprints"]["verileakFinding/v1"]) == 64
    assert run["tool"]["driver"]["rules"][0]["id"] == "known-value"
    assert run["invocations"][0]["executionSuccessful"] is True
    assert run["invocations"][0]["exitCode"] == 1
    assert run["properties"]["verileakStatus"] == "LEAK_DETECTED"


def test_fingerprint_is_stable_across_runs(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text(f"Dear {NAME},", encoding="utf-8")
    first = run_of(scan(str(tmp_path), expected=[NAME]))["results"][0]
    second = run_of(scan(str(tmp_path), expected=[NAME]))["results"][0]
    assert first["partialFingerprints"] == second["partialFingerprints"]


def test_coverage_gap_is_a_notification_not_silence(tmp_path: Path) -> None:
    (tmp_path / "img.pdf").write_bytes(fx.with_image())
    report = scan(str(tmp_path), expected=[NAME])
    assert report.status is Status.UNSUPPORTED
    run = run_of(report)
    assert run["results"] == []
    notes = run["invocations"][0]["toolExecutionNotifications"]
    gaps = [n for n in notes if n["descriptor"]["id"] == "coverage.NOT_INSPECTED_UNSUPPORTED"]
    assert gaps
    assert all(n["level"] == "warning" for n in gaps)
    assert "pdf.rev.page.image" in {n["locations"][0]["logicalLocations"][0]["name"] for n in gaps}
    assert run["properties"]["verileakStatus"] == "UNSUPPORTED"


def test_accepted_gap_is_a_note(tmp_path: Path) -> None:
    (tmp_path / "img.pdf").write_bytes(fx.with_image())
    policy = Policy(accept_incomplete=("pdf.rev.page.image",))
    notes = run_of(scan(str(tmp_path), expected=[NAME], policy=policy))["invocations"][0][
        "toolExecutionNotifications"
    ]
    accepted = [n for n in notes if n["descriptor"]["id"] == "coverage.EXCLUDED_BY_POLICY"]
    assert accepted
    assert {n["level"] for n in accepted} == {"note"}


def test_error_marks_execution_unsuccessful(tmp_path: Path) -> None:
    (tmp_path / "bad.pdf").write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 4)
    report = scan(str(tmp_path), expected=[NAME])
    assert report.status is Status.ERROR
    run = run_of(report)
    assert run["invocations"][0]["executionSuccessful"] is False
    levels = {n["level"] for n in run["invocations"][0]["toolExecutionNotifications"]}
    assert "error" in levels


def test_allowlisted_finding_is_suppressed(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text(f"x {NAME}", encoding="utf-8")
    entry = AllowEntry(reason="public sample", expires=dt.date(2099, 1, 1))
    report = scan(str(tmp_path), expected=[NAME], policy=Policy(allowlist=(entry,)))
    (result,) = run_of(report)["results"]
    assert result["suppressions"] == [{"kind": "external", "justification": "allow#0"}]


def test_embedded_document_location(tmp_path: Path) -> None:
    (tmp_path / "outer.docx").write_bytes(dx.with_embedded(dx.simple(f"Dear {NAME}")))
    (result,) = run_of(scan(str(tmp_path), expected=[NAME]))["results"]
    loc = result["locations"][0]
    assert loc["physicalLocation"]["artifactLocation"]["uri"].endswith("/outer.docx")
    fqn = loc["logicalLocations"][0]["fullyQualifiedName"]
    assert fqn.startswith("word/embeddings/")
    assert "::docx.body/" in fqn


def test_hashed_paths_stay_hashed(tmp_path: Path) -> None:
    (tmp_path / "secret-name.txt").write_text(f"Dear {NAME},", encoding="utf-8")
    report = scan(str(tmp_path), expected=[NAME], policy=Policy(path_style="hashed"))
    text = report.to_sarif()
    assert "secret-name" not in text
    uri = json.loads(text)["runs"][0]["results"][0]["locations"][0]["physicalLocation"]
    assert uri["artifactLocation"]["uri"].startswith("target:")


@pytest.mark.parametrize(
    ("path", "uri"),
    [
        ("docs/a b.pdf", "docs/a%20b.pdf"),
        ("C:/x/<path-segment#1>/a.pdf", "file:///C:/x/%3Cpath-segment%231%3E/a.pdf"),
        ("/srv/data/a.pdf", "file:///srv/data/a.pdf"),
        ("target:0123abcd", "target:0123abcd"),
        ("dir\\a.txt", "dir/a.txt"),
    ],
)
def test_uri(path: str, uri: str) -> None:
    assert _uri(path) == uri


def test_guard_blocks_sarif_containing_a_value() -> None:
    # A location that (wrongly) contained a value must never be written.
    from verileak import scan_text

    base = scan_text("nothing here", expected=[NAME])
    gap = CoverageRecord(Location(f"{NAME}.txt", "text.body"), CoverageState.NOT_INSPECTED_ERROR)
    target = TargetReport(target="x.txt", format="text", status=Status.ERROR, coverage=(gap,))
    report = Report(
        tool_version=base.tool_version,
        status=Status.ERROR,
        targets=(target,),
        started_utc=base.started_utc,
        duration_s=0.0,
        guard=base.guard,
    )
    with pytest.raises(OutputGuardError):
        report.to_sarif()


def test_structure_has_no_nulls_in_required_fields(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text(f"Dear {NAME},", encoding="utf-8")
    data = to_sarif_dict(scan(str(tmp_path), expected=[NAME]))
    driver = data["runs"][0]["tool"]["driver"]
    assert driver["name"] == "VeriLeak"
    assert driver["semanticVersion"]


def test_cli_writes_sarif(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "a.txt").write_text(f"Dear {NAME},", encoding="utf-8")
    exp = tmp_path / "exp.txt"
    exp.write_text(NAME + "\n", encoding="utf-8")
    out = tmp_path / "r.sarif"
    code = main(
        ["verify", str(tmp_path / "a.txt"), "--expected-file", str(exp), "--format", "sarif",
         "-o", str(out)]
    )  # fmt: skip
    assert code == 1
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["runs"][0]["results"][0]["ruleId"] == "known-value"
    assert NAME not in out.read_text(encoding="utf-8")
