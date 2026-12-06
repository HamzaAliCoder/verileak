"""Verification result model.

Findings, observations, diagnostics and coverage records are separate types on
purpose. A finding means "a sensitive value is present". A coverage record says
what was (or was not) inspected. Mixing them is how a verifier ends up
reporting "clean" when it simply did not look.

No type in this module ever holds a sensitive value. Values are referenced by
``ref`` (an expected-value source reference or a keyed fingerprint).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal


class Status(StrEnum):
    """Result state of a target or a whole run.

    There is deliberately no CLEAN or SAFE state. The best possible result is
    ``NO_FINDINGS_WITHIN_SCOPE``, which is only meaningful together with the
    coverage record.
    """

    LEAK_DETECTED = "LEAK_DETECTED"
    ERROR = "ERROR"
    INCOMPLETE = "INCOMPLETE"
    UNSUPPORTED = "UNSUPPORTED"
    NO_FINDINGS_WITHIN_SCOPE = "NO_FINDINGS_WITHIN_SCOPE"

    @property
    def precedence(self) -> int:
        """Higher wins when combining results (LEAK_DETECTED is highest)."""
        return _PRECEDENCE[self]

    @property
    def exit_code(self) -> int:
        return _EXIT_CODES[self]


_PRECEDENCE = {
    Status.LEAK_DETECTED: 4,
    Status.ERROR: 3,
    Status.INCOMPLETE: 2,
    Status.UNSUPPORTED: 1,
    Status.NO_FINDINGS_WITHIN_SCOPE: 0,
}

_EXIT_CODES = {
    Status.NO_FINDINGS_WITHIN_SCOPE: 0,
    Status.LEAK_DETECTED: 1,
    Status.INCOMPLETE: 2,
    Status.UNSUPPORTED: 2,
    Status.ERROR: 3,
}

EXIT_USAGE = 64


def combine(statuses: list[Status] | tuple[Status, ...]) -> Status:
    """Combine statuses by precedence. An empty sequence cannot succeed."""
    if not statuses:
        return Status.INCOMPLETE
    return max(statuses, key=lambda s: s.precedence)


class EvidenceClass(StrEnum):
    KNOWN_EXACT = "KNOWN_EXACT"
    KNOWN_NORMALIZED = "KNOWN_NORMALIZED"
    #: Found only after mapping look-alike characters (view V4).
    KNOWN_CONFUSABLE = "KNOWN_CONFUSABLE"
    DETECTED_VALIDATED = "DETECTED_VALIDATED"
    DETECTED_FORMAT = "DETECTED_FORMAT"
    DETECTED_CONTEXT = "DETECTED_CONTEXT"
    DETECTED_MODEL = "DETECTED_MODEL"


class CoverageState(StrEnum):
    INSPECTED = "INSPECTED"
    INSPECTED_PARTIAL = "INSPECTED_PARTIAL"
    NOT_INSPECTED_UNSUPPORTED = "NOT_INSPECTED_UNSUPPORTED"
    NOT_INSPECTED_ENCRYPTED = "NOT_INSPECTED_ENCRYPTED"
    NOT_INSPECTED_LIMIT = "NOT_INSPECTED_LIMIT"
    NOT_INSPECTED_ERROR = "NOT_INSPECTED_ERROR"
    NOT_INSPECTED_TIMEOUT = "NOT_INSPECTED_TIMEOUT"
    EXCLUDED_BY_POLICY = "EXCLUDED_BY_POLICY"
    #: Declared by discovery but not yet inspected. Never valid in a final report.
    PENDING = "PENDING"


class View(StrEnum):
    """Normalisation views, from strictest (V0) to most permissive (V4)."""

    V0 = "V0"  # raw
    V1 = "V1"  # NFKC + casefold
    V2 = "V2"  # V1 + default-ignorables removed + whitespace collapsed
    V3 = "V3"  # V2 + digits of any script to ASCII + separators dropped
    V4 = "V4"  # V3 + Unicode confusables mapped to their prototype (UTS #39)

    @property
    def rank(self) -> int:
        return int(self.value[1])


Severity = Literal["high", "medium", "low"]


@dataclass(frozen=True, slots=True)
class Location:
    """Where something was found. Display strings are sanitised before output."""

    target: str
    channel: str
    instance: str = ""
    revisions: tuple[int, ...] = ()
    in_latest: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "target": self.target,
            "channel": self.channel,
            "instance": self.instance,
        }
        if self.revisions:
            out["revisions"] = list(self.revisions)
        if self.in_latest is not None:
            out["in_latest"] = self.in_latest
        return out


@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    evidence_class: EvidenceClass
    entity_type: str | None
    location: Location
    view: View
    ref: str
    severity: Severity
    seen_by: tuple[str, ...] = ()
    allowlisted_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "evidence_class": self.evidence_class.value,
            "entity_type": self.entity_type,
            "location": self.location.to_dict(),
            "view": self.view.value,
            "ref": self.ref,
            "severity": self.severity,
            "seen_by": list(self.seen_by),
            "allowlisted_by": self.allowlisted_by,
        }


@dataclass(frozen=True, slots=True)
class Observation:
    """A fact worth knowing that is not itself a leak (e.g. superseded revisions)."""

    id: str
    location: Location
    detail_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "location": self.location.to_dict(), "detail": self.detail_code}


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """A problem during processing. Never carries exception messages (they may quote content)."""

    code: str
    location: Location | None = None
    exception_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "location": self.location.to_dict() if self.location else None,
            "exception_type": self.exception_type,
        }


@dataclass(frozen=True, slots=True)
class CoverageRecord:
    location: Location
    state: CoverageState
    paths: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "location": self.location.to_dict(),
            "state": self.state.value,
            "paths": list(self.paths),
        }


@dataclass(frozen=True, slots=True)
class TargetReport:
    target: str
    format: str | None
    status: Status
    findings: tuple[Finding, ...] = ()
    observations: tuple[Observation, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()
    coverage: tuple[CoverageRecord, ...] = ()
    children: tuple[TargetReport, ...] = ()

    def iter_findings(self) -> tuple[Finding, ...]:
        out = list(self.findings)
        for child in self.children:
            out.extend(child.iter_findings())
        return tuple(out)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "format": self.format,
            "status": self.status.value,
            "findings": [f.to_dict() for f in self.findings],
            "observations": [o.to_dict() for o in self.observations],
            "diagnostics": [d.to_dict() for d in self.diagnostics],
            "coverage": [c.to_dict() for c in self.coverage],
            "children": [c.to_dict() for c in self.children],
        }


REPORT_SCHEMA = "verileak-report/1"


@dataclass(frozen=True, slots=True)
class Report:
    tool_version: str
    status: Status
    targets: tuple[TargetReport, ...]
    started_utc: str
    duration_s: float
    policy_summary: dict[str, Any] = field(default_factory=dict)
    limits: dict[str, Any] = field(default_factory=dict)
    schema: str = REPORT_SCHEMA
    #: Output guard of the run (holds sensitive values in memory; never serialised).
    guard: Any = field(default=None, repr=False, compare=False)

    @property
    def findings(self) -> tuple[Finding, ...]:
        out: list[Finding] = []
        for t in self.targets:
            out.extend(t.iter_findings())
        return tuple(out)

    def exit_code(self) -> int:
        return self.status.exit_code

    def to_json(self) -> str:
        """Serialise to JSON through the output guard (raises OutputGuardError)."""
        from verileak.report import render_json  # local import avoids a cycle

        return render_json(self)

    def to_text(self, *, color: bool = False) -> str:
        """Render the human-readable report through the output guard."""
        from verileak.report import render_text

        return render_text(self, color=color)

    def to_sarif(self) -> str:
        """Serialise to SARIF 2.1.0 through the output guard."""
        from verileak.sarif import render_sarif

        return render_sarif(self)

    def write_json(self, path: str) -> None:
        """Write JSON to a new file. Nothing is written if the guard trips.

        The file must not exist (mode ``x``): reports never overwrite files.
        """
        data = self.to_json()
        with open(path, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(data)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "tool_version": self.tool_version,
            "status": self.status.value,
            "started_utc": self.started_utc,
            "duration_s": round(self.duration_s, 6),
            "policy": self.policy_summary,
            "limits": self.limits,
            "targets": [t.to_dict() for t in self.targets],
        }
