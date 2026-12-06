"""pytest integration: assert that generated files do not contain given values.

Enable it explicitly (it is not loaded automatically), either on the command
line or in a ``conftest.py``::

    pytest -p verileak.pytest_plugin
    # or, in conftest.py:
    pytest_plugins = ["verileak.pytest_plugin"]

Then use the ``verileak`` fixture::

    def test_export_has_no_customer_data(tmp_path, verileak):
        pdf = render_invoice(customer=FAKE_CUSTOMER, out=tmp_path)
        verileak.assert_absent(pdf, values=[FAKE_CUSTOMER.name, FAKE_CUSTOMER.iban])

``assert_absent`` fails unless the status is ``NO_FINDINGS_WITHIN_SCOPE``:
a leak fails, and so does anything that could not be fully inspected
(unsupported, incomplete, error), unless the test accepts specific channels
with ``accept_incomplete``. The failure message lists statuses, channel IDs
and value references, never values, and is raised without a traceback so
that pytest does not print local variables.

Options (``pytest.ini`` / ``pyproject.toml``):

* ``verileak_isolation`` = ``none`` (default) or ``process``.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from verileak.model import Report

PathLike = str | os.PathLike[str]


def _summary(report: Report) -> str:
    lines = [f"VeriLeak status: {report.status.value} (expected NO_FINDINGS_WITHIN_SCOPE)"]
    for f in report.findings:
        if f.allowlisted_by:
            continue
        loc = f.location
        lines.append(f"  leak: {f.ref} in {loc.target} :: {loc.channel} {loc.instance}".rstrip())
    stack = list(report.targets)
    while stack:
        t = stack.pop()
        stack.extend(t.children)
        for c in t.coverage:
            if c.state.value not in ("INSPECTED", "EXCLUDED_BY_POLICY"):
                loc = c.location
                lines.append(f"  not inspected ({c.state.value}): {loc.target} :: {loc.channel}")
        for d in t.diagnostics:
            lines.append(f"  diagnostic: {d.code} in {t.target}")
    return "\n".join(lines)


@dataclass
class VeriLeakFixture:
    """Helper returned by the ``verileak`` fixture."""

    isolation: str = "none"
    reports: list[Report] = field(default_factory=list)

    def scan(
        self,
        paths: PathLike | Iterable[PathLike],
        values: Sequence[str],
        *,
        accept_incomplete: Sequence[str] = (),
        detectors: str = "none",
    ) -> Report:
        """Run VeriLeak and return the report (no assertion)."""
        from verileak import Policy, scan

        report = scan(
            paths,
            expected=list(values),
            policy=Policy(accept_incomplete=tuple(accept_incomplete)),
            detectors=detectors,  # type: ignore[arg-type]
            isolation=self.isolation,  # type: ignore[arg-type]
        )
        self.reports.append(report)
        return report

    def assert_absent(
        self,
        paths: PathLike | Iterable[PathLike],
        values: Sequence[str],
        *,
        accept_incomplete: Sequence[str] = (),
        detectors: str = "none",
    ) -> Report:
        """Fail the test unless no value is found and everything was inspected."""
        from verileak import Status

        if not values:
            pytest.fail("assert_absent needs at least one value", pytrace=False)
        report = self.scan(paths, values, accept_incomplete=accept_incomplete, detectors=detectors)
        if report.status is not Status.NO_FINDINGS_WITHIN_SCOPE:
            message = _summary(report)
            # Defence in depth: the message is built from sanitised locations,
            # but it is checked against the values before it is shown.
            if report.guard is not None and report.guard.contains_guarded(message):
                message = f"VeriLeak status: {report.status.value} (details withheld)"
            pytest.fail(message, pytrace=False)
        return report


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addini(
        "verileak_isolation",
        "VeriLeak isolation for the verileak fixture: none (default) or process",
        default="none",
    )


@pytest.fixture
def verileak(request: pytest.FixtureRequest) -> Any:
    """Check generated files for values that must not be present."""
    isolation = str(request.config.getini("verileak_isolation") or "none")
    if isolation not in ("none", "process"):
        raise pytest.UsageError("verileak_isolation must be 'none' or 'process'")
    return VeriLeakFixture(isolation=isolation)
