"""V4: Unicode confusables (UTS #39) view."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from verileak import _confusables, scan_text
from verileak.expected import ExpectedValues
from verileak.model import EvidenceClass, View
from verileak.normalize import build_views, normalize, v4_char

ROOT = Path(__file__).resolve().parents[2]
NAME = "Kalin Belwick"

# Cyrillic and Greek letters that render like Latin ones.
CYR_A, CYR_E, CYR_O, CYR_I_UKR, CYR_VE_UPPER = "а", "е", "о", "і", "В"
GREEK_ALPHA_UPPER, GREEK_IOTA = "Α", "ι"


@pytest.mark.parametrize(
    "disguised",
    [
        # mixed Cyrillic, including a letter that is confusable only in upper case
        f"K{CYR_A}lin {CYR_VE_UPPER}{CYR_E}lwick",
        f"K{GREEK_ALPHA_UPPER}LIN BELW{GREEK_IOTA}CK",  # Greek in upper-case text
        f"Ka{CYR_I_UKR}in Belwick",  # Ukrainian i for l
        "KAL1N BELWICK",  # digit one for I
    ],
)
def test_disguised_value_is_found_in_v4(disguised: str) -> None:
    report = scan_text(f"Report for {disguised} today.", expected=[NAME])
    assert report.status.value == "LEAK_DETECTED"
    (finding,) = report.findings
    assert finding.view is View.V4
    assert finding.evidence_class is EvidenceClass.KNOWN_CONFUSABLE
    assert finding.severity == "medium"


def test_plain_value_still_found_in_stricter_view() -> None:
    report = scan_text(f"Report for {NAME}.", expected=[NAME])
    (finding,) = report.findings
    assert finding.view is View.V0
    assert finding.evidence_class is EvidenceClass.KNOWN_EXACT


@pytest.mark.parametrize("other", ["Kalon Belwick", "Kalin Bellwick", "Karin Belwick", "Kalin"])
def test_different_names_are_not_confusable(other: str) -> None:
    report = scan_text(f"Report for {other}.", expected=[NAME])
    assert report.findings == ()


def test_v4_maps_back_to_the_source_span() -> None:
    source = f"x K{CYR_A}lin y"
    vt = build_views(source)[View.V4]
    needle = normalize("Kalin", View.V4)
    i = vt.text.index(needle)
    s, e = vt.source_span(i, i + len(needle))
    assert source[s:e] == f"K{CYR_A}lin"


def test_upper_case_only_confusable_is_mapped_before_folding() -> None:
    # Cyrillic "В" looks like "B"; its lower case "в" does not look like "b".
    assert normalize(CYR_VE_UPPER, View.V4) == "b"
    assert normalize("в", View.V4) != "b"


def test_ascii_policy() -> None:
    assert normalize("Il1", View.V4) == "lll"
    assert normalize("|", View.V4) == ""  # ASCII punctuation is dropped, not mapped
    assert normalize("O0o", View.V4) == "ooo"
    assert normalize("m", View.V4) == "m"  # "rn" is not mapped (multi-character)
    assert normalize("A-b c", View.V4) == "abc"


def test_dotless_i_is_case_stable_in_v4() -> None:
    # Known V1-V3 limitation: "ı".upper() == "I", whose fold is "i".
    assert normalize("ı", View.V4) == normalize("ı".upper(), View.V4)


def test_ignorables_and_combining_marks() -> None:
    assert normalize("Ka​lin", View.V4) == normalize("Kalin", View.V4)
    assert normalize("é", View.V4) == normalize("é", View.V4)


@settings(max_examples=300)
@given(st.text(max_size=40))
def test_v4_is_idempotent(text: str) -> None:
    once = normalize(text, View.V4)
    assert normalize(once, View.V4) == once


@settings(max_examples=300)
@given(st.characters())
def test_every_character_maps_without_error(ch: str) -> None:
    out = v4_char(ch)
    assert all(c.isalnum() for c in out)


def test_short_values_are_not_matched_in_skeleton_views() -> None:
    # MIN_SKELETON_LEN applies to V3 and V4: "allag" (5) would match "we all agree".
    values = ExpectedValues.from_iterable(["Al1 Ag"], allow_short=True)
    report = scan_text("We all agree.", expected=values)
    assert report.findings == ()


def test_generated_table_records_its_source() -> None:
    assert _confusables.VERSION == "16.0.0"
    text = (ROOT / "src" / "verileak" / "_confusables.py").read_text(encoding="utf-8")
    assert "95bd0aad6dced5ebc63436f459c06ab21a8d107cd842fb57f5c3a1e91bca8611" in text
    licence = (ROOT / "LICENSES" / "Unicode-3.0.txt").read_text(encoding="utf-8")
    assert licence.startswith("UNICODE LICENSE V3")
    assert "Unicode-3.0" in (ROOT / "NOTICE").read_text(encoding="utf-8")
    # The table is data only: no code beyond the two constants.
    assert hashlib.sha256(text.encode()).hexdigest()  # file is readable UTF-8
    assert text.count("def ") == 0
