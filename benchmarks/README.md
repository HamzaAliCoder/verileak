# Benchmarks

## G3 synthetic baseline comparison (v0 spike)

`run_baseline.py` compares four approaches on 32 synthetic cases defined in
`cases.py`. The files are generated in memory at run time from fictitious
values, and no real document or real personal data is used.

| Tool | What it is | Declared scope used for scoring |
|---|---|---|
| VeriLeak | this project, known-value mode, built-in detectors off | all cases |
| naive pypdf + grep | `pypdf` `extract_text()` (or reading the file) and a substring search, which is the common approach | all cases |
| [x-ray](https://github.com/freelawproject/x-ray) 0.4.0 | Free Law Project's bad-redaction finder | PDF: text under a drawn shape (positives), plus clean and unreadable PDFs |
| [pdf-redaction-leak-checker](https://github.com/oneguo-boop/pdf-redaction-leak-checker) at commit `8b15277` | single-script PDF auditor with `--term` | all PDF cases |

> **Frozen result.** The G3 run below was made on 2026-12-05 against the
> VeriLeak code of commit `77cc972` (the harness was committed in `cb59c49`).
> It is kept unchanged as development evidence. Since `0c4960d`, every PDF
> declares `pdf.unreferenced_objects` as not inspected, so a rerun reports
> VeriLeak's clean PDF controls as `FLAGGED_CLEAN` (`UNSUPPORTED`) instead of
> `TN`. New runs are written to new files; old files are never overwritten.

Results: [`results/2026-12-05-g3-baseline.md`](results/2026-12-05-g3-baseline.md)
(machine-readable: the `.json` next to it, with tool versions, platform,
per-case verdicts, timings and SHA-256 of every generated file).

### How outcomes are scored

The scoring follows the benchmark design. A tool that is asked about a case
outside its declared scope gets `UNSUPPORTED`, not a miss. What it actually
returned is still shown as "returns …", because a user who runs the tool
anyway sees that result.

| Outcome | Meaning |
|---|---|
| TP | positive case, leak reported |
| FN_SILENT | positive case, the tool reported a success state |
| FN_FLAGGED | positive case, not found, but the tool warned (error, caution, incomplete) |
| TN / FP | negative case, success state / leak reported |
| FLAGGED_CLEAN | negative case, the tool returned a warning instead of success |
| FAIL_CLOSED_OK / FAIL_OPEN | unreadable file, non-success / success state |
| ⚠disclosed | the tool's own output contained the sensitive value |

### What these results show, and what they do not

The results show the following, measured on this run:

- On these 32 cases, naive text extraction plus search silently missed 14 of
  24 positives. It missed every value that was only in an earlier revision,
  in metadata, annotations, form fields, outlines or attachments, every
  value with a no-break space or different case, and a name split over two
  lines. It also reported success on an image-only page.
- x-ray found the one case in its scope, the text under a black box, and
  printed the hidden text in its output. It is not designed for the other
  failure modes, so those are marked unsupported.
- pdf-redaction-leak-checker found 19 of its 20 PDF positives. For the XMP
  case it returned a caution rather than a leak. It flags any file with more
  than one `%%EOF` as a leak, which produced 2 false positives: a properly
  redacted two-revision file and a clean linearised file. It returns
  "caution" for any PDF that contains text.
- VeriLeak reported all 24 positives through the expected channel, raised no
  false positives on the 4 negatives, and returned a non-success state for
  all 4 unreadable files.

These results do not show the following:

- **They do not show real-world reliability.** The cases, the generators and
  VeriLeak were written by the same author in the same session, with the
  same PDF generators used by VeriLeak's own tests (reportlab, pypdf,
  pikepdf). This is a strong bias in VeriLeak's favour. There is no
  independent or held-out set yet.
- The sample is small. With 20 to 24 positives per tool, one case changes
  recall by about 4–5 percentage points, so no confidence intervals are
  claimed.
- The tools solve different problems. x-ray needs no list of values, while
  VeriLeak and the checker need the values to look for. A higher score here
  does not mean one tool is better in general.
- DOCX, images with OCR, confusable characters and real-world producers
  (Word, Acrobat, LibreOffice, scanners) are not covered.

### Reproducing

```sh
uv sync
# comparators live outside VeriLeak's environment (x-ray depends on AGPL PyMuPDF)
uv venv --python 3.12 /path/to/xray-venv
VIRTUAL_ENV=/path/to/xray-venv uv pip install x-ray==0.4.0
git clone https://github.com/oneguo-boop/pdf-redaction-leak-checker /path/to/checker
git -C /path/to/checker checkout 8b15277f10c92256731d2f8f50a1b97c49d3a02e
uv run python benchmarks/run_baseline.py --out benchmarks/results \
    --xray-python /path/to/xray-venv/bin/python \
    --checker-script /path/to/checker/audit_pdf_redaction.py
```

The checker uses Poppler's `pdftotext` when it is on `PATH`. The recorded
run used pdftotext 4.00. Tools left out are reported as `NOT_RUN`.
