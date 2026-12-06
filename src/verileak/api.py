"""Public Python API."""

from __future__ import annotations

import os
from collections import deque
from collections.abc import Iterable, Sequence
from contextlib import nullcontext
from typing import TYPE_CHECKING, Any, Literal

from verileak.adapters import get_adapter
from verileak.budget import Limits
from verileak.detectors import Detector, default_detectors
from verileak.engine import Run, TargetContext
from verileak.errors import ConfigError, LeakDetected, LimitExceeded, VerificationIncomplete
from verileak.expected import ExpectedValues
from verileak.fingerprint import FingerprintKey
from verileak.loader import discover, read_bounded, sniff
from verileak.matching import Backend
from verileak.model import CoverageState, Report, Status
from verileak.policy import Policy
from verileak.worker import inspect_isolated

if TYPE_CHECKING:
    from concurrent.futures import Future

DetectorSpec = Literal["default", "none"] | Sequence[Detector]
Isolation = Literal["none", "process"]
#: Upper bound for parallel workers; each may use up to the memory limit.
MAX_JOBS = 64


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


def _inspect_file(run: Run, ctx: TargetContext, path: str) -> None:
    with ctx.channel("fs.name") as names:
        names.emit(path.replace("\\", "/"))
    try:
        data = read_bounded(path, run.limits.max_file_bytes)
    except LimitExceeded as exc:
        ctx.declare("file.content", CoverageState.NOT_INSPECTED_LIMIT)
        ctx.diagnose(f"limit.{exc.kind}")
        return
    except OSError as exc:
        ctx.declare("file.content", CoverageState.NOT_INSPECTED_ERROR)
        ctx.diagnose("io.read_failed", exc=exc)
        return
    fmt = sniff(data, path)
    adapter = get_adapter(fmt) if fmt else None
    if adapter is None:
        ctx.format = fmt
        ctx.declare("file.content", CoverageState.NOT_INSPECTED_UNSUPPORTED)
        return
    adapter(data, ctx)


_SKIPPED = {
    "symlink": ("fs.symlink", CoverageState.NOT_INSPECTED_UNSUPPORTED),
    "special": ("fs.special_file", CoverageState.NOT_INSPECTED_UNSUPPORTED),
    "loop": ("fs.directory_loop", CoverageState.NOT_INSPECTED_UNSUPPORTED),
    "missing": ("fs.missing", CoverageState.NOT_INSPECTED_ERROR),
}


def scan(
    targets: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
    *,
    expected: ExpectedValues | Iterable[str] | None = None,
    policy: Policy | None = None,
    limits: Limits | None = None,
    detectors: DetectorSpec = "default",
    follow_symlinks: bool = False,
    fingerprint_key: FingerprintKey | None = None,
    isolation: Isolation = "none",
    jobs: int = 1,
) -> Report:
    """Verify files and directories (recursively). Inputs are never modified.

    ``isolation="process"`` inspects each file in a separate worker process
    with a hard timeout and a memory limit (see docs/isolation.md). It needs
    ``detectors`` to be ``"default"`` or ``"none"``.

    ``jobs`` > 1 runs up to that many workers at the same time (process
    isolation only; each file still gets its own fresh process). The report
    lists targets in the same order as with ``jobs=1``.
    """
    paths = (
        [os.fspath(targets)]
        if isinstance(targets, (str, os.PathLike))
        else [os.fspath(t) for t in targets]
    )
    if not paths:
        raise ConfigError("no targets given")
    if isolation not in ("none", "process"):
        raise ConfigError("isolation must be 'none' or 'process'")
    if isolation == "process" and detectors not in ("default", "none"):
        raise ConfigError("isolation='process' supports only the built-in detector sets")
    if isinstance(jobs, bool) or not isinstance(jobs, int) or not 1 <= jobs <= MAX_JOBS:
        raise ConfigError(f"jobs must be an integer from 1 to {MAX_JOBS}")
    if jobs > 1 and isolation != "process":
        raise ConfigError("jobs > 1 needs isolation='process'")
    run = make_run(
        expected=expected,
        policy=policy,
        limits=limits,
        detectors=detectors,
        fingerprint_key=fingerprint_key,
    )

    def inspect(ctx: TargetContext, path: str) -> None:
        try:
            if isolation == "process":
                inspect_isolated(run, ctx, path, str(detectors))
            else:
                _inspect_file(run, ctx, path)
        except Exception as exc:  # noqa: BLE001 - any failure must fail closed (FC-1)
            # Keep findings made before the failure; the target cannot succeed.
            ctx.diagnose("error.engine", exc=exc)

    # Contexts are finished on this thread in discovery order. Worker threads
    # only wait for their process and fill their own context.
    pending: deque[tuple[TargetContext, Future[None] | None]] = deque()

    def finish_oldest() -> None:
        ctx, future = pending.popleft()
        if future is not None:
            future.result()  # inspect() never raises; re-raises only interpreter errors
        run.targets.append(ctx.finish(run.policy))

    pool_cm: Any = nullcontext(None)
    if jobs > 1:
        # Imported here: worker processes import this module and never need it.
        from concurrent.futures import ThreadPoolExecutor

        pool_cm = ThreadPoolExecutor(max_workers=jobs, thread_name_prefix="verileak")
    with pool_cm as pool:
        for found in discover(paths, follow_symlinks=follow_symlinks):
            ctx = run.context(found.path)
            if found.kind != "file":
                channel, state = _SKIPPED[found.kind]
                ctx.declare(channel, state)
                pending.append((ctx, None))
            elif jobs == 1:
                inspect(ctx, found.path)
                pending.append((ctx, None))
            else:
                pending.append((ctx, pool.submit(inspect, ctx, found.path)))
            # Bounded look-ahead: never more than 2 x jobs targets in memory.
            while len(pending) > 2 * jobs:
                finish_oldest()
        while pending:
            finish_oldest()
    return run.report()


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
