"""Structure-aware fuzzing of the PDF adapter (Hypothesis).

Seeds are valid PDFs from several producers that contain the planted value
in different channels. Mutations work on bytes and on PDF structure
(cross-reference offsets, object numbers, stream lengths, filters,
``startxref``, keywords). Set ``VERILEAK_FUZZ_EXAMPLES`` to run more cases.
"""

from __future__ import annotations

import os
import re
import tempfile
from functools import cache
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from fuzz.harness import VALUE, check

import pdf_fixtures as fx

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
        fx.plain(f"Dear {VALUE}"),
        fx.plain("Summary", Author=VALUE),
        fx.incremental_redaction(f"Dear {VALUE}", "Dear [REDACTED]"),
        fx.in_form_xobject(VALUE, nested=True),
        fx.with_orphans(fx.orphan_string(40, VALUE)),
        fx.with_object_streams(fx.plain(f"Dear {VALUE}")),
        fx.with_xmp(VALUE),
        fx.linearized(f"Dear {VALUE}"),
        fx.raw_page(f"BT ({VALUE}) Tj ET".encode(), ("/ASCII85Decode", "/FlateDecode")),
    )


TOKENS = [
    b"obj", b"endobj", b"stream", b"endstream", b"xref", b"trailer", b"startxref",
    b"%%EOF", b"<<", b">>", b"[", b"]", b"/Length 0", b"/Length 999999999",
    b"/Filter /FlateDecode", b"/Filter /LZWDecode", b"/Type /ObjStm", b"/Prev 0",
    b"/Root 1 0 R", b"/Kids [3 0 R 3 0 R]", b"/Parent 3 0 R", b"1 0 R", b"99999 0 R",
    b"-1", b"0", b"4294967296", b"(", b")", b"\\", b"\x00", b"\xff" * 8,
]  # fmt: skip
_NUMBER = re.compile(rb"\d+")


def _replace_number(data: bytes, index: int, new: int) -> bytes:
    matches = list(_NUMBER.finditer(data))
    if not matches:
        return data
    m = matches[index % len(matches)]
    return data[: m.start()] + str(new).encode() + data[m.end() :]


@st.composite
def mutated(draw: st.DrawFn) -> bytes:
    data = bytearray(draw(st.sampled_from(seeds())))
    for _ in range(draw(st.integers(1, 6))):
        n = len(data)
        pos = draw(st.integers(0, max(n - 1, 0)))
        op = draw(
            st.sampled_from(["flip", "insert", "delete", "token", "number", "truncate", "dup"])
        )
        if op == "flip" and n:
            data[pos] ^= 1 << draw(st.integers(0, 7))
        elif op == "insert":
            data[pos:pos] = draw(st.binary(min_size=1, max_size=32))
        elif op == "delete" and n:
            del data[pos : pos + draw(st.integers(1, 64))]
        elif op == "token":
            data[pos:pos] = draw(st.sampled_from(TOKENS))
        elif op == "number":
            new = draw(st.sampled_from([0, 1, 2, 7, 255, 65535, 2**31, 10**12]))
            data = bytearray(_replace_number(bytes(data), draw(st.integers(0, 10_000)), new))
        elif op == "truncate" and n:
            del data[pos:]
        elif op == "dup" and n:
            end = min(n, pos + draw(st.integers(1, 512)))
            data[pos:pos] = data[pos:end] * draw(st.integers(1, 4))
    return bytes(data)


@SETTINGS
@given(mutated())
def test_mutated_pdf_never_fails_open(data: bytes) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        check(data, ".pdf", Path(tmp))


def test_seeds_are_detected() -> None:
    # The seeds themselves must be leaks; otherwise the fuzzer tests nothing.
    with tempfile.TemporaryDirectory() as tmp:
        for seed in seeds():
            assert check(seed, ".pdf", Path(tmp)).status.value == "LEAK_DETECTED"


@settings(max_examples=min(EXAMPLES, 100), deadline=None)
@given(
    st.sampled_from(range(len(seeds()))),
    st.sampled_from(["trailing_comment", "trailing_newlines", "crlf_after_eof"]),
)
def test_harmless_trailing_bytes_keep_detection(index: int, how: str) -> None:
    # Metamorphic: bytes after the last %%EOF that readers ignore must not
    # change a detected leak into anything else.
    tail = {
        "trailing_comment": b"\n% generated\n",
        "trailing_newlines": b"\n\n\n",
        "crlf_after_eof": b"\r\n",
    }[how]
    with tempfile.TemporaryDirectory() as tmp:
        report = check(seeds()[index] + tail, ".pdf", Path(tmp))
    assert report.status.value == "LEAK_DETECTED", (how, report.status)
