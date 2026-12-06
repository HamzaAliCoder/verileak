"""Warn when an expected-values file could be committed (threat T-27).

An expected-values file holds the very data VeriLeak is meant to keep out of
documents. Kept inside a git work tree without being ignored, it is one
``git add .`` away from being committed and pushed.

The check is advisory: it never changes the result or exit code. It runs
``git check-ignore`` with hooks and the filesystem monitor disabled, so no
program configured by the repository is started. Without git, a file inside
a work tree is reported as "could not check".
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Literal

Exposure = Literal["outside", "ignored", "not_ignored", "tracked", "unknown"]

_SAFE_GIT = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=" + os.devnull,
    "--no-pager",
)


def _work_tree(path: Path) -> Path | None:
    for parent in path.parents:
        if (parent / ".git").exists():
            return parent
    return None


def _git(git: str, top: Path, *args: str) -> int | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv; the path is the user's own file
            [git, *_SAFE_GIT, "-C", str(top), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode


def exposure(path: str | os.PathLike[str]) -> Exposure:
    """How exposed ``path`` is to being committed by git."""
    resolved = Path(path).resolve()
    top = _work_tree(resolved)
    if top is None:
        return "outside"
    git = shutil.which("git")
    if git is None:
        return "unknown"
    rel = str(resolved.relative_to(top))
    if _git(git, top, "ls-files", "--error-unmatch", "--", rel) == 0:
        return "tracked"
    code = _git(git, top, "check-ignore", "-q", "--", rel)
    if code == 0:
        return "ignored"
    if code == 1:
        return "not_ignored"
    return "unknown"


MESSAGES: dict[Exposure, str] = {
    "tracked": "is tracked by git: its values are in the repository history. "
    "Remove it from the repository and rotate any real values.",
    "not_ignored": "is inside a git work tree and not ignored. "
    "Add it to .gitignore or keep it outside the repository.",
    "unknown": "is inside a git work tree; VeriLeak could not check whether git ignores it.",
}


def warning_for(label: str, path: str | os.PathLike[str]) -> str | None:
    """A warning line for the expected-values file ``label``, or None."""
    message = MESSAGES.get(exposure(path))
    return f"warning: expected-values file {label} {message}" if message else None
