"""``verileak demo``: a folder of synthetic documents where redaction went wrong.

Every file is generated here, from code, with one fictional name. Nothing is
downloaded and no real data is involved. Five documents still contain the
name in a place a viewer does not show; one is properly rewritten. Running
``verileak verify`` on the folder shows each failure mode with its channel.
"""

from __future__ import annotations

import json
from pathlib import Path

from verileak.selftest import _docx_comment, _docx_deleted, _incremental, _unreferenced

#: Fictional person used by the demo. Not a canary of the test suite.
DEMO_NAME = "Orla Fennimore"

_FILES: dict[str, tuple[str, str]] = {
    "invoice-redacted.pdf": (
        "pdf",
        "black-box redaction saved incrementally: the old page is still in the file",
    ),
    "board-report.pdf": ("pdf", "the name survives in an object no page uses any more"),
    "contract-final.docx": ("docx", "a tracked deletion: hidden in Word's final view"),
    "review-notes.docx": ("docx", "a reviewer comment that was never deleted"),
    "export.json": ("json", "the name written with JSON unicode escapes"),
    "summary.txt": ("text", "properly rewritten: no finding expected"),
}


def _json_escaped(value: str) -> bytes:
    escaped = "".join(f"\\u{ord(c):04x}" for c in value)
    return ('{"customer": {"name": "' + escaped + '", "balance": 12}}\n').encode("ascii")


def build(directory: str | Path) -> dict[str, Path]:
    """Create the demo folder. ``directory`` must not exist yet."""
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=False)
    docs = root / "documents"
    docs.mkdir()
    contents = {
        "invoice-redacted.pdf": _incremental(f"Customer: {DEMO_NAME}", "Customer: [REDACTED]"),
        "board-report.pdf": _unreferenced(f"Prepared by {DEMO_NAME}"),
        "contract-final.docx": _docx_deleted(DEMO_NAME),
        "review-notes.docx": _docx_comment(DEMO_NAME),
        "export.json": _json_escaped(DEMO_NAME),
        "summary.txt": b"Customer: [REDACTED]\nBalance: 12\n",
    }
    for name, data in contents.items():
        with open(docs / name, "xb") as fh:
            fh.write(data)
    expected = root / "expected.txt"
    with open(expected, "x", encoding="utf-8", newline="\n") as fh:
        fh.write("# Values that must not appear in documents/ (fictional)\n")
        fh.write(DEMO_NAME + "\n")
    with open(root / "README.txt", "x", encoding="utf-8", newline="\n") as fh:
        fh.write("VeriLeak demo: synthetic documents, one fictional name.\n\n")
        for name, (_fmt, why) in _FILES.items():
            fh.write(f"documents/{name}: {why}\n")
    return {"documents": docs, "expected": expected}


def manifest() -> str:
    """A JSON description of the demo files (no values)."""
    return json.dumps({name: why for name, (_f, why) in _FILES.items()}, indent=1)
