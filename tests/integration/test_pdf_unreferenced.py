"""Objects that no PDF revision references."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from verileak import CoverageState, Limits, Report, Status, scan
from verileak.adapters.pdf_objects import _members, decode_stream, raw_objects

import canaries
import pdf_fixtures as fx

NAME = canaries.NAME
OBJ = "pdf.unreferenced_object"
CHANNEL = "pdf.unreferenced_objects"


def run(tmp_path: Path, data: bytes, **kw: object) -> Report:
    path = tmp_path / "doc.pdf"
    path.write_bytes(data)
    report = scan(str(path), expected=[NAME], detectors="none", **kw)  # type: ignore[arg-type]
    sys.stdout.write(report.to_text())
    return report


def gaps(report: Report) -> dict[tuple[str, str], CoverageState]:
    return {
        (c.location.channel, c.location.instance): c.state
        for c in report.targets[0].coverage
        if c.state is not CoverageState.INSPECTED
    }


def unreferenced_findings(report: Report) -> set[str]:
    return {f.location.instance for f in report.findings if f.location.channel == CHANNEL}


@pytest.mark.parametrize(
    "orphan",
    [
        fx.orphan_string(90, f"Client {NAME}"),
        fx.orphan_stream(90, f"BT ({NAME}) Tj ET".encode()),
        fx.orphan_stream(90, f"note: {NAME}".encode(), ("/FlateDecode",)),
        fx.orphan_stream(90, f"note: {NAME}".encode(), ("/ASCII85Decode", "/FlateDecode")),
        fx.orphan_stream(90, f"note: {NAME}".encode(), ("/ASCIIHexDecode",)),
    ],
    ids=["string", "raw-stream", "flate", "a85-flate", "hex"],
)
def test_value_only_in_unreferenced_object_is_found(tmp_path: Path, orphan: bytes) -> None:
    r = run(tmp_path, fx.with_orphans(orphan))
    assert r.status is Status.LEAK_DETECTED
    assert unreferenced_findings(r) == {"obj90"}
    assert r.findings[0].seen_by == ("P2",)


def test_unreferenced_object_stream_member_is_found(tmp_path: Path) -> None:
    members = [b"(harmless)", f"({NAME})".encode()]
    r = run(tmp_path, fx.with_orphans(fx.orphan_object_stream(91, members)))
    assert r.status is Status.LEAK_DETECTED
    assert unreferenced_findings(r) == {"obj91/1"}


def test_clean_unreferenced_objects_are_inspected_and_counted(tmp_path: Path) -> None:
    r = run(tmp_path, fx.with_orphans(fx.orphan_string(90, "nothing here")))
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    obs = {o.id: o.detail_code for o in r.targets[0].observations}
    assert obs[CHANNEL] == "1"


def test_referenced_objects_are_not_reported_as_unreferenced(tmp_path: Path) -> None:
    r = run(tmp_path, fx.plain(f"Dear {NAME}", Author=NAME))
    assert r.status is Status.LEAK_DETECTED
    assert unreferenced_findings(r) == set()
    r = run(tmp_path, fx.incremental_redaction(f"Client {NAME}", "Client [REDACTED]"))
    assert unreferenced_findings(r) == set()  # rev 0 reaches the old content stream


@pytest.mark.parametrize(
    ("orphan", "state"),
    [
        (fx.orphan_stream(90, b"x" * 50, ("/LZWDecode",)), CoverageState.NOT_INSPECTED_UNSUPPORTED),
        (
            b"90 0 obj\n<< /Length 5 /Filter /FlateDecode /DecodeParms << /Predictor 12 >> >>"
            b"\nstream\nxxxxx\nendstream\nendobj\n",
            CoverageState.NOT_INSPECTED_UNSUPPORTED,
        ),
        (
            b"90 0 obj\n<< /Length 5 /Filter 7 0 R >>\nstream\nxxxxx\nendstream\nendobj\n",
            CoverageState.NOT_INSPECTED_UNSUPPORTED,
        ),
        (
            b"90 0 obj\n<< /Length 9 /Filter /FlateDecode >>\n"
            b"stream\nnot-zlib!\nendstream\nendobj\n",
            CoverageState.NOT_INSPECTED_ERROR,
        ),
    ],
    ids=["lzw", "predictor", "indirect-filter", "corrupt-flate"],
)
def test_undecodable_unreferenced_object_is_a_declared_gap(
    tmp_path: Path, orphan: bytes, state: CoverageState
) -> None:
    r = run(tmp_path, fx.with_orphans(orphan))
    assert gaps(r) == {(OBJ, "obj90"): state}
    expected = {
        CoverageState.NOT_INSPECTED_UNSUPPORTED: Status.UNSUPPORTED,
        CoverageState.NOT_INSPECTED_ERROR: Status.ERROR,
    }[state]
    assert r.status is expected


def test_unreferenced_stream_over_limit(tmp_path: Path) -> None:
    orphan = fx.orphan_stream(90, b" " * 50_000, ("/FlateDecode",))
    r = run(
        tmp_path, fx.with_orphans(orphan), limits=Limits(max_decompressed_bytes_per_stream=10_000)
    )
    assert gaps(r)[(OBJ, "obj90")] is CoverageState.NOT_INSPECTED_LIMIT
    assert r.status is Status.INCOMPLETE


def test_object_budget(tmp_path: Path) -> None:
    r = run(tmp_path, fx.plain("hello"), limits=Limits(max_pdf_objects=2))
    assert gaps(r)[(CHANNEL, "")] is CoverageState.NOT_INSPECTED_LIMIT
    assert r.status is Status.INCOMPLETE


def test_encrypted_orphans_cannot_be_read(tmp_path: Path) -> None:
    base = fx.encrypted("cover", user_password="")
    r = run(tmp_path, fx.with_orphans(fx.orphan_string(90, "opaque"), base=base))
    assert gaps(r)[(CHANNEL, "encrypted_orphans")] is CoverageState.NOT_INSPECTED_ENCRYPTED
    assert r.status is Status.INCOMPLETE


def test_password_protected_pdf_is_incomplete_not_error(tmp_path: Path) -> None:
    r = run(tmp_path, fx.encrypted(NAME, user_password="pw"))
    assert r.status is Status.INCOMPLETE
    assert gaps(r)[(CHANNEL, "")] is CoverageState.NOT_INSPECTED_ENCRYPTED


def test_unparseable_pdf_has_unknown_reachability(tmp_path: Path) -> None:
    r = run(tmp_path, b"%PDF-1.7\n1 0 obj (" + NAME.encode() + b") endobj\n")
    assert r.status is Status.ERROR
    assert gaps(r)[(CHANNEL, "")] is CoverageState.NOT_INSPECTED_ERROR


def test_raw_object_parser_skips_headers_inside_streams() -> None:
    inner = b"5 0 obj (decoy) endobj"
    data = fx.orphan_stream(1, inner) + fx.orphan_string(2, "after")
    assert [o.number for o in raw_objects(data)] == [1, 2]


def test_raw_object_parser_tolerates_truncation() -> None:
    objs = list(raw_objects(b"7 0 obj << /Length 99 >>\nstream\nabc"))
    assert objs[0].stream == b"abc"


def test_member_parser_and_ahx_odd_digits(tmp_path: Path) -> None:
    assert _members(b"10 0 11 4 (a) (b)", b"/N 2 /First 10") == [(0, b"(a) "), (1, b"(b)")]

    class Ctx:  # minimal budget stand-in
        class budget:
            limits = Limits()

            @staticmethod
            def charge_decompressed(n: int) -> None:
                pass

    assert decode_stream(b"/Filter /AHx", b"5A6>", Ctx()) == b"Z`"  # type: ignore[arg-type]


def test_compressed_referenced_objects_are_not_unreferenced(tmp_path: Path) -> None:
    data = fx.with_object_streams(fx.plain(f"Dear {NAME}", Author=NAME))
    assert b"/ObjStm" in data
    r = run(tmp_path, data)
    assert r.status is Status.LEAK_DETECTED
    assert unreferenced_findings(r) == set()
    assert CHANNEL not in {o.id for o in r.targets[0].observations}


def test_orphan_next_to_object_streams_is_found(tmp_path: Path) -> None:
    base = fx.with_object_streams(fx.plain("Quarterly summary"))
    r = run(tmp_path, fx.with_orphans(fx.orphan_string(90, NAME), base=base))
    assert unreferenced_findings(r) == {"obj90"}


def test_shadowed_object_number_is_still_scanned(tmp_path: Path) -> None:
    # Same number as a live object, but no xref points at this copy.
    r = run(tmp_path, fx.with_orphans(fx.orphan_string(1, NAME)))
    assert unreferenced_findings(r) == {"obj1"}


def test_repaired_xref_does_not_create_false_orphans(tmp_path: Path) -> None:
    base = fx.plain("Quarterly summary")
    i = base.index(b"1 0 obj")
    shifted = base[:i] + b"% padding that shifts every xref offset\n" + base[i:]
    r = run(tmp_path, shifted)
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert CHANNEL not in {o.id for o in r.targets[0].observations}


def test_missing_xref_fails_closed(tmp_path: Path) -> None:
    base = fx.plain(f"Dear {NAME}")
    r = run(tmp_path, base[: base.rindex(b"xref")] + b"%%EOF\n")
    assert r.status is not Status.NO_FINDINGS_WITHIN_SCOPE
    assert gaps(r)[(CHANNEL, "")] is CoverageState.NOT_INSPECTED_ERROR
