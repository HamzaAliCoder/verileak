"""Worker process entry point (started by verileak.worker; not a public API).

Reads one JSON job from stdin, inspects one file and writes one JSON result
to stdout. Exit code 0 means a result was written; any other code makes the
parent declare the target as not inspected.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from typing import Any

MAX_JOB_BYTES = 1024 * 1024 * 1024


def _limit_memory(nbytes: int) -> str:
    """Apply OS limits inside the worker; return whether memory is enforced."""
    if sys.platform == "win32":
        return "enforced"  # Job Object applied by the parent before the job was sent
    import resource

    with contextlib.suppress(ValueError, OSError):
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "darwin":
        return "unenforced"  # macOS accepts RLIMIT_AS but does not enforce it
    try:
        resource.setrlimit(resource.RLIMIT_AS, (nbytes, nbytes))
    except (ValueError, OSError):
        return "unenforced"
    return "enforced"


def _run_job(job: dict[str, Any]) -> dict[str, Any]:
    from verileak.api import _detectors, _inspect_file
    from verileak.budget import Budget, Limits
    from verileak.engine import Run, TargetContext
    from verileak.expected import ExpectedValue, ExpectedValues
    from verileak.fingerprint import FingerprintKey
    from verileak.policy import Policy
    from verileak.worker import PROTOCOL

    limits = Limits(**job["limits"])
    memory = _limit_memory(limits.max_worker_memory_bytes)
    expected = None
    if job["expected_source"] is not None:
        expected = ExpectedValues(
            (ExpectedValue(**item) for item in job["expected"]), source=job["expected_source"]
        )
    run = Run(
        expected=expected,
        detectors=_detectors("none" if job["detectors"] == "none" else "default"),
        policy=Policy.strict(),
        limits=limits,
        fingerprint_key=FingerprintKey(bytes.fromhex(job["fp_key"]), stable=job["fp_stable"]),
    )
    ctx = TargetContext(job["path"], job["display"], run.scanner, Budget(limits))
    try:
        _inspect_file(run, ctx, job["path"])
    except Exception as exc:  # noqa: BLE001 - any failure must fail closed (FC-1)
        ctx.diagnose("error.engine", exc=exc)
    target = ctx.finish(Policy.strict())
    return {"v": PROTOCOL, "memory_limit": memory, "target": target.to_dict()}


def _read_job(stream: Any) -> bytes:
    # read(n) may allocate n bytes up front, which a memory limit rejects;
    # read in chunks instead and stop at MAX_JOB_BYTES.
    chunks: list[bytes] = []
    total = 0
    while chunk := stream.read(1 << 20):
        total += len(chunk)
        if total > MAX_JOB_BYTES:
            raise ValueError("job too large")
        chunks.append(chunk)
    return b"".join(chunks)


def main() -> None:
    out = sys.stdout.buffer
    sys.stdout = io.TextIOWrapper(io.BytesIO())  # nothing else may reach the result pipe
    try:
        job = json.loads(_read_job(sys.stdin.buffer))
        if not isinstance(job, dict):
            raise TypeError
    except (ValueError, TypeError):
        sys.exit(70)
    result = _run_job(job)
    out.write(json.dumps(result).encode("utf-8"))
    out.flush()
    sys.exit(0)
