# Internal holdout: results and how to read them

> **INTERNAL.** The corpus, its generator and VeriLeak were written by the
> same author. The generator is separate from the test suite (enforced by
> tests), but the author knew which channels VeriLeak reads when choosing the
> cases. These results show that VeriLeak does what it was designed to do on
> synthetic files. They are **not** evidence of real-world reliability and
> must not be quoted without this note. See [SPEC.md](SPEC.md).

Corpus: seed 20261206, generator version 2, 355 files (221 positive,
108 negative, 16 must-flag, 10 malformed or over a limit). Windows 11,
Python 3.13. Raw results are in `benchmarks/results/` with the SHA-256 of
every file measured.

## VeriLeak

| Run | Result file | Isolation | Recall (positives) | Silent misses | False positives | Must-flag not success | Fail-open | Median time per file |
|---|---|---|---|---|---|---|---|---|
| 1 (generator v1) | `2026-12-06T005946Z-holdout-verileak` | none | 221/221 | 0/237 | 0/108 | 16/16 | 0/10 | 0.053 s |
| 2 | `2026-12-06T010339Z-holdout-verileak` | none | 221/221 | 0/237 | 0/108 | 16/16 | 0/10 | 0.016 s |
| 3 | `2026-12-06T010647Z-holdout-verileak` | process | 221/221 | 0/237 | 0/108 | 16/16 | 0/10 | 0.44 s |

With 221 positives, the Wilson 95 % interval for recall is 98.3–100 %; for
108 negatives the false-positive interval is 0–3.4 %. With 16 must-flag and
10 malformed cases the intervals are wide (80.6–100 % and 0–27.8 %).

What the runs found that was **not** a detection result:

- run 1: four Markdown cases named a channel that does not exist (a
  labelling error in the generator, fixed in version 2);
- run 1: every file read allocated the whole size limit, about 100 MB of
  Python heap per file. Fixed in VeriLeak `a31eba2`; median peak heap is now
  about 1 MB.

The 16 must-flag cases (value only in an LZW stream, JavaScript, a binary
attachment, an encrypted PDF, image bytes, an XML part with a DTD, an
embedded XLSX, an encrypted Office file) all end `UNSUPPORTED` or `INCOMPLETE`
(the two encrypted kinds); none is detected as a leak, and none is reported
as success.

## Comparison

Result file: `2026-12-06T011110Z-holdout-comparison`. Versions: pypdf 7.2.0,
x-ray 0.4.0 (PyMuPDF 1.24.14), pdf-redaction-leak-checker at commit
`8b15277f`, pdftotext 4.00 (Xpdf, the copy bundled with Git for Windows;
Poppler's pdftotext may behave differently).

Each tool is scored **only within its declared scope**. A case outside it is
`UNSUPPORTED`, not a miss.

| Tool | Scope | Positives in scope | Negatives in scope | Must-flag in scope | Malformed in scope |
|---|---|---|---|---|---|
| VeriLeak | all | 221 TP | 108 TN | 16 flagged | 10 failed closed |
| naive extract + search | all | 42 TP, 177 silent, 2 flagged | 106 TN, 2 flagged | 12 silent, 4 flagged | 4 fail-open, 6 failed closed |
| raw byte search | all | 21 TP, 200 silent | 108 TN | 2 TP, 14 silent | 10 fail-open |
| pdftotext + search | PDF (108 positives) | 44 TP, 64 silent | 46 TN | 6 silent, 2 flagged | 2 fail-open, 3 failed closed |
| x-ray | PDF, text under shapes (5 positives) | 5 TP | 44 TN, 2 FP | 6 silent, 2 flagged | 2 fail-open, 3 failed closed |
| pdf-redaction-leak-checker | PDF (108 positives) | 90 TP, 18 flagged | 2 FP, 44 flagged | 4 TP, 4 flagged | 5 failed closed |

### Reading this fairly

- **Most positives use a Unicode variant** (upper case, no-break space,
  zero-width space, fullwidth, doubled space). The naive pipelines search for
  the exact string, which is what such scripts usually do. Restricted to the
  62 positives written exactly, the naive pipeline found 36, raw byte search
  21, pdftotext 19 of 26 PDFs and the checker 25 of 26 PDFs (one flagged).
  VeriLeak found 62.
- **x-ray does not take values.** It reports any text under a filled
  rectangle. Its two "false positives" are negative files that do have text
  under a box, just not the listed value; for x-ray's purpose they are
  correct. It also prints the text it finds: in the case checked by hand it
  printed the part of the name under the box, not the whole value, which is
  why the "output contained a value" check (whole value) is 0.
- **pdf-redaction-leak-checker** is the closest tool. It found most PDF
  positives and was never silent on them. On 44 of 46 PDF negatives it gave a
  non-clean verdict rather than "clean" (it does not claim verification when
  unsure, a cautious design). Its two false positives were linearised files
  holding a look-alike or partial name.
- **Raw byte search** cannot fail, so it "succeeds" on every malformed file.
  It only finds values stored uncompressed.
- **The naive pipeline** strips tags from `word/document.xml` without
  parsing it, so broken or huge XML still "succeeds" (4 fail-open).
- **Runtime** (all 355 files, in-process): VeriLeak 5.4 s, naive 0.6 s, raw
  0.07 s, pdftotext 4.5 s, x-ray 142 s, checker 42 s. x-ray and the checker
  start a new process for every file, so their numbers include start-up.

### What this does not show

- Real documents: none were used.
- Formats other than PDF, DOCX and text formats.
- Adversarial files built to defeat VeriLeak by someone other than its
  author.
- Whether the variant mix (about two thirds non-exact) is realistic. It was
  chosen to test normalisation, not to model real documents.
