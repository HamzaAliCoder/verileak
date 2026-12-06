"""End-to-end check of the pre-commit hooks with the real pre-commit tool.

    uv run --with pre-commit python scripts/e2e_precommit.py

Creates a temporary git repository with synthetic PDFs and runs
``pre-commit try-repo`` against this checkout. Exits non-zero on any
unexpected result. Values are synthetic and never printed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
VALUE = "Quillon Brackwater-Example"  # synthetic


def _pdf(path: Path, text: str) -> None:
    c = canvas.Canvas(str(path))
    c.drawString(72, 720, text)
    c.save()


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        list(args), cwd=repo, env=env, capture_output=True, text=True, check=False
    )


def _hook(repo: Path, hook: str, *files: str) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("pre-commit")
    if exe is None:
        sys.exit("pre-commit is not installed (use: uv run --with pre-commit ...)")
    return _run(repo, exe, "try-repo", str(ROOT), hook, "--verbose", "--files", *files)


def main() -> int:
    git = shutil.which("git") or "git"
    failures: list[str] = []
    # On Windows, pre-commit needs the test repository on the same drive as
    # this checkout; VERILEAK_E2E_TMP selects the parent directory.
    with tempfile.TemporaryDirectory(dir=os.environ.get("VERILEAK_E2E_TMP")) as tmp:
        repo = Path(tmp)
        _run(repo, git, "init", "-q")
        _run(repo, git, "config", "user.email", "e2e@example.invalid")
        _run(repo, git, "config", "user.name", "e2e")
        (repo / ".gitignore").write_text(".verileak/\n", encoding="utf-8")
        (repo / ".verileak").mkdir()
        (repo / ".verileak" / "expected.txt").write_text(VALUE + "\n", encoding="utf-8")
        _pdf(repo / "leak.pdf", f"Account holder: {VALUE}")
        _pdf(repo / "clean.pdf", "Account holder: [REDACTED]")
        (repo / ".pre-commit-config.yaml").write_text("repos: []\n", encoding="utf-8")
        _run(repo, git, "add", ".")
        _run(repo, git, "commit", "-qm", "fixtures")

        # try-repo takes hook args from the repository's .pre-commit-hooks.yaml;
        # expected values come from the environment variable instead.
        os.environ["VERILEAK_EXPECTED_FILE"] = str(repo / ".verileak" / "expected.txt")
        cases = [
            ("leak is found", "verileak-verify", ["leak.pdf"], "LEAK_DETECTED"),
            ("clean file passes", "verileak-verify", ["clean.pdf"], None),
        ]
        for name, hook, files, marker in cases:
            done = _hook(repo, hook, *files)
            out = done.stdout + done.stderr
            ok = (
                done.returncode == 0 if marker is None else (done.returncode != 0 and marker in out)
            )
            if VALUE in done.stdout + done.stderr:
                failures.append(f"{name}: value printed")
            if not ok:
                failures.append(f"{name}: pre-commit exit {done.returncode}")
                print(done.stdout[-2000:], done.stderr[-2000:], sep="\n")

        # A tracked expected-values file must stop the hook.
        tracked = repo / "expected-tracked.txt"
        tracked.write_text(VALUE + "\n", encoding="utf-8")
        _run(repo, git, "add", tracked.name)
        os.environ["VERILEAK_EXPECTED_FILE"] = str(tracked)
        done = _hook(repo, "verileak-verify", "clean.pdf")
        if done.returncode == 0 or "--require-ignored" not in done.stdout + done.stderr:
            failures.append("tracked expected file: hook did not refuse")
            print(done.stdout[-2000:], done.stderr[-2000:], sep="\n")
    for line in failures:
        print("FAIL:", line)
    print("pre-commit e2e:", "ok" if not failures else f"{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
