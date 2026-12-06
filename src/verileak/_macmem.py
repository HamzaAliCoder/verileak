"""Physical memory footprint of a process on macOS (libproc, via ctypes).

macOS accepts ``RLIMIT_AS`` but does not enforce it, so the parent polls the
worker's footprint instead (see ``worker._MemoryWatchdog``). ``ri_phys_footprint``
is the figure the kernel itself uses for memory pressure decisions.

Only plain integers cross the ctypes boundary: a pid in, a fixed-size struct
out. Nothing from the document is involved.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from collections.abc import Callable

RUSAGE_INFO_V0 = 0


class _RusageInfoV0(ctypes.Structure):
    _fields_ = (
        ("ri_uuid", ctypes.c_uint8 * 16),
        ("ri_user_time", ctypes.c_uint64),
        ("ri_system_time", ctypes.c_uint64),
        ("ri_pkg_idle_wkups", ctypes.c_uint64),
        ("ri_interrupt_wkups", ctypes.c_uint64),
        ("ri_pageins", ctypes.c_uint64),
        ("ri_wired_size", ctypes.c_uint64),
        ("ri_resident_size", ctypes.c_uint64),
        ("ri_phys_footprint", ctypes.c_uint64),
        ("ri_proc_start_abstime", ctypes.c_uint64),
        ("ri_proc_exit_abstime", ctypes.c_uint64),
    )


def footprint_probe() -> Callable[[int], int | None] | None:
    """Return ``probe(pid) -> bytes or None``, or None if libproc is unavailable."""
    path = ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib"
    try:
        lib = ctypes.CDLL(path, use_errno=True)
        fn = lib.proc_pid_rusage
    except (OSError, AttributeError):
        return None
    fn.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.POINTER(_RusageInfoV0))
    fn.restype = ctypes.c_int

    def probe(pid: int) -> int | None:
        info = _RusageInfoV0()
        if fn(pid, RUSAGE_INFO_V0, ctypes.byref(info)) != 0:
            return None  # process gone or not permitted
        return int(info.ri_phys_footprint)

    return probe
