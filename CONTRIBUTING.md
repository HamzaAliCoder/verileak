# Contributing

Thank you for helping. Bug reports, documentation fixes and pull requests are
welcome. For security problems, do not open an issue; see
[SECURITY.md](SECURITY.md).

## How changes are accepted

- Open an issue before a large change, so we can agree on the approach.
- Every change goes through a pull request against `main`. All required
  checks must pass. The lead maintainer reviews and merges; see
  [GOVERNANCE.md](GOVERNANCE.md).
- Bug reports must use **synthetic data only**. Never attach real documents,
  real personal data or real secrets, even if they are already redacted.

## Licensing of contributions

VeriLeak is licensed under Apache-2.0. By submitting a contribution you agree
that it is licensed under Apache-2.0, as section 5 of the licence describes.
You keep the copyright in your contribution; there is no contributor licence
agreement. Only submit work that you have the right to submit. Please add a
`Signed-off-by:` line (`git commit -s`) to certify this under the
[Developer Certificate of Origin](https://developercertificate.org/).

Do not copy code from projects whose licence is incompatible with
Apache-2.0. If you add third-party material, add its licence to `LICENSES/`
and to [COPYRIGHT.md](COPYRIGHT.md).

## Development

```sh
uv sync
uv run pytest            # tests, with the canary privacy plugin always on
uv run ruff check . && uv run ruff format --check .
uv run mypy              # strict
uv run python scripts/check_public_safety.py --all-files

# longer, randomised fuzzing of the PDF and DOCX adapters
VERILEAK_FUZZ_RANDOM=1 VERILEAK_FUZZ_EXAMPLES=3000 uv run pytest tests/fuzz
```

Rules that keep the project trustworthy:

- **Use synthetic data only.** Use the canary values in `tests/canaries.py`.
  Build credential-shaped strings at run time; never commit them literally.
- **Fail closed.** A new code path that cannot inspect something must
  record a coverage gap. It must never return early as success.
- **Never print values.** Every test output is checked by the canary plugin.
  A test that intentionally shows a value must be marked
  `allow_canary_output`.
- **Do not tune to the benchmark.** Changes must reference a failure mode or
  a bug, not a benchmark case ID.
- **Commits** follow [Conventional Commits](https://www.conventionalcommits.org/).
  The message describes what was tested and what was not.

## Name and logo

Forks are welcome. A distributed fork must use a different name and logo;
see [TRADEMARK.md](TRADEMARK.md).

## Code of conduct

This project follows the [Contributor Covenant 2.1](CODE_OF_CONDUCT.md).
