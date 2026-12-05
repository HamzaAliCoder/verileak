"""Unit tests for the Aho-Corasick matchers."""

from __future__ import annotations

import pytest

from verileak.matching import (
    NativeAhoCorasick,
    PureAhoCorasick,
    build_matcher,
    native_available,
)

BACKENDS = [PureAhoCorasick, NativeAhoCorasick]


@pytest.fixture(params=BACKENDS, ids=["pure", "native"])
def make(request: pytest.FixtureRequest) -> type:
    if request.param is NativeAhoCorasick and not native_available():
        pytest.skip("pyahocorasick not installed")
    return request.param  # type: ignore[no-any-return]


def test_classic_example(make: type) -> None:
    m = make(["he", "she", "his", "hers"])
    assert sorted(m.iter_matches("ushers")) == [(1, 4, 1), (2, 4, 0), (2, 6, 3)]


def test_overlapping_and_nested(make: type) -> None:
    m = make(["aa", "aaa"])
    assert sorted(m.iter_matches("aaaa")) == [(0, 2, 0), (0, 3, 1), (1, 3, 0), (1, 4, 1), (2, 4, 0)]


def test_duplicate_patterns_report_each_id(make: type) -> None:
    m = make(["abc", "abc"])
    assert sorted(m.iter_matches("xabc")) == [(1, 4, 0), (1, 4, 1)]


def test_no_match_and_empty_text(make: type) -> None:
    m = make(["needle"])
    assert list(m.iter_matches("haystack")) == []
    assert list(m.iter_matches("")) == []


def test_no_patterns(make: type) -> None:
    assert list(make([]).iter_matches("anything")) == []


def test_empty_pattern_rejected(make: type) -> None:
    with pytest.raises(ValueError, match="empty pattern"):
        make(["ok", ""])


def test_unicode_patterns(make: type) -> None:
    text = "نام: زارا، شناخت ۱۲۳۴"
    m = make(["زارا", "۱۲۳"])
    a, b = text.index("زارا"), text.index("۱۲۳")
    assert sorted(m.iter_matches(text)) == [(a, a + 4, 0), (b, b + 3, 1)]


def test_build_matcher_backends() -> None:
    assert build_matcher(["a"], "pure").backend == "pure"
    expected = "native" if native_available() else "pure"
    assert build_matcher(["a"], "auto").backend == expected
