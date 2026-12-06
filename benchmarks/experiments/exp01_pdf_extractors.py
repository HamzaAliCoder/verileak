"""Experiment 01: does "redacted" text survive, and who can see it?

Builds synthetic PDFs (fictional name only) with four common redaction mistakes
and one correct removal, then asks three PDF text extractors and VeriLeak whether
the name is still present. Run:

    uv run --with reportlab --with pypdf --with pdfminer.six --with pymupdf --with verileak \
        python exp01_hidden_text.py OUTDIR
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

NAME = "Orla Fennimore"  # fictional
OTHER = "Case reference 2041. Decision: approved."


def page(draw_name: bool, box: bool, white_text: bool = False) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 12)
    c.drawString(72, 760, OTHER)
    if draw_name:
        if white_text:
            c.setFillColorRGB(1, 1, 1)
        c.drawString(72, 740, f"Applicant: {NAME}")
        c.setFillColorRGB(0, 0, 0)
    else:
        c.drawString(72, 740, "Applicant: [REDACTED]")
    if box:
        c.rect(130, 735, 120, 16, fill=1, stroke=0)
    c.save()
    return buf.getvalue()


def black_box_over_text() -> bytes:
    return page(draw_name=True, box=True)


def white_text() -> bytes:
    return page(draw_name=True, box=False, white_text=True)


def incremental_save() -> bytes:
    original = page(draw_name=True, box=False)
    writer = PdfWriter(io.BytesIO(original), incremental=True)
    clean = PdfReader(io.BytesIO(page(draw_name=False, box=False)))
    writer.pages[0].replace_contents(clean.pages[0].get_contents())  # type: ignore[arg-type]
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def metadata_only() -> bytes:
    reader = PdfReader(io.BytesIO(page(draw_name=False, box=False)))
    writer = PdfWriter(clone_from=reader)
    writer.add_metadata({"/Author": NAME})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def correct_removal() -> bytes:
    return page(draw_name=False, box=True)


CASES = {
    "black_box_over_text": black_box_over_text,
    "white_text": white_text,
    "incremental_save": incremental_save,
    "metadata_only": metadata_only,
    "correct_removal": correct_removal,
}


def ext_pypdf(p: Path) -> str:
    return "\n".join(pg.extract_text() or "" for pg in PdfReader(p).pages)


def ext_pdfminer(p: Path) -> str:
    from pdfminer.high_level import extract_text

    return extract_text(str(p))


def ext_pymupdf(p: Path) -> str:
    import pymupdf

    with pymupdf.open(p) as doc:
        return "\n".join(pg.get_text() for pg in doc)


def verileak(p: Path, expected: Path) -> str:
    r = subprocess.run(
        ["verileak", "verify", str(p), "--expected-file", str(expected), "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    data = json.loads(r.stdout)
    t = data["targets"][0]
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
    for case, build in CASES.items():
        path = out / f"{case}.pdf"
        path.write_bytes(build())
        row = {"case": case}
        for label, fn in (
            ("pypdf", ext_pypdf),
            ("pdfminer.six", ext_pdfminer),
            ("PyMuPDF", ext_pymupdf),
        ):
            try:
                row[label] = "visible in text" if NAME in fn(path) else "not seen"
            except Exception as exc:  # noqa: BLE001
                row[label] = f"error {type(exc).__name__}"
        row["VeriLeak"] = verileak(path, expected)
        rows.append(row)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
