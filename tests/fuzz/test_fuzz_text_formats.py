"""Fuzzing of the text, Markdown, JSON and CSV adapters (Hypothesis).

Same invariants as the document fuzzers (fuzz/harness.py): a report for
every input, no value in any rendering, and no success after a failed or
partial parse. Two detection properties are checked as well: a value
written with JSON unicode escapes, and a value inside a quoted CSV field,
must still be found.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from fuzz.harness import VALUE, check

EXAMPLES = int(os.environ.get("VERILEAK_FUZZ_EXAMPLES", "60"))
SETTINGS = settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    derandomize=os.environ.get("VERILEAK_FUZZ_RANDOM") is None,
)

SEEDS: dict[str, bytes] = {
    ".txt": f"Account holder: {VALUE}\nBalance: 12\n".encode(),
    ".md": f"# Report\n\n| who | note |\n|---|---|\n| {VALUE} | ok |\n".encode(),
    ".json": json.dumps({"a": [1, {"name": VALUE}], "b": None}).encode(),
    ".csv": f'id,name,note\n1,"{VALUE}","x, y"\n2,other,z\n'.encode(),
}
NOISE = [b"\x00", b"\xff\xfe", b"\xef\xbb\xbf", b'"', b"\\", b"{", b"[", b"\r\n", b",", b"\x80"]


@st.composite
def mutated(draw: st.DrawFn) -> tuple[str, bytes]:
    suffix = draw(st.sampled_from(sorted(SEEDS)))
    data = bytearray(SEEDS[suffix])
    for _ in range(draw(st.integers(1, 6))):
        op = draw(st.sampled_from(["flip", "insert", "delete", "truncate", "repeat", "nest"]))
        pos = draw(st.integers(0, max(len(data) - 1, 0)))
        if op == "flip" and data:
            data[pos] ^= 1 << draw(st.integers(0, 7))
        elif op == "insert":
            data[pos:pos] = draw(st.sampled_from(NOISE))
        elif op == "delete" and data:
            del data[pos : pos + draw(st.integers(1, 8))]
        elif op == "truncate":
            del data[pos:]
        elif op == "repeat" and data:
            end = min(len(data), pos + draw(st.integers(1, 16)))
            data[pos:pos] = data[pos:end] * draw(st.integers(1, 4))
        elif op == "nest":
            depth = draw(st.integers(1, 2000))
            data[pos:pos] = b"[" * depth
    return suffix, bytes(data)


@SETTINGS
@given(mutated())
def test_mutated_text_formats_never_fail_open(case: tuple[str, bytes]) -> None:
    suffix, data = case
    with tempfile.TemporaryDirectory() as tmp:
        check(data, suffix, Path(tmp))


def test_seeds_are_detected() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for suffix, seed in SEEDS.items():
            assert check(seed, suffix, Path(tmp)).status.value == "LEAK_DETECTED", suffix


@settings(max_examples=min(EXAMPLES, 100), deadline=None)
@given(st.sets(st.integers(0, len(VALUE) - 1)), st.integers(0, 6))
def test_json_unicode_escapes_are_detected(escaped: set[int], depth: int) -> None:
    text = "".join(f"\\u{ord(c):04x}" if i in escaped else c for i, c in enumerate(VALUE))
    doc = "[" * depth + '{"k": "' + text + '"}' + "]" * depth
    with tempfile.TemporaryDirectory() as tmp:
        assert check(doc.encode(), ".json", Path(tmp)).status.value == "LEAK_DETECTED"


@settings(max_examples=min(EXAMPLES, 100), deadline=None)
@given(st.integers(0, 5), st.booleans(), st.sampled_from([",", ";", "\t"]))
def test_csv_quoted_fields_are_detected(column: int, crlf: bool, sep: str) -> None:
    cells = [f"c{i}" for i in range(6)]
    cells[column] = f'"{VALUE}"'
    end = "\r\n" if crlf else "\n"
    doc = sep.join(f"h{i}" for i in range(6)) + end + sep.join(cells) + end
    with tempfile.TemporaryDirectory() as tmp:
        assert check(doc.encode(), ".csv", Path(tmp)).status.value == "LEAK_DETECTED"
