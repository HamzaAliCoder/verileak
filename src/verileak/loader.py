"""Target discovery and bounded reading.

Security rules (THREAT_MODEL T-08, T-09):

* symbolic links are not followed unless explicitly requested, and loops are
  detected by (device, inode) when they are;
* only regular files are read; FIFOs, devices and sockets are reported as
  unsupported and never opened (opening a FIFO could block forever);
* a file is read with a hard byte limit, never trusting the size reported by
  the file system alone;
* input files are opened read-only and never modified.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from verileak.errors import LimitExceeded

TargetKind = Literal["file", "symlink", "special", "missing", "loop"]


@dataclass(frozen=True, slots=True)
class FoundTarget:
    path: str
    kind: TargetKind


def discover(paths: list[str], *, follow_symlinks: bool = False) -> Iterator[FoundTarget]:
    """Expand files and directories (recursively, in sorted order)."""
    seen_dirs: set[tuple[int, int]] = set()
    for raw in paths:
        yield from _walk(raw, follow_symlinks, seen_dirs)


def _walk(path: str, follow: bool, seen: set[tuple[int, int]]) -> Iterator[FoundTarget]:
    try:
        st = os.lstat(path)
    except OSError:
        yield FoundTarget(path, "missing")
        return
    if stat.S_ISLNK(st.st_mode):
        if not follow:
            yield FoundTarget(path, "symlink")
            return
        try:
            st = os.stat(path)
        except OSError:
            yield FoundTarget(path, "missing")  # dangling link
            return
    if stat.S_ISDIR(st.st_mode):
        key = (st.st_dev, st.st_ino)
        if key in seen:
            yield FoundTarget(path, "loop")
            return
        seen.add(key)
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except OSError:
            yield FoundTarget(path, "missing")
            return
        for entry in entries:
            yield from _walk(entry.path, follow, seen)
    elif stat.S_ISREG(st.st_mode):
        yield FoundTarget(path, "file")
    else:
        yield FoundTarget(path, "special")


def read_bounded(path: str, max_bytes: int) -> bytes:
    """Read a regular file, raising LimitExceeded beyond ``max_bytes``."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise LimitExceeded("not_a_regular_file")
        # read(n) can allocate n bytes up front (100 MiB by default), even for a
        # tiny file; read in chunks and stop just past the limit instead.
        chunks: list[bytes] = []
        total = 0
        with os.fdopen(fd, "rb", closefd=False) as fh:
            while total <= max_bytes and (chunk := fh.read(min(1 << 20, max_bytes + 1 - total))):
                chunks.append(chunk)
                total += len(chunk)
    finally:
        os.close(fd)
    if total > max_bytes:
        raise LimitExceeded("file_bytes")
    return b"".join(chunks)


_EXTENSIONS = {
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".csv": "csv",
    ".tsv": "csv",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".log": "text",
    ".text": "text",
}


def sniff(data: bytes, name: str) -> str | None:
    """Return a format id, or None when the content is not supported.

    Content signatures win over extensions, so a PDF renamed to ``.txt`` is
    still treated as a PDF.
    """
    head = data[:1024]
    suffix = Path(name).suffix.lower()
    if head.lstrip().startswith(b"%PDF-") or (suffix == ".pdf" and b"%PDF-" in head):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        # Entry names are stored uncompressed in the central directory.
        if b"word/document.xml" in data or suffix in (".docx", ".docm", ".dotx", ".dotm"):
            return "docx"
        return None  # other zip-based formats (XLSX, PPTX, ODT, ...): not supported
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole"  # legacy .doc/.xls, or a password-protected OOXML file
    fmt = _EXTENSIONS.get(suffix)
    if fmt:
        return fmt
    if head.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
        return "text"
    if b"\x00" in data[:8192]:
        return None
    return "text"
