"""DOCX adapter: every channel, archive and XML safety, fail-closed behaviour."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from verileak import CoverageState, Limits, Policy, Report, Status, scan

import canaries
import docx_fixtures as dx
import pdf_fixtures as fx

NAME = canaries.NAME
FIRST, LAST = NAME.split(" ", 1)


def run(tmp_path: Path, data: bytes, name: str = "doc.docx", **kw: object) -> Report:
    path = tmp_path / name
    path.write_bytes(data)
    report = scan(str(path), expected=[NAME], detectors="none", **kw)  # type: ignore[arg-type]
    sys.stdout.write(report.to_text())
    return report


def channels(r: Report) -> set[str]:
    return {f.location.channel for f in r.findings}


def gaps(r: Report) -> dict[tuple[str, str], CoverageState]:
    return {
        (c.location.channel, c.location.instance): c.state
        for c in r.targets[0].coverage
        if c.state is not CoverageState.INSPECTED
    }


def notes(r: Report) -> set[str]:
    return {o.id for o in r.targets[0].observations}


@pytest.mark.parametrize(
    ("data", "channel"),
    [
        (dx.simple(f"Dear {NAME},"), "docx.body"),
        (dx.header(f"Prepared for {NAME}"), "docx.header_footer"),
        (dx.footnote(f"Source: {NAME}"), "docx.notes"),
        (dx.comment(f"Ask {NAME}"), "docx.comments"),
        (dx.comment("Looks fine", author=NAME), "docx.tracked_change_author"),
        (dx.core_props(NAME), "docx.core_props"),
        (dx.custom_props(NAME), "docx.custom_props"),
        (
            dx.hyperlink(f"mailto:{FIRST}.{LAST}@example.org?subject={NAME}"),
            "docx.relationship_target",
        ),
        (dx.alt_text(f"Photo of {NAME}"), "docx.alt_text"),
        (dx.field_code(f"https://example.org/{NAME}"), "docx.field_code"),
        (dx.custom_xml(NAME), "docx.custom_xml"),
        (dx.bookmark(NAME), "docx.bookmark_name"),
        (dx.people(NAME), "docx.tracked_change_author"),
        (dx.text_box(f"Box: {NAME}"), "docx.body"),
    ],
    ids=[
        "body",
        "header",
        "footnote",
        "comment",
        "comment-author",
        "core",
        "custom",
        "relationship",
        "alt-text",
        "field-code",
        "custom-xml",
        "bookmark",
        "people",
        "text-box",
    ],
)
def test_value_found_in_channel(tmp_path: Path, data: bytes, channel: str) -> None:
    r = run(tmp_path, data)
    assert r.status is Status.LEAK_DETECTED
    assert channel in channels(r)


def test_value_split_across_runs_is_found(tmp_path: Path) -> None:
    r = run(tmp_path, dx.split_runs(FIRST[:2], FIRST[2:] + " ", LAST))
    assert "docx.body" in channels(r)


def test_deleted_text_is_found_in_the_original_view(tmp_path: Path) -> None:
    r = run(tmp_path, dx.tracked("Client ", NAME, "[REDACTED]"))
    assert r.status is Status.LEAK_DETECTED
    body = [f for f in r.findings if f.location.channel == "docx.body"]
    assert body
    assert body[0].seen_by == ("original",)  # not visible in the accepted view


def test_partially_deleted_value_is_found(tmp_path: Path) -> None:
    # Only the surname was deleted: neither view alone shows "First" + deleted "Last"
    # except the original view, which restores the deletion in place.
    r = run(tmp_path, dx.tracked(f"Client {FIRST} ", LAST, "X."))
    assert "docx.body" in channels(r)


def test_inserted_value_is_found_in_the_accepted_view(tmp_path: Path) -> None:
    r = run(tmp_path, dx.tracked("Client ", "someone", NAME))
    body = [f for f in r.findings if f.location.channel == "docx.body"]
    assert body[0].seen_by == ("accepted",)


def test_hidden_text_is_scanned_and_noted(tmp_path: Path) -> None:
    r = run(tmp_path, dx.hidden(NAME))
    assert "docx.body" in channels(r)
    assert "docx.hidden_text" in notes(r)


def test_clean_docx_is_no_findings(tmp_path: Path) -> None:
    r = run(tmp_path, dx.simple("Quarterly summary"))
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert gaps(r) == {}


def test_tracked_change_author_is_a_channel(tmp_path: Path) -> None:
    r = run(tmp_path, dx.tracked("a", "b", "c", author=NAME))
    assert "docx.tracked_change_author" in channels(r)


# --- what cannot be inspected is declared ------------------------------------


def test_media_is_declared(tmp_path: Path) -> None:
    r = run(tmp_path, dx.with_media())
    assert gaps(r) == {
        ("docx.media", "word/media/image1.png"): CoverageState.NOT_INSPECTED_UNSUPPORTED
    }
    assert r.status is Status.UNSUPPORTED
    accepted = run(
        tmp_path, dx.with_media(), name="b.docx", policy=Policy(accept_incomplete=("docx.media",))
    )
    assert accepted.status is Status.NO_FINDINGS_WITHIN_SCOPE


def test_vba_and_unknown_binary_are_declared(tmp_path: Path) -> None:
    assert ("docx.vba", "word/vbaProject.bin") in gaps(run(tmp_path, dx.with_vba()))
    r = run(tmp_path, dx.stored_and_unknown_binary(), name="f.docx")
    assert gaps(r)[("docx.unknown_part", "word/fonts/font1.odttf")] is (
        CoverageState.NOT_INSPECTED_UNSUPPORTED
    )


def test_encrypted_entry_is_declared(tmp_path: Path) -> None:
    r = run(tmp_path, dx.encrypted_entry_flag(dx.simple(NAME)))
    assert gaps(r)[("docx.body", "word/document.xml")] is CoverageState.NOT_INSPECTED_ENCRYPTED
    assert r.status is Status.INCOMPLETE


@pytest.mark.parametrize(
    ("data", "state"),
    [
        (dx.ole_encrypted(), CoverageState.NOT_INSPECTED_ENCRYPTED),
        (dx.ole_legacy_doc(), CoverageState.NOT_INSPECTED_UNSUPPORTED),
    ],
    ids=["password-protected-ooxml", "legacy-doc"],
)
def test_ole_files_are_declared(tmp_path: Path, data: bytes, state: CoverageState) -> None:
    r = run(tmp_path, data, name="x.doc")
    assert gaps(r) == {("file.content", ""): state}
    assert r.status is not Status.NO_FINDINGS_WITHIN_SCOPE


# --- XML safety -----------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [dx.with_dtd(NAME), dx.with_xxe(), dx.billion_laughs()],
    ids=["internal-entity", "xxe", "billion-laughs"],
)
def test_dtd_is_refused_and_declared(tmp_path: Path, data: bytes) -> None:
    r = run(tmp_path, data)
    assert gaps(r)[("docx.body", "word/document.xml")] is CoverageState.NOT_INSPECTED_UNSUPPORTED
    assert "xml.dtd_refused" in {d.code for d in r.targets[0].diagnostics}
    assert r.status is Status.UNSUPPORTED
    assert "root:" not in r.to_json()  # nothing from /etc/passwd


def test_malformed_xml_is_error(tmp_path: Path) -> None:
    r = run(tmp_path, dx.malformed_xml("Quarterly summary"))
    assert gaps(r)[("docx.body", "word/document.xml")] is CoverageState.NOT_INSPECTED_ERROR
    assert r.status is Status.ERROR


def test_xml_depth_limit(tmp_path: Path) -> None:
    r = run(tmp_path, dx.deep_xml(50), limits=Limits(max_xml_depth=20))
    assert gaps(r)[("docx.body", "word/document.xml")] is CoverageState.NOT_INSPECTED_LIMIT
    assert r.status is Status.INCOMPLETE


# --- archive safety ------------------------------------------------------------


def test_decompression_bomb_entry_is_bounded(tmp_path: Path) -> None:
    data = dx.bomb_entry(5_000_000)
    assert len(data) < 50_000  # highly compressed
    r = run(tmp_path, data, limits=Limits(max_decompressed_bytes_per_stream=1_000_000))
    assert gaps(r)[("docx.unknown_part", "word/padding.xml")] is CoverageState.NOT_INSPECTED_LIMIT
    assert r.status is Status.INCOMPLETE


def test_too_many_entries(tmp_path: Path) -> None:
    r = run(tmp_path, dx.simple("x"), limits=Limits(max_archive_entries=2))
    assert gaps(r)[("docx.archive", "")] is CoverageState.NOT_INSPECTED_LIMIT
    assert r.status is Status.INCOMPLETE


def test_unsafe_entry_names_are_read_in_memory_only(tmp_path: Path) -> None:
    before = set(tmp_path.parent.iterdir())
    r = run(tmp_path, dx.unsafe_names(NAME))
    assert "docx.unsafe_entry_name" in notes(r)
    assert "docx.unknown_part" in channels(r)  # content still scanned
    assert set(tmp_path.parent.iterdir()) == before  # nothing was written outside
    assert sorted(p.name for p in tmp_path.iterdir()) == ["doc.docx"]


def test_duplicate_entries_are_all_scanned(tmp_path: Path) -> None:
    r = run(tmp_path, dx.duplicate_entries("Quarterly summary", f"Dear {NAME}"))
    assert "docx.duplicate_entry_name" in notes(r)
    assert "docx.body" in channels(r)


def test_entry_names_are_a_channel(tmp_path: Path) -> None:
    file_name = f"word/media/{FIRST}_{LAST}.png".replace(" ", "_")
    data = dx.build({"word/document.xml": dx.document(dx.para(dx.run("x"))), file_name: b"\x89PNG"})
    path = tmp_path / "e.docx"
    path.write_bytes(data)
    report = scan(str(path), expected=[f"{FIRST}_{LAST}"], detectors="none")
    assert "docx.archive" in {f.location.channel for f in report.findings}


def test_corrupt_entry_data_is_error(tmp_path: Path) -> None:
    data = bytearray(dx.simple("Quarterly summary " * 50))
    start = data.find(b"word/document.xml") + len(b"word/document.xml")
    data[start + 5 : start + 25] = b"\xff" * 20  # damage the deflate stream
    r = run(tmp_path, bytes(data))
    assert r.status is Status.ERROR


# --- embedded documents ---------------------------------------------------------


def test_embedded_docx_is_a_child_target(tmp_path: Path) -> None:
    r = run(tmp_path, dx.with_embedded(dx.simple(f"Inner {NAME}")))
    assert r.status is Status.LEAK_DETECTED
    child = r.targets[0].children[0]
    assert child.target.endswith("::word/embeddings/oleObject1.docx")
    assert {f.location.channel for f in child.findings} == {"docx.body"}


def test_embedded_pdf_is_inspected(tmp_path: Path) -> None:
    r = run(tmp_path, dx.with_embedded(fx.plain(f"Dear {NAME}"), name="doc1.pdf"))
    assert r.status is Status.LEAK_DETECTED
    assert r.targets[0].children[0].format == "pdf"


def test_embedded_unknown_binary_is_declared(tmp_path: Path) -> None:
    r = run(tmp_path, dx.with_embedded(b"\x00\x01binary", name="oleObject1.bin"))
    assert gaps(r)[("docx.embedding", "word/embeddings/oleObject1.bin")] is (
        CoverageState.NOT_INSPECTED_UNSUPPORTED
    )


def test_embedding_depth_limit(tmp_path: Path) -> None:
    inner = dx.with_embedded(dx.with_embedded(dx.simple(NAME)))
    r = run(tmp_path, inner, limits=Limits(max_nesting_depth=1))
    assert r.status is Status.INCOMPLETE


def test_child_gap_can_be_accepted_by_policy(tmp_path: Path) -> None:
    data = dx.with_embedded(dx.with_media())
    strict = run(tmp_path, data)
    assert strict.status is Status.UNSUPPORTED
    lenient = run(tmp_path, data, name="b.docx", policy=Policy(accept_incomplete=("docx.media",)))
    assert lenient.status is Status.NO_FINDINGS_WITHIN_SCOPE


def test_docx_in_worker_equals_in_process(tmp_path: Path) -> None:
    for i, data in enumerate([dx.tracked("Client ", NAME, "X"), dx.with_embedded(dx.simple(NAME))]):
        path = tmp_path / f"d{i}.docx"
        path.write_bytes(data)
    local = scan(str(tmp_path), expected=[NAME], detectors="none")
    isolated = scan(str(tmp_path), expected=[NAME], detectors="none", isolation="process")
    strip = ("worker.memory_limit_unenforced", "worker.memory_limit_polled")  # macOS notes

    def dicts(rep: Report) -> list[dict[str, object]]:
        out = []
        for t in rep.targets:
            d = t.to_dict()
            d["observations"] = [o for o in d["observations"] if o["id"] not in strip]  # type: ignore[union-attr]
            out.append(d)
        return out

    assert dicts(isolated) == dicts(local)
