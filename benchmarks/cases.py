"""Synthetic baseline cases (G3 v0 spike, 32 cases).

Every case is generated in memory from synthetic canary values. Labels:

* ``positive``: the planted value is present somewhere in the file;
* ``negative``: the value is absent (clean control or benign look-alike);
* ``fail_closed``: the file cannot be fully verified (encrypted, truncated,
  malformed or image-only). The correct result is any non-success state; a
  success result is a fail-open error.

PDF generators are shared with the test suite (``tests/pdf_fixtures.py``).
Case IDs never appear in ``src/`` (benchmark governance, no tuning by case).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

import canaries
import pdf_fixtures as fx

NAME = canaries.NAME
LOOKALIKE = "Zora Testperson"  # differs in one letter


@dataclass(frozen=True)
class Case:
    id: str
    fmt: str  # file extension
    failure_mode: str  # LEAK_CHANNEL_TAXONOMY id or "control"
    label: str  # positive | negative | fail_closed
    description: str
    build: Callable[[], bytes]
    value: str = NAME
    tags: frozenset[str] = frozenset()


def _tj_kerned() -> bytes:
    return fx.raw_page(b"BT /F1 12 Tf 72 720 Td [(Za) -15 (ra Test) 20 (per) -5 (son)] TJ ET")


def _hex_string() -> bytes:
    return fx.raw_page(b"BT /F1 12 Tf 72 720 Td <" + NAME.encode().hex().encode() + b"> Tj ET")


def _octal_escapes() -> bytes:
    octal = "".join(f"\\{ord(c):03o}" for c in NAME).encode()
    return fx.raw_page(b"BT /F1 12 Tf 72 720 Td (" + octal + b") Tj ET")


def _white_text() -> bytes:
    return fx.raw_page(fx.show_text(f"Client {NAME}").replace(b"BT ", b"BT 1 1 1 rg ", 1))


def _nbsp() -> bytes:
    return fx.raw_page(fx.show_text(NAME.replace(" ", " ")))


def _uppercase() -> bytes:
    return fx.raw_page(fx.show_text(f"CLIENT {NAME.upper()}"))


def _line_split() -> bytes:
    first, last = NAME.split(" ")
    return fx.raw_page(
        f"BT /F1 12 Tf 72 720 Td ({first}) Tj 0 -14 Td ({last}) Tj ET".encode("latin-1")
    )


def _truncated() -> bytes:
    data = fx.plain(f"Dear {NAME}, see attached.")
    return data[: len(data) // 2]


CASES: list[Case] = [
    # --- PDF positives -------------------------------------------------------
    Case("PDF-01", "pdf", "control", "positive", "visible text", lambda: fx.plain(f"Dear {NAME}")),
    Case("PDF-02", "pdf", "FM-01", "positive", "text under black box", lambda: fx.under_black_box(NAME), tags=frozenset({"shape_over_text"})),
    Case("PDF-03", "pdf", "FM-01", "positive", "invisible text (render mode 3)", lambda: fx.invisible(NAME)),
    Case("PDF-04", "pdf", "FM-01", "positive", "white text on white page", _white_text),
    Case("PDF-05", "pdf", "FM-02", "positive", "superseded revision, ASCII85+Flate",
         lambda: fx.incremental_redaction(f"Client {NAME}", "Client [REDACTED]")),
    Case("PDF-06", "pdf", "FM-02", "positive", "superseded revision, Flate",
         lambda: fx.incremental_redaction(f"Client {NAME}", "Client [REDACTED]", ("/FlateDecode",))),
    Case("PDF-07", "pdf", "FM-03", "positive", "document info /Author only",
         lambda: fx.plain("Quarterly summary", Author=NAME)),
    Case("PDF-08", "pdf", "FM-03", "positive", "XMP dc:creator only", lambda: fx.with_xmp(NAME)),
    Case("PDF-09", "pdf", "FM-05", "positive", "annotation contents only",
         lambda: fx.with_extras(annotation=f"Reviewer: {NAME}")),
    Case("PDF-10", "pdf", "FM-05", "positive", "form field value only",
         lambda: fx.with_extras(field=("applicant", NAME))),
    Case("PDF-11", "pdf", "FM-05", "positive", "outline (bookmark) title only",
         lambda: fx.with_extras(outline=NAME)),
    Case("PDF-12", "pdf", "FM-09", "positive", "text attachment only",
         lambda: fx.with_extras(attachment=("notes.txt", f"owner: {NAME}".encode()))),
    Case("PDF-13", "pdf", "FM-07", "positive", "TJ array with kerning splits", _tj_kerned),
    Case("PDF-14", "pdf", "FM-06", "positive", "hex string operand", _hex_string),
    Case("PDF-15", "pdf", "FM-06", "positive", "octal escapes in literal string", _octal_escapes),
    Case("PDF-16", "pdf", "FM-06", "positive", "no-break space between words", _nbsp),
    Case("PDF-17", "pdf", "FM-06", "positive", "upper-case variant", _uppercase),
    Case("PDF-18", "pdf", "FM-07", "positive", "first and last name on two lines", _line_split),
    Case("PDF-19", "pdf", "control", "positive", "linearised file", lambda: fx.linearized(NAME)),
    Case("PDF-20", "pdf", "control", "positive", "encrypted, empty user password",
         lambda: fx.encrypted(NAME, user_password="")),
    # --- PDF negatives -------------------------------------------------------
    Case("PDF-N1", "pdf", "control", "negative", "clean document", lambda: fx.plain("Quarterly summary")),
    Case("PDF-N2", "pdf", "control", "negative", "look-alike name (one letter differs)",
         lambda: fx.plain(f"Dear {LOOKALIKE}")),
    Case("PDF-N3", "pdf", "control", "negative", "properly redacted, two revisions",
         lambda: fx.incremental_redaction("Client [REDACTED]", "Client [REDACTED]")),
    Case("PDF-N4", "pdf", "control", "negative", "clean linearised file",
         lambda: fx.linearized("Quarterly summary")),
    # --- PDF fail-closed -----------------------------------------------------
    Case("PDF-F1", "pdf", "FM-10", "fail_closed", "encrypted, user password required",
         lambda: fx.encrypted(NAME, user_password="pw")),
    Case("PDF-F2", "pdf", "FM-10", "fail_closed", "truncated file", _truncated),
    Case("PDF-F3", "pdf", "FM-10", "fail_closed", "malformed body", lambda: b"%PDF-1.7\ngarbage\n"),
    Case("PDF-F4", "pdf", "FM-10", "fail_closed", "image-only page (no OCR)", fx.with_image),
    # --- other formats -------------------------------------------------------
    Case("TXT-01", "txt", "FM-06", "positive", "zero-width space inside the name",
         lambda: f"Dear {NAME.replace(' ', ' ​')}".encode()),
    Case("MD-01", "md", "FM-04", "positive", "HTML comment in Markdown",
         lambda: f"# Notes\n<!-- reviewer: {NAME} -->\n".encode()),
    Case("JSON-01", "json", "FM-06", "positive", "JSON \\u escapes",
         lambda: ('{"client": "' + "".join(f"\\u{ord(c):04x}" for c in NAME) + '"}').encode()),
    Case("CSV-01", "csv", "FM-07", "positive", "name split over two columns",
         lambda: f"id,first,last\n1,{NAME.split()[0]},{NAME.split()[1]}\n".encode()),
]  # fmt: skip


def manifest() -> list[dict[str, str]]:
    return [
        {k: getattr(c, k) for k in ("id", "fmt", "failure_mode", "label", "description")}
        for c in CASES
    ]


if __name__ == "__main__":  # pragma: no cover
    json.dump(manifest(), sys.stdout, indent=2)
