"""Run the G3 synthetic baseline comparison.

Usage (from the repository root)::

    uv run python benchmarks/run_baseline.py --out benchmarks/results \\
        [--xray-python PATH] [--checker-script PATH]

Comparators that are not installed are reported as ``NOT_RUN`` rather than
silently dropped. Third-party tools run in their own environments as
subprocesses: x-ray depends on AGPL-licensed PyMuPDF and must never be
installed into VeriLeak's environment (ADR-0006).

Scoring (per case and tool), following design/BENCHMARK_DESIGN §4:

* positive: leak reported -> TP; success state -> FN_SILENT;
  any other state -> FN_FLAGGED (the user was at least warned);
* negative: leak reported -> FP; success state -> TN; other -> FLAGGED_CLEAN;
* fail_closed: success state -> FAIL_OPEN; anything else -> FAIL_CLOSED_OK;
* the case is outside the tool's declared scope -> UNSUPPORTED.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases import CASES, Case

LEAK, SUCCESS, OTHER, UNSUPPORTED = "leak", "success", "other", "unsupported"
Raw = tuple[str, str, str]  # (verdict, tool-specific detail, text shown to the user)


def run_verileak(path: Path, case: Case) -> Raw:
    from verileak import Status, scan

    report = scan(str(path), expected=[case.value], detectors="none")
    status = report.status
    shown = report.to_json() + report.to_text()
    if status is Status.LEAK_DETECTED:
        channels = ",".join(sorted({f.location.channel for f in report.findings}))
        return LEAK, f"{status.value}:{channels}", shown
    if status is Status.NO_FINDINGS_WITHIN_SCOPE:
        return SUCCESS, status.value, shown
    return OTHER, status.value, shown


def run_naive(path: Path, case: Case) -> Raw:
    """Common practice: extract text with pypdf (or read the file) and search."""
    try:
        if case.fmt == "pdf":
            from pypdf import PdfReader

            text = "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
        else:
            text = path.read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - any failure is a non-success outcome
        return OTHER, f"error:{type(exc).__name__}", ""
    return (LEAK, "found", "") if case.value in text else (SUCCESS, "not found", "")


def make_xray(python: str) -> Callable[[Path, Case], Raw]:
    # x-ray 0.4.0 exposes inspect() as a coroutine; older releases were synchronous.
    code = (
        "import asyncio, inspect, json, sys, xray; "
        "r = xray.inspect(sys.argv[1]); "
        "r = asyncio.run(r) if inspect.isawaitable(r) else r; "
        "print(json.dumps(r))"
    )

    def run(path: Path, case: Case) -> Raw:
        if case.fmt != "pdf":
            return UNSUPPORTED, "pdf only", ""
        proc = subprocess.run(
            [python, "-I", "-c", code, str(path)],
            capture_output=True, text=True, timeout=120, check=False,
        )  # fmt: skip
        shown = proc.stdout + proc.stderr
        if proc.returncode != 0:
            return OTHER, "error", shown
        result = json.loads(proc.stdout)
        return (LEAK, f"pages:{len(result)}", shown) if result else (SUCCESS, "{}", shown)

    return run


def make_checker(script: str) -> Callable[[Path, Case], Raw]:
    def run(path: Path, case: Case) -> Raw:
        if case.fmt != "pdf":
            return UNSUPPORTED, "pdf only", ""
        proc = subprocess.run(
            [sys.executable, "-I", script, str(path), "--term", case.value, "--json"],
            capture_output=True, text=True, timeout=120, check=False,
        )  # fmt: skip
        shown = proc.stdout + proc.stderr
        if proc.returncode == 2:
            return OTHER, "error", shown
        verdict = json.loads(proc.stdout)["verdict"]
        if proc.returncode == 1:
            return LEAK, verdict, shown
        if verdict == "VERIFIED_CLEAN":
            return SUCCESS, verdict, shown
        return OTHER, verdict, shown

    return run


#: Declared scope of each tool (BENCHMARK_DESIGN section 5). Positives outside
#: a tool's scope are UNSUPPORTED, not misses; what the tool actually returned
#: is still recorded as ``user_visible``. Negatives and unreadable files of a
#: supported format are in scope for every tool that accepts that format.
SCOPES: dict[str, Callable[[Case], bool]] = {
    "verileak": lambda c: True,
    "naive_pypdf_grep": lambda c: True,
    "x-ray": lambda c: c.fmt == "pdf" and (c.label != "positive" or "shape_over_text" in c.tags),
    "pdf-redaction-leak-checker": lambda c: c.fmt == "pdf",
}


def score(label: str, verdict: str) -> str:
    if verdict == UNSUPPORTED:
        return "UNSUPPORTED"
    if label == "positive":
        return {LEAK: "TP", SUCCESS: "FN_SILENT"}.get(verdict, "FN_FLAGGED")
    if label == "negative":
        return {LEAK: "FP", SUCCESS: "TN"}.get(verdict, "FLAGGED_CLEAN")
    return "FAIL_OPEN" if verdict == SUCCESS else "FAIL_CLOSED_OK"


def _tool_versions(xray_python: str | None, checker: str | None) -> dict[str, str]:
    versions = {"verileak": version("verileak"), "pypdf": version("pypdf")}
    if xray_python:
        out = subprocess.run(
            [xray_python, "-I", "-c",
             "import importlib.metadata as m;print(m.version('x-ray'),m.version('PyMuPDF'))"],
            capture_output=True, text=True, check=True,
        ).stdout.split()  # fmt: skip
        versions["x-ray"], versions["PyMuPDF (x-ray dependency)"] = out
    if checker:
        commit = subprocess.run(
            ["git", "-C", str(Path(checker).parent), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()  # fmt: skip
        versions["pdf-redaction-leak-checker"] = commit or "unknown"
        pdftotext = subprocess.run(
            ["pdftotext", "-v"],
            capture_output=True,
            text=True,
            check=False,
        )
        first = (pdftotext.stderr or pdftotext.stdout).splitlines()
        versions["pdftotext (checker layer 1)"] = first[0] if first else "not found"
    return versions


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--xray-python", help="python executable of a venv with x-ray installed")
    ap.add_argument("--checker-script", help="path to audit_pdf_redaction.py")
    args = ap.parse_args()

    tools: dict[str, Callable[[Path, Case], Raw] | None] = {
        "verileak": run_verileak,
        "naive_pypdf_grep": run_naive,
        "x-ray": make_xray(args.xray_python) if args.xray_python else None,
        "pdf-redaction-leak-checker": (
            make_checker(args.checker_script) if args.checker_script else None
        ),
    }
    started = dt.datetime.now(dt.UTC)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for case in CASES:
            data = case.build()
            path = Path(tmp) / f"{case.id.lower()}.{case.fmt}"
            path.write_bytes(data)
            row: dict[str, object] = {
                "id": case.id, "fmt": case.fmt, "failure_mode": case.failure_mode,
                "label": case.label, "description": case.description,
                "sha256": hashlib.sha256(data).hexdigest(), "results": {},
            }  # fmt: skip
            for name, tool in tools.items():
                if tool is None:
                    row["results"][name] = {"outcome": "NOT_RUN"}  # type: ignore[index]
                    continue
                t0 = time.perf_counter()
                verdict, detail, shown = tool(path, case)
                visible = score(case.label, verdict)
                row["results"][name] = {  # type: ignore[index]
                    "outcome": visible if SCOPES[name](case) else "UNSUPPORTED",
                    "user_visible": visible,
                    "verdict": verdict,
                    "detail": detail,
                    "discloses_value": case.value.casefold() in shown.casefold(),
                    "seconds": round(time.perf_counter() - t0, 3),
                }
            rows.append(row)

    summary = {name: _metrics([r["results"][name] for r in rows]) for name in tools}  # type: ignore[index]
    result = {
        "schema": "verileak-bench-results/0",
        "dataset": "g3-baseline-v0 (synthetic, generated at run time)",
        "cases": len(rows),
        "started_utc": started.isoformat(timespec="seconds"),
        "finished_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
        },
        "tools": _tool_versions(args.xray_python, args.checker_script),
        "command": " ".join(["benchmarks/run_baseline.py", *sys.argv[1:2]]),
        "summary": summary,
        "rows": rows,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = started.strftime("%Y-%m-%dT%H%M%SZ")
    # Mode "x": an existing result file is never overwritten.
    with open(args.out / f"{stamp}-g3-baseline.json", "x", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(result, indent=2) + "\n")
    with open(args.out / f"{stamp}-g3-baseline.md", "x", encoding="utf-8", newline="") as fh:
        fh.write(render_markdown(result))
    print(json.dumps(summary, indent=2))
    return 0


def _metrics(results: list[dict[str, object]]) -> dict[str, object]:
    counts = Counter(str(r["outcome"]) for r in results)
    positives = counts["TP"] + counts["FN_SILENT"] + counts["FN_FLAGGED"]
    negatives = counts["TN"] + counts["FP"] + counts["FLAGGED_CLEAN"]
    return {
        "outcomes": dict(sorted(counts.items())),
        "in_scope_positives": positives,
        "recall": round(counts["TP"] / positives, 3) if positives else None,
        "silent_miss_rate": round(counts["FN_SILENT"] / positives, 3) if positives else None,
        "false_positives": counts["FP"],
        "in_scope_negatives": negatives,
        "fail_open": counts["FAIL_OPEN"],
        "value_disclosed_in_output": sum(bool(r.get("discloses_value")) for r in results),
    }


def render_markdown(result: dict[str, object]) -> str:
    tools = list(result["summary"])  # type: ignore[call-overload]
    lines = [
        "# G3 synthetic baseline comparison",
        "",
        f"Run {result['started_utc']} on {result['environment']['platform']}, "  # type: ignore[index]
        f"Python {result['environment']['python']}. {result['cases']} synthetic cases.",  # type: ignore[index]
        "",
        "Tool versions: "
        + "; ".join(f"{k} {v}" for k, v in result["tools"].items())  # type: ignore[attr-defined]
        + ".",
        "",
        "| Case | Label | Failure mode | Description | " + " | ".join(tools) + " |",
        "|---|---|---|---|" + "---|" * len(tools),
    ]
    for r in result["rows"]:  # type: ignore[attr-defined]
        cells = []
        for t in tools:
            res = r["results"][t]
            cell = res["outcome"]
            if cell == "UNSUPPORTED" and res.get("user_visible") not in (None, "UNSUPPORTED"):
                cell += f" (returns {res['user_visible']})"
            if res.get("discloses_value"):
                cell += " ⚠disclosed"
            cells.append(cell)
        lines.append(
            f"| {r['id']} | {r['label']} | {r['failure_mode']} | {r['description']} | "
            + " | ".join(cells)
            + " |"
        )
    summary = result["summary"]
    keys = [
        ("in_scope_positives", "In-scope positives"),
        ("recall", "Recall (in scope)"),
        ("silent_miss_rate", "Silent-miss rate (in scope)"),
        ("false_positives", "False positives"),
        ("in_scope_negatives", "In-scope negatives"),
        ("fail_open", "Fail-open on unreadable files"),
        ("value_disclosed_in_output", "Cases where output contained the value"),
    ]
    lines += ["", "## Metrics", "", "| Metric | " + " | ".join(tools) + " |",
              "|---|" + "---|" * len(tools)]  # fmt: skip
    for key, title in keys:
        vals = [str(summary[t].get(key, "n/a")) for t in tools]  # type: ignore[index]
        lines.append(f"| {title} | " + " | ".join(vals) + " |")
    lines += ["", "## Outcome counts", "", "| Outcome | " + " | ".join(tools) + " |",
              "|---|" + "---|" * len(tools)]  # fmt: skip
    outcomes = sorted({o for s in summary.values() for o in s.get("outcomes", {})})  # type: ignore[attr-defined]
    for o in outcomes:
        counts = [str(summary[t].get("outcomes", {}).get(o, 0)) for t in tools]  # type: ignore[index]
        lines.append(f"| {o} | " + " | ".join(counts) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
