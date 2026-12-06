"""Command-line interface.

Sensitive values never travel on the command line (process lists, shell
history and CI logs expose arguments). Expected values come from a file,
standard input or ``VERILEAK_EXPECTED_FILE`` (which holds a path).

Exit codes: 0 no findings within scope, 1 leak detected, 2 incomplete or
unsupported, 3 error, 64 usage error.
"""

from __future__ import annotations

import errno
import json
import os
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version

import click

from verileak._version import __version__
from verileak.api import scan
from verileak.budget import Limits
from verileak.errors import ConfigError, OutputGuardError
from verileak.expected import ENV_VAR, ExpectedValues
from verileak.fingerprint import FingerprintKey
from verileak.model import EXIT_USAGE, Report
from verileak.policy import Policy

#: Options people might expect that would put secrets on the command line.
_INLINE_VALUE_OPTIONS = ("--expected", "--value", "--values", "--secret", "--password", "--term")
_INLINE_MESSAGE = (
    "VeriLeak does not accept sensitive values as command-line arguments, because "
    "arguments are visible in process lists, shell history and CI logs. Put the "
    "values in a file and use --expected-file PATH or --expected-stdin."
)


def _limits(max_file_size: int | None, timeout: float | None, max_memory: int | None) -> Limits:
    kwargs: dict[str, float] = {}
    if max_file_size is not None:
        kwargs["max_file_bytes"] = max_file_size
    if timeout is not None:
        kwargs["timeout_seconds_per_target"] = timeout
    if max_memory is not None:
        kwargs["max_worker_memory_bytes"] = max_memory
    return Limits(**kwargs)  # type: ignore[arg-type]


def _emit(report: Report, fmt: str | None, output: str | None) -> None:
    chosen = fmt or ("text" if sys.stdout.isatty() and not output else "json")
    rendered = {
        "text": report.to_text,
        "json": report.to_json,
        "sarif": report.to_sarif,
    }[chosen]()
    if output:
        with open(output, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(rendered)
    else:
        click.echo(rendered, nl=False)


def _common(func: click.decorators.FC) -> click.decorators.FC:
    options = [
        click.argument("paths", nargs=-1, required=True, type=click.Path()),
        click.option(
            "--format",
            "fmt",
            type=click.Choice(["text", "json", "sarif"]),
            help="Output format: text, json or sarif (SARIF 2.1.0). "
            "Default: text on a terminal, JSON otherwise.",
        ),
        click.option(
            "-o",
            "--output",
            type=click.Path(dir_okay=False),
            help="Write the report to a new file (never overwrites).",
        ),
        click.option(
            "--detectors",
            type=click.Choice(["default", "none"]),
            default="default",
            show_default=True,
        ),
        click.option(
            "--accept-incomplete",
            multiple=True,
            metavar="CHANNEL_GLOB",
            help="Accept a coverage gap for matching channels (echoed in the report).",
        ),
        click.option(
            "--path-style",
            type=click.Choice(["relative", "hashed"]),
            default="relative",
            show_default=True,
            help="'hashed' replaces paths with keyed identifiers (for public CI logs).",
        ),
        click.option("--follow-symlinks", is_flag=True, help="Follow symbolic links."),
        click.option(
            "--isolation",
            type=click.Choice(["process", "none"]),
            default="process",
            show_default=True,
            help="'process' inspects each file in a bounded worker process.",
        ),
        click.option(
            "--jobs",
            "-j",
            type=click.IntRange(min=1, max=64),
            default=1,
            show_default=True,
            help="Worker processes running at the same time (process isolation only). "
            "Peak memory can reach JOBS x the worker memory limit.",
        ),
        click.option(
            "--max-memory",
            type=click.IntRange(min=1),
            metavar="BYTES",
            help="Memory limit of each worker process.",
        ),
        click.option("--max-file-size", type=click.IntRange(min=1), metavar="BYTES"),
        click.option("--timeout", type=click.FloatRange(min=0.001), metavar="SECONDS"),
        click.option(
            "--fingerprint-key-file",
            type=click.Path(dir_okay=False),
            help="Stable fingerprint key (default: a random key per run).",
        ),
    ]
    for option in reversed(options):
        func = option(func)
    return func


def _run(
    paths: Sequence[str],
    expected: ExpectedValues | None,
    *,
    fmt: str | None,
    output: str | None,
    detectors: str,
    accept_incomplete: Sequence[str],
    path_style: str,
    follow_symlinks: bool,
    isolation: str,
    jobs: int,
    max_memory: int | None,
    max_file_size: int | None,
    timeout: float | None,
    fingerprint_key_file: str | None,
) -> None:
    key = FingerprintKey.from_file(fingerprint_key_file) if fingerprint_key_file else None
    report = scan(
        list(paths),
        expected=expected,
        policy=Policy(
            accept_incomplete=tuple(accept_incomplete),
            path_style="hashed" if path_style == "hashed" else "relative",
        ),
        limits=_limits(max_file_size, timeout, max_memory),
        detectors="none" if detectors == "none" else "default",
        follow_symlinks=follow_symlinks,
        fingerprint_key=key,
        isolation="none" if isolation == "none" else "process",
        jobs=jobs,
    )
    _emit(report, fmt, output)
    sys.exit(report.exit_code())


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="verileak")
def cli() -> None:
    """VeriLeak: find what redaction missed."""


@cli.command("scan")
@_common
def scan_cmd(**kwargs: object) -> None:
    """Scan files with the built-in detectors (no expected values)."""
    _run(expected=None, **kwargs)  # type: ignore[arg-type]


def _warn_if_committable(label: str, path: str, *, require_ignored: bool = False) -> None:
    # Advisory by default (T-27); with --require-ignored the run stops instead.
    # The label is printed, not the path or any value.
    from verileak.repocheck import exposure, warning_for

    if require_ignored and exposure(path) not in ("outside", "ignored"):
        refusal = warning_for(label, path) or f"expected-values file {label} could not be checked"
        raise ConfigError(refusal.removeprefix("warning: ") + " (--require-ignored)")
    message = warning_for(label, path)
    if message:
        click.echo(message, err=True)


@cli.command("verify")
@click.option(
    "--expected-file",
    "expected_files",
    multiple=True,
    type=click.Path(dir_okay=False),
    help="File with one expected value per line (repeatable).",
)
@click.option("--expected-stdin", is_flag=True, help="Read expected values from stdin.")
@click.option("--allow-short", is_flag=True, help="Accept short or low-entropy values.")
@click.option(
    "--require-ignored",
    is_flag=True,
    help="Stop (exit 64) unless every expected-values file is outside a git work tree "
    "or ignored by git. Used by the pre-commit hook.",
)
@_common
def verify_cmd(
    expected_files: tuple[str, ...],
    expected_stdin: bool,
    allow_short: bool,
    require_ignored: bool,
    **kwargs: object,
) -> None:
    """Check that the expected values do not appear anywhere in the files."""
    sources: list[ExpectedValues] = []
    for i, path in enumerate(expected_files, 1):
        sources.append(ExpectedValues.from_file(path, source=f"file{i}", allow_short=allow_short))
        _warn_if_committable(f"file{i}", path, require_ignored=require_ignored)
    if expected_stdin:
        lines = sys.stdin.read().splitlines()
        sources.append(ExpectedValues.from_lines(lines, source="stdin", allow_short=allow_short))
    if not sources and os.environ.get(ENV_VAR):
        sources.append(ExpectedValues.from_env(allow_short=allow_short))
        _warn_if_committable("env1", os.environ[ENV_VAR], require_ignored=require_ignored)
    if not sources:
        raise ConfigError(f"verify needs --expected-file, --expected-stdin or {ENV_VAR}")
    merged = ExpectedValues(
        [v for s in sources for v in s], source="+".join(s.source for s in sources)
    )
    _run(expected=merged, **kwargs)  # type: ignore[arg-type]


@cli.command("selftest")
@click.option("--format", "fmt", type=click.Choice(["text", "json"]), default="text")
@click.option("--isolation", type=click.Choice(["process", "none"]), default="process")
def selftest_cmd(fmt: str, isolation: str) -> None:
    """Check that VeriLeak works on this machine (synthetic files only).

    The output holds check names, statuses and versions, never values, paths
    or user names, so it can be attached to a bug report.
    """
    from verileak import selftest

    result = selftest.main("none" if isolation == "none" else "process")
    if fmt == "json":
        click.echo(json.dumps(result, indent=2))
    else:
        for check in result["checks"]:
            mark = "ok  " if check["passed"] else "FAIL"
            click.echo(
                f"{mark}  {check['name']:<30} expected {check['expected']}, got {check['actual']}"
            )
        click.echo("environment:")
        for key, val in result["environment"].items():
            click.echo(f"  {key}: {val}")
        verdict = "all checks passed" if result["passed"] else "SOME CHECKS FAILED"
        click.echo(f"{verdict} ({result['duration_s']} s)")
    sys.exit(0 if result["passed"] else 3)


@cli.command("demo")
@click.argument("directory", type=click.Path(file_okay=False))
def demo_cmd(directory: str) -> None:
    """Create a folder of synthetic documents where redaction went wrong.

    DIRECTORY must not exist. The files contain one fictional name; nothing
    is downloaded. Then run the command that is printed.
    """
    from verileak import demo

    try:
        paths = demo.build(directory)
    except FileExistsError as exc:
        raise ConfigError("the demo directory already exists; choose a new one") from exc
    click.echo(f"Created 6 synthetic documents in {paths['documents']}")
    click.echo("Five still contain a fictional name in places a viewer does not show.")
    click.echo("Run:")
    click.echo(f'  verileak verify "{paths["documents"]}" --expected-file "{paths["expected"]}"')


@cli.command("version")
def version_cmd() -> None:
    """Show VeriLeak and key dependency versions."""
    click.echo(f"verileak {__version__}")
    for dist in ("pypdf", "click", "pyahocorasick"):
        try:
            click.echo(f"  {dist} {version(dist)}")
        except PackageNotFoundError:
            click.echo(f"  {dist} not installed")


def _stdout_closed(exc: OSError) -> bool:
    """True if ``exc`` means the reader of stdout has gone (``verileak ... | head``)."""
    if isinstance(exc, BrokenPipeError):
        return True
    # Windows reports a closed pipe as EINVAL on write or flush.
    return exc.errno == errno.EINVAL and os.name == "nt"


def _silence_stdout() -> None:
    # Point stdout at the null device so the interpreter's final flush does
    # not raise again (see the Python documentation on SIGPIPE).
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (OSError, ValueError):  # pragma: no cover - stdout without a file descriptor
        pass


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except OSError as exc:
        if not _stdout_closed(exc):
            raise
        _silence_stdout()
        return 1


def _main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a == opt or a.startswith(opt + "=") for a in args for opt in _INLINE_VALUE_OPTIONS):
        click.echo(f"error: {_INLINE_MESSAGE}", err=True)
        return EXIT_USAGE
    try:
        cli.main(args=args, prog_name="verileak", standalone_mode=False)
    except SystemExit as exc:
        return int(exc.code or 0)
    except click.exceptions.Exit as exc:
        return exc.exit_code
    except click.UsageError as exc:
        click.echo(f"usage error: {exc.format_message()}", err=True)
        return EXIT_USAGE
    except click.Abort:
        return EXIT_USAGE
    except ConfigError as exc:
        click.echo(f"configuration error: {exc}", err=True)
        return EXIT_USAGE
    except OutputGuardError:
        click.echo("error: the report contained a guarded value and was not written", err=True)
        return 3
    except FileExistsError:
        click.echo("error: output file exists; VeriLeak never overwrites files", err=True)
        return EXIT_USAGE
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
