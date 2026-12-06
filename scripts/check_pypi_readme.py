"""Check that a built wheel's long description has no relative links or images.

    python scripts/check_pypi_readme.py dist/*.whl

PyPI shows the README outside the repository, so relative links break there.
pyproject.toml rewrites them at build time; this script verifies the result.
"""

from __future__ import annotations

import re
import sys
import zipfile

RELATIVE_LINK = re.compile(r"\]\((?!https?://|#|mailto:)[^)]+\)")
RELATIVE_IMAGE = re.compile(r'(?:src|srcset)="(?!https?://)[^"]+"')


def check(wheel: str) -> list[str]:
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        metadata = archive.read(name).decode("utf-8")
    body = metadata.split("\n\n", 1)[1] if "\n\n" in metadata else ""
    problems = [f"relative link {m}" for m in RELATIVE_LINK.findall(body)]
    problems += [f"relative image {m}" for m in RELATIVE_IMAGE.findall(body)]
    if "Description-Content-Type: text/markdown" not in metadata:
        problems.append("long description is not text/markdown")
    if len(body) < 1000:
        problems.append("long description is missing or too short")
    return problems


def main(argv: list[str]) -> int:
    failed = False
    for wheel in argv:
        for problem in check(wheel):
            print(f"{wheel}: {problem}")
            failed = True
    print("PyPI README: " + ("problems found" if failed else "ok"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
