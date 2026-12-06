"""Format adapters.

An adapter receives the bytes of one target and a TargetContext. It must
declare every channel instance it discovers (``ctx.channel(...)``) and emit the
text it extracts from it. The engine takes care of matching, coverage and
failure handling.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module

from verileak.engine import TargetContext

Adapter = Callable[[bytes, TargetContext], None]

#: format ID -> (module in verileak.adapters, function). Modules are imported
#: on first use, so a worker that inspects a text file does not load pypdf.
_SPECS: dict[str, tuple[str, str]] = {
    "text": ("text", "inspect_text"),
    "markdown": ("text", "inspect_markdown"),
    "json": ("jsonfmt", "inspect_json"),
    "jsonl": ("jsonfmt", "inspect_jsonl"),
    "csv": ("csvfmt", "inspect_csv"),
    "pdf": ("pdf", "inspect_pdf"),
    "docx": ("docx", "inspect_docx"),
    "ole": ("docx", "inspect_ole"),
}
FORMATS = frozenset(_SPECS)

#: Loaded adapters (and test overrides), keyed by format ID.
ADAPTERS: dict[str, Adapter] = {}


def get_adapter(format_id: str) -> Adapter | None:
    adapter = ADAPTERS.get(format_id)
    if adapter is None and format_id in _SPECS:
        module, name = _SPECS[format_id]
        adapter = getattr(import_module(f"verileak.adapters.{module}"), name)
        ADAPTERS[format_id] = adapter
    return adapter
