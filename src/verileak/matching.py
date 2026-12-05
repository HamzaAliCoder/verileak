"""Multi-pattern exact matching with the Aho-Corasick automaton.

Why Aho-Corasick: VeriLeak may look for thousands of expected values at once.
A regex alternation ``a|b|c|...`` slows down sharply as the list grows and does
not report overlapping matches. Aho-Corasick builds a trie of all patterns plus
"failure links" (where to continue after a mismatch: the longest proper suffix
of the current path that is also a trie prefix). The text is then read once,
in time proportional to its length plus the number of matches, independent of
the number of patterns.

Two interchangeable backends exist:

* :class:`PureAhoCorasick`: dependency-free, always available.
* :class:`NativeAhoCorasick`: uses ``pyahocorasick`` (the ``fast`` extra).

Both report *every* occurrence, including overlapping ones, as half-open
``(start, end, pattern_id)`` triples. Property tests check that the two backends
agree exactly with a brute-force search.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator, Sequence
from typing import Literal, Protocol

Backend = Literal["auto", "pure", "native"]


class Matcher(Protocol):
    backend: str

    def iter_matches(self, text: str) -> Iterator[tuple[int, int, int]]:
        """Yield ``(start, end, pattern_id)`` for every occurrence, overlaps included."""
        ...


class PureAhoCorasick:
    """Aho-Corasick automaton in pure Python."""

    backend = "pure"

    def __init__(self, patterns: Sequence[str]) -> None:
        if any(not p for p in patterns):
            raise ValueError("empty pattern")
        self._lengths = [len(p) for p in patterns]
        goto: list[dict[str, int]] = [{}]
        own: list[list[int]] = [[]]
        for pid, pattern in enumerate(patterns):
            node = 0
            for ch in pattern:
                nxt = goto[node].get(ch)
                if nxt is None:
                    nxt = len(goto)
                    goto[node][ch] = nxt
                    goto.append({})
                    own.append([])
                node = nxt
            own[node].append(pid)

        fail = [0] * len(goto)
        # Output link: nearest node on the failure chain that ends a pattern.
        out_link = [-1] * len(goto)
        queue: deque[int] = deque(goto[0].values())
        while queue:
            node = queue.popleft()
            for ch, child in goto[node].items():
                f = fail[node]
                while f and ch not in goto[f]:
                    f = fail[f]
                target = goto[f].get(ch, 0)
                fail[child] = target if target != child else 0
                out_link[child] = fail[child] if own[fail[child]] else out_link[fail[child]]
                queue.append(child)
        self._goto = goto
        self._fail = fail
        self._own = [tuple(ids) for ids in own]
        self._out_link = out_link

    def iter_matches(self, text: str) -> Iterator[tuple[int, int, int]]:
        goto, fail, own, out_link, lengths = (
            self._goto,
            self._fail,
            self._own,
            self._out_link,
            self._lengths,
        )
        node = 0
        for i, ch in enumerate(text):
            while node and ch not in goto[node]:
                node = fail[node]
            node = goto[node].get(ch, 0)
            hit = node if own[node] else out_link[node]
            while hit > 0:
                end = i + 1
                for pid in own[hit]:
                    yield end - lengths[pid], end, pid
                hit = out_link[hit]


class NativeAhoCorasick:
    """Adapter over ``pyahocorasick`` (BSD-3-Clause), installed with the ``fast`` extra."""

    backend = "native"

    def __init__(self, patterns: Sequence[str]) -> None:
        import ahocorasick  # optional dependency (fast extra)

        if any(not p for p in patterns):
            raise ValueError("empty pattern")
        automaton = ahocorasick.Automaton()
        ids: dict[str, list[int]] = {}
        for pid, pattern in enumerate(patterns):
            ids.setdefault(pattern, []).append(pid)
        for pattern, pids in ids.items():
            automaton.add_word(pattern, (len(pattern), tuple(pids)))
        self._automaton = automaton
        self._empty = not ids
        if ids:
            automaton.make_automaton()

    def iter_matches(self, text: str) -> Iterator[tuple[int, int, int]]:
        if self._empty or not text:
            return
        for last, (length, pids) in self._automaton.iter(text):
            end = last + 1
            for pid in pids:
                yield end - length, end, pid


def native_available() -> bool:
    try:
        import ahocorasick  # noqa: F401
    except ImportError:
        return False
    return True


def build_matcher(patterns: Sequence[str], backend: Backend = "auto") -> Matcher:
    """Build a matcher; ``auto`` prefers the native backend when installed."""
    if backend == "native" or (backend == "auto" and native_available()):
        return NativeAhoCorasick(patterns)
    return PureAhoCorasick(patterns)
