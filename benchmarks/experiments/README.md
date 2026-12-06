# Experiments: what text extraction misses

Two small, reproducible experiments on **synthetic** files. Each file contains one
fictional name ("Orla Fennimore") in a place where a redaction step went wrong. One
file per experiment had the name removed properly.

These are **internal experiments by the VeriLeak author**. They are not independent
validation, and they are not a benchmark of the libraries below. pypdf, pdfminer.six,
PyMuPDF, python-docx, docx2txt and mammoth are text extractors, and they behave as
designed. The question is narrower: *if a team checks a redacted file by extracting its
text and searching it, what would that check conclude?*

## Results (run 2026-12-06, Python 3.13, Windows 11)

### exp01 — PDF

| Case | What was done | pypdf | pdfminer.six | PyMuPDF | VeriLeak 0.1.0 |
|---|---|---|---|---|---|
| `black_box_over_text` | black rectangle drawn over the text | name in text | name in text | name in text | `LEAK_DETECTED` (page text) |
| `white_text` | text coloured white | name in text | name in text | name in text | `LEAK_DETECTED` (page text) |
| `incremental_save` | page content replaced in an incremental update; the earlier revision stays in the file | not seen | not seen | not seen | `LEAK_DETECTED` (revision 0 page text) |
| `metadata_only` | name only in the document information `/Author` | not seen | not seen | not seen | `LEAK_DETECTED` (`pdf.rev.info`) |
| `correct_removal` | name never written | not seen | not seen | not seen | `NO_FINDINGS_WITHIN_SCOPE` |

A plain byte search (`grep -a "Orla Fennimore"`) found the name in only one of the four
leaking PDFs (`metadata_only`), because page content streams are compressed.

### exp02 — DOCX

| Case | What was done | python-docx | docx2txt | mammoth | VeriLeak 0.1.0 |
|---|---|---|---|---|---|
| `tracked_deletion` | name deleted with Track Changes on (`w:del`) | not seen | not seen | not seen | `LEAK_DETECTED` (`docx.body`, deleted text) |
| `comment` | name only in a review comment | not seen | not seen | not seen | `LEAK_DETECTED` (`docx.comments`) |
| `hidden_text` | name formatted as hidden text (`w:vanish`) | name in text | name in text | name in text | `LEAK_DETECTED` (`docx.body`) |
| `document_properties` | name only as the document author | not seen | not seen | not seen | `LEAK_DETECTED` (`docx.core_props`) |
| `correct_removal` | name never written | not seen | not seen | not seen | `NO_FINDINGS_WITHIN_SCOPE` |

Searching the unzipped XML (`unzip -p file.docx | grep`) finds all four DOCX leaks, but
only because these files are tiny and uncompressed inside; it gives no channel and no
coverage record.

Library versions: reportlab 5.1.3, pypdf 7.3.0, pdfminer.six 20260107, PyMuPDF 2.2
(package metadata), python-docx 1.2.0, docx2txt 0.9, mammoth 1.13.1.

Raw results: [results/exp01.json](results/exp01.json), [results/exp02.json](results/exp02.json).
The generated files are in `fixtures/`, with checksums in
[fixtures/SHA256SUMS.txt](fixtures/SHA256SUMS.txt). Running the scripts again gives the
same results; byte-identical files are not expected, because the PDF generator writes a
creation date.

## What the results show

1. **Drawing over text or colouring it white is not redaction.** Every extractor returns
   the name, and so would copy and paste.
2. **An empty text search is not proof of removal.** In the incremental-save, metadata,
   tracked-deletion, comment and document-property cases, every extractor returned no name,
   but the file still contains it.
3. **A raw byte search is unreliable for PDF.** Compression hides page text from `grep`.

## Reproduce

```sh
cd benchmarks/experiments
uv run --no-project --with reportlab --with pypdf --with pdfminer.six --with pymupdf \
    --with verileak python exp01_pdf_extractors.py out/exp01
uv run --no-project --with python-docx --with docx2txt --with mammoth \
    --with verileak python exp02_docx_extractors.py out/exp02
```

Inside this repository, uv applies the project's `exclude-newer` date. Add
`--exclude-newer <today's date>` if uv cannot find the VeriLeak release.

## Limitations

- Five constructed cases per format; real documents are messier. These numbers say nothing
  about how often each mistake happens in practice.
- Each extractor was run with its default text API only. Other APIs (annotations, metadata,
  revision access) could reveal more; that is exactly what a verification tool must do.
- VeriLeak was written by the author of these experiments. A result by someone else, on
  their own files, would carry more weight; see [the sealed corpus kit](../sealed/README.md).
- Not covered: OCR of images, glyph-position side channels, and the length of a black box.
  VeriLeak does not detect those either ([limitations](../../docs/limitations.md)).
