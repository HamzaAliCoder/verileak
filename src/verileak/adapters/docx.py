"""DOCX (Office Open XML word-processing) adapter.

Every zip entry is enumerated, not only the parts reachable through
relationships, because values hide in parts that Word never shows.

Safety:
* The archive is read in memory only; nothing is extracted to disk, so entry
  names (which may contain ``../`` or absolute paths) are never used as paths.
* Entry count, the decompressed size of each entry (counted while reading,
  not taken from the header) and the total size are bounded by the budget.
* XML is parsed with defusedxml with DTDs forbidden: no entity expansion,
  no external entities (XXE). A part with a DTD is not inspected and is
  declared as such. Element nesting is bounded.

Text in a paragraph is joined across runs (a value split by spell-check
or formatting into several ``w:r`` runs is still one string). Two views are
scanned: **accepted** (as displayed: insertions kept, deletions dropped)
and **original** (insertions dropped, deleted text restored).
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, iterparse

from verileak.engine import EncryptedContent, TargetContext, UnsupportedContent
from verileak.errors import LimitExceeded
from verileak.model import CoverageState

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_STORIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"word/document\d*\.xml"), "docx.body"),
    (re.compile(r"word/(header|footer)\d*\.xml"), "docx.header_footer"),
    (re.compile(r"word/(footnotes|endnotes)\.xml"), "docx.notes"),
    (re.compile(r"word/comments\w*\.xml"), "docx.comments"),
    (re.compile(r"word/glossary/document\.xml"), "docx.glossary"),
)
_PARTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"word/people\.xml"), "docx.people"),
    (re.compile(r"docProps/core\.xml"), "docx.core_props"),
    (re.compile(r"docProps/app\.xml"), "docx.app_props"),
    (re.compile(r"docProps/custom\.xml"), "docx.custom_props"),
    (re.compile(r"word/settings\.xml"), "docx.settings"),
    (re.compile(r"(.*/)?_rels/.*\.rels"), "docx.relationship_target"),
    (re.compile(r"customXml/.*\.xml"), "docx.custom_xml"),
)
_ALT_TEXT = {"descr", "title"}
_ALT_ELEMENTS = {"docPr", "cNvPr"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _classify(name: str) -> tuple[str, str]:
    """Return (kind, channel) for one entry name."""
    for pattern, channel in _STORIES:
        if pattern.fullmatch(name):
            return "story", channel
    for pattern, channel in _PARTS:
        if pattern.fullmatch(name):
            return "xml", channel
    lower = name.lower()
    if lower.endswith((".xml", ".rels", ".vml")):
        return "xml", "docx.unknown_part"
    if lower.startswith("word/media/"):
        return "binary", "docx.media"
    if lower.endswith("vbaproject.bin"):
        return "binary", "docx.vba"
    if lower.startswith("word/embeddings/"):
        return "embedding", "docx.embedding"
    return "other", "docx.unknown_part"


def _unsafe_name(name: str) -> bool:
    return (
        name.startswith(("/", "\\"))
        or ":" in name.split("/", 1)[0]
        or ".." in posixpath.normpath(name.replace("\\", "/")).split("/")
    )


def _read_entry(archive: zipfile.ZipFile, info: zipfile.ZipInfo, ctx: TargetContext) -> bytes:
    """Read one entry, counting real decompressed bytes against the budget."""
    limit = ctx.budget.limits.max_decompressed_bytes_per_stream
    if info.flag_bits & 0x1:
        raise EncryptedContent
    chunks: list[bytes] = []
    total = 0
    try:
        with archive.open(info) as fh:
            while chunk := fh.read(1 << 20):
                total += len(chunk)
                if total > limit:
                    raise LimitExceeded("zip_entry_bytes")
                chunks.append(chunk)
    except NotImplementedError:
        raise UnsupportedContent from None  # compression method not supported
    data = b"".join(chunks)
    ctx.budget.charge_decompressed(len(data))
    return data


def _events(data: bytes, ctx: TargetContext) -> Iterator[tuple[str, Any]]:
    depth = 0
    max_depth = ctx.budget.limits.max_xml_depth
    for event, elem in iterparse(io.BytesIO(data), events=("start", "end"), forbid_dtd=True):
        if event == "start":
            depth += 1
            if depth > max_depth:
                raise LimitExceeded("xml_depth")
        else:
            depth -= 1
        yield event, elem


@dataclass
class _Para:
    accepted: list[str] = field(default_factory=list)
    original: list[str] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)


@dataclass
class _Surfaces:
    """Text gathered from one part, grouped by channel."""

    story: list[tuple[str, str, str]] = field(default_factory=list)  # (where, accepted, original)
    other: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    hidden: bool = False

    def add(self, channel: str, where: str, text: str) -> None:
        if text and text.strip():
            self.other.setdefault(channel, []).append((where, text))


def _attributes(elem: Any, part: str, out: _Surfaces, default: str) -> None:
    local = _local(elem.tag)
    for key, value in elem.attrib.items():
        name = _local(key)
        if name == "author":
            out.add("docx.tracked_change_author", part, value)
        elif local == "bookmarkStart" and name == "name":
            out.add("docx.bookmark_name", part, value)
        elif local in _ALT_ELEMENTS and name in _ALT_TEXT:
            out.add("docx.alt_text", part, value)
        else:
            out.add(default, part, value)


def _parse_story(data: bytes, part: str, ctx: TargetContext) -> _Surfaces:
    out = _Surfaces()
    stack: list[_Para] = []
    inserted = deleted = 0
    hidden_run = False
    number = 0
    for event, elem in _events(data, ctx):
        tag = elem.tag
        if event == "start":
            _attributes(elem, part, out, "docx.attribute")
            if tag == f"{W}p":
                stack.append(_Para())
            elif tag == f"{W}ins":
                inserted += 1
            elif tag == f"{W}del":
                deleted += 1
            elif tag == f"{W}r":
                hidden_run = False
            elif tag == f"{W}vanish":
                hidden_run = True
            continue
        para = stack[-1] if stack else None
        if tag in (f"{W}t", f"{W}delText", f"{W}instrText") and para is None:
            stack.append(para := _Para())  # text outside a paragraph is still text
        if tag == f"{W}t" and para is not None:
            text = elem.text or ""
            if hidden_run and text:
                out.hidden = True
            if not deleted:
                para.accepted.append(text)
            if not inserted:
                para.original.append(text)
        elif tag == f"{W}delText" and para is not None:
            para.original.append(elem.text or "")
        elif tag == f"{W}instrText" and para is not None:
            para.fields.append(elem.text or "")
        elif tag in (f"{W}tab", f"{W}br", f"{W}cr") and para is not None:
            sep = "\t" if tag == f"{W}tab" else "\n"
            para.accepted.append(sep)
            para.original.append(sep)
        elif tag == f"{W}ins":
            inserted -= 1
        elif tag == f"{W}del":
            deleted -= 1
        elif tag == f"{W}p" and stack:
            number += 1
            done = stack.pop()
            where = f"{part}/p{number}"
            out.story.append((where, "".join(done.accepted), "".join(done.original)))
            out.add("docx.field_code", where, "".join(done.fields))
        elif tag not in (f"{W}t", f"{W}delText", f"{W}instrText"):
            out.add("docx.other_text", part, elem.text or "")
        elem.clear()
    for leftover in stack:  # unclosed paragraphs cannot occur in well-formed XML
        number += 1
        where = f"{part}/p{number}"
        out.story.append((where, "".join(leftover.accepted), "".join(leftover.original)))
    return out


def _parse_generic(data: bytes, part: str, channel: str, ctx: TargetContext) -> _Surfaces:
    out = _Surfaces()
    for event, elem in _events(data, ctx):
        if event == "start":
            _attributes(elem, part, out, channel)
        else:
            out.add(channel, part, elem.text or "")
            out.add(channel, part, elem.tail or "")
            elem.clear()
    return out


def _emit(surfaces: _Surfaces, story_channel: str | None, part: str, ctx: TargetContext) -> None:
    for channel, items in surfaces.other.items():
        with ctx.channel(channel, part) as ch:
            for where, text in items:
                ch.emit(text, where=where)
    if story_channel is not None:
        with ctx.channel(story_channel, part) as ch:
            for where, accepted, original in surfaces.story:
                ch.emit(accepted, where=where, path="accepted")
                if original != accepted:
                    ch.emit(original, where=where, path="original")
    if surfaces.hidden:
        ctx.observe("docx.hidden_text", story_channel or "", part)


def _inspect_xml(data: bytes, kind: str, channel: str, part: str, ctx: TargetContext) -> None:
    try:
        if kind == "story":
            surfaces = _parse_story(data, part, ctx)
            _emit(surfaces, channel, part, ctx)
        else:
            _emit(_parse_generic(data, part, channel, ctx), None, part, ctx)
    except DefusedXmlException:
        ctx.declare(channel, CoverageState.NOT_INSPECTED_UNSUPPORTED, part)
        ctx.diagnose("xml.dtd_refused")
    except ParseError:
        ctx.declare(channel, CoverageState.NOT_INSPECTED_ERROR, part)
        ctx.diagnose("xml.malformed")
    except LimitExceeded as exc:  # parsing finished nothing: no surface was emitted
        ctx.declare(channel, CoverageState.NOT_INSPECTED_LIMIT, part)
        ctx.diagnose(f"limit.{exc.kind}")


def _inspect_embedding(data: bytes, name: str, ctx: TargetContext) -> None:
    from verileak.adapters import get_adapter
    from verileak.loader import sniff

    fmt = sniff(data, name)
    adapter = get_adapter(fmt) if fmt else None
    if adapter is None or ctx.depth >= ctx.budget.limits.max_nesting_depth:
        state = (
            CoverageState.NOT_INSPECTED_LIMIT
            if adapter is not None
            else CoverageState.NOT_INSPECTED_UNSUPPORTED
        )
        ctx.declare("docx.embedding", state, name)
        return
    child = ctx.child(name)
    try:
        adapter(data, child)
    except Exception as exc:  # noqa: BLE001 - a failed child fails closed
        child.diagnose("error.engine", exc=exc)
    ctx.add_child(child)


def inspect_docx(data: bytes, ctx: TargetContext) -> None:
    ctx.format = "docx"
    limits = ctx.budget.limits
    archive: zipfile.ZipFile | None = None
    infos: list[zipfile.ZipInfo] = []
    with ctx.channel("docx.archive") as ch:
        opened = zipfile.ZipFile(io.BytesIO(data))
        infos = opened.infolist()
        if len(infos) > limits.max_archive_entries:
            raise LimitExceeded("archive_entries")
        for info in infos:
            ch.emit(info.filename, where="entry_name")
        archive = opened  # only an archive whose directory was read completely
    if archive is None:
        return
    names = [i.filename for i in infos]
    if len(set(names)) != len(names):
        ctx.observe("docx.duplicate_entry_name")
    if any(_unsafe_name(n) for n in names):
        ctx.observe("docx.unsafe_entry_name")
    for index, info in enumerate(infos):
        ctx.budget.check_time()
        if info.is_dir():
            continue
        part = info.filename if names.count(info.filename) == 1 else f"{info.filename}#{index}"
        kind, channel = _classify(info.filename)
        if kind == "binary":
            ctx.declare(channel, CoverageState.NOT_INSPECTED_UNSUPPORTED, part)
            continue
        try:
            payload = _read_entry(archive, info, ctx)
        except EncryptedContent:
            ctx.declare(channel, CoverageState.NOT_INSPECTED_ENCRYPTED, part)
            continue
        except UnsupportedContent:
            ctx.declare(channel, CoverageState.NOT_INSPECTED_UNSUPPORTED, part)
            continue
        except LimitExceeded as exc:
            ctx.declare(channel, CoverageState.NOT_INSPECTED_LIMIT, part)
            ctx.diagnose(f"limit.{exc.kind}")
            continue
        except (zipfile.BadZipFile, zlib.error, OSError, EOFError, ValueError) as exc:
            ctx.declare(channel, CoverageState.NOT_INSPECTED_ERROR, part)
            ctx.diagnose("zip.entry_unreadable", exc=exc)
            continue
        if kind in ("story", "xml"):
            _inspect_xml(payload, kind, channel, part, ctx)
        elif kind == "embedding":
            _inspect_embedding(payload, info.filename, ctx)
        else:
            _inspect_other(payload, part, ctx)


def _inspect_other(payload: bytes, part: str, ctx: TargetContext) -> None:
    """A part that is neither XML nor a known binary: text if it decodes."""
    if b"\x00" in payload[:8192]:
        ctx.declare("docx.unknown_part", CoverageState.NOT_INSPECTED_UNSUPPORTED, part)
        return
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        ctx.declare("docx.unknown_part", CoverageState.NOT_INSPECTED_UNSUPPORTED, part)
        return
    with ctx.channel("docx.unknown_part", part) as ch:
        ch.emit(text, where=part)


def inspect_ole(data: bytes, ctx: TargetContext) -> None:
    """OLE compound files: legacy .doc, or an encrypted (password) OOXML file."""
    ctx.format = "ole"
    marker = "EncryptedPackage".encode("utf-16-le")
    state = (
        CoverageState.NOT_INSPECTED_ENCRYPTED
        if marker in data
        else CoverageState.NOT_INSPECTED_UNSUPPORTED
    )
    ctx.declare("file.content", state)
