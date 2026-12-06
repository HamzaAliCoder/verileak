# Worker-process isolation

Document parsers process untrusted input. A crafted file can make a parser
loop, allocate a great deal of memory or crash. A deadline checked between
pages cannot stop a parser that is stuck inside a single call, so VeriLeak can
inspect each file in a separate worker process that it is able to kill.

| | Command line | Python API |
|---|---|---|
| Default | `--isolation process` | `isolation="none"` |
| Opt out / in | `--isolation none` | `scan(..., isolation="process")` |

## What the worker gets, and how

- The worker is a new interpreter started with `-I -S` (no user site, no
  `PYTHON*` variables, no current directory on the import path) and a minimal
  environment (on Windows only `SYSTEMROOT`, `WINDIR`, `TEMP` and `TMP`; on
  other systems only `TMPDIR`, `LANG` and `LC_ALL`).
- Its command line is fixed. The job (file path, limits, expected values and
  the run's fingerprint key) is written to the worker's standard input, so
  none of it is visible in process listings.
- The worker's standard error is discarded, because library messages can
  quote document content.

## What comes back, and how it is checked

The worker writes one JSON document to standard output. The parent:

- rejects results larger than 256 MiB, invalid JSON, an unknown protocol
  version, unknown enum values, wrong types, negative revision numbers and
  the coverage states `PENDING` and `EXCLUDED_BY_POLICY` (accepting gaps is
  the parent's decision, never the worker's);
- replaces every target name in the result with its own;
- applies the run's policy itself and computes the status itself. The status
  that the worker reported is ignored.

Nothing is unpickled. A result that does not validate is reported as
`error.worker_protocol`, and the target is `ERROR`.

## Limits

| Limit | Windows | Linux | macOS |
|---|---|---|---|
| Hard wall-clock timeout (target timeout + 5 s) | process killed | process group killed | process group killed |
| Memory (`--max-memory`, default 2 GiB) | Job Object process memory limit | `RLIMIT_AS` | **polled**: the parent reads the worker's physical footprint (`proc_pid_rusage`) every 50 ms and kills it above the limit; reported as `worker.memory_limit_polled` (`worker.memory_limit_unenforced` if polling is unavailable) |
| No further processes | Job Object, active process limit 1 | not enforced | not enforced |
| Worker killed when VeriLeak exits | Job Object kill-on-close | not guaranteed | not guaranteed |
| Core dumps disabled | n/a (no dump is requested) | `RLIMIT_CORE = 0` | `RLIMIT_CORE = 0` |

Outcomes:

- **Timeout.** The target gets the coverage record `worker:
  NOT_INSPECTED_TIMEOUT` and the diagnostic `limit.timeout_hard`. The result
  is `INCOMPLETE`.
- **Out of memory.** The allocation fails inside the worker. The channel
  being read becomes `NOT_INSPECTED_ERROR` with exception type
  `MemoryError`, or the worker exits. Either way the result is `ERROR`.
- **Crash or non-zero exit.** The target gets `worker: NOT_INSPECTED_ERROR`,
  the diagnostic `error.worker_exit` and the observation `worker.exit_code`.
  The result is `ERROR`.
- **Over the limit on macOS.** The watchdog kills the worker. The target gets
  `worker: NOT_INSPECTED_ERROR` and the diagnostic `limit.memory_polled`. The
  result is `ERROR`.

## Cost and parallel workers

Each file starts one interpreter. A worker imports only the adapter for its
file's format, so a text or DOCX file does not load the PDF library.

`--jobs N` (Python: `scan(..., jobs=N)`) runs up to N workers at the same
time. Every file still gets its own fresh process with the same limits; the
parent only waits for them. The report lists targets in the same order as
with `--jobs 1`, so results are reproducible. Peak memory can reach N times
the worker memory limit, so lower `--max-memory` when raising `--jobs`.

Measured on the development machine (Windows 11, 8 logical CPUs,
Python 3.13), 48 small PDF and DOCX files, median of 3 runs:

| | wall time | speed-up |
|---|---|---|
| before lazy adapter imports, `--jobs 1` | 21.1 s | 1.0x |
| `--jobs 1` | 14.3 s | 1.5x |
| `--jobs 2` | 8.8 s | 2.4x |
| `--jobs 4` | 6.5 s | 3.2x |
| `--jobs 8` | 5.8 s | 3.6x |

Most of the time per small file is interpreter start-up; large files gain
less from imports and more from parallel workers. Numbers from one machine
only. Isolation can be turned off for trusted input with `--isolation none`
(`--jobs` then has no effect and is refused above 1).

## Limits of this design

- On Linux and macOS the worker can start other processes; seccomp and
  sandbox profiles are not used.
- The worker can read any file that the user can read. It is a resource
  boundary, not a filesystem sandbox.
- `RLIMIT_AS` limits address space, not resident memory, so the limit that
  has an effect on Linux is somewhat lower than the number suggests.
- On macOS the memory limit is polled, not enforced by the kernel. Memory
  allocated and used between two readings (50 ms) is not seen, and processes
  started by the worker are not counted. It is a backstop against runaway
  parsers, not a guarantee.
- Custom detector objects cannot be sent to a worker. With
  `isolation="process"` only the built-in detector sets are accepted.
