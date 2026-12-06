"""Check that the maintainer's commits use the approved GitHub no-reply address.

    python scripts/check_commit_identity.py [REV_RANGE]   # default: origin/main..HEAD
    python scripts/check_commit_identity.py --pre-push    # as a git pre-push hook (reads stdin)

A commit whose author or committer name is the maintainer's must use the
maintainer's no-reply address. This keeps personal addresses out of the
public history (including merges made on github.com) and flags commits that
use the maintainer's name with another address.

Offending addresses are never printed, because CI logs are public.
"""

from __future__ import annotations

import subprocess
import sys

MAINTAINER_NAMES = frozenset({"hamza ali", "hamzaalicoder"})
MAINTAINER_EMAIL = "207353521+HamzaAliCoder@users.noreply.github.com"
ZERO_SHA = "0" * 40
SEP = "\x1f"
FORMAT = SEP.join(["%H", "%an", "%ae", "%cn", "%ce"])


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def problems_in(*rev_args: str) -> list[str]:
    """Return one line per offending commit in ``git log <rev_args>``."""
    problems = []
    for line in _git("log", f"--format={FORMAT}", *rev_args).splitlines():
        sha, an, ae, cn, ce = line.split(SEP)
        for role, name, email in (("author", an, ae), ("committer", cn, ce)):
            if name.strip().lower() in MAINTAINER_NAMES and email != MAINTAINER_EMAIL:
                problems.append(
                    f"{sha[:12]}: {role} '{name}' does not use the approved no-reply address"
                )
    return problems


def pre_push_rev_args(stdin: str) -> list[list[str]]:
    """Translate git's pre-push stdin into ``git log`` arguments, one list per ref."""
    result = []
    for line in stdin.splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        local_sha, remote_sha = parts[1], parts[3]
        if local_sha == ZERO_SHA:  # deleting a remote branch
            continue
        if remote_sha == ZERO_SHA:  # new branch: commits that no remote branch has
            result.append([local_sha, "--not", "--remotes"])
        else:
            result.append([f"{remote_sha}..{local_sha}"])
    return result


def main(argv: list[str]) -> int:
    if argv[:1] == ["--pre-push"]:
        arg_lists = pre_push_rev_args(sys.stdin.read())
    else:
        arg_lists = [[argv[0] if argv else "origin/main..HEAD"]]
    problems = [p for args in arg_lists for p in problems_in(*args)]
    for problem in problems:
        print(problem)
    print("commit identity: " + (f"{len(problems)} problem(s)" if problems else "ok"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
