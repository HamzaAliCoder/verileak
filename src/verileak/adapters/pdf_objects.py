"""Scanning PDF objects that no revision references.

A PDF viewer only shows what is reachable from the document catalog. Earlier
revisions are handled by revision slicing; this module handles the rest:
objects that sit in the file but are reachable from **no** revision's trailer
(left behind by editors, "redaction" tools or deliberate hiding).

Method
------
1. For every revision that pypdf could open, walk the reference graph from the
   trailer (iteratively, with a visited set and an object budget) and record
   *where* each reached object is stored: a byte offset for ordinary objects,
   or (object stream number, index) for compressed objects.
2. Find every ``N G obj`` header in the raw bytes. Headers inside an object
   already being parsed (for example in stream data) are skipped.
3. Any object whose location was not reached is decoded by VeriLeak's own
   small parser (FlateDecode, ASCII85Decode, ASCIIHexDecode, all bounded by the
   budget) and its strings and stream text are scanned. Members of object
   streams are checked individually.

What it cannot do (declared, never silent)
------------------------------------------
* Encrypted orphans cannot be decrypted without the document key: the channel
  is ``NOT_INSPECTED_ENCRYPTED`` when such objects exist.
* Other filters or predictors: that object is ``NOT_INSPECTED_UNSUPPORTED``.
* Corrupt data: that object is ``NOT_INSPECTED_ERROR``.
* If no revision could be opened, reachability is unknown and the channel is
  ``NOT_INSPECTED_ERROR``.
"""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

from verileak.engine import TargetContext
from verileak.errors import LimitExceeded
from verileak.model import CoverageState

CHANNEL = "pdf.unreferenced_objects"
OBJECT_CHANNEL = "pdf.unreferenced_object"

Location = tuple[str, int, int]  # ("off", offset, 0) or ("stm", stream number, index)

_HEADER = re.compile(rb"(?<![0-9])(\d{1,10})[ \t\r\n\f\x00]+(\d{1,5})[ \t\r\n\f\x00]+obj\b")
_STREAM = re.compile(rb"stream(?:\r\n|\n|\r)")
_FILTER = re.compile(rb"/Filter\s*(\[[^\]]*\]|/[A-Za-z0-9]+|\d+\s+\d+\s+R)")
_NAME = re.compile(rb"/([A-Za-z0-9]+)")
_PREDICTOR = re.compile(rb"/Predictor\s+(\d+)")
_OBJSTM = re.compile(rb"/Type\s*/ObjStm\b")
_XREF = re.compile(rb"/Type\s*/XRef\b")
_INT = re.compile(rb"/(N|First)\s+(\d+)")

_FLATE = {b"FlateDecode", b"Fl"}
_A85 = {b"ASCII85Decode", b"A85"}
_AHX = {b"ASCIIHexDecode", b"AHx"}


class _Unsupported(Exception):
    """A filter or predictor that this parser does not decode."""


@dataclass(frozen=True)
class RawObject:
    number: int
    offset: int
    head: bytes  # dictionary or value, without stream data
    stream: bytes | None  # raw (still encoded) stream data


def reachable_locations(
    reader: PdfReader, ctx: TargetContext, seen_total: list[int]
) -> set[Location]:
    """Storage locations of every object reachable from the reader's trailer."""
    limit = ctx.budget.limits.max_pdf_objects
    locations: set[Location] = set()
    visited: set[tuple[int, int]] = set()
    stack: list[Any] = list(reader.trailer.values())
    while stack:
        item = stack.pop()
        if isinstance(item, IndirectObject):
            key = (item.idnum, item.generation)
            if key in visited:
                continue
            visited.add(key)
            seen_total[0] += 1
            if seen_total[0] > limit:
                raise LimitExceeded("pdf_objects")
            if seen_total[0] % 512 == 0:
                ctx.budget.check_time()
            location = _location(reader, *key)
            if location is not None:
                locations.add(location)
            try:
                item = item.get_object()
            except Exception:  # noqa: BLE001, S112 - a broken reference leaves it unreached
                continue
        if isinstance(item, DictionaryObject):  # includes streams
            stack.extend(item.values())
        elif isinstance(item, ArrayObject):
            stack.extend(item)
    return locations


def _location(reader: PdfReader, number: int, generation: int) -> Location | None:
    compressed = reader.xref_objStm.get(number)
    if compressed is not None:
        stream_number, index = compressed
        return ("stm", int(stream_number), int(index))
    offset = reader.xref.get(generation, {}).get(number)
    return ("off", int(offset), 0) if offset is not None else None


def raw_objects(data: bytes) -> Iterator[RawObject]:
    """Every object written in the file, in byte order, found by its header."""
    cursor = 0
    for match in _HEADER.finditer(data):
        start = match.start()
        if start < cursor:
            continue  # inside the previous object (for example in its stream data)
        body_start = match.end()
        end = data.find(b"endobj", body_start)
        end = len(data) if end < 0 else end
        stream_match = _STREAM.search(data, body_start, end)
        stream = None
        head_end = end
        if stream_match is not None:
            head_end = stream_match.start()
            stream_end = data.find(b"endstream", stream_match.end())
            if stream_end < 0:
                stream_end = len(data)
            stream = data[stream_match.end() : stream_end].rstrip(b"\r\n")
            end_obj = data.find(b"endobj", stream_end)
            end = len(data) if end_obj < 0 else end_obj
        cursor = end
        yield RawObject(int(match.group(1)), start, data[body_start:head_end], stream)


def _filters(head: bytes) -> list[bytes]:
    match = _FILTER.search(head)
    if match is None:
        return []
    value = match.group(1)
    if value.endswith(b"R"):
        raise _Unsupported  # filter given by indirect reference
    return _NAME.findall(value)


def decode_stream(head: bytes, stream: bytes, ctx: TargetContext) -> bytes:
    """Decode with a small, bounded filter set; raise _Unsupported otherwise."""
    predictor = _PREDICTOR.search(head)
    if predictor is not None and int(predictor.group(1)) > 1:
        raise _Unsupported
    data = stream
    for name in _filters(head):
        if name in _FLATE:
            limit = ctx.budget.limits.max_decompressed_bytes_per_stream
            inflater = zlib.decompressobj()
            data = inflater.decompress(data, limit + 1)
            if len(data) > limit or inflater.unconsumed_tail:
                raise LimitExceeded("decompressed_stream")
        elif name in _A85:
            text = data.strip()
            text = text[2:] if text.startswith(b"<~") else text
            data = base64.a85decode(text if text.endswith(b"~>") else text + b"~>", adobe=True)
        elif name in _AHX:
            hexdigits = bytes(b for b in data.split(b">", 1)[0] if b not in b" \t\r\n\f\x00")
            data = binascii.unhexlify(hexdigits + (b"0" if len(hexdigits) % 2 else b""))
        else:
            raise _Unsupported
        ctx.budget.charge_decompressed(len(data))
    return data


def _members(decoded: bytes, head: bytes) -> list[tuple[int, bytes]]:
    """Split a decoded object stream into (index, member bytes)."""
    ints = dict(_INT.findall(head))
    count, first = int(ints.get(b"N", b"0")), int(ints.get(b"First", b"0"))
    numbers = decoded[:first].split()
    offsets = [int(numbers[i]) for i in range(1, min(len(numbers), 2 * count), 2)]
    members = []
    for index, offset in enumerate(offsets):
        end = offsets[index + 1] if index + 1 < len(offsets) else len(decoded) - first
        members.append((index, decoded[first + offset : first + end]))
    return members


def _decode_or_declare(obj: RawObject, ctx: TargetContext, where: str) -> bytes | None:
    """Decode one orphan stream; a failure becomes a per-object coverage gap."""
    try:
        return decode_stream(obj.head, obj.stream or b"", ctx)
    except _Unsupported:
        state = CoverageState.NOT_INSPECTED_UNSUPPORTED
    except LimitExceeded:
        state = CoverageState.NOT_INSPECTED_LIMIT
    except (zlib.error, ValueError):
        state = CoverageState.NOT_INSPECTED_ERROR
    ctx.declare(OBJECT_CHANNEL, state, where)
    return None


def scan_unreferenced(
    data: bytes,
    readers: Sequence[PdfReader | None],
    ctx: TargetContext,
    *,
    encrypted: bool,
) -> None:
    from verileak.adapters.pdf import content_strings

    opened = [r for r in readers if r is not None]
    if not opened:
        # Reachability is unknown, so nothing can be called unreferenced.
        state = (
            CoverageState.NOT_INSPECTED_ENCRYPTED
            if encrypted
            else CoverageState.NOT_INSPECTED_ERROR
        )
        ctx.declare(CHANNEL, state)
        return
    with ctx.channel(CHANNEL) as channel:
        if len(opened) < len(readers):
            channel.mark_partial()  # reachability from failed revisions is unknown
        seen = [0]
        reached: set[Location] = set()
        for reader in opened:
            reached |= reachable_locations(reader, ctx, seen)
        orphans = unknown = 0
        for obj in raw_objects(data):
            ctx.budget.check_time()
            where = f"obj{obj.number}"
            if obj.stream is not None and _XREF.search(obj.head):
                continue  # cross-reference streams hold offsets only
            if obj.stream is not None and _OBJSTM.search(obj.head):
                if encrypted:
                    unknown += 1  # members are encrypted: cannot tell which are reached
                    continue
                decoded = _decode_or_declare(obj, ctx, where)
                for index, member in _members(decoded or b"", obj.head):
                    if ("stm", obj.number, index) not in reached:
                        orphans += 1
                        channel.emit(content_strings(member), where=f"{where}/{index}", path="P2")
                continue
            if ("off", obj.offset, 0) in reached:
                continue
            orphans += 1
            if encrypted:
                continue
            channel.emit(content_strings(obj.head), where=where, path="P2")
            if obj.stream is not None:
                decoded = _decode_or_declare(obj, ctx, where)
                if decoded is not None:
                    channel.emit(content_strings(decoded), where=where, path="P2")
                    channel.emit(decoded.decode("utf-8", errors="replace"), where=where, path="P2")
        if orphans:
            ctx.observe("pdf.unreferenced_objects", CHANNEL, detail=str(orphans))
    if encrypted and (orphans or unknown):
        # Orphans of an encrypted file are encrypted; without the key they are unread.
        ctx.declare(CHANNEL, CoverageState.NOT_INSPECTED_ENCRYPTED, "encrypted_orphans")
