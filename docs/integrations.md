# Integration design

> **Partly built.** Built so far: the CLI, JSON and SARIF output, the pytest
> plugin and the Python API. Everything else below is a design. Nothing has been published
> as a separate package, GitHub Action or plugin. Interfaces may change.

The aim is to run VeriLeak where documents are **produced**: in tests, in
commits and in CI. One integration is built at a time, starting with the one
that gives developers repeated value.

## Building blocks that exist today

| Block | Use |
|---|---|
| `verileak verify PATHS --expected-file FILE` | exit codes 0 / 1 / 2 / 3 for scripts and CI |
| `--format json -o report.json` | machine-readable report (schema `verileak-report/1`) |
| `--format sarif -o report.sarif` | SARIF 2.1.0 for code-scanning tools |
| `--path-style hashed` | report without file names, for public logs |
| `--isolation process` | each file in a bounded worker (default in the CLI) |
| `verileak.scan()`, `scan_text()`, `raise_for_status()` | Python API |

Values always come from a file, stdin or the Python API, never from a
command-line argument. Every integration must keep that rule.

## Priority

| # | Integration | Why first or later | Effort |
|---|---|---|---|
| 1 | **pytest plugin** | Developers who generate PDFs or DOCX (reports, invoices, exports) can assert that a test fixture's personal data never reaches the output. Runs on every test run: the most frequent use | small |
| 2 | **SARIF output** | Lets GitHub code scanning and other tools show findings without new UI; needed by the CI integrations | small |
| 3 | **pre-commit hook** | Stops committed documents that still contain known values | small |
| 4 | **GitHub Action / GitLab CI template** | Wraps the CLI; depends on SARIF and on the release being published | medium |
| 5 | **Document publishing check** | A step before a document is released (court filing, FOI response, data-room upload) | medium |
| 6 | **AI / RAG ingestion check** | Verify that documents entering a retrieval index do not contain listed values | medium |

## 1. pytest plugin (built)

```python
# conftest.py — the plugin is opt-in, never loaded automatically
pytest_plugins = ["verileak.pytest_plugin"]


# test_export.py
def test_invoice_has_no_customer_data(tmp_path, verileak):
    pdf = render_invoice(customer=FAKE_CUSTOMER, redact=True, out=tmp_path)
    verileak.assert_absent(pdf, values=[FAKE_CUSTOMER.name, FAKE_CUSTOMER.iban])
```

- `verileak.assert_absent(paths, values, accept_incomplete=(), detectors="none")`
  fails unless the status is `NO_FINDINGS_WITHIN_SCOPE`: a leak fails, and so
  does anything not fully inspected, unless the test accepts those channels.
- `verileak.scan(...)` returns the report without asserting.
- The failure message lists the status, channel IDs and value references,
  never values. It is raised without a traceback, so `pytest -l` cannot print
  the values from local variables either, and it is checked with the output
  guard before it is shown.
- `verileak_isolation = process` in the pytest configuration runs each file in
  a bounded worker (default `none`, for speed).
- **Opt-in, not an entry point.** An automatic `pytest11` entry point would
  import VeriLeak in every test run of every project that has it installed.
  Explicit enablement follows the project's rule for plugins.

## 2. SARIF output (built)

`--format sarif` (or `Report.to_sarif()`) writes SARIF 2.1.0, checked
against the official schema during development:

- one `result` per finding: `ruleId` is the rule (`known-value` or a
  detector), the level follows the severity, the message holds only the
  reference (`expected:<list>:<line>`) and the channel; a stable
  `partialFingerprints` entry lets code-scanning tools track it;
- the location is the file (`artifactLocation`) plus a logical location
  with the channel, its instance and, for embedded documents, the path inside
  the container;
- every channel that was not fully inspected, and every error, is a
  `toolExecutionNotification` (accepted gaps as `note`), and
  `executionSuccessful` is false when the status is `ERROR`, so a viewer
  cannot show a partly read file as clean;
- allowlisted findings carry a `suppression`;
- `--path-style hashed` keeps file names out of the output;
- the output guard also checks the percent-decoded text, because URIs encode
  spaces and other characters.

## 3. pre-commit hook (proposed)

```yaml
- repo: <repository>
  rev: <tag>
  hooks:
    - id: verileak-verify
      args: [--expected-file, .verileak/expected.txt]
      types_or: [pdf, docx]
```

The expected-value file must be ignored by git; the hook refuses to run if it
is tracked.

## 4. CI templates (proposed)

- A composite GitHub Action and a GitLab CI include, both calling the
  released package pinned by version and hash.
- Expected values from a CI secret written to a file with mode 0600.
- Uploads SARIF, not the JSON report, to code scanning.
- Fails the job on exit codes 1, 2 or 3 by default.

## 5 and 6. Publishing and RAG checks (proposed)

Both reuse the Python API: a document is checked before it is released or
indexed, and anything other than `NO_FINDINGS_WITHIN_SCOPE` stops it.
Adapters for specific RAG frameworks are not planned until users ask for
them.

## Not planned

- A hosted service or any network feature.
- Integrations that need values on the command line.
