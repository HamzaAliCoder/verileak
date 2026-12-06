"""PDF adapter on synthetic fixtures generated at test time."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

from verileak import CoverageState, Limits, Policy, Report, Status, scan

import canaries
import pdf_fixtures as fx

NAME = canaries.NAME


def run(tmp_path: Path, data: bytes, name: str = "doc.pdf", **kw: object) -> Report:
    path = tmp_path / name
    path.write_bytes(data)
    report = scan(str(path), expected=[NAME], detectors="none", **kw)  # type: ignore[arg-type]
    sys.stdout.write(report.to_text())  # checked by the global canary plugin
    return report


def found(report: Report) -> dict[str, tuple[tuple[str, ...], tuple[int, ...], bool | None]]:
    return {
        f.location.channel: (f.seen_by, f.location.revisions, f.location.in_latest)
        for f in report.findings
    }


def gaps(report: Report) -> dict[str, CoverageState]:
    return {
        c.location.channel: c.state
        for t in report.targets
        for c in t.coverage
        if c.state is not CoverageState.INSPECTED
    }


def observations(report: Report) -> set[str]:
    return {o.id for t in report.targets for o in t.observations}


def test_visible_text_found_by_both_paths_and_metadata(tmp_path: Path) -> None:
    r = run(tmp_path, fx.plain(f"Dear {NAME}", Author=NAME))
    assert r.status is Status.LEAK_DETECTED
    f = found(r)
    assert f["pdf.rev.page.text"] == (("P1",), (0,), True)
    assert f["pdf.rev.page.content_strings"] == (("P2",), (0,), True)
    assert "pdf.rev.info" in f


@pytest.mark.parametrize("make", [fx.under_black_box, fx.invisible], ids=["black-box", "render-3"])
def test_hidden_text_is_found(tmp_path: Path, make: object) -> None:
    r = run(tmp_path, make(NAME))  # type: ignore[operator]
    assert r.status is Status.LEAK_DETECTED
    assert {"pdf.rev.page.text", "pdf.rev.page.content_strings"} <= set(found(r))


def test_reg_bug_001_incremental_redaction(tmp_path: Path) -> None:
    """Value removed in an incremental update (ASCII85 + Flate) is still reported."""
    r = run(tmp_path, fx.incremental_redaction(f"Client {NAME}", "Client [REDACTED]"))
    assert r.status is Status.LEAK_DETECTED
    assert found(r)["pdf.rev.page.content_strings"] == (("P2",), (0,), False)
    assert found(r)["pdf.rev.page.text"] == (("P1",), (0,), False)
    assert "pdf.superseded_revision" in observations(r)
    assert "only in superseded revisions" in r.to_text()


def test_redaction_in_latest_only_is_clean_within_scope(tmp_path: Path) -> None:
    data = fx.incremental_redaction("Client [REDACTED]", "Client [REDACTED]")
    r = run(tmp_path, data)
    # Every revision and every unreferenced object was inspected.
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert gaps(r) == {}
    assert "pdf.superseded_revision" in observations(r)


def test_annotation_form_outline_attachment(tmp_path: Path) -> None:
    data = fx.with_extras(
        annotation=NAME,
        field=("applicant", NAME),
        outline=NAME,
        attachment=("notes.txt", NAME.encode()),
    )
    r = run(tmp_path, data)
    assert {
        "pdf.rev.annotation",
        "pdf.rev.form_field",
        "pdf.rev.outline",
        "pdf.rev.attachment",
    } <= set(found(r))


def test_binary_attachment_is_unsupported(tmp_path: Path) -> None:
    r = run(tmp_path, fx.with_extras(attachment=("a.bin", bytes(range(256)))))
    assert r.status is Status.UNSUPPORTED
    assert gaps(r) == {
        "pdf.rev.attachment.content": CoverageState.NOT_INSPECTED_UNSUPPORTED,
    }


def test_image_without_ocr_is_unsupported(tmp_path: Path) -> None:
    r = run(tmp_path, fx.with_image())
    assert r.status is Status.UNSUPPORTED
    assert gaps(r) == {"pdf.rev.page.image": CoverageState.NOT_INSPECTED_UNSUPPORTED}


def test_image_gap_can_be_accepted_explicitly(tmp_path: Path) -> None:
    policy = Policy(accept_incomplete=("pdf.rev.page.image",))
    r = run(tmp_path, fx.with_image(), policy=policy)
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert r.policy_summary["accept_incomplete"] == ["pdf.rev.page.image"]


def test_encrypted_with_password_is_incomplete(tmp_path: Path) -> None:
    r = run(tmp_path, fx.encrypted(NAME, user_password="pw"))
    assert r.status is Status.INCOMPLETE
    assert gaps(r) == {
        "pdf.rev.structure": CoverageState.NOT_INSPECTED_ENCRYPTED,
        # without a readable revision, reachability is unknown
        "pdf.unreferenced_objects": CoverageState.NOT_INSPECTED_ENCRYPTED,
    }
    assert r.exit_code() == 2


def test_encrypted_with_empty_user_password_is_inspected(tmp_path: Path) -> None:
    r = run(tmp_path, fx.encrypted(NAME, user_password=""))
    assert r.status is Status.LEAK_DETECTED
    assert "pdf.encrypted_empty_user_password" in observations(r)


def test_linearized_is_one_revision(tmp_path: Path) -> None:
    r = run(tmp_path, fx.linearized(NAME))
    assert r.status is Status.LEAK_DETECTED
    assert "pdf.linearized" in observations(r)
    assert "pdf.superseded_revision" not in observations(r)
    assert {f.location.revisions for f in r.findings} == {(0,)}


def test_decompression_limit_is_incomplete(tmp_path: Path) -> None:
    r = run(
        tmp_path, fx.big_flate(200_000), limits=Limits(max_decompressed_bytes_per_stream=10_000)
    )
    assert r.status is Status.INCOMPLETE
    assert CoverageState.NOT_INSPECTED_LIMIT in gaps(r).values()


def test_p1_text_extraction_never_silently_succeeds_on_limit(tmp_path: Path) -> None:
    """pypdf's extract_text() returns "" when a stream exceeds a limit.

    Regression: P1 was recorded as INSPECTED with empty text. Both paths must
    be NOT_INSPECTED_LIMIT because VeriLeak decodes the stream itself first.
    """
    r = run(
        tmp_path, fx.big_flate(200_000), limits=Limits(max_decompressed_bytes_per_stream=10_000)
    )
    assert gaps(r)["pdf.rev.page.text"] is CoverageState.NOT_INSPECTED_LIMIT
    assert gaps(r)["pdf.rev.page.content_strings"] is CoverageState.NOT_INSPECTED_LIMIT


def test_revision_limit_keeps_newest_and_numbering(tmp_path: Path) -> None:
    r = run(
        tmp_path,
        fx.incremental_redaction(f"Client {NAME}", "Client [REDACTED]"),
        limits=Limits(max_pdf_revisions=1),
    )
    assert gaps(r)["pdf.revisions"] is CoverageState.NOT_INSPECTED_LIMIT
    # Revision 0 was not opened, but its old content stream is not reachable
    # from revision 1, so the unreferenced-object scan still reads it.
    assert r.status is Status.LEAK_DETECTED
    assert set(found(r)) == {"pdf.unreferenced_objects"}
    rev_instances = {c.location.instance for t in r.targets for c in t.coverage}
    assert "rev1" in rev_instances
    assert "rev0" not in rev_instances


@pytest.mark.parametrize(
    "data",
    [b"%PDF-1.7\ngarbage", b"%PDF-1.4\n" + b"\x00" * 50, b"%PDF-"],
    ids=["garbage", "nul", "header-only"],
)
def test_malformed_pdf_is_error(
    tmp_path: Path, data: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    r = run(tmp_path, data)
    assert r.status is Status.ERROR
    assert r.exit_code() == 3
    err = capsys.readouterr().err
    assert err == ""  # pypdf messages are counted, never printed


def test_truncated_pdf_never_success(tmp_path: Path) -> None:
    data = fx.plain(f"Dear {NAME}")
    for cut in (len(data) // 3, len(data) // 2, len(data) - 10):
        r = run(tmp_path, data[:cut], name=f"cut{cut}.pdf")
        assert r.status in {Status.LEAK_DETECTED, Status.ERROR, Status.INCOMPLETE}


def test_renamed_pdf_is_still_pdf(tmp_path: Path) -> None:
    r = run(tmp_path, fx.plain(f"Dear {NAME}"), name="notes.txt")
    assert r.targets[0].format == "pdf"
    assert r.status is Status.LEAK_DETECTED


def test_detectors_run_on_pdf_text(tmp_path: Path) -> None:
    path = tmp_path / "c.pdf"
    path.write_bytes(fx.plain(f"contact {canaries.EMAIL}"))
    r = scan(str(path))
    sys.stdout.write(r.to_text())
    assert any(f.rule == "email" for f in r.findings)


def test_pdf_input_unchanged(tmp_path: Path) -> None:
    data = fx.incremental_redaction(f"Client {NAME}", "Client [REDACTED]")
    r = run(tmp_path, data)
    assert (
        hashlib.sha256((tmp_path / "doc.pdf").read_bytes()).digest()
        == hashlib.sha256(data).digest()
    )
    assert r.status is Status.LEAK_DETECTED


TREE_GAP = "pdf.rev.page.xobject_tree"


@pytest.mark.parametrize("nested", [False, True], ids=["form", "nested-form"])
def test_form_xobject_text_found_by_p1_and_p2(tmp_path: Path, nested: bool) -> None:
    r = run(tmp_path, fx.in_form_xobject(f"Dear {NAME}", nested=nested))
    assert r.status is Status.LEAK_DETECTED
    assert found(r)["pdf.rev.page.text"][0] == ("P1",)
    assert found(r)["pdf.rev.page.content_strings"][0] == ("P2",)
    assert gaps(r) == {}


def test_clean_form_xobject_is_inspected(tmp_path: Path) -> None:
    r = run(tmp_path, fx.in_form_xobject("Quarterly summary"))
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert gaps(r) == {}


def test_form_xobject_reference_cycle_terminates(tmp_path: Path) -> None:
    r = run(tmp_path, fx.self_referencing_form())
    assert TREE_GAP not in gaps(r)
    assert r.status is not Status.LEAK_DETECTED


def test_form_xobject_depth_limit_is_declared(tmp_path: Path) -> None:
    r = run(tmp_path, fx.deep_forms(40, f"Dear {NAME}"))
    assert gaps(r)[TREE_GAP] is CoverageState.NOT_INSPECTED_LIMIT
    assert r.status is not Status.NO_FINDINGS_WITHIN_SCOPE


def test_form_xobject_within_depth_limit_found_by_p2(tmp_path: Path) -> None:
    r = run(tmp_path, fx.deep_forms(20, f"Dear {NAME}"))
    assert TREE_GAP not in gaps(r)
    assert found(r)["pdf.rev.page.content_strings"][0] == ("P2",)


def test_form_xobject_over_stream_limit_fails_closed(tmp_path: Path) -> None:
    r = run(
        tmp_path,
        fx.deep_forms(2, "x" * 20_000),
        limits=Limits(max_decompressed_bytes_per_stream=10_000),
    )
    assert r.status is Status.INCOMPLETE
    assert gaps(r)["pdf.rev.page.content_strings"] is CoverageState.NOT_INSPECTED_LIMIT
