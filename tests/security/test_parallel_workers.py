"""Parallel worker processes (`scan(jobs=N)`, `verileak verify --jobs N`)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from test_worker import _comparable, _corpus

from verileak import CoverageState, Limits, Status, scan
from verileak import worker as w
from verileak.errors import ConfigError

import canaries
import pdf_fixtures as fx

NAME = canaries.NAME


def _many(tmp_path: Path, n: int = 12) -> Path:
    for i in range(n):
        body = f"row {i} {NAME}" if i % 3 == 0 else f"row {i}"
        (tmp_path / f"f{i:02}.txt").write_text(body, encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "doc.pdf").write_bytes(fx.plain(f"Dear {NAME}"))
    return tmp_path


@pytest.mark.parametrize("jobs", [2, 4])
def test_parallel_result_equals_sequential_result(tmp_path: Path, jobs: int) -> None:
    root = _corpus(tmp_path)
    one = scan(str(root), expected=[NAME], detectors="none", isolation="process")
    many = scan(str(root), expected=[NAME], detectors="none", isolation="process", jobs=jobs)
    assert _comparable(many) == _comparable(one)
    assert many.status is one.status is Status.LEAK_DETECTED


def test_parallel_order_is_discovery_order(tmp_path: Path) -> None:
    root = _many(tmp_path)
    one = scan(str(root), expected=[NAME], detectors="none", isolation="process")
    many = scan(str(root), expected=[NAME], detectors="none", isolation="process", jobs=5)
    assert [t.target for t in many.targets] == [t.target for t in one.targets]
    assert [t.status for t in many.targets] == [t.status for t in one.targets]


def test_parallel_workers_really_overlap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _many(tmp_path, 6)
    active = 0
    peak = 0
    lock = threading.Lock()
    real = w.inspect_isolated

    def counting(*args: object) -> None:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            real(*args)  # type: ignore[arg-type]
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr("verileak.api.inspect_isolated", counting)
    scan(str(root), expected=[NAME], detectors="none", isolation="process", jobs=3)
    assert 2 <= peak <= 3


def test_failure_in_one_worker_stays_with_its_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _many(tmp_path, 6)
    real = w.inspect_isolated

    def flaky(run: object, ctx: object, path: str, detectors: str) -> None:
        if path.endswith("f03.txt"):
            raise RuntimeError("simulated")
        real(run, ctx, path, detectors)  # type: ignore[arg-type]

    monkeypatch.setattr("verileak.api.inspect_isolated", flaky)
    r = scan(str(root), expected=[NAME], detectors="none", isolation="process", jobs=3)
    by_name = {Path(t.target).name: t for t in r.targets}
    assert by_name["f03.txt"].status is Status.ERROR
    assert "error.engine" in {d.code for d in by_name["f03.txt"].diagnostics}
    assert by_name["f01.txt"].status is Status.NO_FINDINGS_WITHIN_SCOPE
    assert r.status is Status.LEAK_DETECTED  # a leak elsewhere outranks the error


def test_parallel_timeouts_are_per_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w, "GRACE_SECONDS", 0.0)
    root = _many(tmp_path, 4)
    r = scan(
        str(root),
        expected=[NAME],
        limits=Limits(timeout_seconds_per_target=0.01),
        isolation="process",
        jobs=4,
    )
    assert r.status is Status.INCOMPLETE
    for t in r.targets:
        assert ("worker", CoverageState.NOT_INSPECTED_TIMEOUT) in {
            (c.location.channel, c.state) for c in t.coverage
        }


@pytest.mark.parametrize("jobs", [0, -1, 65, 2.0, True, "2"])
def test_bad_jobs_are_refused(tmp_path: Path, jobs: object) -> None:
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ConfigError, match="jobs"):
        scan(str(tmp_path), expected=[NAME], isolation="process", jobs=jobs)  # type: ignore[arg-type]


def test_jobs_need_process_isolation(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ConfigError, match="isolation"):
        scan(str(tmp_path), expected=[NAME], jobs=2)


def test_importing_verileak_does_not_load_parsers() -> None:
    # Worker start-up cost: each worker imports verileak; parser libraries
    # and the thread pool must only load when a file needs them.
    import subprocess
    import sys

    code = (
        "import sys, verileak._worker;"
        "mods = ('pypdf', 'defusedxml', 'concurrent.futures');"
        "print(sorted(m for m in mods if m in sys.modules))"
    )
    out = subprocess.run(  # noqa: S603 - fixed argv
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert out == "[]"
