"""Compare other approaches with VeriLeak on the internal holdout corpus.

    uv run python benchmarks/holdout/compare.py --corpus benchmarks/holdout/.corpus \
        --out benchmarks/results --xray-python PATH --checker-script PATH

Each tool has a declared scope (formats and failure modes it is designed
for). A case outside a tool's scope is ``UNSUPPORTED``, never a miss; what
the tool returned anyway is kept as ``user_visible``. Result files hold case
IDs, outcomes and versions, never values, and are checked for values before
the run ends. The corpus is INTERNAL (see SPEC.md).
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import io
import json
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import Any

LEAK, SUCCESS, OTHER = "leak", "success", "other"
Raw = tuple[str, bool]  # (verdict, the tool's own output contained the value)
TEXT_EXT = {"txt", "md", "json", "jsonl", "csv"}


def _found(text: str, values: list[str]) -> bool:
    return any(v in text for v in values)


def naive_extract(path: Path, case: dict[str, Any]) -> Raw:
    """The common pipeline: extract text with the usual library, then search."""
    values = case["values"]
    try:
        if case["ext"] == "pdf":
            from pypdf import PdfReader

            text = "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
        elif case["ext"] == "docx":
            with zipfile.ZipFile(path) as z:
                xml = z.read("word/document.xml").decode("utf-8")
            text = html.unescape(re.sub(r"<[^>]+>", "", xml))  # docx2txt-style
        else:
            text = path.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001 - any failure is a non-success outcome
        return OTHER, False
    return (LEAK if _found(text, values) else SUCCESS), False


def raw_bytes(path: Path, case: dict[str, Any]) -> Raw:
    """`grep -a` on the file bytes (UTF-8 and UTF-16LE encodings of the value)."""
    data = path.read_bytes()
    needles = [v.encode("utf-8") for v in case["values"]] + [
        v.encode("utf-16-le") for v in case["values"]
    ]
    return (LEAK if any(n in data for n in needles) else SUCCESS), False


def make_pdftotext(binary: str) -> Callable[[Path, dict[str, Any]], Raw]:
    def run(path: Path, case: dict[str, Any]) -> Raw:
        proc = subprocess.run(
            [binary, "-q", str(path), "-"], capture_output=True, timeout=120, check=False
        )
        if proc.returncode != 0:
            return OTHER, False
        text = proc.stdout.decode("utf-8", errors="replace")
        return (LEAK if _found(text, case["values"]) else SUCCESS), False

    return run


def make_xray(python: str) -> Callable[[Path, dict[str, Any]], Raw]:
    code = (
        "import asyncio, inspect, json, sys, xray; "
        "r = xray.inspect(sys.argv[1]); "
        "r = asyncio.run(r) if inspect.isawaitable(r) else r; "
        "print(json.dumps(r))"
    )

    def run(path: Path, case: dict[str, Any]) -> Raw:
        proc = subprocess.run(
            [python, "-I", "-c", code, str(path)],
            capture_output=True, text=True, timeout=120, check=False,
        )  # fmt: skip
        shown = proc.stdout + proc.stderr
        disclosed = _found(shown, case["values"])
        if proc.returncode != 0:
            return OTHER, disclosed
        try:
            result = json.loads(proc.stdout)
        except ValueError:  # exit 0 without a JSON result: not a verdict
            return OTHER, disclosed
        return (LEAK if result else SUCCESS), disclosed

    return run


def make_checker(script: str) -> Callable[[Path, dict[str, Any]], Raw]:
    def run(path: Path, case: dict[str, Any]) -> Raw:
        args = [sys.executable, "-I", script, str(path), "--json"]
        for value in case["values"]:
            args += ["--term", value]
        proc = subprocess.run(args, capture_output=True, text=True, timeout=120, check=False)
        shown = proc.stdout + proc.stderr
        disclosed = _found(shown, case["values"])
        if proc.returncode == 2:
            return OTHER, disclosed
        try:
            verdict = json.loads(proc.stdout)["verdict"]
        except (ValueError, KeyError):
            return OTHER, disclosed
        if proc.returncode == 1:
            return LEAK, disclosed
        return (SUCCESS if verdict == "VERIFIED_CLEAN" else OTHER), disclosed

    return run


def verileak_tool(path: Path, case: dict[str, Any]) -> Raw:
    from verileak import Status, scan

    report = scan(str(path), expected=case["values"], detectors="none")
    shown = report.to_json() + report.to_text()
    if report.status is Status.LEAK_DETECTED:
        return LEAK, _found(shown, case["values"])
    if report.status is Status.NO_FINDINGS_WITHIN_SCOPE:
        return SUCCESS, _found(shown, case["values"])
    return OTHER, _found(shown, case["values"])


# Declared scope of each tool. x-ray finds text under drawn shapes and needs
# no values; the checker audits PDFs for given terms; pdftotext is PDF only.
SCOPES: dict[str, Callable[[dict[str, Any]], bool]] = {
    "verileak": lambda c: True,
    "naive_extract_grep": lambda c: c["ext"] in TEXT_EXT | {"pdf", "docx"},
    "raw_bytes_grep": lambda c: True,
    "pdftotext_grep": lambda c: c["ext"] == "pdf",
    "x-ray": lambda c: (
        c["ext"] == "pdf" and (c["label"] != "positive" or c["family"] == "pdf.black_box")
    ),
    "pdf-redaction-leak-checker": lambda c: c["ext"] == "pdf",
}


def score(label: str, verdict: str) -> str:
    if label in ("positive", "must_flag"):
        return {LEAK: "TP", SUCCESS: "FN_SILENT"}.get(verdict, "FN_FLAGGED")
    if label == "negative":
        return {LEAK: "FP", SUCCESS: "TN"}.get(verdict, "FLAGGED_CLEAN")
    return "FAIL_OPEN" if verdict == SUCCESS else "FAIL_CLOSED_OK"


def summarise(rows: list[dict[str, Any]], tool: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label in ("positive", "negative", "must_flag", "malformed"):
        counts: dict[str, int] = {}
        for r in rows:
            if r["label"] == label:
                o = r["results"][tool]["outcome"]
                counts[o] = counts.get(o, 0) + 1
        out[label] = dict(sorted(counts.items()))
    out["disclosed_value"] = sum(1 for r in rows if r["results"][tool].get("disclosed"))
    times = [r["results"][tool]["seconds"] for r in rows if "seconds" in r["results"][tool]]
    out["seconds_total"] = round(sum(times), 2)
    return out


def _versions(xray: str | None, checker: str | None, pdftotext: str | None) -> dict[str, str]:
    v = {"verileak": version("verileak"), "pypdf": version("pypdf")}
    if xray:
        out = subprocess.run(
            [xray, "-I", "-c", "import importlib.metadata as m;print(m.version('x-ray'),m.version('PyMuPDF'))"],
            capture_output=True, text=True, check=True,
        ).stdout.split()  # fmt: skip
        v["x-ray"], v["PyMuPDF (x-ray dependency)"] = out
    if checker:
        v["pdf-redaction-leak-checker"] = subprocess.run(
            ["git", "-C", str(Path(checker).parent), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False,
        ).stdout.strip() or "unknown"  # fmt: skip
    if pdftotext:
        p = subprocess.run([pdftotext, "-v"], capture_output=True, text=True, check=False)
        v["pdftotext"] = (p.stderr or p.stdout).splitlines()[0]
    return v


def render_md(doc: dict[str, Any]) -> str:
    lines = [
        "# Internal holdout comparison",
        "",
        "> **INTERNAL.** The corpus was written by VeriLeak's author. Tools are scored only",
        "> within their declared scope; everything else is `UNSUPPORTED`, not a miss.",
        "",
        f"- corpus seed {doc['seed']}, generator version {doc['generator_version']}, "
        f"{len(doc['rows'])} cases; VeriLeak commit `{doc['commit']}`",
        f"- platform {doc['platform']}, Python {doc['python']}",
        "- versions: " + ", ".join(f"{k} {v}" for k, v in doc["versions"].items()),
        "",
        "| Tool | Positives in scope | Negatives in scope | Must-flag in scope | Malformed in scope | Output contained a value |",
        "|---|---|---|---|---|---|",
    ]

    def cell(counts: dict[str, int]) -> str:
        shown = {k: v for k, v in counts.items() if k != "UNSUPPORTED"}
        text = ", ".join(f"{k} {v}" for k, v in shown.items()) or "—"
        if counts.get("UNSUPPORTED"):
            text += f" (+{counts['UNSUPPORTED']} unsupported)"
        return text

    for tool, s in doc["summary"].items():
        lines.append(
            f"| {tool} | {cell(s['positive'])} | {cell(s['negative'])} | {cell(s['must_flag'])} "
            f"| {cell(s['malformed'])} | {s['disclosed_value']} |"
        )
    lines += [
        "",
        "TP = leak reported; FN_SILENT = success reported although a value is present;",
        "FN_FLAGGED = not found but a warning or error; FP = leak reported on a negative;",
        "FLAGGED_CLEAN = warning on a negative; FAIL_OPEN = success on a malformed file.",
    ]
    return "\n".join(lines) + "\n"


def _git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--xray-python")
    ap.add_argument("--checker-script")
    ap.add_argument("--pdftotext", default=shutil.which("pdftotext"))
    args = ap.parse_args(argv)
    corpus = Path(args.corpus)
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    tools: dict[str, Callable[[Path, dict[str, Any]], Raw] | None] = {
        "verileak": verileak_tool,
        "naive_extract_grep": naive_extract,
        "raw_bytes_grep": raw_bytes,
        "pdftotext_grep": make_pdftotext(args.pdftotext) if args.pdftotext else None,
        "x-ray": make_xray(args.xray_python) if args.xray_python else None,
        "pdf-redaction-leak-checker": make_checker(args.checker_script)
        if args.checker_script
        else None,
    }
    rows = []
    for case in manifest["cases"]:
        path = corpus / case["file"]
        row: dict[str, Any] = {
            "id": case["id"],
            "label": case["label"],
            "family": case["family"],
            "results": {},
        }
        for name, tool in tools.items():
            if tool is None:
                row["results"][name] = {"outcome": "NOT_RUN"}
                continue
            # x-ray still runs on out-of-scope PDFs so its user-visible verdict is kept.
            if not SCOPES[name](case) and not (name == "x-ray" and case["ext"] == "pdf"):
                row["results"][name] = {"outcome": "UNSUPPORTED"}
                continue
            start = time.perf_counter()
            verdict, disclosed = tool(path, case)
            seconds = round(time.perf_counter() - start, 4)
            outcome = score(case["label"], verdict) if SCOPES[name](case) else "UNSUPPORTED"
            row["results"][name] = {
                "outcome": outcome,
                "user_visible": verdict,
                "disclosed": disclosed,
                "seconds": seconds,
            }
        rows.append(row)
    run_tools = [t for t, f in tools.items() if f is not None]
    doc = {
        "schema": "verileak-holdout-comparison/1",
        "status": "INTERNAL",
        "seed": manifest["seed"],
        "generator_version": manifest["generator_version"],
        "commit": _git_head(),
        "platform": platform.platform(terse=True),
        "python": platform.python_version(),
        "versions": _versions(args.xray_python, args.checker_script, args.pdftotext),
        "summary": {t: summarise(rows, t) for t in run_tools},
        "rows": rows,
    }
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H%M%SZ")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    json_path, md_path = (
        out / f"{stamp}-holdout-comparison.json",
        out / f"{stamp}-holdout-comparison.md",
    )
    with open(json_path, "x", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(doc, indent=1) + "\n")
    with open(md_path, "x", encoding="utf-8", newline="") as fh:
        fh.write(render_md(doc))
    written = (
        json_path.read_text(encoding="utf-8") + md_path.read_text(encoding="utf-8")
    ).casefold()
    for case in manifest["cases"]:
        if any(v.casefold() in written for v in case["values"]):
            json_path.unlink()
            md_path.unlink()
            raise SystemExit(f"privacy check failed for {case['id']}; result files removed")
    print(md_path)
    sys.stdout.write(io.StringIO(render_md(doc)).getvalue())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
