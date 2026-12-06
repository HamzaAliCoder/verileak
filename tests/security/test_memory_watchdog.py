"""Memory watchdog for platforms that do not enforce the worker limit (macOS).

The kill path is tested on every platform with an injected probe; the real
libproc probe is tested on macOS.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from verileak import CoverageState, Limits, Status, scan
from verileak import worker as w
from verileak.model import Location, Observation, TargetReport

import canaries

NAME = canaries.NAME
SLEEPER = "import sys, time; sys.stdin.buffer.read(); time.sleep(30)"


def _file(tmp_path: Path) -> str:
    p = tmp_path / "a.txt"
    p.write_text("hello world", encoding="utf-8")
    return str(p)


def test_watchdog_kills_worker_above_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w, "_BOOTSTRAP", SLEEPER)
    monkeypatch.setattr(w, "_memory_probe", lambda: lambda pid: 10**15)
    r = scan(_file(tmp_path), expected=[NAME], isolation="process")
    t = r.targets[0]
    assert r.status is Status.ERROR
    assert ("worker", CoverageState.NOT_INSPECTED_ERROR) in {
        (c.location.channel, c.state) for c in t.coverage
    }
    assert "limit.memory_polled" in {d.code for d in t.diagnostics}
    assert r.duration_s < 20  # killed, not waited out


def test_watchdog_below_limit_keeps_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w, "_memory_probe", lambda: lambda pid: 1)
    p = tmp_path / "a.txt"
    p.write_text(f"x {NAME}", encoding="utf-8")
    r = scan(str(p), expected=[NAME], isolation="process")
    assert r.status is Status.LEAK_DETECTED


def test_watchdog_without_readings_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(w, "_BOOTSTRAP", "import sys; sys.stdin.buffer.read(); sys.exit(9)")
    monkeypatch.setattr(w, "_memory_probe", lambda: lambda pid: None)
    r = scan(_file(tmp_path), expected=[NAME], isolation="process")
    assert "error.worker_exit" in {d.code for d in r.targets[0].diagnostics}
    assert "limit.memory_polled" not in {d.code for d in r.targets[0].diagnostics}


def test_mark_polled_replaces_only_the_unenforced_note() -> None:
    loc = Location("a.txt", "worker")
    t = TargetReport(
        target="a.txt",
        format="text",
        status=Status.NO_FINDINGS_WITHIN_SCOPE,
        observations=(
            Observation("worker.memory_limit_unenforced", loc),
            Observation("pdf.superseded_revision", loc),
        ),
    )
    ids = [o.id for o in w._mark_polled(t).observations]
    assert ids == ["worker.memory_limit_polled", "pdf.superseded_revision"]


def test_no_probe_off_macos() -> None:
    if sys.platform == "darwin":
        assert w._memory_probe() is not None
    else:
        assert w._memory_probe() is None


@pytest.mark.skipif(sys.platform != "darwin", reason="libproc is macOS only")
def test_real_probe_reads_own_footprint() -> None:
    import os

    from verileak import _macmem

    probe = _macmem.footprint_probe()
    assert probe is not None
    used = probe(os.getpid())
    assert used is not None
    assert 1024 * 1024 < used < 64 * 1024**3


@pytest.mark.skipif(sys.platform != "darwin", reason="libproc is macOS only")
def test_real_watchdog_stops_a_large_allocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Writes 1 GiB (pages are touched, so they count) with a 256 MiB limit.
    monkeypatch.setattr(
        w,
        "_BOOTSTRAP",
        "import sys, time; sys.stdin.buffer.read(); b = b'x' * (1 << 30); time.sleep(30)",
    )
    r = scan(
        _file(tmp_path),
        expected=[NAME],
        limits=Limits(max_worker_memory_bytes=256 * 1024 * 1024),
        isolation="process",
    )
    assert r.status is Status.ERROR
    assert "limit.memory_polled" in {d.code for d in r.targets[0].diagnostics}
