# Governance

VeriLeak was founded by **Hamza Ali** ([@HamzaAliCoder](https://github.com/HamzaAliCoder)),
who owns the official repository and is its lead maintainer.

## Official sources

| What | Official location |
|---|---|
| Source code | https://github.com/HamzaAliCoder/verileak |
| Python package | https://pypi.org/project/verileak/ |
| Documentation | https://hamzaalicoder.github.io/verileak/ |
| Releases | https://github.com/HamzaAliCoder/verileak/releases |
| Security reports | "Report a vulnerability" on the repository's Security tab |

Anything published elsewhere under the VeriLeak name is not an official
VeriLeak release. See [TRADEMARK.md](TRADEMARK.md).

## Decision making

VeriLeak uses a single-maintainer model.

- The lead maintainer makes final decisions on scope, design, code review,
  releases and the roadmap.
- Proposals and disagreements are discussed in public issues. Decisions and
  their reasons are recorded there or in the pull request.
- Security decisions follow [SECURITY.md](SECURITY.md).

## Roles

| Role | Who | Rights |
|---|---|---|
| Lead maintainer | Hamza Ali | repository administration, merging, releases, PyPI publishing, final decisions |
| Contributor | anyone | issues, discussions, pull requests under the Apache-2.0 licence |

Further maintainers or collaborators are appointed only by the lead
maintainer, and their rights are listed here when that happens. There are
none at present.

## Contributions

External pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
Every change to `main` goes through a pull request. Required checks must
pass and the lead maintainer approves the merge. CODEOWNERS assigns all
review to the lead maintainer.

## Releases

Only the lead maintainer creates releases. A release is a GitHub release
with a `vX.Y.Z` tag. Release tags are protected against deletion and
modification. The release workflow builds the package, records a build
provenance attestation and publishes to PyPI through trusted publishing.
The `pypi` deployment environment requires the lead maintainer's approval.
No PyPI token is stored anywhere.

To check that a downloaded file is an official build:

```sh
gh attestation verify verileak-<version>-py3-none-any.whl -R HamzaAliCoder/verileak
```

## Changes to this document

Only the lead maintainer changes this document, through a pull request.
