# Architecture

VeriLeak is a single Python package with no network code and no temporary
files. This page shows how a file becomes a report.

## Data flow

```mermaid
flowchart LR
    subgraph inputs[Inputs]
        F[files and directories<br/>untrusted]
        E[expected values<br/>secret: file or stdin]
    end
    subgraph run[VeriLeak run]
        L[loader.py<br/>discover, read with a byte limit]
        S{sniff<br/>content signature}
        W[worker.py<br/>optional isolated process<br/>deadline + memory limit]
        A[adapters/<br/>pdf, docx, text, json, csv]
        C[engine.py<br/>channels and coverage]
        N[normalize.py<br/>several Unicode views]
        M[matching.py<br/>Aho–Corasick + detectors]
        P[policy.py<br/>acceptance, allowlist]
        G[guard.py<br/>output guard]
    end
    R[report.py<br/>text, JSON<br/>no values]

    F --> L --> S --> W --> A
    E --> M
    A -- surfaces --> C --> N --> M --> C
    C --> P --> G --> R
```

1. **Loader** (`loader.py`) walks the inputs without following symlinks,
   opens only regular files and reads each one with a hard byte limit.
2. **Sniffing** chooses an adapter from the content signature, not only the
   extension. Formats without an adapter become `UNSUPPORTED`.
3. **Worker** (`worker.py`, `_worker.py`, `_winjob.py`): with
   `--isolation process` (the CLI default) each file is inspected in a fresh
   Python process. Expected values reach it through a pipe. The parent
   enforces a deadline and a memory limit (a Job Object on Windows,
   `RLIMIT_AS` on Linux) and validates the JSON result strictly. See
   [isolation.md](isolation.md).
4. **Adapters** (`adapters/`) open **channels** (one place a value can hide,
   for example `pdf.rev.info` or `docx.comments`) and emit text **surfaces**
   into them. A channel that fails, hits a limit, is encrypted or cannot be
   decoded records that state instead of silently returning nothing.
5. **Engine** (`engine.py`) keeps the coverage state of every channel
   instance, applies the time and size **budget** (`budget.py`), and handles
   embedded documents as child targets.
6. **Normaliser** (`normalize.py`) produces several views of each surface
   (exact, case- and width-folded, with invisible characters and spacing
   removed) and keeps offset maps back to the original text.
7. **Matching** (`matching.py`, `detectors/`) finds expected values with an
   Aho–Corasick automaton and optional detectors, with word-boundary checks.
8. **Policy** (`policy.py`) decides the status from findings and coverage:
   anything not fully inspected prevents success unless explicitly accepted.
9. **Output guard** (`guard.py`) checks every output for every value. If one
   is found, nothing is written and the status is `ERROR`.

## Status

```mermaid
flowchart TD
    A{any finding?} -- yes --> LEAK[LEAK_DETECTED · exit 1]
    A -- no --> B{any error, or a channel<br/>that failed to parse?}
    B -- yes --> ERR[ERROR · exit 3]
    B -- no --> C{any channel not inspected<br/>and not accepted?}
    C -- limit / timeout / encrypted / partial --> INC[INCOMPLETE · exit 2]
    C -- unsupported --> UNS[UNSUPPORTED · exit 2]
    C -- no --> OK[NO_FINDINGS_WITHIN_SCOPE · exit 0<br/>not a guarantee]
```

## PDF in more detail

```mermaid
flowchart LR
    B[file bytes] --> RV[split into incremental revisions]
    RV --> R1[for each revision:<br/>pypdf reader]
    R1 --> P1[path 1: pypdf text]
    R1 --> P2[path 2: own content-stream decoder<br/>incl. Form XObjects]
    R1 --> MD[info, XMP, forms, annotations,<br/>outlines, attachments]
    B --> U[body scan: objects no revision references<br/>incl. object streams]
    P1 & P2 --> G[one channel group:<br/>a decode failure marks both]
```

## Design rules

- No value ever leaves the process except as a reference
  (`expected:<list>:<line>`) or a keyed fingerprint.
- Failure is never success: errors, limits, timeouts, encryption and
  unsupported content are all visible in the status.
- No `eval`, `exec`, pickle or shell; document scripts and macros are never
  run.
- Inputs are opened read-only; outputs are created exclusively.

See also [threat-model.md](threat-model.md) and [formats.md](formats.md).
