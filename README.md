<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/verileak-mark-dark.svg">
  <img src="docs/assets/verileak-mark.svg" alt="" width="72" height="72">
</picture>

# VeriLeak

[![PyPI](https://img.shields.io/pypi/v/verileak)](https://pypi.org/project/verileak/)
[![CI](https://github.com/HamzaAliCoder/verileak/actions/workflows/ci.yml/badge.svg)](https://github.com/HamzaAliCoder/verileak/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-hamzaalicoder.github.io-0b7285)](https://hamzaalicoder.github.io/verileak/)
[![Python 3.11–3.14](https://img.shields.io/badge/python-3.11%E2%80%933.14-3776ab)](pyproject.toml)
[![Licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-0b7285)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/HamzaAliCoder/verileak?style=social)](https://github.com/HamzaAliCoder/verileak/stargazers)

**Find what redaction missed.**

VeriLeak checks whether sensitive values you meant to remove are really gone
from a file. It also looks in places viewers do not show: earlier PDF
revisions, metadata, annotations, attachments, form fields, JSON keys and
CSV headers.

It never prints the values it finds. It also never declares a file "clean".
The best possible result is *no findings within the inspected scope*,
together with a record of what was and was not inspected.

> **Status: alpha (0.1.0).** Interfaces may change before 1.0.

## Features

- **Checks hidden places as well as visible text.** Earlier PDF revisions, unreferenced PDF objects,
  metadata, XMP, annotations, attachments, form fields, Word comments, tracked changes, headers and footers,
  JSON keys and CSV headers.
- **Catches values that only look different.** Matching survives zero-width characters, odd whitespace,
  case, Unicode compatibility forms and look-alike letters from other scripts.
- **Never prints what it finds.** Reports point to the location and the line in your expected-values file,
  never to the sensitive value itself.
- **Fails closed.** Anything it could not inspect is reported as partial. It never calls a file "clean".
- **Runs where you need it.** CLI, Python API, pytest plugin, pre-commit hooks, GitHub Action, SARIF output
  for code scanning.
- **Formats:** PDF, DOCX, JSON / JSON Lines, CSV / TSV, plain text and Markdown.

## Try it in one minute

```sh
pipx install verileak          # or: uv tool install verileak, or: pip install verileak
verileak demo /tmp/verileak-demo      # six synthetic documents, one fictional name
verileak verify /tmp/verileak-demo/documents \
    --expected-file /tmp/verileak-demo/expected.txt
```

<img src="docs/assets/demo.gif" alt="Animated terminal recording: Output of verileak demo and verileak verify: five synthetic documents reported as LEAK_DETECTED with their channels, one as NO_FINDINGS_WITHIN_SCOPE" width="100%">

The demo folder holds five documents where redaction went wrong (an
incrementally saved PDF, a PDF object no page uses, a tracked deletion in
Word, a forgotten comment, JSON unicode escapes) and one that was rewritten
properly. VeriLeak reports the five leaks with the channel of each, and the
sixth as `NO_FINDINGS_WITHIN_SCOPE`.

## Where it runs

| Where | How |
|---|---|
| Terminal | `verileak verify PATHS --expected-file FILE`, `verileak scan PATHS` |
| Python | `verileak.scan(...)` returns a report object |
| Tests | pytest plugin: `verileak.assert_absent(path, values=[...])` |
| Before commits | pre-commit hooks `verileak-verify`, `verileak-scan` |
| CI | GitHub Action `HamzaAliCoder/verileak`, SARIF for code scanning |
| Container | `docker run --rm -v "$PWD:/work:ro" ghcr.io/hamzaalicoder/verileak verify . --expected-file expected.txt` |

## Why

Redaction often fails in ways that are invisible on screen:
- a black box drawn over text that is still selectable;
- an incremental save that keeps the previous version of the file;
- a name left in the document properties;
- a value that only differs by a zero-width or no-break space.

Searching the visible text misses all of these. VeriLeak verifies the file
itself.

## Quick start

```sh
# values to look for, one per line (never on the command line)
printf 'Zara Testperson\n' > expected.txt
verileak verify redacted.pdf --expected-file expected.txt
```

Keep real expected-values files outside your repository, or ignored by git.
`verify` warns if one could be committed.

Real output for a synthetic PDF whose name was "redacted" by an incremental
save:

```text
redacted.pdf  [pdf]  LEAK_DETECTED
  high    KNOWN_EXACT         known-value     pdf.rev.page.content_strings  rev0/page1  expected:file1:1  (rev=0; only in superseded revisions; seen_by=P2)
  high    KNOWN_EXACT         known-value     pdf.rev.page.text  rev0/page1  expected:file1:1  (rev=0; only in superseded revisions; seen_by=P1)
  note    pdf.superseded_revision
  coverage: 12 channel instance(s) inspected, 0 other

Targets: 1 (1 LEAK_DETECTED)
Status: LEAK_DETECTED (exit 1)
Sensitive values were found. Values are never printed; see references.
```

To look for common identifiers without a list of values, use the built-in
detectors:

```sh
verileak scan exports/
```

The output shows a reference (`expected:file1:1`) instead of the value.
Matching file and folder names are shown as `<segment#n>`.

Each file is inspected in a separate worker process with a hard timeout and
a memory limit ([details](docs/isolation.md)). Use `--jobs 4` to run
several workers at once on large folders. To check that VeriLeak works
on your machine, run the built-in self-test. It uses synthetic files only,
and its output contains no values or paths, so you can attach it to a bug
report:

```sh
verileak selftest
```

For code-scanning tools, `--format sarif -o report.sarif` writes SARIF
2.1.0. Coverage gaps appear as tool notifications, so a partly inspected file
is never shown as clean.

In CI, use the GitHub Action, and before commits, the pre-commit hooks
([details](docs/integrations.md)):

```yaml
- uses: HamzaAliCoder/verileak@<tag>
  with:
    paths: exports/
    expected-values: ${{ secrets.VERILEAK_EXPECTED }}
```

In a test suite, enable the plugin (`pytest_plugins = ["verileak.pytest_plugin"]`)
and assert that generated files do not contain your fixture data:

```python
def test_export(tmp_path, verileak):
    verileak.assert_absent(make_export(tmp_path), values=["Zara Testperson"])
```

## Results and exit codes

| Status | Exit code | Meaning |
|---|---|---|
| `LEAK_DETECTED` | 1 | at least one value or detector match was found |
| `ERROR` | 3 | a target could not be processed |
| `INCOMPLETE` | 2 | something could not be inspected (limit, timeout, encryption, partial decoding) |
| `UNSUPPORTED` | 2 | a format or part is not supported (for example images without OCR) |
| `NO_FINDINGS_WITHIN_SCOPE` | 0 | nothing found in the inspected scope, which is not a guarantee |
| usage error | 64 | invalid arguments or configuration |

The worst status wins. One unreadable file in a folder makes the whole
result non-success. You can accept specific gaps on purpose, for example
`--accept-incomplete 'pdf.rev.page.image'`. Accepted gaps are listed in the
report. Errors can never be accepted.

## What is checked

| Format | Channels |
|---|---|
| Text, Markdown | body (UTF-8, UTF-16; other encodings marked partial), HTML comments noted |
| JSON, JSON Lines | keys, strings (escapes decoded), number literals, every duplicate key |
| CSV, TSV | header, cells, and values split across neighbouring cells |
| DOCX | body, headers, footers, notes, comments, text boxes (runs joined; accepted and original views of tracked changes), hidden text, authors, field codes, alt text, bookmarks, document properties, custom XML, relationship targets, every other XML part, entry names, embedded documents |
| PDF (spike) | page text by two independent paths (the second also reads Form XObjects), every incremental revision, objects that no revision references, document info, XMP, form fields, annotations, outlines, attachments |
| All | the file name |

Matching runs on several normalised forms of the text. They handle Unicode
compatibility forms, case, zero-width characters, whitespace variants,
digits from other scripts and look-alike letters from other scripts
(Cyrillic "а" for Latin "a"). Findings say which form matched.

See [docs/limitations.md](docs/limitations.md) for what is **not** checked and
[docs/formats.md](docs/formats.md) for every channel ID.

## Python API

```python
from verileak import scan

report = scan("exports/", expected=["Zara Testperson"])
print(report.status, report.exit_code())
report.write_json("verileak-report.json")  # never overwrites an existing file
```

## Comparison

Two **internal** synthetic benchmarks compare VeriLeak with naive text
search, raw byte search, pdftotext, x-ray and pdf-redaction-leak-checker,
each scored only within its own scope:

- a 32-case baseline ([benchmarks/README.md](benchmarks/README.md));
- a 355-case holdout made by a separate generator
  ([results and how to read them](benchmarks/holdout/RESULTS.md)).

Both were written by VeriLeak's author and use no real documents, so they are
not evidence of real-world reliability. Read the notes before drawing
conclusions.

## Documentation

- [Formats and channels](docs/formats.md), [limitations](docs/limitations.md),
  [worker isolation](docs/isolation.md)
- [Architecture](docs/architecture.md), [threat model](docs/threat-model.md)
- [Getting started](docs/getting-started.md), [integrations](docs/integrations.md) (pytest, SARIF, pre-commit, GitHub Action)
- [Benchmarks and how to reproduce them](docs/benchmarks.md)
- [Experiments: what text extraction misses in PDF and Word files](benchmarks/experiments/README.md) (internal, reproducible)
- [Roadmap](ROADMAP.md), [changelog](CHANGELOG.md), [citation](CITATION.cff)

## Contributing

Bug reports, false positives, false negatives and new format ideas are all welcome.

- Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md).
- Look for issues labelled [`good first issue`](https://github.com/HamzaAliCoder/verileak/labels/good%20first%20issue)
  or [`help wanted`](https://github.com/HamzaAliCoder/verileak/labels/help%20wanted).
- Found a redaction failure VeriLeak misses? Open an issue with a **synthetic** reproduction. Never attach a real
  document.
- Report security problems privately as described in [SECURITY.md](SECURITY.md).

If VeriLeak is useful to you, a ⭐ on the repository helps other people find it.

## Security

See [SECURITY.md](SECURITY.md). VeriLeak reads files and never modifies,
executes or uploads them.

## Official sources

VeriLeak is founded and maintained by Hamza Ali
([@HamzaAliCoder](https://github.com/HamzaAliCoder)). The only official
sources are:

- code and releases: https://github.com/HamzaAliCoder/verileak
- package: https://pypi.org/project/verileak/ (`pip install verileak`)
- documentation: https://hamzaalicoder.github.io/verileak/

Forks and modified versions are welcome under the licence but are not
official releases; see [GOVERNANCE.md](GOVERNANCE.md) and
[TRADEMARK.md](TRADEMARK.md).

## Licence

Apache-2.0. See [LICENSE](LICENSE), [NOTICE](NOTICE) and
[COPYRIGHT.md](COPYRIGHT.md). The name and logo are covered by
[TRADEMARK.md](TRADEMARK.md).
