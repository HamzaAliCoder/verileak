# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Container image `ghcr.io/hamzaalicoder/verileak`, built from the released PyPI package and published on each release.

### Added
- Governance, copyright, authorship and name/logo policy: GOVERNANCE.md,
  COPYRIGHT.md, AUTHORS.md, TRADEMARK.md; official sources listed in the
  README, the documentation, NOTICE and CITATION.cff.
- CONTRIBUTING.md now accepts external pull requests (Apache-2.0 section 5,
  Developer Certificate of Origin sign-off).
- `scripts/check_commit_identity.py`: CI and a maintainer pre-push hook
  (`.githooks/pre-push`) reject commits that use the maintainer's name
  without the maintainer's no-reply address; addresses are never printed.
- Package metadata lists the maintainer.
- `benchmarks/experiments`: two reproducible internal experiments (PDF and DOCX)
  comparing text-extraction checks with VeriLeak on synthetic redaction
  mistakes, with fixtures, checksums and raw results; a test keeps the
  published VeriLeak result true for every fixture.
- Documentation site: link-preview (OpenGraph) tags with the social card,
  page descriptions, `sitemap.xml` and `robots.txt`.

### Fixed
- Package metadata now lists project URLs (documentation, repository,
  issues, changelog), so the PyPI page links back to the project.

### Changed
- docs/limitations.md cites the glyph-position redaction attack
  (Bland, Iyer and Levchenko, PoPETs 2023) under side channels.

## [0.1.0] - 2026-12-06

First public release: 0.1.0rc1 plus the changes below. Published to PyPI
with trusted publishing, a build provenance attestation and a CycloneDX
SBOM.

### Added
- Release workflow (PyPI trusted publishing, provenance, SBOM) and GitHub
  Pages deployment for the documentation.
- The PyPI project page shows the README with working links and images
  (relative links are rewritten to GitHub URLs when the package is built).
- Supported-versions table in SECURITY.md, README badges and a social
  preview card.

### Fixed
- A closed output pipe (`verileak version | head -1`) no longer prints a
  traceback; the command exits with status 1.

## [0.1.0rc1] - 2026-12-06

First release candidate. Built and verified locally; not published.

### Changed
- macOS: the worker memory limit is now polled. The parent reads the
  worker's physical footprint every 50 ms and kills it above the limit
  (`limit.memory_polled`, result `ERROR`); results carry
  `worker.memory_limit_polled` instead of `worker.memory_limit_unenforced`.
- Worker start-up: adapters are imported on first use, so a worker loads
  only the parser its file needs (about 32% less time on a mixed set of
  small files).

### Added
- `verileak demo DIR`: six synthetic documents showing five ways redaction
  fails (incremental PDF save, unreferenced PDF object, tracked deletion,
  comment, JSON unicode escapes) and one correct rewrite.
- Fuzz tests for the text, Markdown, JSON and CSV adapters, including
  detection of values written with JSON unicode escapes and inside quoted
  CSV fields.
- GitHub Action (`action.yml`, composite): checks paths against expected
  values from a secret (written to a private file, never on a command line)
  or runs the built-in detectors; writes SARIF, JSON or text; outputs the
  exit code. Tested in CI on Linux, Windows and macOS.
- pre-commit hooks `verileak-verify` and `verileak-scan` for PDF and DOCX.
- `verify --require-ignored`: exit 64 before scanning when an
  expected-values file could be committed (used by the pre-commit hook).
- Sealed corpus kit (`benchmarks/sealed`): someone other than the author
  scores VeriLeak on their own labelled files with `run.py`; `--check`
  validates the manifest and hashes; result files carry no values and are
  checked for them before the run ends.
- CI builds a CycloneDX 1.5 SBOM of the runtime dependencies
  (`dist/verileak.cdx.json`) next to the wheel.
- `verify` warns on stderr when an expected-values file is tracked by git or
  sits in a work tree without being ignored (threat T-27). The warning names
  the file by its label (`file1`), never its path or values.
- `--jobs N` / `scan(jobs=N)`: up to N isolated workers at the same time,
  each file still in its own fresh process; target order is unchanged.
- Structure-aware fuzz tests for the PDF and DOCX adapters (`tests/fuzz`):
  every mutated file must produce a report, never print the planted value
  and never report success after a failed or partial parse; lossless
  repacking must keep a detected leak. A weekly CI job runs them randomised.
- Opt-in pytest plugin `verileak.pytest_plugin` with a `verileak` fixture:
  `assert_absent()` fails on leaks and on anything not fully inspected;
  failure messages contain no values.
- `--format sarif` and `Report.to_sarif()`: SARIF 2.1.0 output. Coverage
  gaps and errors are tool notifications; allowlisted findings are
  suppressions; the output guard also checks percent-decoded text.
- View V4: look-alike characters from other scripts (Unicode confusables,
  UTS #39, data file 16.0.0) are matched. Such findings have the new
  evidence class `KNOWN_CONFUSABLE` and severity medium.
- Verification engine.
  - Statuses in precedence order: `LEAK_DETECTED`, `ERROR`, `INCOMPLETE`,
    `UNSUPPORTED`, `NO_FINDINGS_WITHIN_SCOPE`. There is no "clean" state.
  - A per-channel coverage record; unfinished channels cannot become
    success.
- Unicode normalisation views with offset maps, and an Aho-Corasick matcher
  in pure Python, with optional `pyahocorasick`.
- Expected values from files, standard input or `VERILEAK_EXPECTED_FILE`,
  with short-value rejection and keyed HMAC fingerprints.
- Output guard, path and location sanitising, and hashed path style.
- File discovery with symlink and special-file safety, and bounded reading.
- Adapters for text, Markdown, JSON, JSON Lines and CSV/TSV.
- PDF adapter (technical spike):
  - every revision, read through two extraction paths; the second path
    also reads Form XObjects, with a cycle check and a depth limit;
  - metadata, XMP, form fields, annotations, outlines and attachments;
  - objects that no revision references, including members of object
    streams, with per-object coverage gaps for undecodable data and a
    `max_pdf_objects` bound on the reference walk.
- Worker-process isolation (default on the command line): hard timeout,
  memory limit (Job Object on Windows, `RLIMIT_AS` on Linux; reported as
  unenforced on macOS), JSON results validated field by field, no values on
  the command line.
- `verileak selftest`: sixteen checks on synthetic files (leaks in text,
  JSON, CSV, PDF page text, metadata, superseded revisions, unreferenced
  objects, DOCX deleted text and comments; clean controls; fail-closed
  cases) and an environment summary
  without values, paths or user names. Run in CI on every platform and
  against the installed wheel.
- DOCX adapter: every zip entry, two views of tracked changes, runs joined
  per paragraph, comments, notes, headers and footers, authors, properties,
  relationships, alt text, field codes, custom XML, embedded documents as
  child targets. XML through defusedxml with DTDs forbidden; archive entry
  count, entry size and nesting depth bounded; nothing extracted to disk.
- Password-protected Office files are reported as encrypted.
- Eight built-in detectors with evidence classes (validated, format,
  context).
- Command line: `verileak scan`, `verileak verify`, `verileak version`.
- A 32-case synthetic baseline comparison in `benchmarks/`.

### Known limitations
- See [docs/limitations.md](docs/limitations.md).
