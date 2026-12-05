"""CSV/TSV adapter.

Channels: ``csv.header`` (first row), ``csv.cell`` (every other cell) and
``csv.row`` (a second extraction pass over each row with cells joined by a
space). The row pass only reports matches that cross a cell boundary, for
example a name split into first-name and last-name columns, so findings are
not duplicated.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from verileak.adapters.text import decode_text
from verileak.engine import TargetContext
from verileak.errors import LimitExceeded


def _dialect(text: str, name: str) -> type[csv.Dialect] | csv.Dialect:
    if Path(name).suffix.lower() == ".tsv":
        return csv.excel_tab
    try:
        return csv.Sniffer().sniff(text[:65536], delimiters=",;\t|")
    except csv.Error:
        return csv.excel


def inspect_csv(data: bytes, ctx: TargetContext) -> None:
    ctx.format = "csv"
    text, exact = decode_text(data, ctx)
    ctx.empty_allowed = not text.strip()
    if ctx.empty_allowed:
        ctx.observe("target.empty")
        return
    limit = ctx.budget.limits.max_csv_field_chars
    with ctx.channels("csv.header", "csv.cell", "csv.row") as (header, cells, rows):
        if not exact:
            for h in (header, cells, rows):
                h.mark_partial()
        previous = csv.field_size_limit()
        csv.field_size_limit(limit)
        try:
            reader = csv.reader(io.StringIO(text, newline=""), _dialect(text, ctx.raw_target))
            for rowno, row in enumerate(reader, 1):
                target = header if rowno == 1 else cells
                for colno, cell in enumerate(row, 1):
                    target.emit(cell, where=f"row{rowno}/col{colno}")
                if len(row) > 1:
                    joined = " ".join(row)
                    bounds: list[int] = []
                    pos = 0
                    for cell in row[:-1]:
                        pos += len(cell)
                        bounds.append(pos)
                        pos += 1

                    def crosses(s: int, e: int, b: list[int] = bounds) -> bool:
                        return any(s < x < e for x in b)

                    rows.emit(joined, where=f"row{rowno}", path="P2", accept=crosses)
        except csv.Error as exc:
            if "field larger than field limit" in str(exc):
                raise LimitExceeded("csv_field_chars") from None
            raise
        finally:
            csv.field_size_limit(previous)
