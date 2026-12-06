"""Experiment 02: what does a Word file keep after you "remove" a name?

Builds synthetic DOCX files (one fictional name) where the name survives in a tracked
deletion, a comment, hidden text or the document properties, plus one correct file. Then
asks three DOCX text extractors and VeriLeak whether the name is still present.

    uv run --no-project --with python-docx --with docx2txt --with mammoth \
        --with verileak python exp02_docx_extractors.py OUTDIR

All content is synthetic. The extractors are text extractors, not leak checkers: the
experiment shows what a verification step based on text extraction would conclude.
"""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

NAME = "Orla Fennimore"  # fictional
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
CORE_REL = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
COMMENTS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
DOC_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
COMMENTS_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
CORE_CT = "application/vnd.openxmlformats-package.core-properties+xml"


def _run(text: str, extra: str = "") -> str:
    return f'<w:r>{extra}<w:t xml:space="preserve">{text}</w:t></w:r>'


def build(path: Path, body: str, comments: str = "", creator: str = "Records Office") -> None:
    overrides = f'<Override PartName="/word/document.xml" ContentType="{DOC_CT}"/>'
    overrides += f'<Override PartName="/docProps/core.xml" ContentType="{CORE_CT}"/>'
    doc_rels = ""
    if comments:
        overrides += f'<Override PartName="/word/comments.xml" ContentType="{COMMENTS_CT}"/>'
        doc_rels = f'<Relationship Id="rC" Type="{COMMENTS_REL}" Target="comments.xml"/>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{CT}">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>',
        )
        z.writestr(
            "_rels/.rels",
            f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PKG}">'
            f'<Relationship Id="rId1" Type="{DOC_REL}" Target="word/document.xml"/>'
            f'<Relationship Id="rId2" Type="{CORE_REL}" Target="docProps/core.xml"/></Relationships>',
        )
        z.writestr(
            "word/_rels/document.xml.rels",
            f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PKG}">{doc_rels}</Relationships>',
        )
        z.writestr(
            "word/document.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W}" xmlns:r="{R}">'
            f"<w:body>{body}</w:body></w:document>",
        )
        if comments:
            z.writestr(
                "word/comments.xml",
                f'<?xml version="1.0" encoding="UTF-8"?><w:comments xmlns:w="{W}">'
                f'<w:comment w:id="0" w:author="Reviewer"><w:p>{_run(comments)}</w:p></w:comment>'
                "</w:comments>",
            )
        z.writestr(
            "docProps/core.xml",
            '<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:creator>{creator}</dc:creator></cp:coreProperties>",
        )


INTRO = "<w:p>" + _run("Case reference 2041. Decision: approved.") + "</w:p>"


def tracked_deletion(p: Path) -> None:
    deleted = (
        '<w:del w:id="1" w:author="Editor" w:date="2026-12-01T10:00:00Z">'
        f'<w:r><w:delText xml:space="preserve">{NAME}</w:delText></w:r></w:del>'
    )
    build(p, INTRO + "<w:p>" + _run("Applicant: ") + deleted + _run("[REDACTED]") + "</w:p>")


def comment(p: Path) -> None:
    body = (
        INTRO
        + '<w:p><w:commentRangeStart w:id="0"/>'
        + _run("Applicant: [REDACTED]")
        + '<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r></w:p>'
    )
    build(p, body, comments=f"Check spelling of {NAME} before release")


def hidden_text(p: Path) -> None:
    hidden = _run(NAME, extra="<w:rPr><w:vanish/></w:rPr>")
    build(p, INTRO + "<w:p>" + _run("Applicant: [REDACTED] ") + hidden + "</w:p>")


def document_properties(p: Path) -> None:
    build(p, INTRO + "<w:p>" + _run("Applicant: [REDACTED]") + "</w:p>", creator=NAME)


def correct_removal(p: Path) -> None:
    build(p, INTRO + "<w:p>" + _run("Applicant: [REDACTED]") + "</w:p>")


CASES: dict[str, Callable[[Path], None]] = {
    "tracked_deletion": tracked_deletion,
    "comment": comment,
    "hidden_text": hidden_text,
    "document_properties": document_properties,
    "correct_removal": correct_removal,
}


def ext_python_docx(p: Path) -> str:
    import docx

    return "\n".join(par.text for par in docx.Document(str(p)).paragraphs)


def ext_docx2txt(p: Path) -> str:
    import docx2txt

    return str(docx2txt.process(str(p)))


def ext_mammoth(p: Path) -> str:
    import mammoth

    with p.open("rb") as f:
        return str(mammoth.extract_raw_text(f).value)


def verileak(p: Path, expected: Path) -> str:
    r = subprocess.run(
        ["verileak", "verify", str(p), "--expected-file", str(expected), "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    t = json.loads(r.stdout)["targets"][0]
    channels = sorted(
        {
            f["location"]["channel"]
            for f in t.get("findings", [])
            if f.get("evidence_class", "").startswith("KNOWN")
        }
    )
    return f"{t['status']} {','.join(channels)}".strip()


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    expected = out / "expected.txt"
    expected.write_text(NAME + "\n", encoding="utf-8")
    rows = []
    for case, build_case in CASES.items():
        path = out / f"{case}.docx"
        build_case(path)
        row = {"case": case}
        for label, fn in (
            ("python-docx", ext_python_docx),
            ("docx2txt", ext_docx2txt),
            ("mammoth", ext_mammoth),
        ):
            try:
                row[label] = "visible in text" if NAME in fn(path) else "not seen"
            except Exception as exc:  # noqa: BLE001 - record the failure as a result
                row[label] = f"error {type(exc).__name__}"
        row["VeriLeak"] = verileak(path, expected)
        rows.append(row)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
