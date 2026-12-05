"""Output guard and location sanitising.

VeriLeak must never become the leak. Every serialised output (text, JSON,
SARIF, error messages) is scanned for every guarded value: all expected values
and every value a detector found during the run. A hit means a bug or an
unexpected path into the output; the output is refused and the run becomes an
ERROR (FC-9).

The same matcher is used to sanitise display strings such as file paths and
JSON keys: a path segment that contains a guarded value is replaced by a
positional placeholder like ``<segment#2>``.

The guard uses the V0, V1 and V2 views without word boundaries, so it also
catches case, width and zero-width variants. V3 (digit skeleton) is not used
for the guard because report numbers (durations, line numbers) would collide
with short numeric identifiers.
"""

from __future__ import annotations

from collections.abc import Iterable

from verileak.matching import Matcher, build_matcher
from verileak.model import View
from verileak.normalize import build_views, normalize

GUARD_VIEWS = frozenset({View.V0, View.V1, View.V2})


class OutputGuard:
    __slots__ = ("_dirty", "_matchers", "_placeholders", "_values")

    def __init__(self, values: Iterable[str] = ()) -> None:
        self._values: set[str] = set()
        self._matchers: dict[View, Matcher] = {}
        self._dirty = True
        self._placeholders: dict[str, str] = {}
        self.add(values)

    def __repr__(self) -> str:
        return f"OutputGuard(n={len(self._values)})"

    def __len__(self) -> int:
        return len(self._values)

    def add(self, values: Iterable[str]) -> None:
        before = len(self._values)
        self._values.update(v for v in values if v.strip())
        if len(self._values) != before:
            self._dirty = True

    def _build(self) -> dict[View, Matcher]:
        if self._dirty:
            ordered = sorted(self._values)
            self._matchers = {}
            for view in GUARD_VIEWS:
                patterns = sorted({p for v in ordered if (p := normalize(v, view))})
                self._matchers[view] = build_matcher(patterns)
            self._dirty = False
        return self._matchers

    def contains_guarded(self, text: str) -> bool:
        """True if ``text`` contains any guarded value in any guard view."""
        if not self._values or not text:
            return False
        matchers = self._build()
        views = build_views(text, GUARD_VIEWS)
        return any(next(iter(matchers[v].iter_matches(views[v].text)), None) for v in GUARD_VIEWS)

    def sanitize_path(self, display: str, *, separators: str = "/\\") -> str:
        """Replace each path segment that contains a guarded value."""
        if not display or not self._values:
            return display
        out: list[str] = []
        segment = ""
        for ch in display:
            if ch in separators:
                out.append(self._segment(segment))
                out.append(ch)
                segment = ""
            else:
                segment += ch
        out.append(self._segment(segment))
        return "".join(out)

    def _segment(self, segment: str) -> str:
        if not segment or not self.contains_guarded(segment):
            return segment
        if segment not in self._placeholders:
            self._placeholders[segment] = f"<segment#{len(self._placeholders) + 1}>"
        return self._placeholders[segment]
