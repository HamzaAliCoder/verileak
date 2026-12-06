"""``verileak demo`` builds a folder that shows each failure mode."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from verileak import demo, scan
from verileak.cli import main


def test_demo_folder_shows_five_leaks_and_one_clean_file(tmp_path: Path) -> None:
    paths = demo.build(tmp_path / "demo")
    report = scan(
        str(paths["documents"]), expected=[demo.DEMO_NAME], detectors="none", isolation="none"
    )
    by_name = {Path(t.target).name: t.status.value for t in report.targets}
    assert by_name == {
        "invoice-redacted.pdf": "LEAK_DETECTED",
        "board-report.pdf": "LEAK_DETECTED",
        "contract-final.docx": "LEAK_DETECTED",
        "review-notes.docx": "LEAK_DETECTED",
        "export.json": "LEAK_DETECTED",
        "summary.txt": "NO_FINDINGS_WITHIN_SCOPE",
    }
    assert set(json.loads(demo.manifest())) == set(by_name)


def test_demo_never_overwrites(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "exists"
    target.mkdir()
    assert main(["demo", str(target)]) == 64
    assert "already exists" in capsys.readouterr().err
    assert list(target.iterdir()) == []


def test_demo_cli_prints_the_next_command_but_not_the_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["demo", str(tmp_path / "d")]) == 0
    out = capsys.readouterr().out
    assert "verileak verify" in out
    assert "--expected-file" in out
    assert demo.DEMO_NAME not in out


def test_closed_pipe_exits_quietly() -> None:
    # `verileak version | head -1`: the reader closes the pipe early.
    import subprocess
    import sys

    proc = subprocess.Popen(
        [sys.executable, "-m", "verileak", "version"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None
    assert proc.stderr is not None
    proc.stdout.close()
    err = proc.stderr.read()
    proc.wait(timeout=60)
    proc.stderr.close()
    assert b"Traceback" not in err


def test_readme_demo_image_is_real_current_output() -> None:
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "render_demo", root / "scripts/render_demo_svg.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    svg = module.render(module.capture())
    assert (root / "docs/assets/demo.svg").read_text(encoding="utf-8") == svg, (
        "run: uv run python scripts/render_demo_svg.py"
    )
    assert demo.DEMO_NAME not in svg
