"""Inspect one file in a separate, bounded worker process.

Why: parsers of untrusted documents can hang, allocate without bound or crash.
A cooperative deadline (``Budget.check_time``) cannot stop a parser that is
stuck inside one call. The worker process can be killed.

Design (see docs/isolation.md):

* The worker is a fresh interpreter started with ``-I -S`` and a minimal
  environment. Nothing sensitive is passed on the command line: the job,
  including expected values and the fingerprint key, is written to its stdin.
* The result comes back as JSON on stdout and is validated field by field.
  Nothing is unpickled. A result that does not validate fails closed.
* Hard wall-clock timeout: the worker is killed at the target timeout plus a
  grace period, and the target is ``NOT_INSPECTED_TIMEOUT``.
* Memory: on Windows a Job Object limits process memory, allows no child
  processes and kills the worker when the handle closes. On Linux the worker
  sets ``RLIMIT_AS``. macOS does not enforce ``RLIMIT_AS``; there the parent
  polls the worker's physical footprint and kills it above the limit. That is
  weaker than a kernel limit (a spike between two polls is not seen), so it
  is reported as the observation ``worker.memory_limit_polled``. If polling
  is unavailable, ``worker.memory_limit_unenforced`` is reported.
* Core dumps are disabled in the worker (``RLIMIT_CORE = 0``) where the
  platform supports it, so expected values cannot end up in a dump file.
* The worker's stderr is discarded: messages from libraries may quote
  document content.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from verileak.engine import Run, TargetContext
from verileak.model import (
    CoverageRecord,
    CoverageState,
    Diagnostic,
    EvidenceClass,
    Finding,
    Location,
    Observation,
    Status,
    TargetReport,
    View,
)

PROTOCOL = 1
GRACE_SECONDS = 5.0
MAX_RESULT_BYTES = 256 * 1024 * 1024
MAX_CHILD_DEPTH = 32
EXIT_OK = 0
EXIT_BAD_JOB = 70
#: Interval of the memory watchdog where the OS limit is not enforced (macOS).
POLL_SECONDS = 0.05

_BOOTSTRAP = (
    "import sys,json;"
    "sys.path[:0]=json.loads(sys.stdin.buffer.readline());"
    "from verileak._worker import main;main()"
)
_ENV_KEEP = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")


class WorkerProtocolError(Exception):
    """The worker's output did not validate."""


# --- parent side -------------------------------------------------------------


def _interpreter() -> str:
    # On Windows a venv's python.exe is a launcher that starts a second
    # process; the base interpreter is started directly so that the Job
    # Object covers the process that parses the file.
    if os.name == "nt":
        return getattr(sys, "_base_executable", None) or sys.executable
    return sys.executable


def _child_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() in _ENV_KEEP}


def _job(run: Run, ctx: TargetContext, path: str, detectors: str) -> dict[str, Any]:
    return {
        "v": PROTOCOL,
        "path": path,
        "display": ctx.display,
        "detectors": detectors,
        "limits": run.limits.to_dict(),
        "fp_key": run.fp_key.material().hex(),
        "fp_stable": run.fp_key.stable,
        "expected_source": run.expected.source if run.expected else None,
        "expected": [
            {"value": e.value, "ref": e.ref, "kind": e.kind, "boundary": e.boundary}
            for e in run.expected or ()
        ],
    }


def _search_path() -> list[str]:
    return [p for p in sys.path if p and os.path.isabs(p)]


Probe = Callable[[int], int | None]


def _memory_probe() -> Probe | None:
    """Footprint probe for platforms whose kernel does not enforce the limit."""
    if sys.platform != "darwin":
        return None
    from verileak import _macmem

    return _macmem.footprint_probe()


class _MemoryWatchdog:
    """Poll a worker's memory and kill it above the limit (best effort)."""

    def __init__(self, proc: subprocess.Popen[bytes], probe: Probe, limit: int) -> None:
        self.proc = proc
        self.probe = probe
        self.limit = limit
        self.exceeded = False
        self.working = False  # at least one successful reading
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="verileak-memwatch", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set() and self.proc.poll() is None:
            used = self.probe(self.proc.pid)
            if used is not None:
                self.working = True
                if used > self.limit:
                    self.exceeded = True
                    _kill(self.proc)
                    return
            self._stop.wait(POLL_SECONDS)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()


def _mark_polled(report: TargetReport) -> TargetReport:
    observations = tuple(
        replace(o, id="worker.memory_limit_polled")
        if o.id == "worker.memory_limit_unenforced"
        else o
        for o in report.observations
    )
    return replace(report, observations=observations)


def inspect_isolated(run: Run, ctx: TargetContext, path: str, detectors: str) -> None:
    """Inspect ``path`` in a worker process and merge the result into ``ctx``."""
    limits = run.limits
    popen_kw: dict[str, Any] = {}
    if sys.platform == "win32":
        popen_kw["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        popen_kw["start_new_session"] = True
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell, no document data
        [_interpreter(), "-I", "-S", "-c", _BOOTSTRAP],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=_child_env(),
        **popen_kw,
    )
    job_handle = None
    watchdog = None
    try:
        if sys.platform == "win32":
            from verileak import _winjob

            # Assigned before the job is written: the worker reads its job
            # first, so no document byte is parsed outside the Job Object.
            job_handle = _winjob.confine(proc, limits.max_worker_memory_bytes)
        probe = _memory_probe()
        if probe is not None:
            watchdog = _MemoryWatchdog(proc, probe, limits.max_worker_memory_bytes)
        payload = (
            json.dumps(_search_path()).encode()
            + b"\n"
            + json.dumps(_job(run, ctx, path, detectors)).encode()
        )
        try:
            out, _ = proc.communicate(
                payload, timeout=limits.timeout_seconds_per_target + GRACE_SECONDS
            )
        except subprocess.TimeoutExpired:
            _kill(proc)
            proc.communicate()
            ctx.declare("worker", CoverageState.NOT_INSPECTED_TIMEOUT)
            ctx.diagnose("limit.timeout_hard")
            return
    finally:
        if watchdog is not None:
            watchdog.stop()
        if job_handle is not None:
            from verileak import _winjob

            _winjob.close(job_handle)
    if watchdog is not None and watchdog.exceeded:
        ctx.declare("worker", CoverageState.NOT_INSPECTED_ERROR)
        ctx.diagnose("limit.memory_polled")
        return
    if proc.returncode != EXIT_OK:
        ctx.declare("worker", CoverageState.NOT_INSPECTED_ERROR)
        ctx.diagnose("error.worker_exit", exc=None)
        ctx.observe("worker.exit_code", detail=str(proc.returncode))
        return
    try:
        result = parse_result(out, ctx.display)
    except WorkerProtocolError:
        ctx.declare("worker", CoverageState.NOT_INSPECTED_ERROR)
        ctx.diagnose("error.worker_protocol")
        return
    if watchdog is not None and watchdog.working:
        result = _mark_polled(result)
    ctx.absorb(result)


def _kill(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        proc.kill()  # the Job Object also kills anything left in the job
        return
    with contextlib.suppress(ProcessLookupError):  # already gone
        os.killpg(proc.pid, signal.SIGKILL)


# --- validation of the worker's result ----------------------------------------


def _str(d: dict[str, Any], key: str, *, optional: bool = False) -> Any:
    value = d.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise WorkerProtocolError(key)
    return value


def _location(d: Any, display: str) -> Location:
    if not isinstance(d, dict):
        raise WorkerProtocolError("location")
    revisions = d.get("revisions", [])
    in_latest = d.get("in_latest")
    if not isinstance(revisions, list) or not all(
        isinstance(r, int) and not isinstance(r, bool) and r >= 0 for r in revisions
    ):
        raise WorkerProtocolError("revisions")
    if in_latest is not None and not isinstance(in_latest, bool):
        raise WorkerProtocolError("in_latest")
    # The target is always the parent's own display name.
    return Location(display, _str(d, "channel"), _str(d, "instance"), tuple(revisions), in_latest)


def _enum(cls: Any, value: Any) -> Any:
    try:
        return cls(value)
    except ValueError:
        raise WorkerProtocolError(cls.__name__) from None


def _list(d: dict[str, Any], key: str) -> list[Any]:
    value = d.get(key)
    if not isinstance(value, list):
        raise WorkerProtocolError(key)
    return value


def _child_name(d: Any, parent: str) -> str:
    """An embedded target keeps its name, which must extend the parent's."""
    name = d.get("target") if isinstance(d, dict) else None
    if not isinstance(name, str) or not name.startswith(parent + "::"):
        raise WorkerProtocolError("child target")
    return name


def _target(d: Any, display: str, depth: int = 0) -> TargetReport:
    if not isinstance(d, dict) or depth > MAX_CHILD_DEPTH:
        raise WorkerProtocolError("target")
    findings = []
    for f in _list(d, "findings"):
        if not isinstance(f, dict):
            raise WorkerProtocolError("finding")
        seen_by = _list(f, "seen_by")
        if not all(isinstance(p, str) for p in seen_by):
            raise WorkerProtocolError("seen_by")
        severity = _str(f, "severity")
        if severity not in ("high", "medium", "low"):
            raise WorkerProtocolError("severity")
        findings.append(
            Finding(
                rule=_str(f, "rule"),
                evidence_class=_enum(EvidenceClass, f.get("evidence_class")),
                entity_type=_str(f, "entity_type", optional=True),
                location=_location(f.get("location"), display),
                view=_enum(View, f.get("view")),
                ref=_str(f, "ref"),
                severity=severity,
                seen_by=tuple(seen_by),
            )
        )
    observations = []
    for o in _list(d, "observations"):
        if not isinstance(o, dict):
            raise WorkerProtocolError("observation")
        observations.append(
            Observation(_str(o, "id"), _location(o.get("location"), display), _str(o, "detail"))
        )
    diagnostics = []
    for g in _list(d, "diagnostics"):
        if not isinstance(g, dict):
            raise WorkerProtocolError("diagnostic")
        loc = g.get("location")
        diagnostics.append(
            Diagnostic(
                _str(g, "code"),
                None if loc is None else _location(loc, display),
                _str(g, "exception_type", optional=True),
            )
        )
    coverage = []
    for c in _list(d, "coverage"):
        if not isinstance(c, dict):
            raise WorkerProtocolError("coverage")
        paths = _list(c, "paths")
        if not all(isinstance(p, str) for p in paths):
            raise WorkerProtocolError("paths")
        state = _enum(CoverageState, c.get("state"))
        if state in (CoverageState.EXCLUDED_BY_POLICY, CoverageState.PENDING):
            raise WorkerProtocolError("state")  # acceptance is applied by the parent only
        coverage.append(CoverageRecord(_location(c.get("location"), display), state, tuple(paths)))
    children = tuple(_target(c, _child_name(c, display), depth + 1) for c in _list(d, "children"))
    return TargetReport(
        target=display,
        format=_str(d, "format", optional=True),
        status=_enum(Status, d.get("status")),
        findings=tuple(findings),
        observations=tuple(observations),
        diagnostics=tuple(diagnostics),
        coverage=tuple(coverage),
        children=children,
    )


def parse_result(raw: bytes, display: str) -> TargetReport:
    if len(raw) > MAX_RESULT_BYTES:
        raise WorkerProtocolError("size")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise WorkerProtocolError("json") from None
    if not isinstance(doc, dict) or doc.get("v") != PROTOCOL:
        raise WorkerProtocolError("protocol")
    report = _target(doc.get("target"), display)
    memory = doc.get("memory_limit")
    if memory not in ("enforced", "unenforced"):
        raise WorkerProtocolError("memory_limit")
    if memory == "unenforced":
        obs = Observation("worker.memory_limit_unenforced", Location(display, "worker"))
        report = replace(report, observations=(*report.observations, obs))
    return report
