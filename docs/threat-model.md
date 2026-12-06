# Threat model

This document describes what VeriLeak protects, from whom, and how. It states
what the code does today and what it does not do yet. Each mitigation names a
test or a document where it can be checked. It is reviewed whenever an adapter
is added, before every release and after every security report.

## 1. System

VeriLeak reads files locally and reports **whether and where** values you
supplied (and, optionally, detected secrets) are still present. It never
prints the values. It has no network code. It runs on developer machines, in
CI runners and as a Python library.

```
 untrusted file bytes ──► loader ─► adapter (PDF, DOCX, text…) ─► normaliser ─► matcher ──► report
 expected values (secret) ──────────────────────────────────────────────────────▲          (no values)
                     └──────────── optional worker process, no network ──────────┘
```

## 2. Assets

| ID | Asset | Why it matters |
|---|---|---|
| A1 | Expected values supplied by the user | They are the secrets being checked for. VeriLeak must never become the leak. |
| A2 | Values detected in files | Same sensitivity as A1. |
| A3 | Target files, their names and paths | Names and paths can identify people. |
| A4 | Reports, logs, exit status | Often uploaded to CI systems, so treated as semi-public. |
| A5 | Correctness of the result | A wrong `NO_FINDINGS_WITHIN_SCOPE` leads to a real disclosure. |
| A6 | The host | Memory, CPU, disk and processes of the machine running VeriLeak. |
| A7 | Test and benchmark data | Must never contain real personal data. |

## 3. Actors and trust

| Actor | Trust |
|---|---|
| Operator (developer, CI owner) | Trusted: chooses inputs, options and detectors. |
| **Author of a scanned file** | **Untrusted**: may craft files to crash, exhaust or blind the verifier. |
| Reader of reports and CI logs | Semi-trusted: may see reports, not A1/A2. |
| Other users of a shared CI runner | Untrusted: may see process lists and world-readable files. |

## 4. Threats and mitigations

Residual risk: **L** low, **M** medium, **H** high.

### 4.1 Malicious input against the host (A6)

| ID | Threat | Mitigation | Evidence | Residual |
|---|---|---|---|---|
| T-01 | Decompression bombs in PDF streams | Every decoded stream is charged to a per-stream and per-target budget; pypdf runs with scoped limits; a limit gives `NOT_INSPECTED_LIMIT`, never success | `tests/integration/test_pdf.py` (limit tests) | L |
| T-02 | Zip bombs in DOCX | Entries are read in chunks and the **actual** decompressed bytes are counted (header sizes are not trusted); per-entry and per-target budgets; entry-count limit; embedded documents followed only to a fixed depth | `tests/integration/test_docx.py` | L. No compression-ratio check; the byte budgets bound the cost instead |
| T-03 | Zip path traversal ("zip slip") | Nothing is ever extracted to disk. Entry names are only strings; unsafe names are reported as an observation and still scanned | `test_docx.py` (unsafe names) | L |
| T-04 | XML external entities, entity expansion | All XML goes through `defusedxml` with DTDs forbidden; a part with a DTD is reported unsupported; XML nesting depth is limited | `test_docx.py` (DTD, depth) | L |
| T-05 | Malformed PDFs (cycles, broken cross-reference tables, broken object streams) | Iterative object walk with a visited set and an object budget; every channel is wrapped; any parser exception gives `NOT_INSPECTED_ERROR` | `test_pdf.py`, `test_pdf_unreferenced.py`, `test_failure_paths.py` | M: parser bugs in dependencies remain possible. Structure-aware fuzzing (`tests/fuzz`, weekly randomised CI job) found no violation in 6,000 random cases; that is evidence, not proof |
| T-06 | Slow matching (regex backtracking, huge value lists) | Linear Aho–Corasick matching; detector patterns without nested quantifiers; value count limited | matcher property tests; `tests/security/test_redos.py` (every built-in detector on 17 hostile 200,000-character inputs, bound 3 s each; locally below 0.3 s) | L for built-in detectors; custom detectors are the caller's responsibility |
| T-07 | CPU, memory or time exhaustion by a legal but hostile file | With `--isolation process` (the CLI default) each file is inspected in a separate worker with a hard deadline and a memory limit; on expiry the worker is killed and the file is `NOT_INSPECTED_TIMEOUT` | `tests/security/test_worker.py`, [isolation.md](isolation.md) | L on Windows and Linux. **M on macOS**: the kernel does not enforce the limit; the parent polls the worker's footprint every 50 ms and kills it above the limit, reported as `worker.memory_limit_polled`. A spike between polls is not seen |
| T-08 | Symlinks, devices, FIFOs, loops | Links not followed by default; only regular files are read; loops detected | `tests/security/test_loader.py` (runs on Linux and macOS in CI) | L |
| T-09 | Overwriting files through output options | Output files are created exclusively and never overwritten; inputs are opened read-only | CLI tests | L |
| T-10 | Code execution through content | No `eval`, `exec`, pickle or shell. PDF JavaScript and DOCX macros are never run, only declared. pypdf's external JBIG2 decoder is disabled. Worker results are strictly validated JSON | ruff security rules; `test_worker.py` | L |

### 4.2 Blinding the verifier: false assurance (A5)

| ID | Threat | Mitigation | Evidence | Residual |
|---|---|---|---|---|
| T-11 | Encrypted documents | Empty user password tried; otherwise `NOT_INSPECTED_ENCRYPTED`. Encrypted zip entries and encrypted Office files are never success | `test_pdf.py`, `test_docx.py` | L |
| T-12 | Old PDF revisions and objects no revision references | Every revision is scanned. Objects that no revision references are found by scanning the file body (including inside object streams) and inspected; what cannot be decoded is declared | `test_pdf_unreferenced.py` | L–M: an object hidden in a way the body scan does not recognise |
| T-13 | Hidden text, metadata, embedded files, Office side parts | Channels are listed in [formats.md](formats.md). In DOCX every zip entry is enumerated, including parts no relationship points to; unknown XML parts are scanned generically; embedded documents become child targets | `test_docx.py`, `test_pdf.py` | M: the formats are large; anything not read is listed in coverage |
| T-15 | Unicode tricks (zero-width characters, NBSP, fullwidth letters, look-alike letters from other scripts, split runs) | Five normalised views; V4 maps single-character confusables (UTS #39, `confusables.txt` 16.0.0); DOCX runs and PDF `TJ` arrays joined | `tests/unit/test_confusables.py`, property tests | L–M: multi-character look-alikes ("rn" for "m") are not handled |
| T-16 | Parser disagreement (two readers see different content) | Two independent PDF text paths; duplicate zip entries and duplicate JSON keys all scanned; both accepted and original tracked-change views of DOCX | `test_pdf.py`, `test_docx.py` | M |
| T-17 | Content that cannot be decoded (images, unknown filters, binary attachments) | Declared `NOT_INSPECTED_UNSUPPORTED`, so the overall status cannot be success unless the operator explicitly accepts it | `test_pdf.py`, `test_docx.py` | L |
| T-18 | Bugs in VeriLeak causing a false "no findings" | Two extraction paths for PDF; `verileak selftest` plants a random value in built-in files and checks it is found; internal holdout benchmark | `tests/integration/test_selftest.py`, `benchmarks/holdout/SPEC.md` | M: no mutation testing |
| T-35 | A library fails silently (returns empty text instead of an error) | VeriLeak decodes page streams itself and links both text paths, so a decode failure marks both channels | `test_pdf.py` | L |

### 4.3 Disclosure through VeriLeak's own output (A1–A4)

| ID | Threat | Mitigation | Evidence | Residual |
|---|---|---|---|---|
| T-19 | Values or snippets in reports | Reports contain no values and no snippets; findings refer to `expected:<list>:<line>`. An output guard checks every output against all values; if one is found, nothing is written and the status is `ERROR` | guard tests; a test plugin checks every test's output | L |
| T-20 | Brute-forcing fingerprints | Keyed HMAC-SHA-256 with a random per-run key that is never written; no unsalted hashes | fingerprint tests | L |
| T-21, T-22 | Values inside file names, paths, JSON keys, CSV headers | Matching segments are replaced with `<segment#n>`; `--path-style hashed` | CLI and location tests | L |
| T-23 | Exception messages quoting file content | Only the exception **type** is reported; messages are discarded; worker stderr is discarded | `test_failure_paths.py`, `test_worker.py` | L |
| T-24 | Values in command lines, shell history, process lists | No option takes a value; values come from a file or stdin; value-like options are refused without echoing. Workers receive values through a pipe, never argv or environment | CLI tests, `test_worker.py` | L |
| T-26 | Temporary files | None are created | design | L |
| T-27 | Expected-value files committed or world-readable | `verify` warns on stderr when an expected-values file is tracked by git, or inside a work tree and not ignored (advisory; result unchanged). `git check-ignore` runs with hooks and fsmonitor disabled. File permissions are not checked | `tests/security/test_repocheck.py` | M: warning only; world-readable files are not detected |
| T-28 | Values in memory, swap or core dumps | Python strings cannot be wiped. Workers disable core dumps on POSIX | `test_worker.py` | M (accepted) |
| T-36 | Third-party libraries logging content | pypdf logging and warnings are captured during a scan and only counted | `test_pdf.py` | L |

### 4.4 Supply chain and benchmark

| ID | Threat | Mitigation | Residual |
|---|---|---|---|
| T-30 | Compromised dependency | Three runtime dependencies (click, pypdf, defusedxml); locked versions; dependency audit and licence check in CI; a CycloneDX SBOM of the runtime dependencies is built with every package build; third-party GitHub Actions pinned to commits | M |
| T-31 | Malicious detector plugin | Plugins only run when explicitly enabled and are fully trusted code; refused with process isolation | M (by design) |
| T-32 | Real personal data in fixtures | All test and benchmark files are generated from fictional values at run time; no binary fixtures are committed | L |
| T-33, T-39 | Benchmark written by the same author as the tool | The holdout benchmark uses a separate generator and value pool, enforced by tests, and is labelled **internal**. An independent evaluation is still needed before any public claim | **H** for public claims |

### 4.5 Misuse

| ID | Threat | Mitigation | Residual |
|---|---|---|---|
| T-34 | Using VeriLeak to recover data from someone else's badly redacted document | VeriLeak only reports **that** and **where** a value you already know is present. There is no "unredact" feature and values are never printed | M (inherent) |

## 5. Known gaps

These are open and visible in reports where they apply:

- multi-character look-alikes (T-15);
- text in images (no OCR), EXIF and other image metadata;
- length and position side channels (a black box the exact width of a name);
- XLSX, PPTX, ODT and legacy `.doc` (reported `UNSUPPORTED`);
- macOS worker memory limit is polled, not enforced (T-07);
- no mutation testing; fuzzing is time-limited (see T-05);
- no check of expected-values file permissions (T-27).

See [limitations.md](limitations.md) for the user-facing list.
