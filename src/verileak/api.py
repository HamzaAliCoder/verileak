"""Public Python API."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Literal

from verileak.budget import Limits
from verileak.detectors import Detector, default_detectors
from verileak.engine import Run
from verileak.errors import ConfigError, LeakDetected, VerificationIncomplete
from verileak.expected import ExpectedValues
from verileak.fingerprint import FingerprintKey
from verileak.matching import Backend
from verileak.model import Report, Status
from verileak.policy import Policy

DetectorSpec = Literal["default", "none"] | Sequence[Detector]


def _detectors(spec: DetectorSpec) -> list[Detector]:
    if spec == "default":
        return default_detectors()
    if spec == "none":
        return []
    if isinstance(spec, str):
        raise ConfigError("detectors must be 'default', 'none' or a list of detectors")
    return list(spec)


def _expected(expected: ExpectedValues | Iterable[str] | None) -> ExpectedValues | None:
    if expected is None or isinstance(expected, ExpectedValues):
        return expected
    if isinstance(expected, str):
        raise ConfigError("expected must be an ExpectedValues or an iterable of strings")
    return ExpectedValues.from_iterable(expected)


def make_run(
    *,
    expected: ExpectedValues | Iterable[str] | None = None,
    policy: Policy | None = None,
    limits: Limits | None = None,
    detectors: DetectorSpec = "default",
    fingerprint_key: FingerprintKey | None = None,
    backend: Backend = "auto",
) -> Run:
    return Run(
        expected=_expected(expected),
        detectors=_detectors(detectors),
        policy=policy,
        limits=limits,
        fingerprint_key=fingerprint_key,
        backend=backend,
    )


def scan_text(
    text: str,
    *,
    expected: ExpectedValues | Iterable[str] | None = None,
    channel: str = "text.body",
    name: str = "<text>",
    policy: Policy | None = None,
    limits: Limits | None = None,
    detectors: DetectorSpec = "default",
) -> Report:
    """Verify an in-memory string (e.g. an LLM response or an API payload)."""
    run = make_run(expected=expected, policy=policy, limits=limits, detectors=detectors)
    for ctx in run.iter_contexts([name]):
        ctx.format = "text"
        with ctx.channel(channel) as ch:
            ch.emit(text)
    return run.report()


def raise_for_status(report: Report, *, accept: Iterable[Status] = ()) -> Report:
    """Raise LeakDetected or VerificationIncomplete unless the status is acceptable."""
    accepted = {Status.NO_FINDINGS_WITHIN_SCOPE, *accept}
    if report.status is Status.LEAK_DETECTED:
        raise LeakDetected(report)
    if report.status not in accepted:
        raise VerificationIncomplete(report)
    return report
