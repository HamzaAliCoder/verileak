"""Built-in self-test and privacy-safe environment summary.

``verileak selftest`` writes small synthetic files to a new temporary
directory, scans them the way the user's files would be scanned and checks
that each result is the one VeriLeak must give. It answers the question "does
VeriLeak work on this machine, with these dependency versions?".

The canary value is random and generated for this run only. The output
contains check names, statuses and versions; it never contains the value,
file paths, user names, host names or environment variables, so it can be
pasted into a bug report.
"""

from __future__ import annotations

import io
import os
import platform
import secrets
import sys
import tempfile
import time
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Literal
from xml.sax.saxutils import escape

from verileak._version import __version__
from verileak.api import Isolation, scan
from verileak.model import Report, Status

_ALPHABET = "bcdfghjklmnpqrstvwxz"


def _canary() -> str:
    first = "".join(secrets.choice(_ALPHABET) for _ in range(8)).capitalize()
    last = "".join(secrets.choice(_ALPHABET) for _ in range(9)).capitalize()
    return f"{first} {last}"


# --- a minimal PDF writer (no third-party code) -------------------------------


def _pdf(objects: list[bytes], *, root: int = 1, info: int | None = None) -> bytes:
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    trailer = b"trailer\n<< /Size %d /Root %d 0 R" % (len(objects) + 1, root)
    if info is not None:
        trailer += b" /Info %d 0 R" % info
    out += trailer + b" >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


def _stream(data: bytes, *, extra: bytes = b"") -> bytes:
    packed = zlib.compress(data)
    return (
        b"<< /Length %d /Filter /FlateDecode%s >>\nstream\n"
        % (
            len(packed),
            extra,
        )
        + packed
        + b"\nendstream"
    )


def _text_ops(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return b"BT /F1 12 Tf 72 720 Td (" + escaped.encode("latin-1") + b") Tj ET"


def _page_pdf(text: str, *, title: str = "Report", resources: bytes = b"") -> bytes:
    return _pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >>" + resources + b" >> >>",
            _stream(_text_ops(text)),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Title (" + title.encode("latin-1") + b") >>",
        ],
        info=6,
    )


def _incremental(secret_text: str, safe_text: str) -> bytes:
    base = _page_pdf(secret_text)
    xref_old = int(base.rsplit(b"startxref\n", 1)[1].split(b"\n", 1)[0])
    update = bytearray(base)
    offset = len(update)
    update += b"4 0 obj\n" + _stream(_text_ops(safe_text)) + b"\nendobj\n"
    xref = len(update)
    update += b"xref\n4 1\n%010d 00000 n \n" % offset
    update += b"trailer\n<< /Size 7 /Root 1 0 R /Info 6 0 R /Prev %d >>\n" % xref_old
    update += b"startxref\n%d\n%%%%EOF\n" % xref
    return bytes(update)


def _unreferenced(secret_text: str) -> bytes:
    orphan = _text_ops(secret_text)
    return _page_pdf("Quarterly summary") + b"99 0 obj\n" + _stream(orphan) + b"\nendobj\n"


def _image_page() -> bytes:
    image = b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray "
    image += b"/BitsPerComponent 8 /Length 1 >>\nstream\n\x00\nendstream"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> /XObject << /Im1 7 0 R >> >> >>",
        _stream(b"q 10 0 0 10 72 700 cm /Im1 Do Q " + _text_ops("Figure")),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Title (Figure) >>",
        image,
    ]
    return _pdf(objects, info=6)


_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _docx(paragraph_xml: str, extra: dict[str, str] | None = None) -> bytes:
    document = f"<w:document {_W}><w:body><w:p>{paragraph_xml}</w:p></w:body></w:document>"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return out.getvalue()


def _docx_deleted(value: str) -> bytes:
    """The value survives only as tracked-deleted text."""
    return _docx(
        '<w:r><w:t xml:space="preserve">Client </w:t></w:r>'
        f'<w:del w:id="1" w:author="Reviewer"><w:r><w:delText>{escape(value)}</w:delText>'
        "</w:r></w:del>"
        '<w:ins w:id="2" w:author="Reviewer"><w:r><w:t>[REDACTED]</w:t></w:r></w:ins>'
    )


def _docx_comment(value: str) -> bytes:
    comments = (
        f'<w:comments {_W}><w:comment w:id="0" w:author="Reviewer"><w:p><w:r>'
        f"<w:t>Ask {escape(value)}</w:t></w:r></w:p></w:comment></w:comments>"
    )
    return _docx("<w:r><w:t>Quarterly summary</w:t></w:r>", {"word/comments.xml": comments})


def _docx_dtd() -> bytes:
    """A part with an entity declaration: must be refused, never expanded."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "word/document.xml",
            f'<!DOCTYPE w:document [<!ENTITY e "x">]><w:document {_W}><w:body><w:p><w:r>'
            "<w:t>&e;</w:t></w:r></w:p></w:body></w:document>",
        )
    return out.getvalue()


# --- checks ------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    name: str
    filename: str
    build: Callable[[str], bytes]
    expect: Status
    channel: str | None = None  # a finding must be reported through this channel


CHECKS: tuple[Check, ...] = (
    Check(
        "text.leak", "a.txt", lambda v: f"Dear {v},\n".encode(), Status.LEAK_DETECTED, "text.body"
    ),
    Check(
        "json.leak",
        "b.json",
        lambda v: b'{"client": {"name": "' + v.encode() + b'"}}',
        Status.LEAK_DETECTED,
        "json.string",
    ),
    Check(
        "csv.leak",
        "c.csv",
        lambda v: f"id,name\n1,{v}\n".encode(),
        Status.LEAK_DETECTED,
        "csv.cell",
    ),
    Check(
        "pdf.page_text",
        "d.pdf",
        lambda v: _page_pdf(f"Dear {v}"),
        Status.LEAK_DETECTED,
        "pdf.rev.page.text",
    ),
    Check(
        "pdf.metadata",
        "e.pdf",
        lambda v: _page_pdf("Quarterly summary", title=v),
        Status.LEAK_DETECTED,
        "pdf.rev.info",
    ),
    Check(
        "pdf.superseded_revision",
        "f.pdf",
        lambda v: _incremental(f"Client {v}", "Client [REDACTED]"),
        Status.LEAK_DETECTED,
        "pdf.rev.page.content_strings",
    ),
    Check(
        "pdf.unreferenced_object",
        "g.pdf",
        _unreferenced,
        Status.LEAK_DETECTED,
        "pdf.unreferenced_objects",
    ),
    Check(
        "docx.deleted_text",
        "m.docx",
        _docx_deleted,
        Status.LEAK_DETECTED,
        "docx.body",
    ),
    Check("docx.comment", "n.docx", _docx_comment, Status.LEAK_DETECTED, "docx.comments"),
    Check(
        "no_findings.clean_docx",
        "o.docx",
        lambda v: _docx("<w:r><w:t>Quarterly summary</w:t></w:r>"),
        Status.NO_FINDINGS_WITHIN_SCOPE,
    ),
    Check(
        "fail_closed.docx_with_dtd",
        "p.docx",
        lambda v: _docx_dtd(),
        Status.UNSUPPORTED,
    ),
    Check(
        "no_findings.clean_text",
        "h.txt",
        lambda v: b"Quarterly summary, nothing else.\n",
        Status.NO_FINDINGS_WITHIN_SCOPE,
    ),
    Check(
        "no_findings.clean_pdf",
        "i.pdf",
        lambda v: _page_pdf("Quarterly summary"),
        Status.NO_FINDINGS_WITHIN_SCOPE,
    ),
    Check("fail_closed.image_page", "j.pdf", lambda v: _image_page(), Status.UNSUPPORTED),
    Check("fail_closed.malformed_pdf", "k.pdf", lambda v: b"%PDF-1.7\n1 0 obj <<", Status.ERROR),
    Check(
        "fail_closed.unknown_binary",
        "l.bin",
        lambda v: bytes(range(256)) * 4,
        Status.UNSUPPORTED,
    ),
)


@dataclass(frozen=True)
class CheckResult:
    name: str
    expected: str
    actual: str
    passed: bool


def _judge(check: Check, report: Report) -> CheckResult:
    target = report.targets[0]
    passed = target.status is check.expect
    if check.channel is not None:
        passed = passed and any(f.location.channel == check.channel for f in target.findings)
    return CheckResult(check.name, check.expect.value, target.status.value, passed)


def run_selftest(isolation: Isolation = "process") -> list[CheckResult]:
    value = _canary()
    results = []
    with tempfile.TemporaryDirectory(prefix="verileak-selftest-") as tmp:
        for check in CHECKS:
            path = os.path.join(tmp, check.filename)
            with open(path, "xb") as fh:
                fh.write(check.build(value))
            report = scan(path, expected=[value], detectors="none", isolation=isolation)
            results.append(_judge(check, report))
    return results


def _dist(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not installed"


def environment(isolation: Isolation = "process") -> dict[str, Any]:
    """Versions and capabilities only: no paths, names or environment values."""
    memory: Literal["enforced", "unenforced", "not used"] = "not used"
    if isolation == "process":
        memory = "unenforced" if sys.platform == "darwin" else "enforced"
    return {
        "verileak": __version__,
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "os": platform.system(),
        "os_release": platform.release(),
        "machine": platform.machine(),
        "pypdf": _dist("pypdf"),
        "click": _dist("click"),
        "defusedxml": _dist("defusedxml"),
        "pyahocorasick": _dist("pyahocorasick"),
        "isolation": isolation,
        "worker_memory_limit": memory,
    }


def summary(results: list[CheckResult], isolation: Isolation, seconds: float) -> dict[str, Any]:
    return {
        "schema": "verileak-selftest/1",
        "passed": all(r.passed for r in results),
        "checks": [r.__dict__ for r in results],
        "environment": environment(isolation),
        "duration_s": round(seconds, 3),
    }


def main(isolation: Isolation = "process") -> dict[str, Any]:
    start = time.perf_counter()
    results = run_selftest(isolation)
    return summary(results, isolation, time.perf_counter() - start)
