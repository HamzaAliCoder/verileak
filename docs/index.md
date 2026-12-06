# VeriLeak

**Find what redaction missed.** VeriLeak checks whether values that should
have been removed from a document are still present anywhere in the file
(text, earlier revisions, metadata, comments, tracked changes, attachments,
unreferenced objects) and reports where, without printing them.

It never reports a file as clean or safe. The best result is
`NO_FINDINGS_WITHIN_SCOPE`: nothing was found in everything that could be
inspected, and anything that could not be inspected is listed.

> Pre-release. Nothing has been published yet. Install from source as shown
> in the README.

## Pages

| Page | Contents |
|---|---|
| [Formats and channels](formats.md) | what is read in each format, and what is declared instead |
| [Limitations](limitations.md) | what is not checked |
| [Worker isolation](isolation.md) | deadlines and memory limits per file |
| [Architecture](architecture.md) | how a file becomes a report |
| [Threat model](threat-model.md) | assets, attackers, mitigations and open gaps |
| [Integrations](integrations.md) | design of the pytest plugin, SARIF, pre-commit and CI (not built) |
