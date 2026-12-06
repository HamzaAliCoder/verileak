"""The published experiment fixtures stay intact, and VeriLeak keeps its published result.

benchmarks/experiments/README.md reports that VeriLeak flags every leaking fixture and
passes the correctly redacted ones. This test keeps that statement true.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

import verileak

ROOT = Path(__file__).resolve().parents[2] / "benchmarks" / "experiments" / "fixtures"
FILES = sorted(p for p in ROOT.glob("exp0*/*") if p.suffix in {".pdf", ".docx"})


def test_fixture_checksums() -> None:
    lines = (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    expected = {
        name.strip().lstrip("*"): digest
        for digest, name in (line.split(maxsplit=1) for line in lines)
    }
    assert len(expected) == 12
    for name, digest in expected.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name


@pytest.mark.parametrize("path", FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_published_result_holds(path: Path) -> None:
    values = (path.parent / "expected.txt").read_text(encoding="utf-8").split("\n")
    report = verileak.scan(path, expected=[v for v in values if v])
    status = report.targets[0].status.value
    if path.stem == "correct_removal":
        assert status == "NO_FINDINGS_WITHIN_SCOPE"
    else:
        assert status == "LEAK_DETECTED"


def test_ten_fixtures() -> None:
    assert len(FILES) == 10
