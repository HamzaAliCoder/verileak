"""Format adapters.

An adapter receives the bytes of one target and a TargetContext. It must
declare every channel instance it discovers (``ctx.channel(...)``) and emit the
text it extracts from it. The engine takes care of matching, coverage and
failure handling.
"""

from __future__ import annotations

from collections.abc import Callable

from verileak.adapters import csvfmt, docx, jsonfmt, pdf, text
from verileak.engine import TargetContext

Adapter = Callable[[bytes, TargetContext], None]

ADAPTERS: dict[str, Adapter] = {
    "text": text.inspect_text,
    "markdown": text.inspect_markdown,
    "json": jsonfmt.inspect_json,
    "jsonl": jsonfmt.inspect_jsonl,
    "csv": csvfmt.inspect_csv,
    "pdf": pdf.inspect_pdf,
    "docx": docx.inspect_docx,
    "ole": docx.inspect_ole,
}


def get_adapter(format_id: str) -> Adapter | None:
    return ADAPTERS.get(format_id)
