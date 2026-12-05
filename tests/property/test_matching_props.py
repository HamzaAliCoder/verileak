"""PROP-AC-1: both Aho-Corasick backends equal a brute-force search."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from verileak.matching import NativeAhoCorasick, PureAhoCorasick, native_available

alphabet = st.sampled_from("abcab​١")
patterns = st.lists(st.text(alphabet, min_size=1, max_size=5), max_size=12)
texts = st.text(alphabet, max_size=80)


def brute_force(pats: list[str], text: str) -> list[tuple[int, int, int]]:
    out = []
    for pid, p in enumerate(pats):
        start = text.find(p)
        while start != -1:
            out.append((start, start + len(p), pid))
            start = text.find(p, start + 1)
    return sorted(out)


@settings(max_examples=300)
@given(patterns, texts)
def test_pure_equals_brute_force(pats: list[str], text: str) -> None:
    assert sorted(PureAhoCorasick(pats).iter_matches(text)) == brute_force(pats, text)


@pytest.mark.skipif(not native_available(), reason="pyahocorasick not installed")
@settings(max_examples=300)
@given(patterns, texts)
def test_native_equals_brute_force(pats: list[str], text: str) -> None:
    assert sorted(NativeAhoCorasick(pats).iter_matches(text)) == brute_force(pats, text)
