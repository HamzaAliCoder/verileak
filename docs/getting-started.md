# Getting started

VeriLeak needs Python 3.11 or newer. It runs on Linux, macOS and Windows and
has three runtime dependencies (pypdf, click, defusedxml).

## Install

```sh
pipx install verileak        # or: uv tool install verileak, or: pip install verileak
verileak selftest
```

To try it without installing: `uvx verileak demo ./verileak-demo`.

`selftest` checks the installation on synthetic files and prints no values
or paths. Optional: `pip install ".[fast]"` adds pyahocorasick for faster
matching of long value lists.

## See it work first

```sh
verileak demo ./verileak-demo
verileak verify ./verileak-demo/documents --expected-file ./verileak-demo/expected.txt
```

`demo` writes six synthetic documents with one fictional name into a new
folder (it never overwrites). Five still contain the name somewhere a viewer
does not show it.

## Check a file for values that should be gone

1. Put the values that must not appear in a file, one per line, **outside
   your repository or in an ignored directory**:

   ```text
   Zara Testperson
   zara.testperson@example.com
   ```

2. Run:

   ```sh
   verileak verify redacted.pdf --expected-file ~/private/expected.txt
   ```

3. Read the status:

| Status | Exit code | What to do |
|---|---|---|
| `NO_FINDINGS_WITHIN_SCOPE` | 0 | nothing found in everything that was inspected; read the coverage list |
| `LEAK_DETECTED` | 1 | a value is still in the file; the report says which channel (text, revision, metadata…) |
| `INCOMPLETE` / `UNSUPPORTED` | 2 | part of the file could not be inspected; it is **not** verified |
| `ERROR` | 3 | the file could not be processed |

Values are never printed. Findings refer to them as `expected:file1:2`
(file 1, line 2).

## Without a list of values

```sh
verileak scan exports/
```

runs the built-in detectors for common identifiers and secrets.

## Next steps

- In tests: the pytest plugin ([integrations](integrations.md)).
- Before commits: the pre-commit hooks.
- In CI: the GitHub Action, with SARIF output.
- What each format exposes: [formats and channels](formats.md).
- What is not checked: [limitations](limitations.md).
