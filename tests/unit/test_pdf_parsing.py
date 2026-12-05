"""PDF revision boundaries and the P2 content-string scanner."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from verileak.adapters.pdf import content_strings, revision_ends


def test_revision_ends_single_and_incremental() -> None:
    base = b"%PDF-1.7\n1 0 obj<<>>endobj\nxref\n0 1\ntrailer<<>>\nstartxref\n27\n%%EOF\n"
    assert revision_ends(base) == [len(base)]
    update = (
        base
        + b"2 0 obj<<>>endobj\nxref\n0 1\ntrailer<<>>\nstartxref\n"
        + (str(len(base) + 18).encode() + b"\n%%EOF")
    )
    assert revision_ends(update) == [len(base), len(update)]


def test_revision_ends_cross_reference_stream() -> None:
    data = b"%PDF-1.7\n5 0 obj<</Type/XRef>>stream\nendstream endobj\nstartxref\n9\n%%EOF"
    assert revision_ends(data) == [len(data)]


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.4\nstartxref\n0\n%%EOF\n",  # linearised first-page trailer
        b"%PDF-1.4\nstream data startxref 999 %%EOF inside\n",  # points past itself
        b"%PDF-1.4\nhello world\nstartxref\n9\n%%EOF",  # points at neither xref nor obj
    ],
)
def test_revision_ends_rejects_invalid_boundaries(data: bytes) -> None:
    assert revision_ends(data) == []


@pytest.mark.parametrize(
    ("stream", "text"),
    [
        (b"BT /F1 12 Tf (Hello) Tj ET", " Hello  "),
        (b"BT [(Ze) -20 (ra)] TJ ET", " Zera  "),
        (b"(a\\(b\\)c) Tj", "a(b)c "),
        (b"(nested (paren) ok) Tj", "nested (paren) ok "),
        (b"(\\132\\141r\\141) Tj", "Zara "),
        (b"(line\\\ncontinued) Tj", "linecontinued "),
        (b"(tab\\there\\n) Tj", "tab\there\n "),
        (b"<5A617261> Tj", "Zara "),
        (b"<5A 61 72 6> Tj", "Zar` "),
        (b"<FEFF005A0061> Tj", "Za "),
        (b"<zz> Tj", " "),
        (b"% comment (not text)\n(real) Tj", "real "),
        (b"<< /K (dict) >> BDC", "dict"),
        (b"(unterminated", "unterminated"),
        (b"(x\\q) Tj", "xq "),
    ],
)
def test_content_strings(stream: bytes, text: str) -> None:
    assert content_strings(stream) == text


@given(st.binary(max_size=400))
def test_content_strings_never_crashes(data: bytes) -> None:
    assert isinstance(content_strings(data), str)


@given(st.binary(max_size=400))
def test_revision_ends_are_in_bounds(data: bytes) -> None:
    ends = revision_ends(data)
    assert ends == sorted(ends)
    assert all(0 < e <= len(data) for e in ends)


def test_pypdf_configuration_is_scoped_and_disables_jbig2dec() -> None:
    from pypdf import apply_configuration, get_configuration

    from verileak.adapters.pdf import pypdf_limits

    before = get_configuration()
    with apply_configuration(**pypdf_limits(1234)) as cfg:
        assert cfg.jbig2dec_binary is None  # never start an external program
        assert cfg.zlib_maximum_output_length == 1234
        assert get_configuration() is cfg
    assert get_configuration() is before
