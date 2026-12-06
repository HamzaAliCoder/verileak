"""Structure-aware fuzzing of the DOCX adapter (Hypothesis).

Mutations work at three levels: zip container bytes, the list of entries
(names, duplicates, compression, nesting) and the XML inside entries (tags,
entities, depth, encodings). Set ``VERILEAK_FUZZ_EXAMPLES`` for more cases.
"""

from __future__ import annotations

import io
import os
import tempfile
import warnings
import zipfile
from functools import cache
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from fuzz.harness import VALUE, check

import docx_fixtures as dx

EXAMPLES = int(os.environ.get("VERILEAK_FUZZ_EXAMPLES", "60"))
SETTINGS = settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    derandomize=os.environ.get("VERILEAK_FUZZ_RANDOM") is None,
)


@cache
def seeds() -> tuple[bytes, ...]:
    return (
        dx.simple(f"Dear {VALUE}"),
        dx.split_runs("Dear ", VALUE[:4], VALUE[4:]),
        dx.tracked("Client ", VALUE, "[removed]"),
        dx.comment(f"Ask {VALUE}"),
        dx.header(VALUE),
        dx.footnote(VALUE),
        dx.core_props(VALUE),
        dx.hidden(VALUE),
        dx.custom_xml(VALUE),
        dx.with_embedded(dx.simple(f"Dear {VALUE}")),
    )


def _entries(data: bytes) -> list[tuple[zipfile.ZipInfo, bytes]]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return [(i, z.read(i)) for i in z.infolist()]


def _pack(entries: list[tuple[str, bytes, int]]) -> bytes:
    buf = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(buf, "w") as z:
        warnings.simplefilter("ignore", UserWarning)  # duplicate names are intended
        for name, payload, method in entries:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = method
            z.writestr(info, payload)
    return buf.getvalue()


XML_SNIPPETS = [
    b"<!DOCTYPE x [<!ENTITY e 'v'>]>", b"&e;", b"&amp;", b"&#0;", b"&#x110000;",
    b"<w:p>", b"</w:p>", b"<w:t>", b"</w:t>", b"<w:del>", b"<w:ins>", b"<w:vanish/>",
    b"<![CDATA[", b"]]>", b"<?xml version='1.0' encoding='utf-16'?>", b"\xef\xbb\xbf",
    b"\x00", b"\xff\xfe", b"<a" * 50, b"xmlns:w='urn:x'", b"<w:instrText>", b"\"",
]  # fmt: skip
NAMES = [
    "word/document.xml", "word/../evil.xml", "/abs.xml", "C:/drive.xml", "word\\back.xml",
    "word/embeddings/x.docx", "word/media/i.png", "word/vbaProject.bin", "customXml/item9.xml",
    "word/comments.xml", "", "a" * 300,
]  # fmt: skip


@st.composite
def mutate_xml(draw: st.DrawFn, payload: bytes) -> bytes:
    data = bytearray(payload)
    for _ in range(draw(st.integers(1, 4))):
        pos = draw(st.integers(0, len(data)))
        op = draw(st.sampled_from(["snippet", "delete", "flip", "truncate"]))
        if op == "snippet":
            data[pos:pos] = draw(st.sampled_from(XML_SNIPPETS))
        elif op == "delete":
            del data[pos : pos + draw(st.integers(1, 40))]
        elif op == "flip" and pos < len(data):
            data[pos] ^= 1 << draw(st.integers(0, 7))
        elif op == "truncate":
            del data[pos:]
    return bytes(data)


@st.composite
def mutated(draw: st.DrawFn) -> bytes:
    seed = draw(st.sampled_from(seeds()))
    level = draw(st.sampled_from(["bytes", "entries", "xml", "xml", "xml"]))
    if level == "bytes":
        data = bytearray(seed)
        for _ in range(draw(st.integers(1, 6))):
            pos = draw(st.integers(0, max(len(data) - 1, 0)))
            op = draw(st.sampled_from(["flip", "insert", "delete", "truncate"]))
            if op == "flip" and data:
                data[pos] ^= 1 << draw(st.integers(0, 7))
            elif op == "insert":
                data[pos:pos] = draw(st.binary(min_size=1, max_size=16))
            elif op == "delete" and data:
                del data[pos : pos + draw(st.integers(1, 64))]
            elif op == "truncate":
                del data[pos:]
        return bytes(data)
    entries = [(i.filename, payload, i.compress_type) for i, payload in _entries(seed)]
    if level == "entries":
        for _ in range(draw(st.integers(1, 3))):
            op = draw(st.sampled_from(["rename", "duplicate", "drop", "stored", "nest", "add"]))
            k = draw(st.integers(0, len(entries) - 1))
            name, payload, method = entries[k]
            if op == "rename":
                entries[k] = (draw(st.sampled_from(NAMES)), payload, method)
            elif op == "duplicate":
                entries.append((name, payload[::-1], method))
            elif op == "drop" and len(entries) > 1:
                entries.pop(k)
            elif op == "stored":
                entries[k] = (name, payload, zipfile.ZIP_STORED)
            elif op == "nest":
                entries.append(("word/embeddings/n.docx", _pack(entries), zipfile.ZIP_DEFLATED))
            elif op == "add":
                entries.append((draw(st.sampled_from(NAMES)), payload, method))
    else:
        xml = [k for k, (n, _, _) in enumerate(entries) if n.endswith(".xml")]
        k = draw(st.sampled_from(xml))
        name, payload, method = entries[k]
        entries[k] = (name, draw(mutate_xml(payload)), method)
    return _pack(entries)


@SETTINGS
@given(mutated())
def test_mutated_docx_never_fails_open(data: bytes) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        check(data, ".docx", Path(tmp))


def test_seeds_are_detected() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for seed in seeds():
            assert check(seed, ".docx", Path(tmp)).status.value == "LEAK_DETECTED"


@settings(max_examples=min(EXAMPLES, 100), deadline=None)
@given(
    st.sampled_from(range(len(seeds()))),
    st.sampled_from(["stored", "extra_entry", "reverse_order"]),
)
def test_lossless_repacking_keeps_detection(index: int, how: str) -> None:
    # Metamorphic: changing only how the same content is packed must not
    # turn a detected leak into anything else.
    entries = [(i.filename, payload, i.compress_type) for i, payload in _entries(seeds()[index])]
    if how == "stored":
        entries = [(n, p, zipfile.ZIP_STORED) for n, p, _ in entries]
    elif how == "extra_entry":
        entries.append(("docProps/thumbnail.bin", b"\x00" * 64, zipfile.ZIP_DEFLATED))
    else:
        entries.reverse()
    with tempfile.TemporaryDirectory() as tmp:
        report = check(_pack(entries), ".docx", Path(tmp))
    assert report.status.value in ("LEAK_DETECTED",), (how, report.status)
