"""End-to-end scans of text, Markdown, JSON, JSONL and CSV files."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from verileak import CoverageState, Limits, Policy, Report, Status, scan

import canaries

NAME = canaries.NAME


def run(path: Path, **kw: object) -> Report:
    report = scan(str(path), expected=[NAME], detectors="none", **kw)  # type: ignore[arg-type]
    sys.stdout.write(report.to_text())  # checked by the global canary plugin
    return report


def channels(report: Report) -> set[str]:
    return {f.location.channel for f in report.findings}


def states(report: Report) -> dict[str, CoverageState]:
    return {c.location.channel: c.state for t in report.targets for c in t.coverage}


def test_text_file(tmp_path: Path) -> None:
    f = tmp_path / "letter.txt"
    f.write_text(f"Dear {NAME},\n", encoding="utf-8")
    r = run(f)
    assert r.status is Status.LEAK_DETECTED
    assert channels(r) == {"text.body"}
    assert states(r)["fs.name"] is CoverageState.INSPECTED


def test_no_findings_text(tmp_path: Path) -> None:
    f = tmp_path / "ok.txt"
    f.write_text("nothing sensitive", encoding="utf-8")
    r = run(f)
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert r.exit_code() == 0


def test_filename_channel_and_sanitised_display(tmp_path: Path) -> None:
    f = tmp_path / f"{NAME}.txt"
    f.write_text("body", encoding="utf-8")
    r = run(f)
    assert channels(r) == {"fs.name"}
    assert NAME not in r.to_json()
    assert "<segment#" in r.targets[0].target


def test_utf16_text(tmp_path: Path) -> None:
    f = tmp_path / "u16.txt"
    f.write_bytes(f"x {NAME} y".encode("utf-16"))
    assert run(f).status is Status.LEAK_DETECTED


def test_latin1_fallback_is_incomplete(tmp_path: Path) -> None:
    f = tmp_path / "legacy.txt"
    f.write_bytes("caf\xe9 au lait".encode("latin-1"))
    r = run(f)
    assert r.status is Status.INCOMPLETE
    assert states(r)["text.body"] is CoverageState.INSPECTED_PARTIAL
    assert any(o.id == "text.decoded_with_fallback" for o in r.targets[0].observations)


def test_latin1_fallback_still_reports_leak(tmp_path: Path) -> None:
    f = tmp_path / "legacy.txt"
    f.write_bytes(f"\xe9 {NAME}".encode("latin-1"))
    assert run(f).status is Status.LEAK_DETECTED


def test_empty_file_allowed(tmp_path: Path) -> None:
    f = tmp_path / "empty.txt"
    f.write_bytes(b"")
    r = run(f)
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert any(o.id == "target.empty" for o in r.targets[0].observations)


def test_markdown_comment_observation(tmp_path: Path) -> None:
    f = tmp_path / "notes.md"
    f.write_text(f"# Title\n<!-- reviewer: {NAME} -->\n", encoding="utf-8")
    r = run(f)
    assert channels(r) == {"md.body"}
    assert any(o.id == "md.html_comment" for o in r.targets[0].observations)


def test_json_channels_escapes_and_numbers(tmp_path: Path) -> None:
    f = tmp_path / "data.json"
    escaped = "".join(f"\\u{ord(c):04x}" for c in NAME)
    f.write_text(
        '{"people": [{"' + NAME + '": 1, "full": "' + escaped + '", "id": 123456789}]}',
        encoding="utf-8",
    )
    r = scan(str(f), expected=[NAME, "123456789"], detectors="none")
    sys.stdout.write(r.to_text())
    assert channels(r) == {"json.key", "json.string", "json.number"}
    instances = {f.location.instance for f in r.findings}
    assert "/people/0/full" in instances
    assert "/people/0/id" in instances
    assert any(i.startswith("/people/0/<segment#") for i in instances)


def test_json_duplicate_keys_both_scanned(tmp_path: Path) -> None:
    f = tmp_path / "dup.json"
    f.write_text('{"a": "harmless", "a": "' + NAME + '"}', encoding="utf-8")
    r = run(f)
    assert r.status is Status.LEAK_DETECTED
    assert any(o.id == "json.duplicate_key" for o in r.targets[0].observations)


def test_invalid_json_fails_closed_but_raw_text_scanned(tmp_path: Path) -> None:
    f = tmp_path / "broken.json"
    f.write_text('{"name": "nothing", ', encoding="utf-8")
    r = run(f)
    assert r.status is Status.ERROR
    f.write_text('{"name": "' + NAME + '", ', encoding="utf-8")
    r = run(f)
    assert r.status is Status.LEAK_DETECTED
    assert channels(r) == {"json.raw_text"}
    assert r.findings[0].seen_by == ("P2",)


def test_deep_json_hits_limit(tmp_path: Path) -> None:
    f = tmp_path / "deep.json"
    f.write_text("[" * 300 + "]" * 300, encoding="utf-8")
    r = run(f)
    assert r.status is Status.INCOMPLETE
    assert states(r)["json.key"] is CoverageState.NOT_INSPECTED_LIMIT


def test_very_deep_json_recursion_is_limit(tmp_path: Path) -> None:
    f = tmp_path / "deeper.json"
    f.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
    assert run(f).status is Status.INCOMPLETE


def test_jsonl(tmp_path: Path) -> None:
    f = tmp_path / "log.jsonl"
    f.write_text('{"a": 1}\n\n{"who": "' + NAME + '"}\nnot json\n', encoding="utf-8")
    r = run(f)
    assert r.status is Status.LEAK_DETECTED
    assert {x.location.instance for x in r.findings} == {"line3/who"}
    assert states(r)["json.key"]  # declared per line


def test_empty_jsonl(tmp_path: Path) -> None:
    f = tmp_path / "e.jsonl"
    f.write_text("\n\n", encoding="utf-8")
    assert run(f).status is Status.NO_FINDINGS_WITHIN_SCOPE


def test_csv_header_cell_split_and_multiline(tmp_path: Path) -> None:
    f = tmp_path / "people.csv"
    f.write_text(
        f'id,first,last,notes\n1,Zara,Testperson,"line1\n{NAME}"\n',
        encoding="utf-8",
        newline="",
    )
    r = run(f)
    found = {(x.location.channel, x.location.instance) for x in r.findings}
    assert ("csv.row", "row2") in found  # split across first/last
    assert ("csv.cell", "row2/col4") in found  # multiline cell


def test_csv_header_and_tsv(tmp_path: Path) -> None:
    f = tmp_path / "t.tsv"
    f.write_text(f"{NAME}\tother\n1\t2\n", encoding="utf-8")
    r = run(f)
    assert channels(r) == {"csv.header"}


def test_csv_semicolon_dialect(tmp_path: Path) -> None:
    f = tmp_path / "eu.csv"
    f.write_text(f"a;b;c\n1;{NAME};3\n4;5;6\n", encoding="utf-8")
    r = run(f)
    assert {x.location.instance for x in r.findings} == {"row2/col2"}


def test_csv_field_limit(tmp_path: Path) -> None:
    f = tmp_path / "big.csv"
    f.write_text('a\n"' + "x" * 5000 + '"\n', encoding="utf-8")
    r = run(f, limits=Limits(max_csv_field_chars=1000))
    assert r.status is Status.INCOMPLETE


def test_unsupported_binary_and_zip(tmp_path: Path) -> None:
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01\x02" * 10)
    (tmp_path / "sheet.xlsx").write_bytes(b"PK\x03\x04" + b"\x00" * 20)
    r = run(tmp_path)
    assert [t.status for t in r.targets] == [Status.UNSUPPORTED, Status.UNSUPPORTED]
    assert r.status is Status.UNSUPPORTED
    assert r.exit_code() == 2


def test_corrupt_docx_is_error_not_success(tmp_path: Path) -> None:
    (tmp_path / "doc.docx").write_bytes(b"PK\x03\x04" + b"\x00" * 20)
    r = run(tmp_path)
    assert r.status is Status.ERROR


def test_missing_target_is_error(tmp_path: Path) -> None:
    r = run(tmp_path / "missing.txt")
    assert r.status is Status.ERROR
    assert r.exit_code() == 3


def test_file_size_limit(tmp_path: Path) -> None:
    f = tmp_path / "big.txt"
    f.write_text("x" * 100, encoding="utf-8")
    r = run(f, limits=Limits(max_file_bytes=10))
    assert r.status is Status.INCOMPLETE
    assert r.targets[0].diagnostics[0].code == "limit.file_bytes"


def test_mixed_directory_status_precedence(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text(NAME, encoding="utf-8")
    (tmp_path / "b.bin").write_bytes(b"\x00\x00")
    (tmp_path / "c.txt").write_text("fine", encoding="utf-8")
    r = run(tmp_path)
    assert [t.status for t in r.targets] == [
        Status.LEAK_DETECTED,
        Status.UNSUPPORTED,
        Status.NO_FINDINGS_WITHIN_SCOPE,
    ]
    assert r.status is Status.LEAK_DETECTED


def test_inputs_never_modified(tmp_path: Path) -> None:
    files = {
        "a.txt": NAME.encode(),
        "b.json": json.dumps({"n": NAME}).encode(),
        "c.csv": f"x\n{NAME}\n".encode(),
    }
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}
    run(tmp_path)
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}
    assert before == after


def test_hashed_paths_hide_names(tmp_path: Path) -> None:
    f = tmp_path / "client-acme-contract.txt"
    f.write_text("x", encoding="utf-8")
    r = run(f, policy=Policy(path_style="hashed"))
    assert "acme" not in r.to_json()


def test_scan_accepts_iterables_and_rejects_empty(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    assert len(scan([f, str(f)], detectors="none").targets) == 2
    with pytest.raises(Exception, match="no targets"):
        scan([])


def test_adapter_crash_is_error_not_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import verileak.adapters as adapters

    def boom(data: bytes, ctx: object) -> None:
        raise RuntimeError(NAME)

    monkeypatch.setitem(adapters.ADAPTERS, "text", boom)
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    r = run(f)
    assert r.status is Status.ERROR
    assert NAME not in r.to_json()
