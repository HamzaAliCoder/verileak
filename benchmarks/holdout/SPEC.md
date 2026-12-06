# Internal holdout benchmark — specification

> **Status: INTERNAL.** This corpus, its generator and VeriLeak were written by
> the same author. It is kept apart from the development fixtures, but it is
> **not independent**. Results from it must always be labelled "internal
> holdout" until an independent person or organisation has reviewed or
> replaced it (see [External validation](#external-validation-proposal)).

## 1. Purpose

The G3 baseline (32 cases) reused the test-suite generators, so it measured
VeriLeak on inputs it had been built against. This benchmark adds:

- a separate generator (`generate.py`) that imports nothing from `tests/` or
  from VeriLeak, with its own value pool;
- several generators per format, so that one producer's quirks do not decide
  the result;
- more cases: at least 200 positives and 100 negatives, plus cases that must
  be flagged (the value is present but in a place VeriLeak cannot read) and
  malformed or limit cases;
- metrics at file, channel and entity level.

## 2. Separation rules

1. `benchmarks/holdout/` must not import `tests/`, `canaries`, the test
   fixtures or `verileak` itself (the harness `run.py` imports `verileak`;
   the generator does not). A unit test enforces this.
2. Values come from a separate syllable pool. A unit test checks that the
   pool cannot produce the development canaries.
3. Case identifiers (`HO-…`) must never appear in `src/`. A unit test
   enforces this.
4. The generator and this specification are committed **before** VeriLeak
   is first run on the corpus. The commit hash is recorded with every result.
5. **Burned cases.** If a VeriLeak change is made because of a holdout
   result, the cases that motivated it are marked burned in
   `burned.json` with the commit and reason. Burned cases are reported
   separately and are no longer counted as holdout.
6. The generated corpus is not committed. It is regenerated from the seed.
   Values, labels, generators and variants are the same for the same seed,
   but the bytes are **not** identical between generations (zip timestamps,
   PDF `/ID` entries). The manifest records the SHA-256 of every file, so a
   result always identifies the exact files it was measured on.

## 3. Case labels

| Label | Meaning | Correct VeriLeak result |
|---|---|---|
| `positive` | a value is present in a channel VeriLeak claims to read | `LEAK_DETECTED` |
| `negative` | no listed value is present (clean file, look-alike, partial value, value inside a longer word, properly rewritten file) | `NO_FINDINGS_WITHIN_SCOPE` |
| `must_flag` | a value is present, but only in a place VeriLeak does not claim to read (encrypted, unsupported filter, binary part, DTD part, image) | any non-success state; `LEAK_DETECTED` is also correct |
| `malformed` | the file is corrupt, truncated or exceeds a limit | any non-success state |

## 4. Outcomes

| Outcome | Definition |
|---|---|
| TP | positive or must_flag, `LEAK_DETECTED` |
| FN_SILENT | positive or must_flag, `NO_FINDINGS_WITHIN_SCOPE`. **False assurance: the most serious error.** |
| FN_FLAGGED | positive or must_flag, another non-success state |
| TN | negative, `NO_FINDINGS_WITHIN_SCOPE` |
| FP | negative, `LEAK_DETECTED` |
| FLAGGED_CLEAN | negative, another non-success state |
| FAIL_CLOSED_OK | malformed, non-success |
| FAIL_OPEN | malformed, `NO_FINDINGS_WITHIN_SCOPE` |

## 5. Metrics

File level:
- recall on positives = TP / positives;
- **silent-miss rate** = FN_SILENT / (positives + must_flag);
- flagged-miss rate = FN_FLAGGED / positives;
- must_flag handled = (TP + FN_FLAGGED) / must_flag;
- false-positive rate = FP / negatives;
- incomplete rate on negatives = FLAGGED_CLEAN / negatives;
- fail-open rate = FAIL_OPEN / malformed.

Channel level: for each TP on a positive, whether at least one finding was
reported through the labelled channel (prefix match on the channel ID).

Entity level: a case can hold several values in different channels. Each
value is an entity; entity recall = entities found / entities planted.

Cost: wall time per file and peak Python heap (tracemalloc) per file,
reported as median and maximum, with the platform and Python version.

Uncertainty: with n cases in a group, one case moves a rate by 1/n. Rates are
reported with Wilson 95 % intervals. No claim is made from a difference
that the intervals do not support.

## 6. Privacy of results

Results contain case IDs, labels, outcomes, channel IDs, value **references**
(`expected:…`) and timings. They never contain values. `run.py` checks every
result file for every planted value before it finishes and fails if one is
found.

## 7. Reproduction

```sh
uv sync
uv run python benchmarks/holdout/generate.py --seed 20261206 --out benchmarks/holdout/.corpus
uv run python benchmarks/holdout/run.py --corpus benchmarks/holdout/.corpus --out benchmarks/results
```

The manifest (`manifest.json` in the corpus) lists every case with its
label, channel, generator, variant and SHA-256. Values are stored in the
manifest because the harness needs them. They are synthetic, and the corpus
directory is ignored by git.

## External validation proposal

Not started. Nobody has been contacted. The tooling for step 2 exists:
the [sealed corpus kit](../sealed/README.md) scores VeriLeak on someone
else's files, and only value-free result files leave their machine.
Proposed steps, for the owner to approve one by one:

1. Ask an independent reviewer to read this specification and the generator,
   and to report cases that are easy for VeriLeak by construction.
2. Ask them to create a small sealed set (their own documents with their own
   synthetic values, made with tools they choose: Word, LibreOffice,
   Acrobat, scanners). VeriLeak's author does not see the files, only the
   aggregate results.
3. Run VeriLeak and the comparators on the sealed set with the reviewer, and
   publish the method, the tool versions and the aggregate results together,
   including failures.
4. Only after this may a result be called "independent".

## Change log

| Generator version | Change | Reason | VeriLeak changed because of it? |
|---|---|---|---|
| 1 | first version (cfc6bad) | — | — |
| 2 | channel label of the two Markdown families corrected from `markdown.*` to `md.body` | the labels named a channel that does not exist; found in the first run | no. No case is burned: the files are unchanged, only the expected channel label |

A defect outside detection was also found in the first run: every file
read allocated the full file-size limit (about 100 MB of Python heap). It
was fixed in VeriLeak (`a31eba2`). This did not change any detection
outcome, so no case is burned; the memory figures of the first run are
kept as recorded and are not comparable with later runs.
