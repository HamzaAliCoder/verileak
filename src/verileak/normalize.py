"""Unicode-aware normalisation views with offset maps.

A sensitive value can survive redaction in a disguised form: fullwidth letters,
a zero-width space inside a name, a no-break space instead of a space, or
digits written in another script. VeriLeak therefore matches in four views of
the same text:

=====  =================================================================
View   Transformation
=====  =================================================================
V0     raw text
V1     NFKC + case folding (per base-character segment)
V2     V1, default-ignorable characters removed, whitespace runs -> " "
V3     V2, decimal digits of any script -> ASCII, only letters and digits
=====  =================================================================

Every view keeps two offset arrays mapping each view character back to the
half-open source span ``[start, end)`` it came from. A match in a view can
therefore always be located in the original text, which is what makes the
report useful without ever quoting the text.

Expected values are normalised with exactly the same functions.
"""

from __future__ import annotations

import re
import unicodedata
from array import array
from dataclasses import dataclass

from verileak.model import View

_ASCII_RUN = re.compile(r"[\x00-\x7f]+")
_VARIATION_SELECTORS = ((0xFE00, 0xFE0F), (0xE0100, 0xE01EF), (0x180B, 0x180F))
_EXTRA_IGNORABLE = frozenset({0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0})


def is_default_ignorable(ch: str) -> bool:
    """Approximation of Unicode Default_Ignorable_Code_Point used for V2.

    Covers format characters (category Cf: ZWSP, ZWNJ, ZWJ, word joiner,
    BOM, soft hyphen, bidi controls, tag characters), variation selectors,
    the combining grapheme joiner and Hangul fillers.
    """
    cp = ord(ch)
    if unicodedata.category(ch) == "Cf" or cp in _EXTRA_IGNORABLE:
        return True
    return any(lo <= cp <= hi for lo, hi in _VARIATION_SELECTORS)


def _is_space(ch: str) -> bool:
    return ch.isspace() or unicodedata.category(ch) in ("Zs", "Zl", "Zp")


def _fold(segment: str) -> str:
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", segment).casefold())


@dataclass(frozen=True, slots=True)
class ViewText:
    """One normalised view of a source string."""

    view: View
    text: str
    starts: array[int]
    ends: array[int]

    def source_span(self, start: int, end: int) -> tuple[int, int]:
        """Map the half-open view span ``[start, end)`` to a source span."""
        if not 0 <= start < end <= len(self.text):
            raise ValueError("span outside view")
        return self.starts[start], self.ends[end - 1]


def _v0(source: str) -> ViewText:
    n = len(source)
    return ViewText(View.V0, source, array("I", range(n)), array("I", range(1, n + 1)))


def _v1(source: str) -> ViewText:
    out: list[str] = []
    starts = array("I")
    ends = array("I")
    pos = 0
    n = len(source)
    while pos < n:
        m = _ASCII_RUN.match(source, pos)
        if m:
            run = m.group(0)
            # A following combining mark belongs to the last ASCII character.
            end = m.end()
            if end < n and unicodedata.combining(source[end]):
                run = run[:-1]
                end -= 1
            if run:
                out.append(run.lower())
                starts.extend(range(pos, end))
                ends.extend(range(pos + 1, end + 1))
                pos = end
                continue
        seg_end = pos + 1
        while seg_end < n and unicodedata.combining(source[seg_end]):
            seg_end += 1
        folded = _fold(source[pos:seg_end])
        out.append(folded)
        starts.extend([pos] * len(folded))
        ends.extend([seg_end] * len(folded))
        pos = seg_end
    return ViewText(View.V1, "".join(out), starts, ends)


def _v2(v1: ViewText) -> ViewText:
    out: list[str] = []
    starts = array("I")
    ends = array("I")
    in_space = False
    for i, ch in enumerate(v1.text):
        if is_default_ignorable(ch):
            continue
        if _is_space(ch):
            if in_space:
                ends[-1] = v1.ends[i]
                continue
            in_space = True
            ch = " "
        else:
            in_space = False
        out.append(ch)
        starts.append(v1.starts[i])
        ends.append(v1.ends[i])
    return ViewText(View.V2, "".join(out), starts, ends)


def _v3(v2: ViewText) -> ViewText:
    out: list[str] = []
    starts = array("I")
    ends = array("I")
    for i, ch in enumerate(v2.text):
        digit = unicodedata.decimal(ch, None)
        if digit is not None:
            ch = str(digit)
        elif not unicodedata.category(ch).startswith("L"):
            continue
        out.append(ch)
        starts.append(v2.starts[i])
        ends.append(v2.ends[i])
    return ViewText(View.V3, "".join(out), starts, ends)


def build_views(source: str, views: frozenset[View] | None = None) -> dict[View, ViewText]:
    """Build the requested views (all four by default) of ``source``."""
    wanted = views if views is not None else frozenset(View)
    result: dict[View, ViewText] = {}
    if View.V0 in wanted:
        result[View.V0] = _v0(source)
    if wanted & {View.V1, View.V2, View.V3}:
        v1 = _v1(source)
        if View.V1 in wanted:
            result[View.V1] = v1
        if wanted & {View.V2, View.V3}:
            v2 = _v2(v1)
            if View.V2 in wanted:
                result[View.V2] = v2
            if View.V3 in wanted:
                result[View.V3] = _v3(v2)
    return result


def normalize(value: str, view: View) -> str:
    """Normalise a single value exactly as text is normalised for ``view``."""
    text = build_views(value, frozenset({view}))[view].text
    return text.strip(" ") if view is View.V2 else text
