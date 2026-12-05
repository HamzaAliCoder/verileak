"""Status resolution: the fail-closed core of VeriLeak.

Given what a target produced, decide its status. The rules implement
FC-1, FC-2, FC-3, FC-5, FC-6 and FC-7 of the verification semantics:

* any active (not allowlisted) finding  -> LEAK_DETECTED
* any ERROR diagnostic or NOT_INSPECTED_ERROR coverage -> ERROR
* any limit, timeout, encryption, partial or pending coverage -> INCOMPLETE
* any unsupported coverage -> UNSUPPORTED
* empty coverage -> INCOMPLETE (nothing inspected cannot be success)
* otherwise -> NO_FINDINGS_WITHIN_SCOPE

Policy may accept specific non-error coverage gaps (FC-8). ERROR can never be
accepted.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from fnmatch import fnmatchcase

from verileak.model import (
    CoverageRecord,
    CoverageState,
    Diagnostic,
    Finding,
    Status,
    combine,
)

_INCOMPLETE_STATES = frozenset(
    {
        CoverageState.INSPECTED_PARTIAL,
        CoverageState.NOT_INSPECTED_LIMIT,
        CoverageState.NOT_INSPECTED_TIMEOUT,
        CoverageState.NOT_INSPECTED_ENCRYPTED,
        CoverageState.PENDING,
    }
)
_ACCEPTABLE_STATES = _INCOMPLETE_STATES - {CoverageState.PENDING} | {
    CoverageState.NOT_INSPECTED_UNSUPPORTED
}

#: Diagnostic codes with this prefix are fatal for the target.
ERROR_PREFIX = "error."


def apply_acceptance(
    coverage: Iterable[CoverageRecord], accept_incomplete: Sequence[str]
) -> tuple[CoverageRecord, ...]:
    """Mark accepted coverage gaps as EXCLUDED_BY_POLICY.

    ``accept_incomplete`` holds channel-ID glob patterns. Errors and pending
    records are never accepted.
    """
    out: list[CoverageRecord] = []
    for rec in coverage:
        if rec.state in _ACCEPTABLE_STATES and any(
            fnmatchcase(rec.location.channel, pat) for pat in accept_incomplete
        ):
            rec = CoverageRecord(rec.location, CoverageState.EXCLUDED_BY_POLICY, rec.paths)
        out.append(rec)
    return tuple(out)


def resolve(
    findings: Iterable[Finding],
    diagnostics: Iterable[Diagnostic],
    coverage: Iterable[CoverageRecord],
    children: Iterable[Status] = (),
    *,
    empty_allowed: bool = False,
) -> Status:
    """Resolve one target's status (children are combined by precedence)."""
    coverage = tuple(coverage)
    states = {rec.state for rec in coverage}
    own: Status
    if any(f.allowlisted_by is None for f in findings):
        own = Status.LEAK_DETECTED
    elif CoverageState.NOT_INSPECTED_ERROR in states or any(
        d.code.startswith(ERROR_PREFIX) for d in diagnostics
    ):
        own = Status.ERROR
    elif states & _INCOMPLETE_STATES:
        own = Status.INCOMPLETE
    elif CoverageState.NOT_INSPECTED_UNSUPPORTED in states:
        own = Status.UNSUPPORTED
    elif not coverage and not empty_allowed:
        own = Status.INCOMPLETE
    elif coverage and states <= {CoverageState.EXCLUDED_BY_POLICY} and not empty_allowed:
        # Everything was excluded: nothing at all was inspected.
        own = Status.INCOMPLETE
    else:
        own = Status.NO_FINDINGS_WITHIN_SCOPE
    return combine([own, *children])
