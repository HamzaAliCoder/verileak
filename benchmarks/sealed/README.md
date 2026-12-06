# Sealed corpus: independent evaluation kit

The [internal holdout](../holdout/SPEC.md) and VeriLeak share one author, so
its results are not independent. This kit lets someone else measure VeriLeak
on **their own** documents without the author ever seeing the files or the
values in them. Only the result files are shared, and they never contain
values.

Nobody has been asked to run it yet. Results from it are labelled
"sealed — run by the corpus owner", and only a published result from a
person or organisation unrelated to the author may be called independent.

## 1. Build the corpus

Make documents the way your organisation really makes them: Word,
LibreOffice, Acrobat, a scanner, a PDF printer, a reporting tool. Redact them
the way you normally would, including the mistakes people really make.

Use **synthetic values only** (invented names, test card numbers, RFC 2606
e-mail domains). Do not use real personal data.

Label every file:

| Label | The file contains a listed value… | Correct result |
|---|---|---|
| `positive` | in a channel VeriLeak claims to read ([formats](../../docs/formats.md)) | `LEAK_DETECTED` |
| `negative` | nowhere (properly redacted, look-alikes, partial values) | `NO_FINDINGS_WITHIN_SCOPE` |
| `must_flag` | only where VeriLeak does not claim to read (images, encrypted parts) | any non-success state |
| `malformed` | — the file is corrupt, truncated or over a limit | any non-success state |

Labelling `positive` against `must_flag` needs the channel list in
[formats](../../docs/formats.md). If unsure, use `must_flag` and say so in the
notes: a silent miss on such a file is still counted as the most serious
error.

## 2. Write `manifest.json`

```json
{
  "schema": "verileak-sealed-manifest/1",
  "name": "acme-legal-2027",
  "built_by": "Acme legal engineering",
  "cases": [
    {
      "id": "A-001",
      "label": "positive",
      "file": "pdf/A-001.pdf",
      "sha256": "<64 lowercase hex digits>",
      "values": ["Invented Name", "invented.name@example.org"],
      "channel": "pdf.rev.page.text",
      "family": "acrobat-black-box",
      "variant": "incremental save"
    }
  ]
}
```

- `id`: letters, digits, `.`, `_`, `-`; up to 64 characters; unique.
- `file`: a relative path inside the corpus directory (`/` separators).
- `values`: the values to look for. Each must be long enough for VeriLeak
  (at least 4 characters after normalisation; numbers at least 6 digits)
  and distinct ignoring case.
- `channel` (positives only): the channel prefix where the value is, for
  example `pdf.rev.page.text`, `docx.comments`, `text.body`. Used for the
  channel-accuracy metric only.
- `family` and `variant` (optional): free text, used to group results. Do
  not put values in them.

Check the manifest and the file hashes without scanning:

```sh
uv run python benchmarks/sealed/run.py --corpus /path/to/sealed --check
```

Messages name the case and the field, never a value.

## 3. Run and share

```sh
uv run python benchmarks/sealed/run.py --corpus /path/to/sealed --out /path/to/results
```

Each file is scanned in its own isolated worker (`--isolation process`, the
default). The script writes `<timestamp>-sealed-verileak.json` and `.md`,
never overwriting, then checks both files for every value in any letter case
and deletes them if one is found.

Share the two result files and, if you can, a description of how the corpus
was made. The metrics and outcomes are the same as the holdout's
([SPEC §4–5](../holdout/SPEC.md)): the silent miss rate (a listed value present
but `NO_FINDINGS_WITHIN_SCOPE`) is the number that matters most.

## 4. What a fair report contains

- VeriLeak version and commit (in the result file), platform and Python.
- How the corpus was made: producers, redaction methods, number of files per
  label, and who labelled them.
- Every non-ideal case (the `.md` lists them), including flagged and
  incomplete results, not only the headline rates.
- Wilson 95 % intervals next to every rate; small sets give wide intervals.
