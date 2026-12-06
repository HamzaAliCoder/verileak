# VeriLeak

**Find what redaction missed.** VeriLeak checks whether values that should
have been removed from a document are still present anywhere in the file
(text, earlier revisions, metadata, comments, tracked changes, attachments,
unreferenced objects) and reports where, without printing them.

It never reports a file as clean or safe. The best result is
`NO_FINDINGS_WITHIN_SCOPE`: nothing was found in everything that could be
inspected, and anything that could not be inspected is listed.

> Alpha (0.1.0): interfaces may change before 1.0.
> Install: `pipx install verileak` ([getting started](getting-started.md)).

## Pages

| Page | Contents |
|---|---|
| [Getting started](getting-started.md) | install, first check, reading the result |
| [Formats and channels](formats.md) | what is read in each format, and what is declared instead |
| [Limitations](limitations.md) | what is not checked |
| [Worker isolation](isolation.md) | deadlines and memory limits per file |
| [Architecture](architecture.md) | how a file becomes a report |
| [Threat model](threat-model.md) | assets, attackers, mitigations and open gaps |
| [Integrations](integrations.md) | pytest plugin, SARIF, pre-commit hooks, GitHub Action |
| [Benchmarks](benchmarks.md) | what is measured, how independent it is, how to reproduce it |

Official sources: [repository](https://github.com/HamzaAliCoder/verileak),
[PyPI package](https://pypi.org/project/verileak/) and this site. VeriLeak is
founded and maintained by Hamza Ali; see the
[governance](https://github.com/HamzaAliCoder/verileak/blob/main/GOVERNANCE.md) and
[name and logo policy](https://github.com/HamzaAliCoder/verileak/blob/main/TRADEMARK.md).

```{toctree}
:hidden:

getting-started
formats
limitations
isolation
architecture
threat-model
integrations
benchmarks
```
