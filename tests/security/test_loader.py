"""SEC-FS-*: discovery and bounded reading."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from verileak.errors import LimitExceeded
from verileak.loader import discover, read_bounded, sniff


def kinds(paths: list[str], **kw: bool) -> list[tuple[str, str]]:
    return [(Path(t.path).name, t.kind) for t in discover(paths, **kw)]


def test_directory_walk_sorted(tmp_path: Path) -> None:
    (tmp_path / "b.txt").write_text("b")
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.json").write_text("{}")
    assert kinds([str(tmp_path)]) == [("a.txt", "file"), ("b.txt", "file"), ("c.json", "file")]


def test_missing_path(tmp_path: Path) -> None:
    assert kinds([str(tmp_path / "nope")]) == [("nope", "missing")]


def _symlink_or_skip(target: Path, link: Path, *, is_dir: bool = False) -> None:
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this platform/account")


def test_symlinks_not_followed_by_default(tmp_path: Path) -> None:
    (tmp_path / "real.txt").write_text("x")
    _symlink_or_skip(tmp_path / "real.txt", tmp_path / "link.txt")
    assert ("link.txt", "symlink") in kinds([str(tmp_path)])
    assert ("link.txt", "file") in kinds([str(tmp_path)], follow_symlinks=True)


def test_symlink_loop_detected(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    _symlink_or_skip(tmp_path / "d", tmp_path / "d" / "loop", is_dir=True)
    found = kinds([str(tmp_path)], follow_symlinks=True)
    assert ("loop", "loop") in found


def test_dangling_symlink(tmp_path: Path) -> None:
    _symlink_or_skip(tmp_path / "gone", tmp_path / "dangling")
    assert kinds([str(tmp_path / "dangling")], follow_symlinks=True) == [("dangling", "missing")]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX only")
def test_fifo_is_special_and_never_opened(tmp_path: Path) -> None:
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    assert kinds([str(fifo)]) == [("pipe", "special")]


def test_read_bounded(tmp_path: Path) -> None:
    f = tmp_path / "f.bin"
    f.write_bytes(b"x" * 10)
    assert read_bounded(str(f), 10) == b"x" * 10
    with pytest.raises(LimitExceeded, match="file_bytes"):
        read_bounded(str(f), 9)


def test_read_bounded_rejects_directory(tmp_path: Path) -> None:
    with pytest.raises((LimitExceeded, OSError)):
        read_bounded(str(tmp_path), 10)


@pytest.mark.parametrize(
    ("data", "name", "fmt"),
    [
        (b"%PDF-1.7\n...", "x.txt", "pdf"),  # content wins over extension
        (b"\n\n%PDF-1.4", "a.pdf", "pdf"),
        (b"see %PDF-1.4 docs", "notes.md", "markdown"),
        (b"PK\x03\x04rest", "doc.docx", "docx"),
        (b"PK\x03\x04rest", "sheet.xlsx", None),
        (b"PK\x03\x04..word/document.xml..", "renamed.bin", "docx"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "old.doc", "ole"),
        (b"{}", "a.JSON", "json"),
        (b"{}", "a.ndjson", "jsonl"),
        (b"a,b", "a.tsv", "csv"),
        (b"\xff\xfeh\x00", "noext", "text"),
        (b"\x00\x01\x02", "blob.bin", None),
        (b"plain", "README", "text"),
    ],
)
def test_sniff(data: bytes, name: str, fmt: str | None) -> None:
    assert sniff(data, name) == fmt


def test_small_file_does_not_allocate_the_whole_limit(tmp_path: Path) -> None:
    # Regression: read(max_bytes + 1) allocated 100 MiB for every file.
    import tracemalloc

    from verileak.loader import read_bounded

    path = tmp_path / "a.txt"
    path.write_bytes(b"hello world")
    tracemalloc.start()
    try:
        assert read_bounded(str(path), 100 * 1024 * 1024) == b"hello world"
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 4 * 1024 * 1024


@pytest.mark.parametrize(("size", "ok"), [(4096, True), (4097, False), (3 * 1024 * 1024, False)])
def test_read_limit_boundary(tmp_path: Path, size: int, ok: bool) -> None:
    from verileak.errors import LimitExceeded
    from verileak.loader import read_bounded

    path = tmp_path / "b.bin"
    path.write_bytes(b"x" * size)
    if ok:
        assert len(read_bounded(str(path), 4096)) == size
    else:
        with pytest.raises(LimitExceeded):
            read_bounded(str(path), 4096)
