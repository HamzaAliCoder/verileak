"""PROP-NORM-1..3: offset-map validity, obfuscation robustness, idempotence."""

from __future__ import annotations

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from verileak.model import View
from verileak.normalize import build_views, normalize

ALL_VIEWS = list(View)
texts = st.text(max_size=200)


@given(texts)
def test_offset_maps_are_valid(source: str) -> None:
    """PROP-NORM-1: maps are in range, monotonic and non-empty spans."""
    for vt in build_views(source).values():
        assert len(vt.starts) == len(vt.ends) == len(vt.text)
        prev = 0
        for s, e in zip(vt.starts, vt.ends, strict=True):
            assert 0 <= s < e <= len(source)
            assert s >= prev
            prev = s


@given(texts, st.sampled_from(ALL_VIEWS))
def test_normalisation_is_idempotent(source: str, view: View) -> None:
    """PROP-NORM-3."""
    once = normalize(source, view)
    assert normalize(once, view) == once


_value_chars = st.characters(categories=("Lu", "Ll", "Nd"), max_codepoint=0x2FF)
values = st.text(_value_chars, min_size=6, max_size=20)
filler = st.text(st.characters(categories=("Zs", "Po")), max_size=5)
OBFUSCATIONS = {
    "zwsp": lambda v: "​".join(v),
    "nbsp": lambda v: v[: len(v) // 2] + " " + v[len(v) // 2 :],
    "fullwidth": lambda v: "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in v),
    "upper": str.upper,
    "arabic_digits": lambda v: "".join(
        chr(0x0660 + int(c)) if c.isascii() and c.isdigit() else c for c in v
    ),
}


@settings(max_examples=200)
@given(values, filler, filler, st.sampled_from(sorted(OBFUSCATIONS)))
def test_obfuscated_value_is_found_and_mapped(
    value: str, prefix: str, suffix: str, how: str
) -> None:
    """PROP-NORM-2: an obfuscated value is found in V3 and maps back onto it.

    Known limitation (found by this property): case changes are not invertible
    for some letters, e.g. Turkish dotless i (U+0131) upper-cases to "I", which
    case-folds to "i". Such values are excluded from the "upper" obfuscation and
    documented in docs/limitations.md.
    """
    assume(how != "upper" or value.upper().casefold() == value.casefold())
    hidden = OBFUSCATIONS[how](value)
    source = f"{prefix} {hidden} {suffix}"
    vt = build_views(source)[View.V3]
    needle = normalize(value, View.V3)
    i = vt.text.find(needle)
    assert i >= 0
    s, e = vt.source_span(i, i + len(needle))
    lo = len(prefix) + 1
    assert lo <= s
    assert e <= lo + len(hidden)
