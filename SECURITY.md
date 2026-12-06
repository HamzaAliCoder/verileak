# Security policy

## Supported versions

| Version | Supported |
|---|---|
| latest 0.1.x release (including release candidates) | yes |
| `main` branch | yes |
| anything older | no |

VeriLeak is alpha software. Security fixes are released as new patch
versions; there are no backports.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Once the
repository is public, report it privately through GitHub's
**"Report a vulnerability"** button on the Security tab. Include:

- the VeriLeak version or commit;
- a synthetic file or the steps that reproduce the problem;
- what you expected and what happened.

**Never send real personal data or real secrets.** Recreate the problem with
made-up values. If you cannot, describe the structure of the file instead.

The maintainer aims to acknowledge reports within 7 days. Fixes and advisories are
coordinated with the reporter.

## What counts as a vulnerability

Report anything that makes VeriLeak:

- report success (`NO_FINDINGS_WITHIN_SCOPE`) for content it did not inspect,
  or for a value that is present in an inspected channel;
- print, log or write a sensitive value or an unsalted digest of one;
- crash, hang or use unbounded memory on a crafted input in a way that
  bypasses its limits;
- modify, execute or upload an input file or anything it contains.

Missing support for a format or channel listed in
[docs/limitations.md](docs/limitations.md) is a known limitation, not a
vulnerability.

## Design safeguards

- Expected values are never accepted as command-line arguments.
- Reports contain references, never values. An output guard checks every
  report against all expected and detected values and refuses to write it
  on a match.
- Fingerprints use HMAC-SHA-256 with a random key per run.
- Inputs are opened read-only. Symbolic links are not followed by default.
  Sizes, decompression, depth and time are limited.
- No input content is executed. PDF JavaScript is never run, and pypdf's
  external JBIG2 decoder is disabled.
- Third-party parser messages, which can quote file content, are discarded.
  Only the exception type is kept.
