"""Synthetic DOCX files written directly as OOXML (no third-party generator).

Each builder returns the bytes of a complete .docx archive. Parts can be
added, replaced or corrupted to reach every channel of the adapter.
"""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape, quoteattr

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = (
    f'xmlns:w="{W_NS}" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'
)
CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    "</Relationships>"
)


def t(text: str) -> str:
    return f'<w:t xml:space="preserve">{escape(text)}</w:t>'


def run(text: str, *, hidden: bool = False) -> str:
    props = "<w:rPr><w:vanish/></w:rPr>" if hidden else ""
    return f"<w:r>{props}{t(text)}</w:r>"


def para(*runs: str) -> str:
    return "<w:p>" + "".join(runs) + "</w:p>"


def document(*paragraphs: str) -> str:
    body = "".join(paragraphs)
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {NS}><w:body>{body}</w:body></w:document>"
    )


def story(root: str, *paragraphs: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><w:{root} {NS}>{"".join(paragraphs)}</w:{root}>'


def build(parts: dict[str, bytes | str], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression) as z:
        for name, data in parts.items():
            z.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return out.getvalue()


def docx(body_xml: str, **extra: bytes | str) -> bytes:
    parts: dict[str, bytes | str] = {
        "[Content_Types].xml": CONTENT_TYPES,
        "_rels/.rels": ROOT_RELS,
        "word/document.xml": body_xml,
    }
    parts.update({k.replace("__", "/").replace("_DOT_", "."): v for k, v in extra.items()})
    return build(parts)


def simple(text: str, **extra: bytes | str) -> bytes:
    return docx(document(para(run(text))), **extra)


def split_runs(*pieces: str) -> bytes:
    """One paragraph whose text is split over several runs."""
    return docx(document(para(*(run(p) for p in pieces))))


def tracked(kept: str, deleted: str, inserted: str, author: str = "Reviewer") -> bytes:
    a = quoteattr(author)
    body = para(
        run(kept),
        f'<w:del w:id="1" w:author={a}><w:r><w:delText xml:space="preserve">'
        f"{escape(deleted)}</w:delText></w:r></w:del>",
        f'<w:ins w:id="2" w:author={a}>{run(inserted)}</w:ins>',
    )
    return docx(document(body))


def comment(text: str, author: str = "Reviewer") -> bytes:
    comments = story(
        "comments",
        f'<w:comment w:id="0" w:author={quoteattr(author)}>{para(run(text))}</w:comment>',
    )
    return simple("Quarterly summary", word__comments_DOT_xml=comments)


def header(text: str) -> bytes:
    return simple("Quarterly summary", word__header1_DOT_xml=story("hdr", para(run(text))))


def footnote(text: str) -> bytes:
    notes = story("footnotes", f'<w:footnote w:id="1">{para(run(text))}</w:footnote>')
    return simple("Quarterly summary", word__footnotes_DOT_xml=notes)


def core_props(creator: str) -> bytes:
    core = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:creator>{escape(creator)}</dc:creator></cp:coreProperties>"
    )
    return simple("Quarterly summary", docProps__core_DOT_xml=core)


def custom_props(value: str) -> bytes:
    custom = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" name="Client">'
        f"<vt:lpwstr>{escape(value)}</vt:lpwstr></property></Properties>"
    )
    return simple("Quarterly summary", docProps__custom_DOT_xml=custom)


def hyperlink(url: str) -> bytes:
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        f'Target={quoteattr(url)} TargetMode="External"/></Relationships>'
    )
    body = document(para(f'<w:hyperlink r:id="rId9">{run("our website")}</w:hyperlink>'))
    return docx(body, word___rels__document_DOT_xml_DOT_rels=rels)


def alt_text(description: str) -> bytes:
    drawing = (
        "<w:r><w:drawing><wp:inline>"
        f'<wp:docPr id="1" name="Picture 1" descr={quoteattr(description)}/>'
        "</wp:inline></w:drawing></w:r>"
    )
    return docx(document(para(drawing)))


def field_code(target: str) -> bytes:
    body = para(
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>',
        f'<w:r><w:instrText xml:space="preserve"> HYPERLINK "{escape(target)}" </w:instrText></w:r>',
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>',
        run("link"),
    )
    return docx(document(body))


def hidden(text: str) -> bytes:
    return docx(document(para(run("Visible part. "), run(text, hidden=True))))


def custom_xml(value: str) -> bytes:
    item = f'<?xml version="1.0"?><data><client>{escape(value)}</client></data>'
    return simple("Quarterly summary", customXml__item1_DOT_xml=item)


def bookmark(name: str) -> bytes:
    body = para(f'<w:bookmarkStart w:id="0" w:name={quoteattr(name)}/>', run("Section"))
    return docx(document(body))


def people(author: str) -> bytes:
    xml = (
        '<?xml version="1.0"?><w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
        f"<w15:person w15:author={quoteattr(author)}/></w15:people>"
    )
    return simple("Quarterly summary", word__people_DOT_xml=xml)


def text_box(text: str) -> bytes:
    box = f"<w:r><w:pict><w:txbxContent>{para(run(text))}</w:txbxContent></w:pict></w:r>"
    return docx(document(para(run("Before box "), box, run(" after box"))))


def with_media() -> bytes:
    return simple("Figure", word__media__image1_DOT_png=b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)


def with_embedded(payload: bytes, name: str = "oleObject1.docx") -> bytes:
    return simple("See attachment", **{f"word__embeddings__{name.replace('.', '_DOT_')}": payload})


def with_dtd(entity_value: str) -> bytes:
    body = (
        '<?xml version="1.0"?>'
        f'<!DOCTYPE w:document [<!ENTITY e "{escape(entity_value)}">]>'
        f"<w:document {NS}><w:body>{para('<w:r><w:t>&e;</w:t></w:r>')}</w:body></w:document>"
    )
    return docx(body)


def with_xxe() -> bytes:
    body = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE w:document [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        f"<w:document {NS}><w:body>{para('<w:r><w:t>&x;</w:t></w:r>')}</w:body></w:document>"
    )
    return docx(body)


def billion_laughs() -> bytes:
    entities = '<!ENTITY a0 "lol">' + "".join(
        f'<!ENTITY a{i} "{("&a" + str(i - 1) + ";") * 10}">' for i in range(1, 10)
    )
    body = (
        f'<?xml version="1.0"?><!DOCTYPE w:document [{entities}]>'
        f"<w:document {NS}><w:body>{para('<w:r><w:t>&a9;</w:t></w:r>')}</w:body></w:document>"
    )
    return docx(body)


def malformed_xml(text: str) -> bytes:
    return docx(f"<w:document {NS}><w:body><w:p><w:r><w:t>{escape(text)}</w:t></w:r>")


def deep_xml(depth: int) -> bytes:
    inner = "<w:sdt>" * depth + para(run("deep")) + "</w:sdt>" * depth
    return docx(document(inner))


def bomb_entry(size: int) -> bytes:
    """A highly compressed entry that decompresses to ``size`` bytes."""
    return simple("Quarterly summary", word__padding_DOT_xml=b"<a>" + b" " * size + b"</a>")


def unsafe_names(text: str) -> bytes:
    return build(
        {
            "[Content_Types].xml": CONTENT_TYPES,
            "word/document.xml": document(para(run("Quarterly summary"))),
            "../../evil.xml": f"<a>{escape(text)}</a>",
            "/abs/evil2.xml": "<a>x</a>",
        }
    )


def duplicate_entries(first: str, second: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("word/document.xml", document(para(run(first))))
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # zipfile warns about duplicate names
            z.writestr("word/document.xml", document(para(run(second))))
    return out.getvalue()


def stored_and_unknown_binary() -> bytes:
    return docx(
        document(para(run("Quarterly summary"))),
        word__fonts__font1_DOT_odttf=b"\x00\x01\x02\x03" * 16,
    )


def with_vba() -> bytes:
    return simple("Macro document", word__vbaProject_DOT_bin=b"\xd0\xcf\x11\xe0" + b"\x00" * 64)


def encrypted_entry_flag(data: bytes) -> bytes:
    """Set the 'encrypted' flag on word/document.xml (no real encryption)."""
    raw = bytearray(data)
    name = b"word/document.xml"
    pos = 0
    while (pos := raw.find(name, pos)) >= 0:
        local = raw.rfind(b"PK\x03\x04", 0, pos)
        central = raw.rfind(b"PK\x01\x02", 0, pos)
        if central > local and pos - central == 46:
            raw[central + 8] |= 0x01
        elif pos - local == 30:
            raw[local + 6] |= 0x01
        pos += len(name)
    return bytes(raw)


def ole_encrypted() -> bytes:
    return (
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + "EncryptedPackage".encode("utf-16-le")
    )


def ole_legacy_doc() -> bytes:
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + "WordDocument".encode("utf-16-le")
