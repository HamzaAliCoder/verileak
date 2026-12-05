"""Engine, output guard, policy and report tests (in-memory text)."""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

import pytest

from verileak import (
    AllowEntry,
    CoverageState,
    EvidenceClass,
    LeakDetected,
    OutputGuardError,
    Policy,
    Status,
    VerificationIncomplete,
    View,
    make_run,
    raise_for_status,
    scan_text,
)
from verileak.detectors import Detection
from verileak.engine import EncryptedContent, UnsupportedContent
from verileak.errors import LimitExceeded, TargetTimeout
from verileak.guard import OutputGuard
from verileak.model import Report

import canaries


def show(report: Report) -> None:
    """Render through the guard and print: the canary plugin checks the output."""
    sys.stdout.write(report.to_text())
    sys.stdout.write(report.to_json())


def test_exact_leak_found_and_not_printed() -> None:
    report = scan_text(f"Dear {canaries.NAME}, welcome.", expected=[canaries.NAME])
    show(report)
    assert report.status is Status.LEAK_DETECTED
    (f,) = report.findings
    assert f.evidence_class is EvidenceClass.KNOWN_EXACT
    assert f.ref == "expected:list1:1"
    assert f.view is View.V0
    assert report.exit_code() == 1


def test_normalized_leak_reports_strictest_view() -> None:
    text = "ZARA​TESTPERSON and Zara Testperson"
    report = scan_text(text, expected=[canaries.NAME])
    show(report)
    (f,) = report.findings  # merged per location
    assert f.view is View.V0


def test_obfuscated_only() -> None:
    report = scan_text("Ｚａｒａ Ｔｅｓｔｐｅｒｓｏｎ", expected=[canaries.NAME])
    show(report)
    (f,) = report.findings
    assert f.evidence_class is EvidenceClass.KNOWN_NORMALIZED


def test_skeleton_match_for_identifier() -> None:
    report = scan_text("NI: qq-12-34-56-c.", expected=[canaries.NINO])
    show(report)
    assert report.findings[0].view is View.V3


def test_word_boundary_prevents_substring_match() -> None:
    report = scan_text("id 9123456789", expected=["123456"])
    show(report)
    assert report.status is Status.NO_FINDINGS_WITHIN_SCOPE


def test_no_findings_has_coverage_and_note() -> None:
    report = scan_text("nothing to see", expected=[canaries.NAME])
    out = report.to_text()
    assert report.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert report.targets[0].coverage[0].state is CoverageState.INSPECTED
    assert "not a guarantee" in out
    assert "CLEAN" not in out
    assert "SAFE" not in out.upper().replace("UNSAFE", "")


def test_json_schema_shape() -> None:
    data = json.loads(scan_text("x", expected=[canaries.NAME]).to_json())
    assert data["schema"] == "verileak-report/1"
    assert data["targets"][0]["coverage"][0]["state"] == "INSPECTED"


def test_detected_values_are_guarded_and_fingerprinted() -> None:
    class Digits:
        id = "test-digits"
        entity_type = "number"
        view = View.V0

        def find(self, text: str):  # type: ignore[no-untyped-def]
            i = text.find("4111")
            if i >= 0:
                yield Detection(i, i + 16, EvidenceClass.DETECTED_VALIDATED)

    report = scan_text(f"card {canaries.CARD} end", detectors=[Digits()])
    show(report)
    (f,) = report.findings
    assert f.ref.startswith("fp:")
    assert f.severity == "high"
    assert report.guard.contains_guarded(canaries.CARD)


def test_location_segment_sanitised() -> None:
    run = make_run(expected=[canaries.NAME], detectors="none")
    for ctx in run.iter_contexts([f"exports/{canaries.NAME}.txt"]):
        with ctx.channel("json.string") as ch:
            ch.emit(canaries.NAME, where=f"/people/{canaries.NAME}/name")
    report = run.report()
    show(report)
    loc = report.findings[0].location
    assert re.fullmatch(r"exports/<segment#\d+>", loc.target)
    assert re.fullmatch(r"/people/<segment#\d+>/name", loc.instance)


def test_hashed_paths() -> None:
    run = make_run(policy=Policy(path_style="hashed"), detectors="none")
    for ctx in run.iter_contexts(["secret/dir/file.txt"]):
        with ctx.channel("text.body") as ch:
            ch.emit("hello")
    report = run.report()
    assert report.targets[0].target.startswith("target:")
    assert "secret" not in report.to_json()


def test_output_guard_blocks_leaky_output(tmp_path: Path) -> None:
    run = make_run(expected=[canaries.NAME], detectors="none")
    for ctx in run.iter_contexts(["a.txt"]):
        ctx.format = canaries.NAME  # simulate a bug that leaks a value into a field
        with ctx.channel("text.body") as ch:
            ch.emit("nothing")
    report = run.report()
    with pytest.raises(OutputGuardError):
        report.to_json()
    with pytest.raises(OutputGuardError):
        report.to_text()
    out = tmp_path / "r.json"
    with pytest.raises(OutputGuardError):
        report.write_json(str(out))
    assert not out.exists()


def test_write_json_never_overwrites(tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    out.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        scan_text("x").write_json(str(out))
    assert out.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize(
    ("exc", "state", "status"),
    [
        (LimitExceeded("x"), CoverageState.NOT_INSPECTED_LIMIT, Status.INCOMPLETE),
        (TargetTimeout(), CoverageState.NOT_INSPECTED_TIMEOUT, Status.INCOMPLETE),
        (EncryptedContent(), CoverageState.NOT_INSPECTED_ENCRYPTED, Status.INCOMPLETE),
        (UnsupportedContent(), CoverageState.NOT_INSPECTED_UNSUPPORTED, Status.UNSUPPORTED),
        (KeyError(canaries.NAME), CoverageState.NOT_INSPECTED_ERROR, Status.ERROR),
    ],
)
def test_channel_failures_fail_closed(exc: Exception, state: CoverageState, status: Status) -> None:
    run = make_run(detectors="none")
    for ctx in run.iter_contexts(["t"]):
        with ctx.channel("ok") as ch:
            ch.emit("fine")
        with ctx.channel("broken"):
            raise exc
    report = run.report()
    show(report)
    assert report.status is status
    assert report.targets[0].coverage[1].state is state
    # exception messages are never kept
    assert canaries.NAME not in report.to_json()


def test_pending_channel_is_incomplete() -> None:
    run = make_run(detectors="none")
    for ctx in run.iter_contexts(["t"]):
        ctx.channel("declared.never.inspected")
    assert run.report().status is Status.INCOMPLETE


def test_finding_beats_failure_in_other_channel() -> None:
    run = make_run(expected=[canaries.NAME], detectors="none")
    for ctx in run.iter_contexts(["t"]):
        with ctx.channel("a") as ch:
            ch.emit(canaries.NAME)
        with ctx.channel("b"):
            raise ValueError
    assert run.report().status is Status.LEAK_DETECTED


def test_surface_limit_fails_closed() -> None:
    from verileak.budget import Limits

    report = scan_text("x" * 50, limits=Limits(max_text_chars_per_surface=10))
    assert report.status is Status.INCOMPLETE
    assert report.targets[0].diagnostics[0].code == "limit.text_chars_per_surface"


def test_engine_level_error() -> None:
    run = make_run(detectors="none")
    run.target_error("bad.bin", RuntimeError(canaries.NAME))
    report = run.report()
    show(report)
    assert report.status is Status.ERROR
    assert report.targets[0].diagnostics[0].exception_type == "RuntimeError"


def test_allowlist_requires_reason_and_expires() -> None:
    entry = AllowEntry(reason="public sample", expires=dt.date(2099, 1, 1), ref="expected:list1:1")
    report = scan_text(canaries.NAME, expected=[canaries.NAME], policy=Policy(allowlist=(entry,)))
    assert report.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert report.findings[0].allowlisted_by == "allow#0"
    expired = AllowEntry(reason="old", expires=dt.date(2000, 1, 1))
    report = scan_text(canaries.NAME, expected=[canaries.NAME], policy=Policy(allowlist=(expired,)))
    assert report.status is Status.LEAK_DETECTED
    assert any(d.code == "warn.allowlist_expired" for d in report.targets[0].diagnostics)
    with pytest.raises(Exception, match="reason"):
        AllowEntry(reason=" ", expires=dt.date(2099, 1, 1))


def test_accept_incomplete_is_echoed() -> None:
    run = make_run(policy=Policy(accept_incomplete=("img.*",)), detectors="none")
    for ctx in run.iter_contexts(["t"]):
        with ctx.channel("text") as ch:
            ch.emit("x")
        with ctx.channel("img.page"):
            raise UnsupportedContent
    report = run.report()
    assert report.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert json.loads(report.to_json())["policy"]["accept_incomplete"] == ["img.*"]


def test_raise_for_status() -> None:
    with pytest.raises(LeakDetected):
        raise_for_status(scan_text(canaries.NAME, expected=[canaries.NAME]))
    run = make_run(detectors="none")
    for ctx in run.iter_contexts(["t"]):
        ctx.channel("x")
    with pytest.raises(VerificationIncomplete):
        raise_for_status(run.report())
    ok = scan_text("fine")
    assert raise_for_status(ok) is ok


def test_bad_arguments() -> None:
    with pytest.raises(Exception, match="iterable"):
        scan_text("x", expected=canaries.NAME)  # a bare string is a likely mistake
    with pytest.raises(Exception, match="detectors"):
        scan_text("x", detectors="all")  # type: ignore[arg-type]


def test_guard_repr_hides_values() -> None:
    g = OutputGuard([canaries.NAME])
    assert canaries.NAME not in repr(g)
    assert len(g) == 1
    assert g.sanitize_path("") == ""


@pytest.mark.allow_canary_output
def test_canary_marker_allows_deliberate_output() -> None:
    sys.stdout.write(canaries.NAME)


def test_canary_plugin_catches_leak(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The global privacy check fails a session that prints a canary (isolated run)."""
    tests_dir = str(Path(__file__).resolve().parents[1])
    monkeypatch.setenv("PYTHONPATH", tests_dir)
    pytester.makeconftest("from canary_plugin import *\n")
    pytester.makepyfile("import canaries\ndef test_x():\n    print(canaries.NAME.upper())\n")
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["*PRIV-GUARD-ALL*", "*test_x*"])


def test_finding_merges_revisions_and_in_latest() -> None:
    run = make_run(expected=[canaries.NAME], detectors="none")
    for ctx in run.iter_contexts(["doc.pdf"]):
        for rev, latest in ((0, False), (2, True), (1, False)):
            with ctx.channel(
                "pdf.rev.page.text", "page1", revisions=(rev,), in_latest=latest
            ) as ch:
                ch.emit(f"x {canaries.NAME} y")
    report = run.report()
    show(report)
    (finding,) = report.findings
    assert finding.location.revisions == (0, 1, 2)
    assert finding.location.in_latest is True


def test_finding_only_in_superseded_revisions() -> None:
    run = make_run(expected=[canaries.NAME], detectors="none")
    for ctx in run.iter_contexts(["doc.pdf"]):
        for rev in (0, 1):
            with ctx.channel("pdf.rev.info", "", revisions=(rev,), in_latest=False) as ch:
                ch.emit(canaries.NAME)
        with ctx.channels("a", "b", instance="i", revisions=(2,), in_latest=True) as (a, b):
            a.emit("nothing")
            b.emit("nothing")
    report = run.report()
    show(report)
    (finding,) = report.findings
    assert finding.location.revisions == (0, 1)
    assert finding.location.in_latest is False
    assert "only in superseded revisions" in report.to_text()
