# Roadmap

VeriLeak is a release candidate (`0.1.0rc1`). Nothing has been published to PyPI yet. This
roadmap lists intended work in priority order; it carries no dates, and items
can change after review or user feedback.

## Now: harden and prove

- [x] Every incremental PDF revision, and objects no revision references
- [x] PDF text through two independent paths, including Form XObjects
- [x] Isolated worker processes with deadline and memory limit
- [x] Parallel isolated workers (`--jobs N`) and lazy adapter imports
- [x] `verileak selftest`
- [x] DOCX with tracked changes, comments, notes, properties, relationships and embedded documents
- [x] Internal holdout benchmark with a separate generator ([SPEC](benchmarks/holdout/SPEC.md))
- [x] Kit for independent evaluation on a sealed corpus ([benchmarks/sealed](benchmarks/sealed/README.md))
- [ ] Independent evaluation of the benchmark by someone other than the author
- [x] Fuzzing of the PDF and DOCX adapters (structure-aware, Hypothesis)
- [x] macOS worker memory limit: polled footprint watchdog (kernel enforcement is not available)

## Next: first release candidate

- [x] SARIF output for code-scanning tools
- [x] pytest plugin: assert that generated files do not contain given values
- [x] pre-commit hooks
- [x] Confusable characters (Unicode UTS #39), single characters
- [x] Warning when an expected-value file is inside a repository and not ignored
- [ ] Documentation website

## Later

- [ ] XLSX and PPTX
- [x] GitHub Action (in this repository; not yet on the Marketplace)
- [ ] GitLab CI template: designed, not built; see [integrations](docs/integrations.md)
- [ ] Verification of documents before they enter AI or RAG pipelines
- [ ] OCR for text in images (optional extra)

## Not planned

- Recovering or printing values from documents ("unredaction")
- A "clean" or "safe" verdict: VeriLeak only reports what it found within what it could inspect
- Network features or telemetry
