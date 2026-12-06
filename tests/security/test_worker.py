"""Bounded worker processes (OWNER directive step 9): isolation, limits, IPC."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from verileak import CoverageState, Limits, Status, scan
from verileak import worker as w
from verileak.errors import ConfigError

import canaries
import pdf_fixtures as fx

NAME = canaries.NAME


UNENFORCED = "worker.memory_limit_unenforced"
POLLED = "worker.memory_limit_polled"


def _comparable(report: Any) -> list[dict[str, Any]]:
    """Target dicts without the platform note that only isolated runs carry."""
    out = []
    for t in report.targets:
        d = t.to_dict()
        if sys.platform == "darwin":  # asserted separately below
            d["observations"] = [
                o for o in d["observations"] if o["id"] not in (UNENFORCED, POLLED)
            ]
        out.append(d)
    return out


def _corpus(tmp_path: Path) -> Path:
    (tmp_path / "leak.pdf").write_bytes(fx.plain(f"Dear {NAME}", Author=NAME))
    (tmp_path / "clean.pdf").write_bytes(fx.plain("Quarterly summary"))
    (tmp_path / "orphan.pdf").write_bytes(fx.with_orphans(fx.orphan_string(90, NAME)))
    (tmp_path / "img.pdf").write_bytes(fx.with_image())
    (tmp_path / "a.txt").write_text(f"x {NAME}", encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({"k": NAME}), encoding="utf-8")
    return tmp_path


def test_isolated_result_equals_in_process_result(tmp_path: Path) -> None:
    root = _corpus(tmp_path)
    local = scan(str(root), expected=[NAME], detectors="none")
    isolated = scan(str(root), expected=[NAME], detectors="none", isolation="process")
    assert _comparable(isolated) == _comparable(local)
    assert isolated.status is Status.LEAK_DETECTED


def test_isolation_uses_same_fingerprints_with_detectors(tmp_path: Path) -> None:
    (tmp_path / "c.txt").write_text("card 4111 1111 1111 1111", encoding="utf-8")
    from verileak.fingerprint import FingerprintKey

    key = FingerprintKey(b"k" * 32, stable=True)
    local = scan(str(tmp_path), fingerprint_key=key)
    isolated = scan(str(tmp_path), fingerprint_key=key, isolation="process")
    assert _comparable(isolated) == _comparable(local)
    assert isolated.findings


def test_policy_is_applied_by_the_parent(tmp_path: Path) -> None:
    from verileak import Policy

    (tmp_path / "img.pdf").write_bytes(fx.with_image())
    policy = Policy(accept_incomplete=("pdf.rev.page.image",))
    r = scan(str(tmp_path), expected=[NAME], policy=policy, isolation="process")
    assert r.status is Status.NO_FINDINGS_WITHIN_SCOPE


class _Recorder:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        real = subprocess.Popen

        def spy(args: list[str], **kw: Any) -> Any:
            self.calls.append((list(args), dict(kw.get("env") or {})))
            return real(args, **kw)

        monkeypatch.setattr(w.subprocess, "Popen", spy)


def test_values_and_key_never_in_argv_or_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = _Recorder(monkeypatch)
    monkeypatch.setenv("VERILEAK_TEST_MARKER", NAME)
    _corpus(tmp_path)
    scan(str(tmp_path / "a.txt"), expected=[NAME], isolation="process")
    assert rec.calls
    for args, env in rec.calls:
        blob = " ".join(args) + " ".join(f"{k}={v}" for k, v in env.items())
        assert NAME not in blob
        assert "-I" in args
        assert "-S" in args
        assert "VERILEAK_TEST_MARKER" not in env


def test_hard_timeout_kills_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w, "GRACE_SECONDS", 0.0)
    (tmp_path / "a.txt").write_text(f"x {NAME}", encoding="utf-8")
    r = scan(
        str(tmp_path / "a.txt"),
        expected=[NAME],
        limits=Limits(timeout_seconds_per_target=0.01),
        isolation="process",
    )
    t = r.targets[0]
    assert r.status is Status.INCOMPLETE
    assert {(c.location.channel, c.state) for c in t.coverage} == {
        ("worker", CoverageState.NOT_INSPECTED_TIMEOUT)
    }
    assert "limit.timeout_hard" in {d.code for d in t.diagnostics}


def test_worker_crash_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w, "_BOOTSTRAP", "import sys; sys.exit(9)")
    (tmp_path / "a.txt").write_text("hello world", encoding="utf-8")
    r = scan(str(tmp_path / "a.txt"), expected=[NAME], isolation="process")
    t = r.targets[0]
    assert r.status is Status.ERROR
    assert "error.worker_exit" in {d.code for d in t.diagnostics}
    assert ("worker.exit_code", "9") in {(o.id, o.detail_code) for o in t.observations}


def test_garbage_output_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        w, "_BOOTSTRAP", "import sys; sys.stdin.buffer.read(); sys.stdout.write('{\"v\": 1}')"
    )
    (tmp_path / "a.txt").write_text("hello world", encoding="utf-8")
    r = scan(str(tmp_path / "a.txt"), expected=[NAME], isolation="process")
    assert r.status is Status.ERROR
    assert "error.worker_protocol" in {d.code for d in r.targets[0].diagnostics}


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not enforce RLIMIT_AS")
def test_memory_limit_is_enforced(tmp_path: Path) -> None:
    (tmp_path / "doc.pdf").write_bytes(fx.plain("Quarterly summary"))
    ok = scan(str(tmp_path), expected=[NAME], isolation="process")
    assert ok.status is Status.NO_FINDINGS_WITHIN_SCOPE  # control
    # Too little memory to even load the PDF parser: the worker fails and the
    # target fails closed instead of being reported as inspected.
    r = scan(
        str(tmp_path),
        expected=[NAME],
        limits=Limits(max_worker_memory_bytes=8 * 1024 * 1024),
        isolation="process",
    )
    assert r.status is Status.ERROR
    t = r.targets[0]
    exceptions = {d.exception_type for d in t.diagnostics}
    codes = {d.code for d in t.diagnostics}
    # Linux/Windows: the allocation fails or the worker exits. macOS: the
    # parent's footprint watchdog kills the worker.
    assert "MemoryError" in exceptions or codes & {"error.worker_exit", "limit.memory_polled"}


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not enforce RLIMIT_AS")
def test_modest_memory_limit_still_inspects(tmp_path: Path) -> None:
    # Regression: the worker used to preallocate a 1 GiB read buffer for its job.
    (tmp_path / "doc.pdf").write_bytes(fx.plain(f"Dear {NAME}"))
    r = scan(
        str(tmp_path),
        expected=[NAME],
        limits=Limits(max_worker_memory_bytes=256 * 1024 * 1024),
        isolation="process",
    )
    assert r.status is Status.LEAK_DETECTED


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_memory_limit_is_polled_on_macos(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("hello world", encoding="utf-8")
    r = scan(str(tmp_path / "a.txt"), expected=[NAME], isolation="process")
    ids = {o.id for o in r.targets[0].observations}
    assert POLLED in ids
    assert UNENFORCED not in ids


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_job_object_blocks_child_processes() -> None:
    from verileak import _winjob

    code = (
        "import sys, subprocess\n"
        "sys.stdin.read()\n"
        "try:\n"
        "    subprocess.run([sys.executable, '-c', '0'], check=True)\n"
        "    print('spawned')\n"
        "except OSError:\n"
        "    print('blocked')\n"
    )
    proc = subprocess.Popen(  # noqa: S603 - fixed test command
        [w._interpreter(), "-I", "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    handle = _winjob.confine(proc, 512 * 1024 * 1024)
    try:
        out, _ = proc.communicate("", timeout=60)
    finally:
        _winjob.close(handle)
    assert out.strip() == "blocked"


def test_custom_detectors_are_refused_with_isolation(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        scan(str(tmp_path), detectors=[], isolation="process")
    with pytest.raises(ConfigError):
        scan(str(tmp_path), isolation="thread")  # type: ignore[arg-type]


# --- result validation (no unsafe deserialisation) ---------------------------

GOOD: dict[str, Any] = {
    "v": 1,
    "memory_limit": "enforced",
    "target": {
        "target": "spoofed/elsewhere.txt",
        "format": "text",
        "status": "NO_FINDINGS_WITHIN_SCOPE",
        "findings": [],
        "observations": [],
        "diagnostics": [],
        "coverage": [
            {
                "location": {"target": "x", "channel": "text.body", "instance": ""},
                "state": "INSPECTED",
                "paths": ["P1"],
            }
        ],
        "children": [],
    },
}


def _with(path: list[Any], value: Any) -> bytes:
    doc = json.loads(json.dumps(GOOD))
    node = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return json.dumps(doc).encode()


def test_valid_result_is_bound_to_the_parents_target_name() -> None:
    report = w.parse_result(json.dumps(GOOD).encode(), "mine.txt")
    assert report.target == "mine.txt"
    assert report.coverage[0].location.target == "mine.txt"


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"\xff\xfe",
        b"[]",
        _with(["v"], 2),
        _with(["memory_limit"], "maybe"),
        _with(["target", "status"], "CLEAN"),
        _with(["target", "coverage", 0, "state"], "EXCLUDED_BY_POLICY"),
        _with(["target", "coverage", 0, "state"], "PENDING"),
        _with(["target", "coverage", 0, "paths"], [1]),
        _with(["target", "coverage", 0, "location", "revisions"], [-1]),
        _with(["target", "coverage", 0, "location", "in_latest"], "yes"),
        _with(["target", "findings"], [{"rule": 1}]),
        _with(["target", "findings"], "x"),
        _with(["target", "observations"], [7]),
        _with(["target", "diagnostics"], [None]),
        _with(["target", "coverage"], [None]),
        _with(["target", "children"], [None]),
    ],
)
def test_invalid_results_are_rejected(raw: bytes) -> None:
    with pytest.raises(w.WorkerProtocolError):
        w.parse_result(raw, "t")


def test_oversized_result_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w, "MAX_RESULT_BYTES", 10)
    with pytest.raises(w.WorkerProtocolError):
        w.parse_result(json.dumps(GOOD).encode(), "t")


# --- the worker entry point, exercised in-process ----------------------------


def _job_for(tmp_path: Path) -> dict[str, Any]:
    from verileak.engine import Run

    (tmp_path / "a.txt").write_text(f"x {NAME}", encoding="utf-8")
    from verileak.api import make_run

    run: Run = make_run(expected=[NAME], detectors="none")
    ctx = run.context(str(tmp_path / "a.txt"))
    return w._job(run, ctx, str(tmp_path / "a.txt"), "none")


def test_worker_entry_point_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    from verileak import _worker

    monkeypatch.setattr(_worker, "_limit_memory", lambda n: "enforced")
    job = _job_for(tmp_path)
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(job).encode()))
    out = io.BytesIO()
    stdout = io.TextIOWrapper(out)
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    with pytest.raises(SystemExit) as exit_info:
        _worker.main()
    assert exit_info.value.code == 0
    report = w.parse_result(out.getvalue(), "t")
    assert {f.location.channel for f in report.findings} == {"text.body"}


@pytest.mark.parametrize("payload", [b"not json", b"[1, 2]"])
def test_worker_rejects_bad_job(monkeypatch: pytest.MonkeyPatch, payload: bytes) -> None:
    import io

    from verileak import _worker

    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload)))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO()))
    with pytest.raises(SystemExit) as exit_info:
        _worker.main()
    assert exit_info.value.code == w.EXIT_BAD_JOB


def test_worker_job_size_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    from verileak import _worker

    monkeypatch.setattr(_worker, "MAX_JOB_BYTES", 4)
    with pytest.raises(ValueError, match="too large"):
        _worker._read_job(io.BytesIO(b"0123456789"))


def test_worker_engine_failure_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from verileak import _worker, api

    def boom(*args: Any) -> None:
        raise RuntimeError

    monkeypatch.setattr(_worker, "_limit_memory", lambda n: "enforced")
    monkeypatch.setattr(api, "_inspect_file", boom)
    result = _worker._run_job(_job_for(tmp_path))
    assert result["target"]["status"] == "ERROR"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource limits")
def test_posix_limits_are_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    import resource

    from verileak import _worker

    calls: list[tuple[int, tuple[int, int]]] = []
    monkeypatch.setattr(resource, "setrlimit", lambda kind, value: calls.append((kind, value)))
    state = _worker._limit_memory(123)
    assert (resource.RLIMIT_CORE, (0, 0)) in calls
    if sys.platform == "darwin":
        assert state == "unenforced"
    else:
        assert (resource.RLIMIT_AS, (123, 123)) in calls
        assert state == "enforced"


def test_unenforced_memory_limit_becomes_an_observation() -> None:
    doc = dict(GOOD, memory_limit="unenforced")
    report = w.parse_result(json.dumps(doc).encode(), "t")
    assert "worker.memory_limit_unenforced" in {o.id for o in report.observations}


def test_child_targets_must_extend_the_parent_name() -> None:
    child = json.loads(json.dumps(GOOD["target"]))
    child["target"] = "t::word/embeddings/a.docx"
    doc = json.loads(json.dumps(GOOD))
    doc["target"]["children"] = [child]
    report = w.parse_result(json.dumps(doc).encode(), "t")
    assert report.children[0].target == "t::word/embeddings/a.docx"
    child["target"] = "elsewhere.docx"
    with pytest.raises(w.WorkerProtocolError):
        w.parse_result(json.dumps(doc).encode(), "t")
