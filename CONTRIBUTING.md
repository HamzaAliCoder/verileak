# Contributing

VeriLeak is in pre-alpha and is **not accepting external code contributions
yet**. Bug reports with synthetic reproductions will be welcome once the
repository is public. For security problems, see [SECURITY.md](SECURITY.md).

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

## Code of conduct

This project follows the [Contributor Covenant 2.1](CODE_OF_CONDUCT.md).
