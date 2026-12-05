"""Exception types.

Messages are fixed templates and codes only. They never include file content
or sensitive values, because exception text often ends up in CI logs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from verileak.model import Report


class VerileakError(Exception):
    """Base class for all VeriLeak errors."""


class ConfigError(VerileakError):
    """Invalid configuration or usage (CLI exit code 64)."""


class OutputGuardError(VerileakError):
    """A serialised output contained a guarded value; nothing was written."""

    def __init__(self) -> None:
        super().__init__("output guard blocked a report containing a guarded value")


class LimitExceeded(VerileakError):
    """A resource budget was exhausted. ``kind`` names the limit."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"limit exceeded: {kind}")
        self.kind = kind


class TargetTimeout(LimitExceeded):
    def __init__(self) -> None:
        super().__init__("timeout")


class _ReportError(VerileakError):
    def __init__(self, report: Report, message: str) -> None:
        super().__init__(message)
        self.report = report


class LeakDetected(_ReportError):
    def __init__(self, report: Report) -> None:
        super().__init__(report, f"LEAK_DETECTED: {len(report.findings)} finding(s)")


class VerificationIncomplete(_ReportError):
    def __init__(self, report: Report) -> None:
        super().__init__(report, f"{report.status.value}: verification did not complete")
