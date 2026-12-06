# Integration design

> **Design only.** None of the integrations below exists yet, except the
> existing CLI, JSON output and Python API. Nothing has been published as a
> separate package, GitHub Action or plugin. Interfaces may change.

The aim is to run VeriLeak where documents are **produced**: in tests, in
commits and in CI. One integration is built at a time, starting with the one
that gives developers repeated value.

## Building blocks that exist today

| Block | Use |
|---|---|
| `verileak verify PATHS --expected-file FILE` | exit codes 0 / 1 / 2 / 3 for scripts and CI |
| `--format json -o report.json` | machine-readable report (schema `verileak-report/1`) |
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

## 1. pytest plugin (proposed)

```python
def test_invoice_has_no_customer_data(tmp_path, verileak):
    pdf = render_invoice(customer=FAKE_CUSTOMER, redact=True, out=tmp_path)
    verileak.assert_absent(pdf, values=[FAKE_CUSTOMER.name, FAKE_CUSTOMER.iban])
```

- A fixture `verileak` wrapping `scan()` with `detectors="none"`.
- `assert_absent` fails on `LEAK_DETECTED` **and** on any incomplete,
  unsupported or error status, unless the test explicitly accepts it.
- The failure message lists channel IDs and value references, never values,
  so CI logs stay clean.
- Shipped as an entry point inside the main package (`pytest11`), enabled
  only when pytest loads it; no extra dependency.

## 2. SARIF output (proposed)

- `--format sarif`: one result per finding (`ruleId` = channel ID, message
  without values, location = file and channel path) and one notification per
  coverage gap.
- Paths hashed when `--path-style hashed` is used.
- The output guard applies as for every format.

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
