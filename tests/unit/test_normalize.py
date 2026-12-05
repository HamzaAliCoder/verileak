"""Unit tests for normalisation views and offset maps."""

from __future__ import annotations

import pytest

from verileak.model import View
from verileak.normalize import build_views, is_default_ignorable, normalize

NBSP, NNBSP, ZWSP, ZWJ, SHY, RLO, BOM = " ", " ", "​", "‍", "­", "‮", "﻿"


def find_source(source: str, value: str, view: View) -> str | None:
    """Return the source substring for the first match of value in view, if any."""
    vt = build_views(source)[view]
    needle = normalize(value, view)
    i = vt.text.find(needle)
    if i < 0:
        return None
    s, e = vt.source_span(i, i + len(needle))
    return source[s:e]


def test_v0_is_identity() -> None:
    vt = build_views("Zara Testperson")[View.V0]
    assert vt.text == "Zara Testperson"
    assert vt.source_span(5, 15) == (5, 15)


@pytest.mark.parametrize(
    ("source", "view"),
    [
        ("ZARA TESTPERSON", View.V1),  # case
        ("Ｚａｒａ Ｔｅｓｔｐｅｒｓｏｎ", View.V1),  # fullwidth
        (f"Zara{NBSP}Testperson", View.V2),  # no-break space
        (f"Zara{NNBSP}Testperson", View.V2),  # narrow no-break space
        (f"Za{ZWSP}ra Test{ZWJ}person", View.V2),  # zero-width characters
        (f"Zara Test{SHY}person", View.V2),  # soft hyphen
        (f"Zara{RLO} Testperson", View.V2),  # bidi control
        (f"{BOM}Zara   Testperson", View.V2),  # BOM + whitespace run
        ("Zara\tTestperson", View.V2),  # tab
    ],
)
def test_name_variants_found_and_mapped(source: str, view: View) -> None:
    got = find_source(source, "Zara Testperson", view)
    assert got is not None
    assert normalize(got, view) == normalize("Zara Testperson", view)


@pytest.mark.parametrize(
    "source",
    [
        "QQ 12 34 56 C",
        "QQ-12-34-56-C",
        "qq.12.34.56.c",
        "QQ١٢٣٤٥٦C",  # Arabic-Indic digits
        "QQ۱۲۳۴۵۶C",  # Extended Arabic-Indic digits (Urdu/Persian)
        "QQ१२३४५६C",  # Devanagari digits
        "ＱＱ１２３４５６Ｃ",  # fullwidth
    ],
)
def test_identifier_skeleton(source: str) -> None:
    got = find_source(f"ref: {source}.", "QQ123456C", View.V3)
    assert got is not None
    assert normalize(got, View.V3) == "qq123456c"


def test_offsets_point_into_source_with_prefix() -> None:
    source = f"Report for Ｚａｒａ{ZWSP} Ｔｅｓｔｐｅｒｓｏｎ, page 2"
    got = find_source(source, "zara testperson", View.V2)
    assert got == f"Ｚａｒａ{ZWSP} Ｔｅｓｔｐｅｒｓｏｎ"


def test_ligature_expands_and_maps_back() -> None:
    vt = build_views("ofﬁce")[View.V1]
    assert vt.text == "office"
    assert vt.source_span(2, 4) == (2, 3)  # "fi" came from one source character


def test_combining_marks_compose() -> None:
    decomposed = "José"  # e + combining acute
    assert normalize(decomposed, View.V1) == normalize("José", View.V1)
    vt = build_views(decomposed)[View.V1]
    assert vt.source_span(len(vt.text) - 1, len(vt.text)) == (3, 5)


def test_casefold_sharp_s() -> None:
    assert normalize("Straße", View.V1) == normalize("STRASSE", View.V1)


def test_v3_drops_separators_and_symbols() -> None:
    assert normalize("+44 (0)7700-900 123", View.V3) == "4407700900123"


def test_normalize_v2_strips_outer_space() -> None:
    assert normalize(f"{NBSP}Zara{NBSP}", View.V2) == "zara"


def test_empty_input() -> None:
    views = build_views("")
    assert all(v.text == "" for v in views.values())


def test_subset_of_views() -> None:
    views = build_views("abc", frozenset({View.V3}))
    assert set(views) == {View.V3}


@pytest.mark.parametrize(("start", "end"), [(0, 0), (-1, 2), (2, 9)])
def test_source_span_rejects_invalid(start: int, end: int) -> None:
    with pytest.raises(ValueError, match="span"):
        build_views("abcd")[View.V1].source_span(start, end)


@pytest.mark.parametrize("ch", [ZWSP, ZWJ, SHY, RLO, BOM, "️", "͏", "\U000e0101"])
def test_ignorables(ch: str) -> None:
    assert is_default_ignorable(ch)


@pytest.mark.parametrize("ch", ["a", " ", NBSP, "1", "ا"])
def test_not_ignorable(ch: str) -> None:
    assert not is_default_ignorable(ch)
