"""PDF adapter (G3 technical spike).

What it does
------------
* **Revisions.** An incremental save appends a new section that ends with
  ``startxref <offset> %%EOF``; viewers show only the newest one, but the old
  bytes remain. Each validated boundary yields a revision that is parsed on
  its own, so content that was "removed" in a later revision is still found.
  A boundary is valid only if its ``startxref`` offset points inside the
  prefix at an ``xref`` table or an object (cross-reference stream). This
  rejects the first-page trailer of linearised files (offset 0) and ``%%EOF``
  bytes that happen to occur inside binary streams.
* **Two extraction paths for page text.** P1 is pypdf's text extraction (uses
  font ToUnicode maps). P2 is VeriLeak's own scan of string operands in the
  decoded content stream, which also sees text drawn under black boxes or with
  invisible rendering modes.
* **Other channels.** Document information dictionary, XMP metadata, form
  fields, annotations, outlines, attachment names and text attachments.
* **Fail closed.** Encrypted documents that do not open with the empty user
  password, unsupported stream filters, image content (no OCR) and binary
  attachments are recorded as not inspected. pypdf decompression limits are
  set from VeriLeak's budget for the duration of one target (pypdf keeps its
  configuration in a context variable, so this does not leak to other code);
  hitting them is a limit, not success. The external ``jbig2dec`` program is
  disabled so an untrusted PDF never causes a subprocess to run.
"""

from __future__ import annotations

import io
import logging
import re
import warnings
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import Any

from pypdf import PasswordType, PdfReader, apply_configuration
from pypdf.errors import FileNotDecryptedError, LimitReachedError
from pypdf.generic import DictionaryObject, IndirectObject

from verileak.adapters.pdf_objects import scan_unreferenced
from verileak.engine import EncryptedContent, TargetContext, UnsupportedContent
from verileak.errors import LimitExceeded
from verileak.model import CoverageState

_EOF = re.compile(rb"startxref\s+(\d+)\s*%%EOF[ \t]*(?:\r\n|\r|\n)?")
_OBJ = re.compile(rb"\d+\s+\d+\s+obj\b")
_TEXT_OPS = frozenset({b"Tj", b"TJ", b"'", b'"', b"Td", b"TD", b"T*", b"Tm", b"BT", b"ET"})
_DELIMS = b"()<>[]{}/%"
_WS = b" \t\r\n\f\x00"
_ESCAPES = {ord("n"): b"\n", ord("r"): b"\r", ord("t"): b"\t", ord("b"): b"\b", ord("f"): b"\f"}
ANNOT_KEYS = ("/Contents", "/T", "/Subj", "/RC", "/NM")


def pypdf_limits(max_stream_bytes: int) -> dict[str, Any]:
    """pypdf configuration overrides derived from VeriLeak's budget."""
    return {
        "maximum_declared_stream_length": max_stream_bytes,
        "array_based_stream_maximum_output_length": max_stream_bytes,
        "jbig2_maximum_output_length": max_stream_bytes,
        "lzw_maximum_output_length": max_stream_bytes,
        "run_length_maximum_output_length": max_stream_bytes,
        "zlib_maximum_output_length": max_stream_bytes,
        "brotli_maximum_output_length": max_stream_bytes,
        "image_maximum_buffer_size": max_stream_bytes,
        "xmp_maximum_input_length": min(max_stream_bytes, 5_000_000),
        "embedded_files_maximum_output_length": max_stream_bytes,
        "jbig2dec_binary": None,
        "disable_legacy_handling": True,
    }


def revision_ends(data: bytes) -> list[int]:
    """Byte offsets just past each validated revision boundary."""
    ends: list[int] = []
    for m in _EOF.finditer(data):
        offset = int(m.group(1))
        if not 0 < offset < m.start():
            continue
        probe = data[offset : offset + 64].lstrip()
        if probe.startswith(b"xref") or _OBJ.match(probe):
            ends.append(m.end())
    return ends


def _decode_pdf_string(raw: bytes) -> str:
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    return raw.decode("latin-1")


def _literal(data: bytes, i: int) -> tuple[bytes, int]:
    """Parse a literal string starting after '('; return (bytes, next index)."""
    out = bytearray()
    depth = 1
    n = len(data)
    while i < n:
        c = data[i]
        if c == 0x5C and i + 1 < n:  # backslash
            nxt = data[i + 1]
            if nxt in _ESCAPES:
                out += _ESCAPES[nxt]
                i += 2
            elif 0x30 <= nxt <= 0x37:  # octal, up to three digits
                j = i + 1
                while j < n and j < i + 4 and 0x30 <= data[j] <= 0x37:
                    j += 1
                out.append(int(data[i + 1 : j], 8) & 0xFF)
                i = j
            elif nxt in (0x0D, 0x0A):  # line continuation
                i += 2
                if nxt == 0x0D and i < n and data[i] == 0x0A:
                    i += 1
            else:
                out.append(nxt)
                i += 2
            continue
        if c == 0x28:
            depth += 1
        elif c == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
        out.append(c)
        i += 1
    return bytes(out), n


def content_strings(data: bytes) -> str:
    """Extract string operands of a content stream (extraction path P2).

    Strings inside one ``TJ`` array are joined directly (kerning splits words);
    text-showing and positioning operators insert a space.
    """
    parts: list[str] = []
    i = 0
    n = len(data)
    while i < n:
        c = data[i]
        if c == 0x28:  # (
            raw, i = _literal(data, i + 1)
            parts.append(_decode_pdf_string(raw))
        elif c == 0x3C:  # <
            if i + 1 < n and data[i + 1] == 0x3C:
                i += 2
                continue
            j = data.find(b">", i + 1)
            j = n if j < 0 else j
            hexdigits = bytes(b for b in data[i + 1 : j] if b not in _WS)
            if len(hexdigits) % 2:
                hexdigits += b"0"
            with suppress(ValueError):
                parts.append(_decode_pdf_string(bytes.fromhex(hexdigits.decode("ascii"))))
            i = j + 1
        elif c == 0x25:  # % comment
            while i < n and data[i] not in (0x0A, 0x0D):
                i += 1
        elif c in _WS or c in _DELIMS:
            i += 1
        else:
            j = i
            while j < n and data[j] not in _WS and data[j] not in _DELIMS:
                j += 1
            if data[i:j] in _TEXT_OPS:
                parts.append(" ")
            i = j
    return "".join(parts)


@contextmanager
def _pypdf_errors() -> Iterator[None]:
    """Translate pypdf signals into VeriLeak's fail-closed signals."""
    try:
        yield
    except LimitReachedError:
        raise LimitExceeded("pdf_stream_output") from None
    except FileNotDecryptedError:
        raise EncryptedContent from None
    except NotImplementedError:
        raise UnsupportedContent from None


def _resolve(obj: Any) -> Any:
    return obj.get_object() if isinstance(obj, IndirectObject) else obj


def _xobjects(page: Any, max_depth: int = 32) -> tuple[set[str], list[Any]]:
    """Subtypes of XObjects reachable from a page, and its Form XObjects.

    Walks Form XObject resources iteratively with a visited set (reference
    cycles are legal in malformed files) and a depth limit; ``"/Limit"`` is
    added to the subtypes when the depth limit stops the walk.
    """
    kinds: set[str] = set()
    forms: list[Any] = []
    seen: set[int] = set()
    stack: list[tuple[Any, int]] = [(page, 0)]
    while stack:
        holder, depth = stack.pop()
        resources = _resolve(holder.get("/Resources")) or {}
        xobjects = _resolve(resources.get("/XObject")) if isinstance(resources, dict) else None
        if not isinstance(xobjects, dict):
            continue
        for ref in xobjects.values():
            xobj = _resolve(ref)
            if id(xobj) in seen or not isinstance(xobj, dict):
                continue
            seen.add(id(xobj))
            subtype = str(xobj.get("/Subtype", ""))
            kinds.add(subtype)
            if subtype == "/Form":
                if depth + 1 > max_depth:
                    kinds.add("/Limit")
                    continue
                forms.append(xobj)
                stack.append((xobj, depth + 1))
    return kinds, forms


def _outline_titles(items: Any) -> Iterator[str]:
    for item in items:
        if isinstance(item, list):
            yield from _outline_titles(item)
        else:
            title = getattr(item, "title", None)
            if title:
                yield str(title)


def _inspect_revision(reader: PdfReader, ctx: TargetContext, rev: int, latest: bool) -> None:
    tag = f"rev{rev}"
    revs = (rev,)
    root = _resolve(reader.trailer.get("/Root")) or DictionaryObject()

    with ctx.channel("pdf.rev.info", tag, revisions=revs, in_latest=latest) as ch, _pypdf_errors():
        for key, value in (reader.metadata or {}).items():
            ch.emit(str(value), where=f"{tag}/{key}")

    if "/Metadata" in root:
        with (
            ctx.channel("pdf.rev.xmp", tag, revisions=revs, in_latest=latest) as ch,
            _pypdf_errors(),
        ):
            raw = _resolve(root["/Metadata"]).get_data()
            ctx.budget.charge_decompressed(len(raw))
            ch.emit(raw.decode("utf-8", errors="replace"), where=f"{tag}/xmp")

    if "/AcroForm" in root:
        with (
            ctx.channel("pdf.rev.form_field", tag, revisions=revs, in_latest=latest) as ch,
            _pypdf_errors(),
        ):
            for name, field in (reader.get_fields() or {}).items():
                ch.emit(str(name), where=f"{tag}/field")
                for key in ("/V", "/TU", "/DV"):
                    if key in field and field[key] is not None:
                        ch.emit(str(field[key]), where=f"{tag}/field{key}")

    if "/Outlines" in root:
        with (
            ctx.channel("pdf.rev.outline", tag, revisions=revs, in_latest=latest) as ch,
            _pypdf_errors(),
        ):
            for title in _outline_titles(reader.outline):
                ch.emit(title, where=f"{tag}/outline")

    names = _resolve(root.get("/Names")) or {}
    if isinstance(names, dict) and "/EmbeddedFiles" in names:
        with (
            ctx.channel("pdf.rev.attachment", tag, revisions=revs, in_latest=latest) as ch,
            _pypdf_errors(),
        ):
            for index, (fname, contents) in enumerate(reader.attachments.items(), 1):
                ch.emit(fname, where=f"{tag}/attachment{index}/name")
                for blob in contents:
                    ctx.budget.charge_decompressed(len(blob))
                    try:
                        text = blob.decode("utf-8")
                    except UnicodeDecodeError:
                        ctx.declare(
                            "pdf.rev.attachment.content",
                            CoverageState.NOT_INSPECTED_UNSUPPORTED,
                            f"{tag}/attachment{index}",
                        )
                        continue
                    ch.emit(text, where=f"{tag}/attachment{index}/content")
    if isinstance(names, dict) and "/JavaScript" in names:
        ctx.declare("pdf.rev.javascript", CoverageState.NOT_INSPECTED_UNSUPPORTED, tag)

    pages: list[Any] = []
    with ctx.channel("pdf.rev.pages", tag, revisions=revs, in_latest=latest), _pypdf_errors():
        pages = list(reader.pages)
    for number, page in enumerate(pages, 1):
        where = f"{tag}/page{number}"
        ctx.budget.check_time()
        # The content stream is decoded first, by VeriLeak, so a limit or filter
        # failure is raised here. pypdf's extract_text() returns "" on such
        # failures instead of raising, which would otherwise look like success.
        group = ctx.channels(
            "pdf.rev.page.text",
            "pdf.rev.page.content_strings",
            instance=where,
            revisions=revs,
            in_latest=latest,
        )
        kinds: set[str] = set()
        with group as (p1, p2), _pypdf_errors():
            stream = page.get_contents()
            if stream is not None:
                raw = stream.get_data()
                ctx.budget.charge_decompressed(len(raw))
                p2.emit(content_strings(raw), path="P2")
            # P2 also reads every Form XObject drawn from this page, nested
            # ones included; a decode failure fails the whole group closed.
            kinds, forms = _xobjects(page)
            for index, form in enumerate(forms, 1):
                raw = form.get_data()
                ctx.budget.charge_decompressed(len(raw))
                p2.emit(content_strings(raw), where=f"{where}/form{index}", path="P2")
            p1.emit(page.extract_text() or "", path="P1")
        annots = _resolve(page.get("/Annots"))
        if annots:
            with (
                ctx.channel("pdf.rev.annotation", where, revisions=revs, in_latest=latest) as ch,
                _pypdf_errors(),
            ):
                for j, ref in enumerate(annots, 1):
                    annot = _resolve(ref)
                    for key in ANNOT_KEYS:
                        if key in annot:
                            ch.emit(str(annot[key]), where=f"{where}/annot{j}{key}")
                    action = _resolve(annot.get("/A")) or {}
                    if isinstance(action, dict) and "/URI" in action:
                        ch.emit(str(action["/URI"]), where=f"{where}/annot{j}/URI")
        if "/Image" in kinds:
            ctx.declare("pdf.rev.page.image", CoverageState.NOT_INSPECTED_UNSUPPORTED, where)
        if "/Limit" in kinds:
            ctx.declare("pdf.rev.page.xobject_tree", CoverageState.NOT_INSPECTED_LIMIT, where)


class _Counter(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    def emit(self, record: logging.LogRecord) -> None:
        self.count += 1


@contextmanager
def _quiet_pypdf() -> Iterator[_Counter]:
    """Count pypdf log records and warnings instead of printing them.

    pypdf messages can quote document bytes, so they are never forwarded to
    the user's terminal or logs; only their number is reported.
    """
    logger = logging.getLogger("pypdf")
    counter = _Counter()
    saved = (logger.handlers[:], logger.propagate, logger.level)
    logger.handlers[:] = [counter]
    logger.propagate = False
    logger.setLevel(logging.WARNING)
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            yield counter
        counter.count += len(caught)
    finally:
        logger.handlers[:], logger.propagate = saved[0], saved[1]
        logger.setLevel(saved[2])


def inspect_pdf(data: bytes, ctx: TargetContext) -> None:
    ctx.format = "pdf"
    limit = ctx.budget.limits.max_decompressed_bytes_per_stream
    with _quiet_pypdf() as counter, apply_configuration(**pypdf_limits(limit)):
        try:
            _inspect_pdf(data, ctx)
        finally:
            if counter.count:
                ctx.observe("pdf.parser_warnings", detail=str(counter.count))


def _inspect_pdf(data: bytes, ctx: TargetContext) -> None:
    limits = ctx.budget.limits
    if b"/Linearized" in data[:1024]:
        ctx.observe("pdf.linearized")
    ends = revision_ends(data)
    prefixes = [data[:end] for end in ends[:-1]] + [data]
    first = 0
    if len(prefixes) > limits.max_pdf_revisions:
        ctx.declare("pdf.revisions", CoverageState.NOT_INSPECTED_LIMIT)
        ctx.diagnose("limit.pdf_revisions")
        first = len(prefixes) - limits.max_pdf_revisions  # keep the newest, keep numbering
    if len(prefixes) > 1:
        ctx.observe("pdf.superseded_revision", detail=f"{len(prefixes) - 1}")
    last = len(prefixes) - 1
    readers: list[PdfReader | None] = []
    encrypted = False
    for rev in range(first, len(prefixes)):
        reader: PdfReader | None = None
        with ctx.channel("pdf.rev.structure", f"rev{rev}", revisions=(rev,)), _pypdf_errors():
            opened = PdfReader(io.BytesIO(prefixes[rev]), strict=False)
            if opened.is_encrypted:
                encrypted = True
                if opened.decrypt("") == PasswordType.NOT_DECRYPTED:
                    raise EncryptedContent
                ctx.observe("pdf.encrypted_empty_user_password", instance=f"rev{rev}")
            reader = opened  # only a fully opened reader is inspected
        readers.append(reader)
        if reader is not None:
            _inspect_revision(reader, ctx, rev, rev == last)
    scan_unreferenced(data, readers, ctx, encrypted=encrypted)
