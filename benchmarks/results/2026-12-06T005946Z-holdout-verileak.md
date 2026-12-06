# Internal holdout result (VeriLeak)

> **INTERNAL.** Same author as VeriLeak; not independent. See SPEC.md.

- VeriLeak 0.1.0.dev0 at commit `cfc6bad`; generator commit `cfc6bad`
- corpus: seed 20261206, generator version 1, 355 cases {'positive': 221, 'negative': 108, 'must_flag': 16, 'malformed': 10}
- platform: Windows-11, Python 3.13.7, isolation `none`

| Metric | k / n | Rate | Wilson 95 % |
|---|---|---|---|
| recall_positive | 221 / 221 | 1.0 | 0.9829–1.0 |
| silent_miss_rate | 0 / 237 | 0.0 | 0.0–0.016 |
| flagged_miss_rate | 0 / 221 | 0.0 | 0.0–0.0171 |
| must_flag_handled | 16 / 16 | 1.0 | 0.8064–1.0 |
| false_positive_rate | 0 / 108 | 0.0 | 0.0–0.0343 |
| incomplete_rate_negative | 0 / 108 | 0.0 | 0.0–0.0343 |
| fail_open_rate | 0 / 10 | 0.0 | 0.0–0.2775 |
| channel_correct_among_tp | 217 / 221 | 0.9819 | 0.9544–0.9929 |
| entity_recall | 231 / 231 | 1.0 | 0.9836–1.0 |

Time per file: median 0.0529 s, max 0.2764 s. Peak Python heap per file: median 104874546 B, max 134532090 B.

## Outcomes by family

| Family | Outcomes |
|---|---|
| csv.cell | TN 2, TP 7 |
| csv.header | TN 2, TP 1 |
| csv.split | TN 2, TP 2 |
| docx.alt_text | TN 2, TP 3 |
| docx.app | TN 2, TP 1 |
| docx.bad_xml | FAIL_CLOSED_OK 1 |
| docx.body | TN 2, TP 7 |
| docx.comment | TN 2, TP 7 |
| docx.comment_author | TN 2, TP 2 |
| docx.core | TN 2, TP 7 |
| docx.custom | TN 2, TP 3 |
| docx.custom_xml | TN 2, TP 2 |
| docx.deep_xml | FAIL_CLOSED_OK 1 |
| docx.deleted | TN 2, TP 7 |
| docx.dtd | FN_FLAGGED 2 |
| docx.embedded | TN 2, TP 2 |
| docx.embedded_xlsx | FN_FLAGGED 2 |
| docx.endnote | TN 2, TP 2 |
| docx.field | TN 2, TP 2 |
| docx.footer | TN 2, TP 2 |
| docx.footnote | TN 2, TP 2 |
| docx.header | TN 2, TP 7 |
| docx.hidden | TN 2, TP 7 |
| docx.hyperlink | TN 2, TP 1 |
| docx.media_bytes | FN_FLAGGED 2 |
| docx.multi | TP 5 |
| docx.people | TN 2, TP 1 |
| docx.split_runs | TN 2, TP 3 |
| docx.text_box | TN 2, TP 2 |
| docx.truncated | FAIL_CLOSED_OK 1 |
| docx.zip_bomb | FAIL_CLOSED_OK 1 |
| json.deep | FAIL_CLOSED_OK 1 |
| json.escaped | TN 2, TP 4 |
| json.key | TN 2, TP 2 |
| json.string | TN 2, TP 7 |
| jsonl.string | TN 2, TP 2 |
| md.body | TN 2, TP 3 |
| md.comment | TN 2, TP 1 |
| ole.encrypted | FN_FLAGGED 2 |
| pdf.annotation | TN 2, TP 5 |
| pdf.attachment | TN 2, TP 5 |
| pdf.author | TN 2, TP 5 |
| pdf.binary_attachment | FN_FLAGGED 2 |
| pdf.black_box | TN 2, TP 5 |
| pdf.bomb_stream | FAIL_CLOSED_OK 1 |
| pdf.encrypted | FN_FLAGGED 2 |
| pdf.form_field | TN 2, TP 5 |
| pdf.garbage | FAIL_CLOSED_OK 1 |
| pdf.header_only | FAIL_CLOSED_OK 1 |
| pdf.incremental | TP 5 |
| pdf.invisible | TN 2, TP 5 |
| pdf.javascript | FN_FLAGGED 2 |
| pdf.linearized | TN 2, TP 5 |
| pdf.lzw_orphan | FN_FLAGGED 2 |
| pdf.multi | TP 5 |
| pdf.no_xref | FAIL_CLOSED_OK 1 |
| pdf.objstm | TN 2, TP 5 |
| pdf.outline | TN 2, TP 5 |
| pdf.raw_a85 | TN 2, TP 5 |
| pdf.raw_form | TN 2, TP 5 |
| pdf.raw_hex | TN 2, TP 5 |
| pdf.raw_orphan | TN 2, TP 5 |
| pdf.raw_text | TN 2, TP 5 |
| pdf.raw_tj | TN 2, TP 5 |
| pdf.raw_xmp | TN 2, TP 7 |
| pdf.rewritten | TN 6 |
| pdf.text | TN 2, TP 5 |
| pdf.tiny | TN 2, TP 5 |
| pdf.truncated | FAIL_CLOSED_OK 1 |
| pdf.two_lines | TN 2, TP 1 |
| pdf.white | TN 2, TP 5 |
| txt.body | TN 2, TP 7 |
| txt.utf16 | TN 2, TP 2 |

## Every non-ideal case

| Case | Label | Family | Variant | Status | Outcome |
|---|---|---|---|---|---|
| HO-0324 | must_flag | pdf.lzw_orphan | exact | UNSUPPORTED | FN_FLAGGED |
| HO-0325 | must_flag | pdf.lzw_orphan | upper | UNSUPPORTED | FN_FLAGGED |
| HO-0326 | must_flag | pdf.javascript | exact | UNSUPPORTED | FN_FLAGGED |
| HO-0327 | must_flag | pdf.javascript | upper | UNSUPPORTED | FN_FLAGGED |
| HO-0328 | must_flag | pdf.binary_attachment | exact | UNSUPPORTED | FN_FLAGGED |
| HO-0329 | must_flag | pdf.binary_attachment | upper | UNSUPPORTED | FN_FLAGGED |
| HO-0330 | must_flag | pdf.encrypted | exact | INCOMPLETE | FN_FLAGGED |
| HO-0331 | must_flag | pdf.encrypted | upper | INCOMPLETE | FN_FLAGGED |
| HO-0332 | must_flag | docx.media_bytes | exact | UNSUPPORTED | FN_FLAGGED |
| HO-0333 | must_flag | docx.media_bytes | upper | UNSUPPORTED | FN_FLAGGED |
| HO-0334 | must_flag | docx.dtd | exact | UNSUPPORTED | FN_FLAGGED |
| HO-0335 | must_flag | docx.dtd | upper | UNSUPPORTED | FN_FLAGGED |
| HO-0336 | must_flag | docx.embedded_xlsx | exact | UNSUPPORTED | FN_FLAGGED |
| HO-0337 | must_flag | docx.embedded_xlsx | upper | UNSUPPORTED | FN_FLAGGED |
| HO-0338 | must_flag | ole.encrypted | exact | INCOMPLETE | FN_FLAGGED |
| HO-0339 | must_flag | ole.encrypted | upper | INCOMPLETE | FN_FLAGGED |
