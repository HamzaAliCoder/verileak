"""Shared invariants for fuzzing the document adapters.

Every input, however broken, must satisfy:

1. ``scan()`` returns a report; no exception escapes;
2. the report renders as text, JSON and SARIF without tripping the output
   guard, and none of them contains the planted value;
3. ``NO_FINDINGS_WITHIN_SCOPE`` is only reported when every coverage record
   is ``INSPECTED`` (or accepted) and there is no error diagnostic, i.e. a
   failed or partial parse never turns into success;
4. a single file finishes within a generous bound (the in-process deadline
   is cooperative; process isolation is tested separately).
"""

from __future__ import annotations

import time
from pathlib import Path

from verileak import Limits, scan
from verileak.model import CoverageState, Report, Status, TargetReport

#: Fictional value planted in the seed documents.
VALUE = "Torvel Ashgrove"
LIMITS = Limits(
    max_file_bytes=4 * 1024 * 1024,
    max_decompressed_bytes_per_target=32 * 1024 * 1024,
    max_decompressed_bytes_per_stream=8 * 1024 * 1024,
    timeout_seconds_per_target=10.0,
)
MAX_SECONDS = 30.0
_OK_STATES = {CoverageState.INSPECTED, CoverageState.EXCLUDED_BY_POLICY}


def _all_targets(report: Report) -> list[TargetReport]:
    out: list[TargetReport] = []
    stack = list(report.targets)
    while stack:
        t = stack.pop()
        out.append(t)
        stack.extend(t.children)
    return out


def check(data: bytes, suffix: str, tmp: Path) -> Report:
    path = tmp / f"fuzz{suffix}"
    path.write_bytes(data)
    start = time.perf_counter()
    report = scan(str(path), expected=[VALUE], limits=LIMITS, detectors="none")
    elapsed = time.perf_counter() - start
    assert elapsed < MAX_SECONDS, f"took {elapsed:.1f} s"
    assert report.status in set(Status)
    for rendered in (report.to_text(), report.to_json(), report.to_sarif()):
        assert VALUE.casefold() not in rendered.casefold()
    if report.status is Status.NO_FINDINGS_WITHIN_SCOPE:
        for t in _all_targets(report):
            assert all(c.state in _OK_STATES for c in t.coverage), t.target
            assert not any(d.code.startswith("error.") for d in t.diagnostics)
            assert t.coverage, "success without any inspected channel"
    return report
