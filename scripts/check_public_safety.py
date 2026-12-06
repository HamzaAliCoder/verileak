"""Block private material from entering this public-safe repository.

Scans staged files (default), all tracked files (--all-files) or every blob in
history (--all-history) for forbidden paths, private markers, local user paths,
non-public e-mail addresses and credential-shaped strings.

Output is ``rule | path | line`` only. Matched text is never printed, so the
guard cannot itself leak what it finds. Exit status: 0 clean, 1 findings, 2 error.

Patterns are assembled from fragments so that this file does not match itself.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator

_J = "".join

FORBIDDEN_PATH_PREFIXES = (
    _J(["track", "ing/"]),
    _J(["priv", "ate/"]),
    _J(["research/", "raw/"]),
)
FORBIDDEN_PATH_NAMES = (
    _J(["OWNER_", "DIRECTIVE"]),
    _J(["PROJECT_", "MASTER_PLAN"]),
    _J(["CLA", "UDE.md"]),
)

CONTENT_RULES: dict[str, re.Pattern[str]] = {
    "private_marker": re.compile(
        _J(["OWNER_", "DIRECTIVE|PROJECT_", "MASTER_PLAN|safeshare", r"-ai\b|", "COMMIT_", "INDEX"])
    ),
    "local_user_path": re.compile(
        _J([r"[A-Za-z]:[\/]+", "Users", r"[\/]+[^\/\s]+|/home/[a-z][\w.-]*/|/Users/[A-Z][\w.-]*/"])
    ),
    "email_address": re.compile(r"\b[\w.+-]+@([\w-]+\.)+[A-Za-z]{2,}\b"),
    "github_token": re.compile(_J(["gh", r"[pousr]_[A-Za-z0-9]{36,}"])),
    "aws_access_key": re.compile(_J(["AK", r"IA[0-9A-Z]{16}"])),
    "anthropic_key": re.compile(_J(["sk-", r"ant-[A-Za-z0-9_-]{20,}"])),
    "openai_key": re.compile(_J(["sk-", r"(proj-)?[A-Za-z0-9]{32,}"])),
    "google_api_key": re.compile(_J(["AI", r"za[0-9A-Za-z_-]{35}"])),
    "private_key_block": re.compile(_J(["-----BEGIN ", r"([A-Z]+ )?PRIVATE ", "KEY-----"])),
    "slack_token": re.compile(_J(["xo", r"x[abpr]-[0-9A-Za-z-]{10,}"])),
}

# Addresses that are public by design: RFC 2606 reserved domains, GitHub user
# no-reply addresses, and GitHub's own web-flow committer address.
ALLOWED_EMAIL = re.compile(
    r"(@(example\.(com|org|net)|[\w-]+\.example|[\w.-]+\.(test|invalid|localhost)"
    r"|users\.noreply\.github\.com)|^noreply@github\.com)$",
    re.IGNORECASE,
)

SELF = "scripts/check_public_safety.py"


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def path_findings(path: str) -> Iterator[str]:
    norm = path.replace("\\", "/")
    if norm.startswith(FORBIDDEN_PATH_PREFIXES) or any(
        n in norm.rsplit("/", 1)[-1] for n in FORBIDDEN_PATH_NAMES
    ):
        yield "forbidden_path"


def content_findings(text: str) -> Iterator[tuple[str, int]]:
    for lineno, line in enumerate(text.splitlines(), 1):
        for rule, pattern in CONTENT_RULES.items():
            for m in pattern.finditer(line):
                if rule == "email_address" and ALLOWED_EMAIL.search(m.group(0)):
                    continue
                yield rule, lineno
                break


def scan(items: Iterable[tuple[str, bytes]]) -> list[tuple[str, str, int]]:
    results: list[tuple[str, str, int]] = []
    for path, data in items:
        results.extend((rule, path, 0) for rule in path_findings(path))
        if path == SELF or b"\x00" in data[:8192]:
            continue  # binary files are checked by path only
        text = data.decode("utf-8", errors="replace")
        results.extend((rule, path, line) for rule, line in content_findings(text))
    return results


def _staged() -> Iterator[tuple[str, bytes]]:
    out = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    for name in filter(None, out.decode().split("\0")):
        yield name, _git("show", f":{name}")


def _tracked() -> Iterator[tuple[str, bytes]]:
    for name in filter(None, _git("ls-files", "-z").decode().split("\0")):
        with open(name, "rb") as fh:
            yield name, fh.read()


def _history() -> Iterator[tuple[str, bytes]]:
    seen: set[str] = set()
    for line in _git("rev-list", "--objects", "--all").decode().splitlines():
        sha, _, name = line.partition(" ")
        if not name or sha in seen or _git("cat-file", "-t", sha).strip() != b"blob":
            continue
        seen.add(sha)
        yield name, _git("cat-file", "blob", sha)
    for raw in _git("log", "--all", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x01").split(
        b"\x01"
    ):
        if raw.strip():
            sha = raw.strip().split(b"\x00", 1)[0].decode()
            yield f"<commit {sha[:12]}>", raw.split(b"\x00", 1)[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all-files", action="store_true", help="scan all tracked files")
    mode.add_argument("--all-history", action="store_true", help="scan every blob and commit")
    args = parser.parse_args(argv)
    try:
        source = _history() if args.all_history else _tracked() if args.all_files else _staged()
        findings = scan(source)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"error | {type(exc).__name__}", file=sys.stderr)
        return 2
    for rule, path, line in findings:
        print(f"{rule} | {path} | {line}")
    print(f"public-safety: {len(findings)} finding(s)", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
