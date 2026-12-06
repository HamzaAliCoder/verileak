# Internal holdout comparison

> **INTERNAL.** The corpus was written by VeriLeak's author. Tools are scored only
> within their declared scope; everything else is `UNSUPPORTED`, not a miss.

- corpus seed 20261206, generator version 2, 355 cases; VeriLeak commit `8ec4030`
- platform Windows-11, Python 3.13.7
- versions: verileak 0.1.0.dev0, pypdf 7.2.0, x-ray 0.4.0, PyMuPDF (x-ray dependency) 1.24.14, pdf-redaction-leak-checker 8b15277f10c92256731d2f8f50a1b97c49d3a02e, pdftotext pdftotext version 4.00

| Tool | Positives in scope | Negatives in scope | Must-flag in scope | Malformed in scope | Output contained a value |
|---|---|---|---|---|---|
| verileak | TP 221 | TN 108 | FN_FLAGGED 16 | FAIL_CLOSED_OK 10 | 0 |
| naive_extract_grep | FN_FLAGGED 2, FN_SILENT 177, TP 42 | FLAGGED_CLEAN 2, TN 106 | FN_FLAGGED 4, FN_SILENT 12 | FAIL_CLOSED_OK 6, FAIL_OPEN 4 | 0 |
| raw_bytes_grep | FN_SILENT 200, TP 21 | TN 108 | FN_SILENT 14, TP 2 | FAIL_OPEN 10 | 0 |
| pdftotext_grep | FN_SILENT 64, TP 44 (+113 unsupported) | TN 46 (+62 unsupported) | FN_FLAGGED 2, FN_SILENT 6 (+8 unsupported) | FAIL_CLOSED_OK 3, FAIL_OPEN 2 (+5 unsupported) | 0 |
| x-ray | TP 5 (+216 unsupported) | FP 2, TN 44 (+62 unsupported) | FN_FLAGGED 2, FN_SILENT 6 (+8 unsupported) | FAIL_CLOSED_OK 3, FAIL_OPEN 2 (+5 unsupported) | 0 |
| pdf-redaction-leak-checker | FN_FLAGGED 18, TP 90 (+113 unsupported) | FLAGGED_CLEAN 44, FP 2 (+62 unsupported) | FN_FLAGGED 4, TP 4 (+8 unsupported) | FAIL_CLOSED_OK 5 (+5 unsupported) | 0 |

TP = leak reported; FN_SILENT = success reported although a value is present;
FN_FLAGGED = not found but a warning or error; FP = leak reported on a negative;
FLAGGED_CLEAN = warning on a negative; FAIL_OPEN = success on a malformed file.
