# Benchmarks

Every number VeriLeak publishes can be reproduced from this repository. All
data is synthetic.

| Benchmark | What it measures | Independence | Where |
|---|---|---|---|
| G3 baseline (32 cases) | first comparison with two other tools | none: shares generators with the tests | `benchmarks/README.md` |
| Internal holdout (355 files) | detection, silent misses, false positives, fail-open, by channel | **internal**: separate generator, same author | `benchmarks/holdout/SPEC.md`, `RESULTS.md` |
| Sealed corpus kit | the same metrics on someone else's files, without sharing them | independent once run by an unrelated party | `benchmarks/sealed/README.md` |
| Extraction experiments (10 files) | what a text-extraction check concludes on PDF and DOCX redaction mistakes | **internal** | `benchmarks/experiments/README.md` |

## Latest internal holdout result

355 files, seed 20261206, process isolation: 221/221 positives detected,
0 silent misses, 0/108 false positives, 16/16 must-flag files flagged,
0/10 malformed files reported as success. These are **internal** results:
the corpus, its generator and VeriLeak share one author. Wilson 95 %
intervals are in the result files; for example 0/108 false positives means
a rate below about 3.4 %, not zero.

## Experiments: what text extraction misses

Two small experiments ask whether checking a redacted file by extracting and
searching its text finds the name that was left behind. Three PDF extractors
returned the name when a black box was drawn over it, but none of them showed a
name kept only in an earlier PDF revision or in the metadata. The three DOCX
extractors did not show tracked deletions, comments or document properties.
VeriLeak 0.1.0 reported all eight leaks and passed both correctly redacted files.
Method, commands, versions and limitations are in
[benchmarks/experiments](https://github.com/HamzaAliCoder/verileak/blob/main/benchmarks/experiments/README.md).

## Reproduce

```sh
uv sync
uv run python benchmarks/holdout/generate.py --seed 20261206 --out benchmarks/holdout/.corpus
uv run python benchmarks/holdout/run.py --corpus benchmarks/holdout/.corpus \
    --out benchmarks/results --isolation process
```

Results are written as new timestamped files and never overwrite earlier
ones. The comparison with other tools (`benchmarks/holdout/compare.py`)
needs the comparators installed separately; see `benchmarks/README.md`.

## Measure VeriLeak on your own documents

Use the sealed corpus kit (`benchmarks/sealed/README.md`): label your own
files, run one command, and share only the result files, which contain no
values. Results from people unrelated to the project are the only way the
benchmark can become independent.
