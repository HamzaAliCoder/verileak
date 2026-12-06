"""Render the README demo image from real ``verileak demo`` + ``verify`` output.

    uv run python scripts/render_demo_svg.py            # writes docs/assets/demo.svg
    uv run python scripts/render_demo_svg.py --check    # fails if the image is stale

The image is plain SVG text (no fonts, scripts or external resources). It is
generated from the CLI's real output on synthetic files, so it cannot show a
result VeriLeak does not produce.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from verileak.cli import main as cli

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets" / "demo.svg"
COMMANDS = [
    ["demo", "verileak-demo"],
    [
        "verify",
        "verileak-demo/documents",
        "--expected-file",
        "verileak-demo/expected.txt",
        "--format",
        "text",
        "--isolation",
        "none",
    ],
]
COLOURS = {
    "LEAK_DETECTED": "#ff8787",
    "NO_FINDINGS_WITHIN_SCOPE": "#8ce99a",
    "high": "#ffa94d",
}
LINE = 18
CHAR = 7.8


def capture() -> list[str]:
    lines: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            for argv in COMMANDS:
                shown = [a for a in argv if a not in ("--isolation", "none")]
                lines.append("$ verileak " + " ".join(shown))
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    cli(argv)
                out = buf.getvalue().replace("\\", "/")
                lines.extend(
                    line for line in out.splitlines() if not line.startswith("  verileak ")
                )
                lines.append("")
        finally:
            os.chdir(cwd)
    while lines and not lines[-1]:
        lines.pop()
    return [line for line in lines if line != "Run:"]


def _tspan(line: str) -> str:
    out = escape(line)
    for word, colour in COLOURS.items():
        out = out.replace(word, f'<tspan fill="{colour}">{word}</tspan>')
    if line.startswith("$ "):
        out = f'<tspan fill="#74c0fc">{out}</tspan>'
    return out


def render(lines: list[str]) -> str:
    width = int(max(len(line) for line in lines) * CHAR) + 40
    height = len(lines) * LINE + 56
    rows = [
        f'<text x="20" y="{44 + i * LINE}" xml:space="preserve">{_tspan(line)}</text>'
        for i, line in enumerate(lines)
    ]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        'aria-label="verileak demo and verify output on synthetic documents">\n'
        f'<rect width="{width}" height="{height}" rx="8" fill="#1f2933"/>\n'
        '<circle cx="20" cy="16" r="5" fill="#495057"/><circle cx="36" cy="16" r="5" '
        'fill="#495057"/><circle cx="52" cy="16" r="5" fill="#495057"/>\n'
        '<g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
        'font-size="13" fill="#e9ecef">\n' + "\n".join(rows) + "\n</g>\n</svg>\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    svg = render(capture())
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != svg:
            print(f"{OUT.relative_to(ROOT)} is stale; run scripts/render_demo_svg.py")
            return 1
        print("demo image is current")
        return 0
    OUT.write_text(svg, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
