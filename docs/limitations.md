# Known limitations

VeriLeak reports *no findings within the inspected scope*. It never says a
file is clean. This page lists what is outside that scope, or only partly
inside it, in version 0.1.0. Every gap that VeriLeak can detect in a
specific file also appears in that file's coverage record and usually makes
the result `INCOMPLETE` or `UNSUPPORTED`.

## Formats

| Format | Status |
|---|---|
| Text, Markdown, JSON, JSON Lines, CSV/TSV | Supported |
| PDF | Technical spike: supported channels are listed below |
| DOCX (Word 2007 and later) | Supported: channels and limits listed below |
| Password-protected Office files | Reported as `NOT_INSPECTED_ENCRYPTED` (`INCOMPLETE`) |
| Legacy `.doc`, XLSX, PPTX and other zip-based formats | Reported as `UNSUPPORTED` |
| Images, scanned pages (OCR) | Reported as `UNSUPPORTED` |
| Anything else with binary content | Reported as `UNSUPPORTED` |

## PDF

**Inspected:**
- objects in the file that no revision refers to (see below for limits);
- page text through two paths: pypdf extraction (P1) and VeriLeak's own
  scan of content-stream strings (P2), which also reads Form XObjects,
  nested ones included;
- every incremental revision;
- the document information dictionary and XMP metadata;
- form field names and values;
- annotation text and link targets;
- outline titles;
- attachment names and UTF-8 attachment content.

**Not inspected, and declared in the coverage record:**
- images (no OCR), declared as `pdf.rev.page.image`;
- binary attachments;
- JavaScript;
- encrypted documents that need a password;
- streams that exceed a size limit or use an unsupported filter;
- **unreferenced objects that cannot be decoded**: objects that no revision
  refers to are scanned (strings, and stream data decoded with FlateDecode,
  ASCII85Decode or ASCIIHexDecode). An object with another filter, a
  predictor, corrupt data or data over the size limit is declared as
  `pdf.unreferenced_object` for that object. In encrypted files unreferenced
  objects cannot be decrypted and are declared as `pdf.unreferenced_objects:
  NOT_INSPECTED_ENCRYPTED`. If no revision can be opened, which objects are
  unreferenced is unknown, and that is declared too;
- Form XObjects nested more than 32 levels deep, declared as
  `pdf.rev.page.xobject_tree: NOT_INSPECTED_LIMIT`.

**Not inspected, and not yet declared in the coverage record:**
- the structure tree (`/Alt`, `/ActualText`), optional-content layer names,
  page labels and named destinations.

**Other limits:**
- **Fonts without a Unicode map.** Text drawn with fonts that have no
  Unicode mapping may be extracted incorrectly by P1. P2 sees raw string
  bytes, which may not match either.
- **Length and position side channels.** The length of a black box, or the
  layout around it, can reveal information. Bland, Iyer and Levchenko showed
  that the positions of the remaining glyphs can be enough to recover redacted
  names ("Story Beyond the Eye: Glyph Positions Break PDF Text Redaction",
  PoPETs 2023, <https://arxiv.org/abs/2206.02285>). VeriLeak does not analyse
  this.

## DOCX

**Inspected** (every zip entry is listed, not only the parts Word uses):
- body text, headers, footers, footnotes, endnotes, comments, text boxes and
  the glossary. Runs are joined per paragraph. Two views are scanned:
  accepted (as displayed) and original (tracked deletions restored,
  insertions removed);
- hidden text (scanned; also noted as `docx.hidden_text`);
- tracked-change and comment authors, `people.xml`, bookmark names, field
  codes, alt text;
- core, app and custom document properties, settings, custom XML parts,
  relationship targets (hyperlinks and other external targets), entry names;
- any other XML part, generically (text and attribute values);
- embedded documents in a supported format, as child targets, up to
  `max_nesting_depth` (default 3) levels.

**Not inspected, and declared:**
- images (`docx.media`), VBA macros (`docx.vba`), other binary parts such as
  fonts (`docx.unknown_part`), and embedded files in unsupported formats
  (`docx.embedding`);
- parts with a DTD: refused before any entity is expanded (no XXE, no
  entity-expansion attack), declared `NOT_INSPECTED_UNSUPPORTED`;
- malformed XML (`NOT_INSPECTED_ERROR`), entries flagged as encrypted,
  entries above the size limit, archives with more than
  `max_archive_entries` entries, and XML nested deeper than `max_xml_depth`.

**Other limits:**
- A value split across two paragraphs is not joined.
- Text produced by fields at display time (for example a page number or a
  merged field value that is not stored in the file) is not visible.
- The archive is read in memory only; entry names are never used as file
  paths, so names such as `../x` cannot write anywhere.

## Matching

- **Confusable characters: single characters only.** View V4 maps letters
  that look alike (Cyrillic "а" for Latin "a", Greek "Ι" for "I") to a common
  form, using Unicode's `confusables.txt` 16.0.0 (UTS #39). Not covered:
  - look-alikes made of several characters ("rn" for "m");
  - ASCII punctuation used as a letter ("|" for "l");
  - characters added to Unicode after 16.0.0.
  V4 merges "i", "l" and "1", and "o" and "0", so a V4 finding
  (`KNOWN_CONFUSABLE`, severity medium) can be a coincidence; it is
  labelled as such.
- **Dotless i.** Case folding is not reversible for U+0131. Views V1 to V3
  may miss the other case form; V4 matches both.
- **Split values.**
  - A value split across JSON fields is not reassembled.
  - A value split across CSV cells is found only when the cells are in the
    same row, joined by a single space.
  - A value split across PDF text lines is found only through P1, which
    joins lines with a newline. That newline counts as whitespace in the
    normalised views.
- **Unknown encodings.** Text files that are not valid UTF-8 or UTF-16 are
  decoded as Latin-1. The channel is then marked partially inspected, so the
  result is at best `INCOMPLETE`.
- **Short values.** Expected values shorter than 4 characters, and purely
  numeric values shorter than 6 digits, are rejected unless you pass
  `--allow-short`. They would match far too often.

## Detectors

The built-in detectors find shapes, not facts. Each finding says how strong
it is:
- `DETECTED_VALIDATED` means a checksum or allocation rule passed;
- `DETECTED_FORMAT` means only the shape matched;
- `DETECTED_CONTEXT` means the shape is ambiguous and a nearby keyword was
  required.

No detector has a measured real-world precision yet. Phone numbers, UK
National Insurance numbers and Pakistani CNICs have no public checksum.

## Resources

- **Timeouts and memory.** The deadline is checked between surfaces and
  between PDF pages. The command line also runs each file in a worker
  process with a hard timeout and a memory limit (see
  [isolation](isolation.md)). The Python API does this only with
  `isolation="process"`. On macOS the kernel does not enforce the memory
  limit; VeriLeak polls the worker's memory and kills it above the limit,
  which is weaker, and the result says "polled".
- **PDF object limit.** `max_pdf_objects` bounds the reference-graph walk
  used to find unreferenced objects. When it is reached,
  `pdf.unreferenced_objects` is declared `NOT_INSPECTED_LIMIT`.

## Privacy

- **Values in memory.** Python cannot erase strings from memory. Expected
  values may remain in process memory, swap or core dumps.
- **Environment variables.** Other processes of the same user can read
  environment variables. `VERILEAK_EXPECTED_FILE` holds only a path, but the
  file it points to must itself be protected.

## Evidence

There are two synthetic benchmarks, both **internal**:

- a 32-case baseline that shares generators with the test suite
  (`benchmarks/README.md`);
- a 355-case holdout made by a separate generator with its own value pool
  (`benchmarks/holdout/SPEC.md`). VeriLeak detected every positive case and
  reported no false positives on it, but the holdout was still written by
  VeriLeak's author, who knows which channels VeriLeak reads.

Neither is evidence of real-world reliability. Real documents from word
processors, scanners and redaction tools have not been tested, and no
independent evaluation has taken place.
