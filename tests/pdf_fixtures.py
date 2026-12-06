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
    NumberObject,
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


def show_text(line: str) -> bytes:
    """A content stream that draws one line of Helvetica text."""
    escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")


def _writer_with_page(content: bytes, filters: list[str]) -> PdfWriter:
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    page[NameObject("/Contents")] = writer._add_object(_stream(content, filters))
    return writer


def _bytes(writer: PdfWriter) -> bytes:
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def raw_page(content: bytes, filters: tuple[str, ...] = ("/FlateDecode",)) -> bytes:
    """One page with a hand-written content stream (TJ arrays, hex strings, ...)."""
    return _bytes(_writer_with_page(content, list(filters)))


def incremental_redaction(
    secret_line: str,
    safe_line: str,
    filters: tuple[str, ...] = ("/ASCII85Decode", "/FlateDecode"),
) -> bytes:
    """REG-BUG-001 shape: revision 0 shows the value; an incremental update
    replaces the page content with a redacted version."""
    first = _bytes(_writer_with_page(show_text(secret_line), list(filters)))
    update = PdfWriter(io.BytesIO(first), incremental=True)
    update.pages[0][NameObject("/Contents")] = update._add_object(
        _stream(show_text(safe_line), list(filters))
    )
    return _bytes(update)


def with_xmp(creator: str) -> bytes:
    """Visible page text is harmless; the value is only in the XMP packet."""
    writer = _writer_with_page(show_text("Quarterly summary"), ["/FlateDecode"])
    packet = (
        '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:creator><rdf:Seq><rdf:li>{creator}</rdf:li></rdf:Seq></dc:creator>"
        '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    ).encode()
    meta = _stream(packet, ["/FlateDecode"])
    meta[NameObject("/Type")] = NameObject("/Metadata")
    meta[NameObject("/Subtype")] = NameObject("/XML")
    writer._root_object[NameObject("/Metadata")] = writer._add_object(meta)
    return _bytes(writer)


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
    """One page whose content stream decompresses to more than ``size`` bytes."""
    return raw_page(b"BT /F1 12 Tf 72 720 Td (x) Tj ET\n" + b" " * size)


def in_form_xobject(text: str, *, nested: bool = False) -> bytes:
    """Text drawn only inside a Form XObject (optionally a form within a form)."""

    def draw(c: canvas.Canvas) -> None:
        c.beginForm("inner")
        c.drawString(72, 720, text)
        c.endForm()
        if nested:
            c.beginForm("outer")
            c.doForm("inner")
            c.endForm()
            c.doForm("outer")
        else:
            c.doForm("inner")

    return make(draw)


def self_referencing_form() -> bytes:
    """A Form XObject whose resources name itself (a reference cycle)."""
    writer = _writer_with_page(b"q /Fm1 Do Q", ["/FlateDecode"])
    form = _stream(b"BT /F1 12 Tf 72 700 Td (cycle) Tj ET", ["/FlateDecode"])
    form[NameObject("/Type")] = NameObject("/XObject")
    form[NameObject("/Subtype")] = NameObject("/Form")
    form[NameObject("/BBox")] = ArrayObject(
        [NumberObject(0)] * 2 + [NumberObject(612), NumberObject(792)]
    )
    ref = writer._add_object(form)
    form_resources = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/Fm1"): ref})}
    )
    form[NameObject("/Resources")] = form_resources
    page = writer.pages[0]
    page[NameObject("/Resources")][NameObject("/XObject")] = DictionaryObject(
        {NameObject("/Fm1"): ref}
    )
    return _bytes(writer)


# --- objects that no revision references ------------------------------------


def orphan_string(number: int, text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"{number} 0 obj\n({escaped})\nendobj\n".encode("latin-1")


def orphan_stream(number: int, payload: bytes, filters: tuple[str, ...] = ()) -> bytes:
    data = payload
    for name in reversed(filters):
        if name == "/FlateDecode":
            data = zlib.compress(data)
        elif name == "/ASCII85Decode":
            data = base64.a85encode(data, adobe=True)[2:]
        elif name == "/ASCIIHexDecode":
            data = data.hex().encode() + b">"
    filt = (" /Filter [" + " ".join(filters) + "]") if filters else ""
    head = f"{number} 0 obj\n<< /Length {len(data)}{filt} >>\nstream\n".encode()
    return head + data + b"\nendstream\nendobj\n"


def orphan_object_stream(number: int, members: list[bytes]) -> bytes:
    """An object stream (/Type /ObjStm) whose members nobody references."""
    offsets, body = [], b""
    for member in members:
        offsets.append(len(body))
        body += member + b" "
    header = " ".join(f"{900 + i} {o}" for i, o in enumerate(offsets)).encode() + b" "
    data = zlib.compress(header + body)
    head = (
        f"{number} 0 obj\n<< /Type /ObjStm /N {len(members)} /First {len(header)} "
        f"/Length {len(data)} /Filter /FlateDecode >>\nstream\n"
    ).encode()
    return head + data + b"\nendstream\nendobj\n"


def with_orphans(*objects: bytes, base: bytes | None = None) -> bytes:
    """Append objects after the final %%EOF: present in the file, unreferenced."""
    return (base or plain("Quarterly summary")) + b"\n" + b"".join(objects)


def with_object_streams(base: bytes) -> bytes:
    """Re-save with compressed object streams and a cross-reference stream."""
    import pikepdf

    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(base)) as pdf:
        pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()


def deep_forms(depth: int, text: str) -> bytes:
    """A chain of ``depth`` Form XObjects; only the innermost draws text."""
    writer = _writer_with_page(b"q /Fm0 Do Q", ["/FlateDecode"])
    inner_ref = None
    for level in reversed(range(depth)):
        body = show_text(text) if inner_ref is None else f"q /Fm{level + 1} Do Q".encode()
        form = _stream(body, ["/FlateDecode"])
        form[NameObject("/Type")] = NameObject("/XObject")
        form[NameObject("/Subtype")] = NameObject("/Form")
        form[NameObject("/BBox")] = ArrayObject(
            [NumberObject(0)] * 2 + [NumberObject(612), NumberObject(792)]
        )
        if inner_ref is not None:
            form[NameObject("/Resources")] = DictionaryObject(
                {
                    NameObject("/XObject"): DictionaryObject(
                        {NameObject(f"/Fm{level + 1}"): inner_ref}
                    )
                }
            )
        inner_ref = writer._add_object(form)
    page = writer.pages[0]
    page[NameObject("/Resources")][NameObject("/XObject")] = DictionaryObject(
        {NameObject("/Fm0"): inner_ref}
    )
    return _bytes(writer)
