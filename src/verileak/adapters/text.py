"""Plain text and Markdown adapters."""

from __future__ import annotations

import codecs
import re

from verileak.engine import TargetContext

_BOMS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def decode_text(data: bytes, ctx: TargetContext) -> tuple[str, bool]:
    """Decode UTF-8 / UTF-16 (BOM). Anything else falls back to Latin-1.

    The fallback always succeeds but may mis-decode other encodings, so the
    caller marks the channel as only partially inspected (fail closed) and an
    observation is recorded.
    """
    for bom, codec in _BOMS:
        if data.startswith(bom):
            return data.decode(codec), True
    try:
        return data.decode("utf-8"), True
    except UnicodeDecodeError:
        ctx.observe("text.decoded_with_fallback", detail="latin-1")
        return data.decode("latin-1"), False


def _inspect(data: bytes, ctx: TargetContext, fmt: str, channel: str) -> None:
    ctx.format = fmt
    ctx.empty_allowed = not data
    if not data:
        ctx.observe("target.empty")
        return
    with ctx.channel(channel) as ch:
        text, exact = decode_text(data, ctx)
        if not exact:
            ch.mark_partial()
        ch.emit(text)
        if fmt == "markdown" and _HTML_COMMENT.search(text):
            ctx.observe("md.html_comment", channel)


def inspect_text(data: bytes, ctx: TargetContext) -> None:
    _inspect(data, ctx, "text", "text.body")


def inspect_markdown(data: bytes, ctx: TargetContext) -> None:
    _inspect(data, ctx, "markdown", "md.body")
