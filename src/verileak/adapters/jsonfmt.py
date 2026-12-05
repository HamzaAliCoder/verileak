"""JSON and JSON Lines adapters.

Keys, strings and numbers are separate channels. Escapes are decoded by the
parser, so a value written with ``\\u`` escapes is still matched. Duplicate keys
are all scanned (different consumers keep different duplicates) and noted as an
observation. Number literals are scanned in their original spelling.

If a document cannot be parsed, the structured channels are recorded as
``NOT_INSPECTED_ERROR`` (fail closed) and the raw text is still scanned on a
second extraction path (P2), so an obvious leak is reported anyway.
"""

from __future__ import annotations

import json
from typing import Any

from verileak.adapters.text import decode_text
from verileak.engine import TargetContext
from verileak.errors import LimitExceeded
from verileak.model import CoverageState

STRUCTURED = ("json.key", "json.string", "json.number")


class _Num(str):
    """A JSON number kept as its source text."""

    __slots__ = ()


class _Pairs(list[tuple[str, Any]]):
    __slots__ = ()


def _parse(text: str) -> Any:
    return json.loads(
        text,
        object_pairs_hook=_Pairs,
        parse_int=_Num,
        parse_float=_Num,
        parse_constant=_Num,
    )


def _escape(segment: str) -> str:
    """JSON Pointer escaping (RFC 6901)."""
    return segment.replace("~", "~0").replace("/", "~1")


def _walk(doc: Any, ctx: TargetContext, prefix: str, partial: bool) -> None:
    max_depth = ctx.budget.limits.max_json_depth
    duplicate = False
    with ctx.channels(*STRUCTURED, instance=prefix) as (keys, strings, numbers):
        if partial:
            for h in (keys, strings, numbers):
                h.mark_partial()
        stack: list[tuple[Any, str, int]] = [(doc, prefix, 0)]
        while stack:
            node, pointer, depth = stack.pop()
            if depth > max_depth:
                raise LimitExceeded("json_depth")
            if isinstance(node, _Pairs):
                names = [k for k, _ in node]
                duplicate = duplicate or len(set(names)) != len(names)
                for key, value in reversed(node):
                    child = f"{pointer}/{_escape(key)}"
                    keys.emit(key, where=child)
                    stack.append((value, child, depth + 1))
            elif isinstance(node, list):
                stack.extend(
                    (node[i], f"{pointer}/{i}", depth + 1) for i in reversed(range(len(node)))
                )
            elif isinstance(node, _Num):
                numbers.emit(str(node), where=pointer or "/")
            elif isinstance(node, str):
                strings.emit(node, where=pointer or "/")
    if duplicate:
        ctx.observe("json.duplicate_key", "json.key", prefix)


def _document(text: str, ctx: TargetContext, prefix: str, partial: bool) -> None:
    try:
        doc = _parse(text)
    except RecursionError:
        for name in STRUCTURED:
            ctx.declare(name, CoverageState.NOT_INSPECTED_LIMIT, prefix)
        ctx.diagnose("limit.json_depth", ctx.location("json.document", prefix))
    except ValueError as exc:
        for name in STRUCTURED:
            ctx.declare(name, CoverageState.NOT_INSPECTED_ERROR, prefix)
        ctx.diagnose("adapter.parse_error", ctx.location("json.document", prefix), exc)
    else:
        _walk(doc, ctx, prefix, partial)
        return
    with ctx.channel("json.raw_text", prefix) as ch:
        ch.emit(text, path="P2")


def inspect_json(data: bytes, ctx: TargetContext) -> None:
    ctx.format = "json"
    text, exact = decode_text(data, ctx)
    _document(text, ctx, "", partial=not exact)


def inspect_jsonl(data: bytes, ctx: TargetContext) -> None:
    ctx.format = "jsonl"
    text, exact = decode_text(data, ctx)
    ctx.empty_allowed = not text.strip()
    if ctx.empty_allowed:
        ctx.observe("target.empty")
    for lineno, line in enumerate(text.splitlines(), 1):
        if line.strip():
            _document(line, ctx, f"line{lineno}", partial=not exact)
