"""Unit tests for status resolution (fail-closed rules)."""

from __future__ import annotations

import pytest

from verileak.model import (
    CoverageRecord,
    CoverageState,
    Diagnostic,
    EvidenceClass,
    Finding,
    Location,
    Status,
    View,
    combine,
)
from verileak.status import apply_acceptance, resolve

LOC = Location("doc.txt", "text.body")


def cov(state: CoverageState, channel: str = "text.body") -> CoverageRecord:
    return CoverageRecord(Location("doc.txt", channel), state)


def finding(allowlisted_by: str | None = None) -> Finding:
    return Finding(
        rule="known-value",
        evidence_class=EvidenceClass.KNOWN_EXACT,
        entity_type=None,
        location=LOC,
        view=View.V0,
        ref="expected:1:1",
        severity="high",
        allowlisted_by=allowlisted_by,
    )


def test_inspected_without_findings_is_no_findings_within_scope() -> None:
    assert resolve([], [], [cov(CoverageState.INSPECTED)]) is Status.NO_FINDINGS_WITHIN_SCOPE


def test_finding_wins_over_everything() -> None:
    status = resolve(
        [finding()],
        [Diagnostic("error.adapter")],
        [cov(CoverageState.NOT_INSPECTED_ERROR)],
        [Status.ERROR],
    )
    assert status is Status.LEAK_DETECTED


def test_allowlisted_finding_does_not_count() -> None:
    status = resolve([finding("allow#1")], [], [cov(CoverageState.INSPECTED)])
    assert status is Status.NO_FINDINGS_WITHIN_SCOPE


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (CoverageState.NOT_INSPECTED_ERROR, Status.ERROR),
        (CoverageState.NOT_INSPECTED_LIMIT, Status.INCOMPLETE),
        (CoverageState.NOT_INSPECTED_TIMEOUT, Status.INCOMPLETE),
        (CoverageState.NOT_INSPECTED_ENCRYPTED, Status.INCOMPLETE),
        (CoverageState.INSPECTED_PARTIAL, Status.INCOMPLETE),
        (CoverageState.PENDING, Status.INCOMPLETE),
        (CoverageState.NOT_INSPECTED_UNSUPPORTED, Status.UNSUPPORTED),
    ],
)
def test_any_gap_prevents_success(state: CoverageState, expected: Status) -> None:
    records = [cov(CoverageState.INSPECTED), cov(state, "other.channel")]
    assert resolve([], [], records) is expected


def test_error_diagnostic_is_error() -> None:
    assert resolve([], [Diagnostic("error.engine")], [cov(CoverageState.INSPECTED)]) is Status.ERROR


def test_non_error_diagnostic_is_not_fatal() -> None:
    status = resolve([], [Diagnostic("warn.decode_fallback")], [cov(CoverageState.INSPECTED)])
    assert status is Status.NO_FINDINGS_WITHIN_SCOPE


def test_empty_coverage_is_incomplete_fc7() -> None:
    assert resolve([], [], []) is Status.INCOMPLETE


def test_empty_coverage_allowed_when_format_permits() -> None:
    assert resolve([], [], [], empty_allowed=True) is Status.NO_FINDINGS_WITHIN_SCOPE


def test_all_excluded_is_incomplete() -> None:
    assert resolve([], [], [cov(CoverageState.EXCLUDED_BY_POLICY)]) is Status.INCOMPLETE


def test_children_propagate() -> None:
    status = resolve([], [], [cov(CoverageState.INSPECTED)], [Status.UNSUPPORTED])
    assert status is Status.UNSUPPORTED


def test_acceptance_marks_matching_channels_only() -> None:
    records = [
        cov(CoverageState.NOT_INSPECTED_UNSUPPORTED, "pdf.rev.page.image"),
        cov(CoverageState.NOT_INSPECTED_LIMIT, "pdf.rev.page.text"),
        cov(CoverageState.INSPECTED, "pdf.rev.info"),
    ]
    out = apply_acceptance(records, ["pdf.rev.page.image"])
    assert [r.state for r in out] == [
        CoverageState.EXCLUDED_BY_POLICY,
        CoverageState.NOT_INSPECTED_LIMIT,
        CoverageState.INSPECTED,
    ]
    assert resolve([], [], out) is Status.INCOMPLETE


@pytest.mark.parametrize("state", [CoverageState.NOT_INSPECTED_ERROR, CoverageState.PENDING])
def test_errors_and_pending_can_never_be_accepted(state: CoverageState) -> None:
    out = apply_acceptance([cov(state)], ["*"])
    assert out[0].state is state


def test_combine_empty_is_incomplete() -> None:
    assert combine([]) is Status.INCOMPLETE


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (Status.NO_FINDINGS_WITHIN_SCOPE, 0),
        (Status.LEAK_DETECTED, 1),
        (Status.INCOMPLETE, 2),
        (Status.UNSUPPORTED, 2),
        (Status.ERROR, 3),
    ],
)
def test_exit_codes(status: Status, code: int) -> None:
    assert status.exit_code == code


def test_no_clean_or_safe_state_exists() -> None:
    names = {s.name for s in Status} | {s.value for s in Status}
    assert not names & {"CLEAN", "SAFE", "PASS", "OK"}
