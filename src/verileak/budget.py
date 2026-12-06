"""Resource limits and per-target budgets (fail closed when exhausted)."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any

from verileak.errors import LimitExceeded, TargetTimeout

MiB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class Limits:
    """Resource limits. Defaults are conservative proposals, to be calibrated."""

    max_file_bytes: int = 100 * MiB
    max_decompressed_bytes_per_target: int = 512 * MiB
    max_decompressed_bytes_per_stream: int = 64 * MiB
    max_text_chars_per_surface: int = 64 * MiB
    max_surfaces_per_target: int = 1_000_000
    max_pdf_objects: int = 1_000_000
    max_pdf_revisions: int = 64
    max_json_depth: int = 256
    max_xml_depth: int = 512
    max_archive_entries: int = 10_000
    #: How deep embedded documents are followed (a file inside a file inside ...).
    max_nesting_depth: int = 3
    max_csv_field_chars: int = 16 * MiB
    max_expected_values: int = 1_000_000
    timeout_seconds_per_target: float = 60.0
    #: Memory limit of an isolated worker process (enforced on Windows and Linux).
    max_worker_memory_bytes: int = 2048 * MiB

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if value <= 0:
                raise ValueError(f"limit {name} must be positive")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Budget:
    """Tracks consumption for one target and raises when a limit is hit."""

    __slots__ = ("_clock", "_deadline", "_decompressed", "_surfaces", "limits")

    def __init__(self, limits: Limits, *, clock: Any = time.monotonic) -> None:
        self.limits = limits
        self._clock = clock
        self._deadline = clock() + limits.timeout_seconds_per_target
        self._decompressed = 0
        self._surfaces = 0

    def check_time(self) -> None:
        if self._clock() > self._deadline:
            raise TargetTimeout

    def charge_decompressed(self, nbytes: int) -> None:
        if nbytes > self.limits.max_decompressed_bytes_per_stream:
            raise LimitExceeded("decompressed_bytes_per_stream")
        self._decompressed += nbytes
        if self._decompressed > self.limits.max_decompressed_bytes_per_target:
            raise LimitExceeded("decompressed_bytes_per_target")

    def charge_surface(self, nchars: int) -> None:
        self.check_time()
        if nchars > self.limits.max_text_chars_per_surface:
            raise LimitExceeded("text_chars_per_surface")
        self._surfaces += 1
        if self._surfaces > self.limits.max_surfaces_per_target:
            raise LimitExceeded("surfaces_per_target")
