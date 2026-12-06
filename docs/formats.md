# Supported formats and channels

A **channel** is one place inside a file where a value can hide. Every report
lists each channel instance with a coverage state, so you can see exactly
what was read and what was not. Channel IDs below appear in reports as
`location.channel` (findings) and in the coverage list.

Coverage states: `INSPECTED`, `INSPECTED_PARTIAL`, `NOT_INSPECTED_UNSUPPORTED`,
`NOT_INSPECTED_ENCRYPTED`, `NOT_INSPECTED_LIMIT`, `NOT_INSPECTED_ERROR`,
`NOT_INSPECTED_TIMEOUT`. Anything other than `INSPECTED` prevents the
`NO_FINDINGS_WITHIN_SCOPE` status unless you explicitly accept it.

## Format matrix

| Format | Detected by | Status | Notes |
|---|---|---|---|
| Plain text (`.txt`, `.log`, no extension) | extension or content | supported | UTF-8 and UTF-16 with BOM; other encodings are decoded with a fallback and marked partial |
| Markdown | extension | supported | read as text; HTML comments are noted |
| JSON, JSON Lines | extension | supported | depth limited |
| CSV, TSV | extension | supported | |
| PDF | `%PDF-` signature | supported (spike quality) | see the PDF channels below |
| DOCX, DOCM, DOTX, DOTM | zip containing `word/document.xml`, or the extension | supported | see the DOCX channels below |
| Encrypted Office files, legacy `.doc` / `.xls` (OLE) | OLE signature | **not inspected** | `ENCRYPTED` or `UNSUPPORTED`, never success |
| XLSX, PPTX, ODT and other zip formats | zip signature | **unsupported** | reported `UNSUPPORTED` |
| Images, audio, video, archives | — | **unsupported** | no OCR |

## Channels

### All formats

| Channel | What is read |
|---|---|
| `fs.name` | the file name and path segments |

### Text, Markdown, JSON, CSV

| Channel | What is read |
|---|---|
| `text.body` | the whole text |
| `md.body` | the whole Markdown source, including HTML comments |
| `json.key`, `json.string`, `json.number` | every key (including duplicates), string (escapes decoded) and number literal |
| `json.raw_text` | the raw document text, as a second path |
| `csv.header`, `csv.cell`, `csv.row` | header cells, each cell, and values split across neighbouring cells of a row |

### PDF

| Channel | What is read |
|---|---|
| `pdf.rev.page.text` | page text extracted by pypdf (path 1) |
| `pdf.rev.page.content_strings` | strings decoded by VeriLeak from the page content stream and its Form XObjects (path 2) |
| `pdf.rev.page.image` | images: **declared unsupported** (no OCR) |
| `pdf.rev.page.xobject_tree` | declared `LIMIT` if Form XObjects are nested deeper than 32 levels |
| `pdf.rev.info` | the document information dictionary |
| `pdf.rev.xmp` | XMP metadata |
| `pdf.rev.form_field` | form field values, defaults and tooltips |
| `pdf.rev.annotation` | annotation contents, titles, subjects, rich text, names, link URIs |
| `pdf.rev.outline` | bookmarks |
| `pdf.rev.attachment` | attachment names |
| `pdf.rev.attachment.content` | attachment content when it is text; binary content is **declared unsupported** |
| `pdf.rev.javascript` | **declared unsupported** (never executed) |
| `pdf.rev.structure` | the structure of each revision |
| `pdf.unreferenced_objects` / `pdf.unreferenced_object` | objects present in the file that no revision references (including inside object streams); objects that cannot be decoded are declared |

`rev` means the channel is read separately for **every incremental revision**,
so text replaced by a later revision is still found. Encrypted PDFs are read
when the user password is empty; otherwise every channel is `ENCRYPTED`.

### DOCX

Both the **accepted** view (deletions removed) and the **original** view
(insertions removed) of tracked changes are read. Runs are joined per
paragraph, so a value split across formatting runs is found.

| Channel | Part or element |
|---|---|
| `docx.body` | `word/document.xml`, including text boxes and hidden text (hidden text also raises an observation) |
| `docx.header_footer` | headers and footers |
| `docx.notes` | footnotes and endnotes |
| `docx.comments` | comments (all comment parts) |
| `docx.glossary` | the glossary document (building blocks) |
| `docx.tracked_change_author` | author attributes in any part (tracked changes, comments, `people.xml`) |
| `docx.people` | the people part |
| `docx.core_props`, `docx.app_props`, `docx.custom_props` | document properties |
| `docx.settings` | `word/settings.xml` |
| `docx.custom_xml` | custom XML parts |
| `docx.relationship_target` | relationship targets (hyperlinks, external links) |
| `docx.bookmark_name` | bookmark names |
| `docx.alt_text` | alternative text of images and shapes |
| `docx.field_code` | field instructions (for example `MERGEFIELD`) |
| `docx.attribute` | other attribute values |
| `docx.other_text` | other text nodes |
| `docx.unknown_part` | any other XML part, scanned generically (including parts no relationship points to) |
| `docx.archive` | zip entry names |
| `docx.embedding` | embedded documents; supported ones become child targets (up to the nesting limit), others are **declared unsupported** |
| `docx.media` | images and other media: **declared unsupported** |
| `docx.vba` | macros: **declared unsupported** (never executed) |

XML with a DTD is refused and declared unsupported (`xml.dtd_refused`);
malformed XML is an error (`xml.malformed`). Duplicate and unsafe zip entry
names are reported as observations.

## Limits

All limits are in `verileak.Limits` and listed in every JSON report. When a
limit is reached the affected channel is `NOT_INSPECTED_LIMIT`, never
success. See [limitations.md](limitations.md) and [isolation.md](isolation.md).
