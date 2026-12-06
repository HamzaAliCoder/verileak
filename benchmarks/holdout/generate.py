"""Generate the internal holdout corpus (see SPEC.md).

This module must not import ``tests/``, the development canaries or
``verileak``. It writes every file and a ``manifest.json`` to ``--out``.

    uv run python benchmarks/holdout/generate.py --seed 20261206 --out benchmarks/holdout/.corpus
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import random
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

GENERATOR_VERSION = 1

# --- values ------------------------------------------------------------------
# A pool of its own: syllables that do not occur in the development canaries.
FIRST_A = ["Ka", "Lo", "Mi", "Ne", "Ru", "Sa", "Vi", "Do", "Fe", "Gu", "Ho", "Ju"]
FIRST_B = ["ren", "lin", "dor", "mak", "sel", "bri", "tov", "mur", "gan", "pex"]
LAST_A = ["Bel", "Cor", "Dar", "Fen", "Gol", "Hal", "Kir", "Mor", "Nol", "Pel"]
LAST_B = ["wick", "stam", "brook", "vane", "holt", "marsh", "dene", "ridge", "ford", "lund"]


def make_name(rng: random.Random, used: set[str]) -> str:
    while True:
        name = (
            rng.choice(FIRST_A)
            + rng.choice(FIRST_B)
            + " "
            + rng.choice(LAST_A)
            + rng.choice(LAST_B)
        )
        if name not in used:
            used.add(name)
            return name


def lookalike(name: str) -> str:
    """Change one letter of the surname (still a plausible name)."""
    first, last = name.split(" ")
    swap = "e" if last[1] != "e" else "a"
    return f"{first} {last[0]}{swap}{last[2:]}"


# --- variants: how the value is written into the file -------------------------

FULLWIDTH = {
    c: chr(ord(c) + 0xFEE0) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
}

VARIANTS: dict[str, Callable[[str], str]] = {
    "exact": lambda v: v,
    "upper": lambda v: v.upper(),
    "nbsp": lambda v: v.replace(" ", "\u00a0"),
    "zwsp": lambda v: v[:2] + "\u200b" + v[2:],
    "fullwidth": lambda v: "".join(FULLWIDTH.get(c, c) for c in v),
    "lower": lambda v: v.lower(),
    "spaced": lambda v: v.replace(" ", "  "),
}
# what the standard PDF fonts (WinAnsi) can encode
LATIN1_VARIANTS = ("exact", "upper", "lower", "nbsp", "spaced")
ALL_VARIANTS = tuple(VARIANTS)


# --- PDF: four independent producers -------------------------------------------


def _rl_canvas(draw: Callable[[object], None]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    c.setFont("Helvetica", 11)
    draw(c)
    c.showPage()
    c.save()
    return buf.getvalue()


def rl_text(s: str) -> bytes:
    return _rl_canvas(lambda c: c.drawString(72, 760, f"Prepared for {s}."))  # type: ignore[attr-defined]


def rl_black_box(s: str) -> bytes:
    def draw(c: object) -> None:
        c.drawString(72, 760, f"Client: {s}")  # type: ignore[attr-defined]
        c.setFillColorRGB(0, 0, 0)  # type: ignore[attr-defined]
        c.rect(110, 755, 200, 16, fill=1, stroke=0)  # type: ignore[attr-defined]

    return _rl_canvas(draw)


def rl_invisible(s: str) -> bytes:
    def draw(c: object) -> None:
        t = c.beginText(72, 760)  # type: ignore[attr-defined]
        t.setTextRenderMode(3)
        t.textLine(s)
        c.drawText(t)  # type: ignore[attr-defined]
        c.drawString(72, 700, "Summary of the quarter.")  # type: ignore[attr-defined]

    return _rl_canvas(draw)


def rl_white(s: str) -> bytes:
    def draw(c: object) -> None:
        c.setFillColorRGB(1, 1, 1)  # type: ignore[attr-defined]
        c.drawString(72, 760, s)  # type: ignore[attr-defined]
        c.setFillColorRGB(0, 0, 0)  # type: ignore[attr-defined]
        c.drawString(72, 700, "Summary of the quarter.")  # type: ignore[attr-defined]

    return _rl_canvas(draw)


def rl_tiny(s: str) -> bytes:
    def draw(c: object) -> None:
        c.setFont("Helvetica", 0.5)  # type: ignore[attr-defined]
        c.drawString(72, 20, s)  # type: ignore[attr-defined]
        c.setFont("Helvetica", 11)  # type: ignore[attr-defined]
        c.drawString(72, 760, "Summary of the quarter.")  # type: ignore[attr-defined]

    return _rl_canvas(draw)


def rl_outline(s: str) -> bytes:
    def draw(c: object) -> None:
        c.drawString(72, 760, "Chapter one")  # type: ignore[attr-defined]
        c.bookmarkPage("ch1")  # type: ignore[attr-defined]
        c.addOutlineEntry(f"Notes on {s}", "ch1", level=0)  # type: ignore[attr-defined]

    return _rl_canvas(draw)


def rl_form_field(s: str) -> bytes:
    def draw(c: object) -> None:
        c.drawString(72, 760, "Applicant:")  # type: ignore[attr-defined]
        c.acroForm.textfield(name="applicant", value=s, x=150, y=750, width=250, height=20)  # type: ignore[attr-defined]

    return _rl_canvas(draw)


def rl_two_lines(s: str) -> bytes:
    first, last = s.split(" ", 1) if " " in s else (s[:3], s[3:])

    def draw(c: object) -> None:
        c.drawString(72, 760, f"Client {first}")  # type: ignore[attr-defined]
        c.drawString(72, 746, f"{last} signed.")  # type: ignore[attr-defined]

    return _rl_canvas(draw)


def _pypdf_base(text: str) -> object:
    from pypdf import PdfReader, PdfWriter

    return PdfWriter(clone_from=PdfReader(io.BytesIO(rl_text(text))))


def _pypdf_bytes(writer: object) -> bytes:
    buf = io.BytesIO()
    writer.write(buf)  # type: ignore[attr-defined]
    return buf.getvalue()


def pypdf_author(s: str) -> bytes:
    w = _pypdf_base("Quarterly summary")
    w.add_metadata({"/Author": s, "/Title": "Quarterly summary"})  # type: ignore[attr-defined]
    return _pypdf_bytes(w)


def pypdf_annotation(s: str) -> bytes:
    from pypdf.annotations import FreeText

    w = _pypdf_base("Quarterly summary")
    w.add_annotation(
        page_number=0, annotation=FreeText(text=f"Check {s}", rect=(50, 550, 200, 650))
    )  # type: ignore[attr-defined]
    return _pypdf_bytes(w)


def pypdf_attachment(s: str) -> bytes:
    w = _pypdf_base("Quarterly summary")
    w.add_attachment("notes.txt", f"Contact: {s}\n".encode())  # type: ignore[attr-defined]
    return _pypdf_bytes(w)


def pypdf_incremental(s: str) -> bytes:
    """Revision 0 shows the value; revision 1 replaces the page content."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    first = rl_text(s)
    w = PdfWriter(io.BytesIO(first), incremental=True)
    page = w.pages[0]
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 11 Tf 72 760 Td (Prepared for [REDACTED].) Tj ET")
    page[NameObject("/Contents")] = w._add_object(stream)
    return _pypdf_bytes(w)


def pike_objstm(s: str) -> bytes:
    import pikepdf

    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(pypdf_author(s))) as pdf:
        pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()


def pike_linearized(s: str) -> bytes:
    import pikepdf

    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(rl_text(s))) as pdf:
        pdf.save(out, linearize=True)
    return out.getvalue()


# A hand-written PDF producer (independent of the libraries above).


def raw_pdf(
    content: bytes,
    *,
    extra_objects: list[bytes] = (),
    trailer_extra: bytes = b"",
    tail: bytes = b"",
) -> bytes:  # type: ignore[assignment]
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> /XObject << /Fx 6 0 R >> >> >>",
        _flate_stream(content),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] /Length 0 >>\nstream\n\nendstream",
        *extra_objects,
    ]
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        trailer_extra,
        xref,
    )
    return bytes(out) + tail


def _flate_stream(data: bytes, extra: bytes = b"") -> bytes:
    packed = zlib.compress(data)
    return (
        b"<< /Length %d /Filter /FlateDecode%s >>\nstream\n" % (len(packed), extra)
        + packed
        + b"\nendstream"
    )


def _lit(s: str) -> bytes:
    raw = s.encode("cp1252")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def raw_text(s: str) -> bytes:
    return raw_pdf(b"BT /F1 11 Tf 72 760 Td " + _lit(f"Dear {s},") + b" Tj ET")


def raw_hex(s: str) -> bytes:
    return raw_pdf(b"BT /F1 11 Tf 72 760 Td <" + s.encode("cp1252").hex().encode() + b"> Tj ET")


def raw_tj_kerned(s: str) -> bytes:
    pieces = [s[i : i + 3] for i in range(0, len(s), 3)]
    array = b" -12 ".join(_lit(p) for p in pieces)
    return raw_pdf(b"BT /F1 11 Tf 72 760 Td [" + array + b"] TJ ET")


def raw_orphan(s: str) -> bytes:
    orphan = (
        b"40 0 obj\n" + _flate_stream(b"BT (" + s.encode("cp1252") + b") Tj ET") + b"\nendobj\n"
    )
    return raw_pdf(b"BT /F1 11 Tf 72 760 Td (Quarterly summary) Tj ET", tail=orphan)


def raw_form(s: str) -> bytes:
    """Text drawn only inside a Form XObject (object 6)."""
    packed = zlib.compress(b"BT /F1 11 Tf 72 700 Td " + _lit(s) + b" Tj ET")
    form = (
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Length %d /Filter /FlateDecode >>\nstream\n"
        % len(packed)
        + packed
        + b"\nendstream"
    )
    return _replace_object(raw_pdf(b"BT /F1 11 Tf 72 760 Td (Summary) Tj ET q /Fx Do Q"), 6, form)


def _replace_object(base: bytes, number: int, body: bytes) -> bytes:
    marker = b"%d 0 obj\n" % number
    start = base.index(marker) + len(marker)
    end = base.index(b"\nendobj\n", start)
    return _fix_xref(base[:start] + body + base[end:])


def _fix_xref(pdf: bytes) -> bytes:
    """Recompute the xref table of a single-revision raw PDF."""
    import re

    body_end = pdf.index(b"xref\n")
    body = pdf[:body_end]
    offsets = {int(m.group(1)): m.start() for m in re.finditer(rb"(?m)^(\d+) 0 obj\n", body)}
    size = max(offsets) + 1
    out = bytearray(body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for n in range(1, size):
        out += b"%010d 00000 n \n" % offsets[n]
    trailer = pdf[pdf.index(b"trailer\n") : pdf.index(b"startxref")]
    out += trailer + b"startxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


def raw_a85(s: str) -> bytes:
    data = zlib.compress(b"BT /F1 11 Tf 72 760 Td " + _lit(s) + b" Tj ET")
    encoded = base64.a85encode(data, adobe=True)[2:]
    stream = (
        b"<< /Length %d /Filter [/ASCII85Decode /FlateDecode] >>\nstream\n" % len(encoded)
        + encoded
        + b"\nendstream"
    )
    return _replace_object(raw_pdf(b""), 4, stream)


def raw_xmp(s: str) -> bytes:
    xmp = (
        '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator><rdf:Seq><rdf:li>'
        f"{escape(s)}</rdf:li></rdf:Seq></dc:creator></rdf:Description></rdf:RDF></x:xmpmeta>"
        '<?xpacket end="w"?>'
    ).encode()
    meta = (
        b"<< /Type /Metadata /Subtype /XML /Length %d >>\nstream\n" % len(xmp)
        + xmp
        + b"\nendstream"
    )
    base = raw_pdf(b"BT /F1 11 Tf 72 760 Td (Summary) Tj ET", extra_objects=[meta])
    return _fix_xref(
        base.replace(
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Catalog /Pages 2 0 R /Metadata 7 0 R >>",
            1,
        )
    )


def raw_lzw_orphan(s: str) -> bytes:
    """Value only in an unreferenced stream with a filter VeriLeak does not decode."""
    payload = s.encode("cp1252")
    orphan = (
        b"41 0 obj\n<< /Length %d /Filter /LZWDecode >>\nstream\n" % len(payload)
        + payload
        + b"\nendstream\nendobj\n"
    )
    return raw_pdf(b"BT /F1 11 Tf 72 760 Td (Quarterly summary) Tj ET", tail=orphan)


def raw_javascript(s: str) -> bytes:
    js = b"<< /S /JavaScript /JS " + _lit(f"app.alert('{s}')") + b" >>"
    names = b"<< /JavaScript << /Names [(a) 8 0 R] >> >>"
    base = raw_pdf(b"BT /F1 11 Tf 72 760 Td (Summary) Tj ET", extra_objects=[names, js])
    return _fix_xref(
        base.replace(
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Catalog /Pages 2 0 R /Names 7 0 R >>",
            1,
        )
    )


def pypdf_binary_attachment(s: str) -> bytes:
    import gzip

    w = _pypdf_base("Quarterly summary")
    w.add_attachment("data.gz", gzip.compress(f"Contact: {s}\n".encode()))  # type: ignore[attr-defined]
    return _pypdf_bytes(w)


def pypdf_encrypted(s: str) -> bytes:
    from pypdf import PdfReader, PdfWriter

    w = PdfWriter(clone_from=PdfReader(io.BytesIO(rl_text(s))))
    w.encrypt(user_password="holdout-pw", owner_password="holdout-owner", algorithm="RC4-128")
    return _pypdf_bytes(w)


# --- DOCX: hand-written OOXML ---------------------------------------------------

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
CT = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/></Types>'
RELS = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'


def _r(text: str, hidden: bool = False) -> str:
    props = "<w:rPr><w:vanish/></w:rPr>" if hidden else ""
    return f'<w:r>{props}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _p(*runs: str) -> str:
    return "<w:p>" + "".join(runs) + "</w:p>"


def _doc(*paras: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{"".join(paras)}</w:body></w:document>'


def _part(root: str, inner: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><w:{root} {W}>{inner}</w:{root}>'


def _zip(parts: dict[str, str | bytes], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def _docx(body: str, **extra: str | bytes) -> bytes:
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": CT,
        "_rels/.rels": RELS,
        "word/document.xml": body,
    }
    parts.update(extra)
    return _zip(parts)


def _clean_body() -> str:
    return _doc(_p(_r("Quarterly summary for the board.")))


def dx_body(s: str) -> bytes:
    return _docx(_doc(_p(_r(f"Dear {s}, thank you."))))


def dx_split_runs(s: str) -> bytes:
    cut = max(1, len(s) // 2)
    return _docx(_doc(_p(_r("Client "), _r(s[:cut]), _r(s[cut:]), _r(" signed."))))


def dx_deleted(s: str) -> bytes:
    return _docx(
        _doc(
            _p(
                _r("Client "),
                f'<w:del w:id="1" w:author="Editor"><w:r><w:delText xml:space="preserve">{escape(s)}</w:delText></w:r></w:del>',
                f'<w:ins w:id="2" w:author="Editor">{_r("[name removed]")}</w:ins>',
            )
        )
    )


def dx_header(s: str) -> bytes:
    return _docx(_clean_body(), **{"word/header1.xml": _part("hdr", _p(_r(f"Prepared for {s}")))})


def dx_footer(s: str) -> bytes:
    return _docx(_clean_body(), **{"word/footer2.xml": _part("ftr", _p(_r(f"Copy of {s}")))})


def dx_footnote(s: str) -> bytes:
    return _docx(
        _clean_body(),
        **{
            "word/footnotes.xml": _part(
                "footnotes", f'<w:footnote w:id="1">{_p(_r(f"Source: {s}"))}</w:footnote>'
            )
        },
    )


def dx_endnote(s: str) -> bytes:
    return _docx(
        _clean_body(),
        **{
            "word/endnotes.xml": _part(
                "endnotes", f'<w:endnote w:id="1">{_p(_r(f"Interview with {s}"))}</w:endnote>'
            )
        },
    )


def dx_comment(s: str) -> bytes:
    c = f'<w:comment w:id="0" w:author="Editor">{_p(_r(f"Confirm with {s}"))}</w:comment>'
    return _docx(_clean_body(), **{"word/comments.xml": _part("comments", c)})


def dx_comment_author(s: str) -> bytes:
    c = f'<w:comment w:id="0" w:author={quoteattr(s)}>{_p(_r("Looks fine"))}</w:comment>'
    return _docx(_clean_body(), **{"word/comments.xml": _part("comments", c)})


def dx_core(s: str) -> bytes:
    core = f'<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>{escape(s)}</dc:creator><cp:lastModifiedBy>Editor</cp:lastModifiedBy></cp:coreProperties>'
    return _docx(_clean_body(), **{"docProps/core.xml": core})


def dx_app(s: str) -> bytes:
    app = f'<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Company>{escape(s)} Holdings</Company></Properties>'
    return _docx(_clean_body(), **{"docProps/app.xml": app})


def dx_custom(s: str) -> bytes:
    custom = f'<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" name="Reviewer"><vt:lpwstr>{escape(s)}</vt:lpwstr></property></Properties>'
    return _docx(_clean_body(), **{"docProps/custom.xml": custom})


def dx_hyperlink(s: str) -> bytes:
    target = (
        "mailto:" + s.replace(" ", ".").replace("\u00a0", ".").lower() + "@example.org?subject=" + s
    )
    rels = f'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId7" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target={quoteattr(target)} TargetMode="External"/></Relationships>'
    body = _doc(_p(f'<w:hyperlink r:id="rId7">{_r("write to us")}</w:hyperlink>'))
    return _docx(body, **{"word/_rels/document.xml.rels": rels})


def dx_alt_text(s: str) -> bytes:
    drawing = f'<w:r><w:drawing><wp:inline><wp:docPr id="1" name="Picture 1" descr={quoteattr("Portrait of " + s)}/></wp:inline></w:drawing></w:r>'
    return _docx(_doc(_p(drawing)))


def dx_field(s: str) -> bytes:
    body = _p(
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>',
        f'<w:r><w:instrText xml:space="preserve"> MERGEFIELD "{escape(s)}" </w:instrText></w:r>',
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>',
    )
    return _docx(_doc(body))


def dx_hidden(s: str) -> bytes:
    return _docx(_doc(_p(_r("Summary. "), _r(s, hidden=True))))


def dx_custom_xml(s: str) -> bytes:
    return _docx(
        _clean_body(),
        **{
            "customXml/item3.xml": f"<?xml version='1.0'?><record><owner>{escape(s)}</owner></record>"
        },
    )


def dx_text_box(s: str) -> bytes:
    box = f"<w:r><w:pict><w:txbxContent>{_p(_r(s))}</w:txbxContent></w:pict></w:r>"
    return _docx(_doc(_p(_r("See box: "), box)))


def dx_people(s: str) -> bytes:
    people = f'<?xml version="1.0"?><w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"><w15:person w15:author={quoteattr(s)}/></w15:people>'
    return _docx(_clean_body(), **{"word/people.xml": people})


def dx_embedded(s: str) -> bytes:
    return _docx(_clean_body(), **{"word/embeddings/oleObject2.docx": dx_body(s)})


def dx_media_bytes(s: str) -> bytes:
    """Value only inside an image part (e.g. EXIF): not readable by VeriLeak."""
    png = (
        b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x10tEXtAuthor\x00" + s.encode("utf-8") + b"\x00" * 16
    )
    return _docx(_clean_body(), **{"word/media/image5.png": png})


def dx_dtd(s: str) -> bytes:
    body = f'<?xml version="1.0"?><!DOCTYPE w:document [<!ENTITY n "{escape(s)}">]><w:document {W}><w:body><w:p><w:r><w:t>&n;</w:t></w:r></w:p></w:body></w:document>'
    return _docx(body)


def dx_embedded_xlsx(s: str) -> bytes:
    xlsx = _zip(
        {
            "xl/sharedStrings.xml": f"<sst><si><t>{escape(s)}</t></si></sst>",
            "[Content_Types].xml": CT,
        }
    )
    return _docx(_clean_body(), **{"word/embeddings/Microsoft_Excel_Worksheet1.xlsx": xlsx})


def ole_encrypted(s: str) -> bytes:
    return (
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        + b"\x00" * 200
        + "EncryptedPackage".encode("utf-16-le")
        + bytes(64)
    )


# --- text formats -------------------------------------------------------------


def t_txt(s: str) -> bytes:
    return f"Meeting notes\nAttendees: {s}, the board.\n".encode()


def t_md(s: str) -> bytes:
    return f"# Notes\n\n- reviewer: **{s}**\n".encode()


def t_md_comment(s: str) -> bytes:
    return f"# Notes\n\n<!-- draft for {s} -->\nPublic text.\n".encode()


def t_json_string(s: str) -> bytes:
    return json.dumps({"case": {"owner": s, "status": "open"}}, ensure_ascii=False).encode()


def t_json_escaped(s: str) -> bytes:
    return json.dumps({"case": {"owner": s}}, ensure_ascii=True).encode()


def t_json_key(s: str) -> bytes:
    return json.dumps({"assignments": {s: "open"}}, ensure_ascii=False).encode()


def t_jsonl(s: str) -> bytes:
    rows = [{"id": 1, "who": "someone"}, {"id": 2, "who": s}]
    return ("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n").encode()


def t_csv_cell(s: str) -> bytes:
    return f"id,name,city\n1,{s},Lahore\n".encode()


def t_csv_split(s: str) -> bytes:
    first, last = s.split(" ", 1) if " " in s else (s, "")
    return f"id,first,last\n7,{first},{last}\n".encode()


def t_csv_header(s: str) -> bytes:
    return f"id,{s}\n1,yes\n".encode()


def t_utf16(s: str) -> bytes:
    return ("\ufeff" + f"Notes for {s}\n").encode("utf-16-le")


# --- case table ------------------------------------------------------------------


@dataclass(frozen=True)
class Spec:
    family: str
    ext: str
    build: Callable[[str], bytes]
    channel: str
    generator: str
    variants: tuple[str, ...]
    negative_ok: bool = True  # whether a negative twin makes sense


PDF_SPECS = [
    Spec("pdf.text", "pdf", rl_text, "pdf.rev.page", "reportlab", LATIN1_VARIANTS),
    Spec("pdf.black_box", "pdf", rl_black_box, "pdf.rev.page", "reportlab", LATIN1_VARIANTS),
    Spec("pdf.invisible", "pdf", rl_invisible, "pdf.rev.page", "reportlab", LATIN1_VARIANTS),
    Spec("pdf.white", "pdf", rl_white, "pdf.rev.page", "reportlab", LATIN1_VARIANTS),
    Spec("pdf.tiny", "pdf", rl_tiny, "pdf.rev.page", "reportlab", LATIN1_VARIANTS),
    Spec("pdf.outline", "pdf", rl_outline, "pdf.rev.outline", "reportlab", LATIN1_VARIANTS),
    Spec(
        "pdf.form_field", "pdf", rl_form_field, "pdf.rev.form_field", "reportlab", LATIN1_VARIANTS
    ),
    Spec("pdf.two_lines", "pdf", rl_two_lines, "pdf.rev.page.text", "reportlab", ("exact",)),
    Spec("pdf.author", "pdf", pypdf_author, "pdf.rev.info", "pypdf", LATIN1_VARIANTS),
    Spec("pdf.annotation", "pdf", pypdf_annotation, "pdf.rev.annotation", "pypdf", LATIN1_VARIANTS),
    Spec("pdf.attachment", "pdf", pypdf_attachment, "pdf.rev.attachment", "pypdf", LATIN1_VARIANTS),
    Spec(
        "pdf.incremental",
        "pdf",
        pypdf_incremental,
        "pdf.rev.page",
        "pypdf",
        LATIN1_VARIANTS,
        negative_ok=False,
    ),
    Spec("pdf.objstm", "pdf", pike_objstm, "pdf.rev.info", "pikepdf", LATIN1_VARIANTS),
    Spec("pdf.linearized", "pdf", pike_linearized, "pdf.rev.page", "pikepdf", LATIN1_VARIANTS),
    Spec("pdf.raw_text", "pdf", raw_text, "pdf.rev.page", "raw", LATIN1_VARIANTS),
    Spec("pdf.raw_hex", "pdf", raw_hex, "pdf.rev.page", "raw", LATIN1_VARIANTS),
    Spec("pdf.raw_tj", "pdf", raw_tj_kerned, "pdf.rev.page", "raw", LATIN1_VARIANTS),
    Spec("pdf.raw_orphan", "pdf", raw_orphan, "pdf.unreferenced_objects", "raw", LATIN1_VARIANTS),
    Spec("pdf.raw_form", "pdf", raw_form, "pdf.rev.page", "raw", LATIN1_VARIANTS),
    Spec("pdf.raw_a85", "pdf", raw_a85, "pdf.rev.page", "raw", LATIN1_VARIANTS),
    Spec("pdf.raw_xmp", "pdf", raw_xmp, "pdf.rev.xmp", "raw", ALL_VARIANTS),
]
DOCX_SPECS = [
    Spec("docx.body", "docx", dx_body, "docx.body", "ooxml", ALL_VARIANTS),
    Spec(
        "docx.split_runs", "docx", dx_split_runs, "docx.body", "ooxml", ("exact", "upper", "nbsp")
    ),
    Spec("docx.deleted", "docx", dx_deleted, "docx.body", "ooxml", ALL_VARIANTS),
    Spec("docx.header", "docx", dx_header, "docx.header_footer", "ooxml", ALL_VARIANTS),
    Spec("docx.footer", "docx", dx_footer, "docx.header_footer", "ooxml", ("exact", "zwsp")),
    Spec("docx.footnote", "docx", dx_footnote, "docx.notes", "ooxml", ("exact", "fullwidth")),
    Spec("docx.endnote", "docx", dx_endnote, "docx.notes", "ooxml", ("exact", "nbsp")),
    Spec("docx.comment", "docx", dx_comment, "docx.comments", "ooxml", ALL_VARIANTS),
    Spec(
        "docx.comment_author",
        "docx",
        dx_comment_author,
        "docx.tracked_change_author",
        "ooxml",
        ("exact", "upper"),
    ),
    Spec("docx.core", "docx", dx_core, "docx.core_props", "ooxml", ALL_VARIANTS),
    Spec("docx.app", "docx", dx_app, "docx.app_props", "ooxml", ("exact",)),
    Spec("docx.custom", "docx", dx_custom, "docx.custom_props", "ooxml", ("exact", "nbsp", "zwsp")),
    Spec("docx.hyperlink", "docx", dx_hyperlink, "docx.relationship_target", "ooxml", ("exact",)),
    Spec(
        "docx.alt_text",
        "docx",
        dx_alt_text,
        "docx.alt_text",
        "ooxml",
        ("exact", "upper", "fullwidth"),
    ),
    Spec("docx.field", "docx", dx_field, "docx.field_code", "ooxml", ("exact", "upper")),
    Spec("docx.hidden", "docx", dx_hidden, "docx.body", "ooxml", ALL_VARIANTS),
    Spec("docx.custom_xml", "docx", dx_custom_xml, "docx.custom_xml", "ooxml", ("exact", "zwsp")),
    Spec("docx.text_box", "docx", dx_text_box, "docx.body", "ooxml", ("exact", "nbsp")),
    Spec("docx.people", "docx", dx_people, "docx.tracked_change_author", "ooxml", ("exact",)),
    Spec("docx.embedded", "docx", dx_embedded, "docx.body", "ooxml", ("exact", "upper")),
]
TEXT_SPECS = [
    Spec("txt.body", "txt", t_txt, "text.body", "stdlib", ALL_VARIANTS),
    Spec("txt.utf16", "txt", t_utf16, "text.body", "stdlib", ("exact", "fullwidth")),
    Spec("md.body", "md", t_md, "markdown.body", "stdlib", ("exact", "nbsp", "zwsp")),
    Spec("md.comment", "md", t_md_comment, "markdown", "stdlib", ("exact",)),
    Spec("json.string", "json", t_json_string, "json.string", "stdlib", ALL_VARIANTS),
    Spec(
        "json.escaped",
        "json",
        t_json_escaped,
        "json.string",
        "stdlib",
        ("exact", "nbsp", "zwsp", "fullwidth"),
    ),
    Spec("json.key", "json", t_json_key, "json.key", "stdlib", ("exact", "upper")),
    Spec("jsonl.string", "jsonl", t_jsonl, "json.string", "stdlib", ("exact", "zwsp")),
    Spec("csv.cell", "csv", t_csv_cell, "csv.cell", "stdlib", ALL_VARIANTS),
    Spec("csv.split", "csv", t_csv_split, "csv.row", "stdlib", ("exact", "upper")),
    Spec("csv.header", "csv", t_csv_header, "csv.header", "stdlib", ("exact",)),
]
MUST_FLAG = [
    ("pdf.lzw_orphan", "pdf", raw_lzw_orphan, "raw"),
    ("pdf.javascript", "pdf", raw_javascript, "raw"),
    ("pdf.binary_attachment", "pdf", pypdf_binary_attachment, "pypdf"),
    ("pdf.encrypted", "pdf", pypdf_encrypted, "pypdf"),
    ("docx.media_bytes", "docx", dx_media_bytes, "ooxml"),
    ("docx.dtd", "docx", dx_dtd, "ooxml"),
    ("docx.embedded_xlsx", "docx", dx_embedded_xlsx, "ooxml"),
    ("ole.encrypted", "docx", ole_encrypted, "raw"),
]


def _malformed() -> list[tuple[str, str, Callable[[], bytes], str]]:
    good_pdf = raw_text("Quarterly summary")
    good_docx = _docx(_clean_body())
    return [
        ("pdf.truncated", "pdf", lambda: good_pdf[: len(good_pdf) // 2], "raw"),
        ("pdf.garbage", "pdf", lambda: b"%PDF-1.7\n" + bytes(range(256)) * 8, "raw"),
        ("pdf.header_only", "pdf", lambda: b"%PDF-", "raw"),
        ("pdf.no_xref", "pdf", lambda: good_pdf[: good_pdf.rindex(b"xref")], "raw"),
        ("docx.truncated", "docx", lambda: good_docx[: len(good_docx) // 2], "ooxml"),
        ("docx.bad_xml", "docx", lambda: _docx("<w:document><w:body><w:p>"), "ooxml"),
        (
            "docx.zip_bomb",
            "docx",
            lambda: _docx(_clean_body(), **{"word/pad.xml": "<a>" + " " * 80_000_000 + "</a>"}),
            "ooxml",
        ),
        (
            "docx.deep_xml",
            "docx",
            lambda: _docx(_doc("<w:sdt>" * 2000 + _p(_r("x")) + "</w:sdt>" * 2000)),
            "ooxml",
        ),
        ("json.deep", "json", lambda: b"[" * 5000 + b"]" * 5000, "stdlib"),
        ("pdf.bomb_stream", "pdf", lambda: raw_pdf(b"BT (x) Tj ET\n" + b" " * 80_000_000), "raw"),
    ]


@dataclass
class Case:
    id: str
    label: str
    family: str
    ext: str
    generator: str
    variant: str
    channel: str | None
    values: list[str]
    planted: list[str] = field(default_factory=list)
    sha256: str = ""
    file: str = ""


def build_cases(seed: int) -> list[tuple[Case, Callable[[], bytes]]]:
    rng = random.Random(seed)
    used: set[str] = set()
    out: list[tuple[Case, Callable[[], bytes]]] = []
    n = 0

    def add(case: Case, make: Callable[[], bytes]) -> None:
        nonlocal n
        n += 1
        case.id = f"HO-{n:04d}"
        out.append((case, make))

    for spec in PDF_SPECS + DOCX_SPECS + TEXT_SPECS:
        for variant in spec.variants:
            value = make_name(rng, used)
            surface = VARIANTS[variant](value)
            add(
                Case(
                    "",
                    "positive",
                    spec.family,
                    spec.ext,
                    spec.generator,
                    variant,
                    spec.channel,
                    [value],
                    [variant],
                ),
                lambda b=spec.build, s=surface: b(s),
            )
        if spec.negative_ok:
            value = make_name(rng, used)
            for kind, surface in (
                ("lookalike", lookalike(value)),
                ("partial", value.split(" ")[0] + " Smith"),
            ):
                add(
                    Case(
                        "", "negative", spec.family, spec.ext, spec.generator, kind, None, [value]
                    ),
                    lambda b=spec.build, s=surface: b(s),
                )
    # multi-entity files: two values in two channels of one DOCX / PDF
    for i in range(10):
        a, b = make_name(rng, used), make_name(rng, used)
        if i % 2:
            make = lambda a=a, b=b: _docx(  # noqa: E731
                _doc(_p(_r(f"Dear {a}"))),
                **{
                    "word/comments.xml": _part(
                        "comments", f'<w:comment w:id="0" w:author="E">{_p(_r(b))}</w:comment>'
                    )
                },
            )
            add(
                Case("", "positive", "docx.multi", "docx", "ooxml", "exact", "docx.body", [a, b]),
                make,
            )
        else:
            make = lambda a=a, b=b: _pdf_author_and_text(a, b)  # noqa: E731
            add(
                Case("", "positive", "pdf.multi", "pdf", "pypdf", "exact", "pdf.rev.info", [a, b]),
                make,
            )
    for family, ext, build, generator in MUST_FLAG:
        for variant in ("exact", "upper"):
            value = make_name(rng, used)
            surface = VARIANTS[variant](value)
            add(
                Case("", "must_flag", family, ext, generator, variant, None, [value]),
                lambda b=build, s=surface: b(s),
            )
    for family, ext, make, generator in _malformed():
        value = make_name(rng, used)
        add(Case("", "malformed", family, ext, generator, "-", None, [value]), make)
    # a properly rewritten (non-incremental) redaction: negative by construction
    for _ in range(6):
        value = make_name(rng, used)
        add(
            Case("", "negative", "pdf.rewritten", "pdf", "reportlab", "rewritten", None, [value]),
            lambda: rl_text("[REDACTED]"),
        )
    return out


def _pdf_author_and_text(a: str, b: str) -> bytes:
    w = _pypdf_base(f"Dear {b}")
    w.add_metadata({"/Author": a})  # type: ignore[attr-defined]
    return _pypdf_bytes(w)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)  # never overwrite a corpus
    cases = []
    for case, make in build_cases(args.seed):
        data = make()
        case.file = f"{case.id}.{case.ext}"
        case.sha256 = hashlib.sha256(data).hexdigest()
        (out / case.file).write_bytes(data)
        cases.append(asdict(case))
    manifest = {
        "schema": "verileak-holdout-manifest/1",
        "generator_version": GENERATOR_VERSION,
        "seed": args.seed,
        "status": "INTERNAL",
        "cases": cases,
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    counts: dict[str, int] = {}
    for c in cases:
        counts[c["label"]] = counts.get(c["label"], 0) + 1
    print(json.dumps({"cases": len(cases), **counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
