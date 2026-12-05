"""PROP-STATUS-1: no combination with an uninspected required channel succeeds."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from verileak.model import CoverageRecord, CoverageState, Location, Status
from verileak.status import apply_acceptance, resolve

states = st.sampled_from(list(CoverageState))
channels = st.sampled_from(["text.body", "json.key", "pdf.rev.info", "pdf.rev.page.image"])
records = st.lists(
    st.builds(lambda s, c: CoverageRecord(Location("t", c), s), states, channels), max_size=8
)
child_statuses = st.lists(st.sampled_from(list(Status)), max_size=4)


@given(records, child_statuses)
def test_success_requires_full_inspection(recs: list[CoverageRecord], kids: list[Status]) -> None:
    status = resolve([], [], recs, kids)
    if status is Status.NO_FINDINGS_WITHIN_SCOPE:
        assert recs
        assert all(
            r.state in (CoverageState.INSPECTED, CoverageState.EXCLUDED_BY_POLICY) for r in recs
        )
        assert any(r.state is CoverageState.INSPECTED for r in recs)
        assert all(k is Status.NO_FINDINGS_WITHIN_SCOPE for k in kids)


@given(records, st.lists(channels, max_size=3))
def test_acceptance_never_hides_errors(recs: list[CoverageRecord], accepted: list[str]) -> None:
    out = apply_acceptance(recs, accepted)
    before = sum(r.state is CoverageState.NOT_INSPECTED_ERROR for r in recs)
    after = sum(r.state is CoverageState.NOT_INSPECTED_ERROR for r in out)
    assert before == after
    if before:
        assert resolve([], [], out) is Status.ERROR


@given(child_statuses)
def test_result_is_at_least_as_severe_as_children(kids: list[Status]) -> None:
    status = resolve([], [], [CoverageRecord(Location("t", "c"), CoverageState.INSPECTED)], kids)
    assert all(status.precedence >= k.precedence for k in kids)
