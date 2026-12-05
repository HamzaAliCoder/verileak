"""Synthetic PDF fixtures, generated at test time (no binary files committed).

Every document contains only canary values from ``tests/canaries.py``.
"""

from __future__ import annotations

import base64
import io
import zlib
from collections.abc import Callable

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    StreamObject,
)
from reportlab.lib.colors import black
from reportlab.pdfgen import canvas


def make(draw: Callable[[canvas.Canvas], None], *, compress: bool = True, **meta: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pageCompression=1 if compress else 0, invariant=1)
    for key, value in meta.items():
        getattr(c, f"set{key}")(value)
    draw(c)
    c.showPage()
    c.save()
    return buf.getvalue()


def plain(text: str, **meta: str) -> bytes:
    return make(lambda c: c.drawString(72, 720, text), **meta)


def under_black_box(text: str) -> bytes:
    """Text drawn, then covered by a filled rectangle: the classic failed redaction."""

    def draw(c: canvas.Canvas) -> None:
        c.drawString(72, 720, text)
        c.setFillColor(black)
        c.rect(70, 715, 300, 18, fill=1, stroke=0)

    return make(draw)


def invisible(text: str) -> bytes:
    def draw(c: canvas.Canvas) -> None:
        t = c.beginText(72, 720)
        t.setTextRenderMode(3)  # neither fill nor stroke
        t.textLine(text)
        c.drawText(t)

    return make(draw)


def _stream(content: bytes, filters: list[str]) -> StreamObject:
    data = content
    for name in reversed(filters):
        if name == "/FlateDecode":
            data = zlib.compress(data)
        elif name == "/ASCII85Decode":
            data = base64.a85encode(data, adobe=True)[2:]  # keep the "~>" end marker
    stream = StreamObject()
    stream._data = data
    stream[NameObject("/Filter")] = ArrayObject(NameObject(f) for f in filters)
    return stream


def incremental_redaction(secret_line: str, safe_line: str) -> bytes:
    """REG-BUG-001 shape: revision 0 shows the value; an incremental update
    replaces the page content (ASCII85 + Flate) with a redacted version."""

    def page_content(line: str) -> bytes:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        return f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")

    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    filters = ["/ASCII85Decode", "/FlateDecode"]
    page[NameObject("/Contents")] = writer._add_object(_stream(page_content(secret_line), filters))
    first = io.BytesIO()
    writer.write(first)

    update = PdfWriter(io.BytesIO(first.getvalue()), incremental=True)
    upage = update.pages[0]
    upage[NameObject("/Contents")] = update._add_object(_stream(page_content(safe_line), filters))
    out = io.BytesIO()
    update.write(out)
    return out.getvalue()


def with_extras(
    *,
    annotation: str | None = None,
    field: tuple[str, str] | None = None,
    outline: str | None = None,
    attachment: tuple[str, bytes] | None = None,
    base: bytes | None = None,
) -> bytes:
    from pypdf.annotations import FreeText
    from pypdf.generic import TextStringObject

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(base or plain("cover page"))))
    if annotation is not None:
        writer.add_annotation(0, FreeText(text=annotation, rect=(50, 550, 200, 650)))
    if field is not None:
        name, value = field
        widget = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/Subtype"): NameObject("/Widget"),
                NameObject("/FT"): NameObject("/Tx"),
                NameObject("/T"): TextStringObject(name),
                NameObject("/V"): TextStringObject(value),
                NameObject("/Rect"): ArrayObject([]),
            }
        )
        ref = writer._add_object(widget)
        page = writer.pages[0]
        annots = page.get("/Annots")
        annots = annots.get_object() if annots is not None else ArrayObject()
        annots.append(ref)
        page[NameObject("/Annots")] = annots
        writer._root_object[NameObject("/AcroForm")] = DictionaryObject(
            {NameObject("/Fields"): ArrayObject([ref])}
        )
    if outline is not None:
        writer.add_outline_item(title=outline, page_number=0)
    if attachment is not None:
        writer.add_attachment(*attachment)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def with_image() -> bytes:
    from reportlab.lib.utils import ImageReader

    raw = io.BytesIO()
    # 2x2 grey PNG built by hand (no Pillow dependency needed for reading).
    import struct

    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x80\x80\x00\x80\x80"))
        + chunk(b"IEND", b"")
    )
    raw.write(png)
    raw.seek(0)
    return make(lambda c: c.drawImage(ImageReader(raw), 72, 600, 50, 50))


def encrypted(text: str, *, user_password: str) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(plain(text))))
    writer.encrypt(user_password=user_password, owner_password="owner-pass", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def linearized(text: str) -> bytes:
    import pikepdf

    src = pikepdf.open(io.BytesIO(plain(text)))
    out = io.BytesIO()
    src.save(out, linearize=True)
    return out.getvalue()


def big_flate(size: int) -> bytes:
    """One page whose content stream decompresses to ``size`` bytes."""
    body = b"BT /F1 12 Tf 72 720 Td (x) Tj ET\n" + b" " * size
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    page[NameObject("/Contents")] = writer._add_object(_stream(body, ["/FlateDecode"]))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
