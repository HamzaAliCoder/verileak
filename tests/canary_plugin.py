"""PRIV-GUARD-ALL: fail the session if any canary appears in captured output.

Every test's captured stdout, stderr and log records are checked with
VeriLeak's own output guard (V0-V2 views, so case, width and zero-width
variants are caught too). Tests that print a canary on purpose must be marked
``allow_canary_output``.

VeriLeak is imported lazily so that coverage measurement starts first.
"""

from __future__ import annotations

from typing import Any

import pytest

_STATE: dict[str, Any] = {"guard": None, "violations": []}


def _guard() -> Any:
    if _STATE["guard"] is None:
        from verileak.guard import OutputGuard

        from canaries import ALL

        _STATE["guard"] = OutputGuard(ALL)
    return _STATE["guard"]


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "allow_canary_output: the test prints canary values on purpose"
    )


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if "allow_canary_output" in report.keywords:
        return
    text = "\n".join(content for _, content in report.sections)
    if text and _guard().contains_guarded(text):
        _STATE["violations"].append(f"{report.nodeid} ({report.when})")


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    violations = _STATE["violations"]
    if violations:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_line("PRIV-GUARD-ALL: canary value in captured output of:", red=True)
            for v in violations:
                reporter.write_line(f"  {v}", red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
