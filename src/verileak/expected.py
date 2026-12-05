"""Expected values: the strings the user meant to remove.

Expected values are the most sensitive data VeriLeak handles. They are only
read from files, standard input or an environment variable that holds a file
path, never from command-line arguments (which are visible in process lists
and shell history). ``repr`` and ``str`` never show them. Reports refer to a
value only as ``expected:<source>:<line>``.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from verileak.errors import ConfigError
from verileak.model import View
from verileak.normalize import normalize

KINDS = frozenset(
    {
        "name",
        "email",
        "phone",
        "payment_card",
        "iban",
        "nino_uk",
        "cnic_pk",
        "aadhaar_in",
        "secret",
        "address",
        "text",
    }
)
ENV_VAR = "VERILEAK_EXPECTED_FILE"
MIN_CHARS = 4
MIN_DIGITS_IF_NUMERIC = 6


@dataclass(frozen=True, slots=True)
class ExpectedValue:
    value: str = field(repr=False)
    ref: str
    kind: str | None = None
    boundary: Literal["word", "none"] = "word"

    def __str__(self) -> str:
        return self.ref


def _too_short(value: str) -> bool:
    folded = normalize(value, View.V2)
    if len(folded) < MIN_CHARS:
        return True
    skeleton = normalize(value, View.V3)
    return skeleton.isdigit() and len(skeleton) < MIN_DIGITS_IF_NUMERIC


def _parse_line(line: str) -> tuple[str | None, str]:
    if line.startswith("raw:"):
        return None, line[4:].strip()
    head, sep, rest = line.partition(":")
    if sep and head.strip() in KINDS and rest.strip():
        return head.strip(), rest.strip()
    return None, line


class ExpectedValues:
    """An immutable collection of expected values."""

    __slots__ = ("_items", "source")

    def __init__(self, items: Iterable[ExpectedValue], source: str) -> None:
        self._items = tuple(items)
        self.source = source

    def __iter__(self) -> Iterator[ExpectedValue]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __repr__(self) -> str:
        return f"ExpectedValues(n={len(self._items)}, source={self.source!r})"

    __str__ = __repr__

    @classmethod
    def from_lines(
        cls,
        lines: Iterable[str],
        *,
        source: str = "file1",
        allow_short: bool = False,
        max_values: int = 1_000_000,
    ) -> ExpectedValues:
        """Parse the expected-values format (one value per line).

        Blank lines and lines whose first non-space character is ``#`` are
        ignored. ``kind: value`` sets a kind; ``raw: value`` disables kind
        parsing. Duplicates (after V2 normalisation) are removed.
        """
        items: list[ExpectedValue] = []
        seen: set[str] = set()
        for lineno, raw_line in enumerate(lines, 1):
            line = raw_line.strip().lstrip("﻿") if lineno == 1 else raw_line.strip()
            if not line or line.startswith("#"):
                continue
            kind, value = _parse_line(line)
            ref = f"expected:{source}:{lineno}"
            if not value:
                continue
            if not allow_short and _too_short(value):
                raise ConfigError(
                    f"{ref}: value too short or low-entropy (use allow_short to override)"
                )
            key = normalize(value, View.V2)
            if key in seen:
                continue
            seen.add(key)
            items.append(ExpectedValue(value=value, ref=ref, kind=kind))
            if len(items) > max_values:
                raise ConfigError("too many expected values")
        return cls(items, source)

    @classmethod
    def from_iterable(
        cls, values: Iterable[str], *, source: str = "list1", allow_short: bool = False
    ) -> ExpectedValues:
        """Build from strings. Each string is taken literally (no kind parsing)."""
        return cls.from_lines(("raw: " + v for v in values), source=source, allow_short=allow_short)

    @classmethod
    def from_file(
        cls,
        path: str | os.PathLike[str],
        *,
        source: str = "file1",
        allow_short: bool = False,
        max_values: int = 1_000_000,
    ) -> ExpectedValues:
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ConfigError("expected-values file is not valid UTF-8") from exc
        except OSError as exc:
            raise ConfigError("cannot read expected-values file") from exc
        return cls.from_lines(
            text.splitlines(), source=source, allow_short=allow_short, max_values=max_values
        )

    @classmethod
    def from_env(cls, var: str = ENV_VAR, *, allow_short: bool = False) -> ExpectedValues:
        path = os.environ.get(var)
        if not path:
            raise ConfigError(f"environment variable {var} is not set")
        return cls.from_file(path, source="env1", allow_short=allow_short)
