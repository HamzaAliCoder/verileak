"""Run VeriLeak on the internal holdout corpus and score it (see SPEC.md).

    uv run python benchmarks/holdout/run.py --corpus benchmarks/holdout/.corpus --out benchmarks/results

Writes ``<timestamp>-holdout-verileak.{json,md}`` (never overwriting) with
outcomes, file, channel and entity metrics, Wilson intervals and timings.
Result files never contain values; this is checked before the run ends.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import platform
import statistics
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any

from verileak import __version__, scan
from verileak.model import Status

SUCCESS = Status.NO_FINDINGS_WITHIN_SCOPE


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def outcome(label: str, status: Status) -> str:
    if label in ("positive", "must_flag"):
        if status is Status.LEAK_DETECTED:
            return "TP"
        return "FN_SILENT" if status is SUCCESS else "FN_FLAGGED"
    if label == "negative":
        if status is SUCCESS:
            return "TN"
        return "FP" if status is Status.LEAK_DETECTED else "FLAGGED_CLEAN"
    return "FAIL_OPEN" if status is SUCCESS else "FAIL_CLOSED_OK"


def _channels(report: Any) -> list[str]:
    out = []
    for target in report.targets:
        stack = [target]
        while stack:
            t = stack.pop()
            out.extend(f.location.channel for f in t.findings if not f.allowlisted_by)
            stack.extend(t.children)
    return sorted(set(out))


def _refs(report: Any) -> set[str]:
    return {f.ref for f in report.findings if not f.allowlisted_by}


def run_case(corpus: Path, case: dict[str, Any], isolation: str) -> dict[str, Any]:
    path = corpus / case["file"]
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != case["sha256"]:
        raise SystemExit(f"{case['id']}: file does not match the manifest")
    tracemalloc.start()
    start = time.perf_counter()
    report = scan(str(path), expected=case["values"], detectors="none", isolation=isolation)  # type: ignore[arg-type]
    seconds = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    status = report.status
    channels = _channels(report)
    refs = _refs(report)
    planted = [f"expected:list1:{i}" for i in range(1, len(case["values"]) + 1)]
    result = {
        "id": case["id"],
        "label": case["label"],
        "family": case["family"],
        "generator": case["generator"],
        "variant": case["variant"],
        "status": status.value,
        "outcome": outcome(case["label"], status),
        "channels": channels,
        "seconds": round(seconds, 4),
        "peak_python_bytes": peak,
    }
    if case["label"] == "positive":
        expected = case["channel"]
        result["channel_ok"] = any(c.startswith(expected) for c in channels)
        result["entities_planted"] = len(planted)
        result["entities_found"] = sum(1 for r in planted if r in refs)
    return result


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    def count(label: str, *outcomes: str) -> int:
        return sum(1 for r in results if r["label"] == label and r["outcome"] in outcomes)

    n = {
        lab: sum(1 for r in results if r["label"] == lab)
        for lab in ("positive", "negative", "must_flag", "malformed")
    }
    tp = count("positive", "TP")
    silent = count("positive", "FN_SILENT") + count("must_flag", "FN_SILENT")
    metrics = {
        "recall_positive": (tp, n["positive"]),
        "silent_miss_rate": (silent, n["positive"] + n["must_flag"]),
        "flagged_miss_rate": (count("positive", "FN_FLAGGED"), n["positive"]),
        "must_flag_handled": (count("must_flag", "TP", "FN_FLAGGED"), n["must_flag"]),
        "false_positive_rate": (count("negative", "FP"), n["negative"]),
        "incomplete_rate_negative": (count("negative", "FLAGGED_CLEAN"), n["negative"]),
        "fail_open_rate": (count("malformed", "FAIL_OPEN"), n["malformed"]),
    }
    tps = [r for r in results if r["label"] == "positive" and r["outcome"] == "TP"]
    metrics["channel_correct_among_tp"] = (sum(1 for r in tps if r["channel_ok"]), len(tps))
    positives = [r for r in results if r["label"] == "positive"]
    metrics["entity_recall"] = (
        sum(r["entities_found"] for r in positives),
        sum(r["entities_planted"] for r in positives),
    )
    out: dict[str, Any] = {"counts": n}
    for name, (k, total) in metrics.items():
        lo, hi = wilson(k, total)
        out[name] = {
            "k": k,
            "n": total,
            "rate": round(k / total, 4) if total else None,
            "wilson95": [round(lo, 4), round(hi, 4)],
        }
    times = [r["seconds"] for r in results]
    peaks = [r["peak_python_bytes"] for r in results]
    out["seconds_median"] = round(statistics.median(times), 4)
    out["seconds_max"] = round(max(times), 4)
    out["peak_python_bytes_median"] = int(statistics.median(peaks))
    out["peak_python_bytes_max"] = max(peaks)
    by_family: dict[str, dict[str, int]] = {}
    for r in results:
        fam = by_family.setdefault(r["family"], {})
        fam[r["outcome"]] = fam.get(r["outcome"], 0) + 1
    out["by_family"] = dict(sorted(by_family.items()))
    return out


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def render_md(doc: dict[str, Any]) -> str:
    s = doc["summary"]
    lines = [
        "# Internal holdout result (VeriLeak)",
        "",
        "> **INTERNAL.** Same author as VeriLeak; not independent. See SPEC.md.",
        "",
        f"- VeriLeak {doc['tool_version']} at commit `{doc['commit']}`; generator commit `{doc['generator_commit']}`",
        f"- corpus: seed {doc['seed']}, generator version {doc['generator_version']}, {sum(s['counts'].values())} cases {s['counts']}",
        f"- platform: {doc['platform']}, Python {doc['python']}, isolation `{doc['isolation']}`",
        "",
        "| Metric | k / n | Rate | Wilson 95 % |",
        "|---|---|---|---|",
    ]
    for name in (
        "recall_positive",
        "silent_miss_rate",
        "flagged_miss_rate",
        "must_flag_handled",
        "false_positive_rate",
        "incomplete_rate_negative",
        "fail_open_rate",
        "channel_correct_among_tp",
        "entity_recall",
    ):
        m = s[name]
        lines.append(
            f"| {name} | {m['k']} / {m['n']} | {m['rate']} | {m['wilson95'][0]}–{m['wilson95'][1]} |"
        )
    lines += [
        "",
        f"Time per file: median {s['seconds_median']} s, max {s['seconds_max']} s. "
        f"Peak Python heap per file: median {s['peak_python_bytes_median']} B, max {s['peak_python_bytes_max']} B.",
        "",
        "## Outcomes by family",
        "",
        "| Family | Outcomes |",
        "|---|---|",
    ]
    for fam, counts in s["by_family"].items():
        lines.append(
            f"| {fam} | " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + " |"
        )
    misses = [
        r
        for r in doc["results"]
        if r["outcome"] in ("FN_SILENT", "FN_FLAGGED", "FP", "FLAGGED_CLEAN", "FAIL_OPEN")
    ]
    lines += [
        "",
        "## Every non-ideal case",
        "",
        "| Case | Label | Family | Variant | Status | Outcome |",
        "|---|---|---|---|---|---|",
    ]
    for r in misses:
        lines.append(
            f"| {r['id']} | {r['label']} | {r['family']} | {r['variant']} | {r['status']} | {r['outcome']} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--isolation", choices=["none", "process"], default="none")
    args = parser.parse_args(argv)
    corpus = Path(args.corpus)
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    results = [run_case(corpus, c, args.isolation) for c in manifest["cases"]]
    doc = {
        "schema": "verileak-holdout-result/1",
        "status": "INTERNAL",
        "tool_version": __version__,
        "commit": _git("rev-parse", "--short", "HEAD"),
        "generator_commit": _git(
            "log", "-1", "--format=%h", "--", "benchmarks/holdout/generate.py"
        ),
        "seed": manifest["seed"],
        "generator_version": manifest["generator_version"],
        "platform": platform.platform(terse=True),
        "python": platform.python_version(),
        "isolation": args.isolation,
        "started_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "summary": summarise(results),
        "results": results,
    }
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H%M%SZ")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"{stamp}-holdout-verileak.json"
    md_path = out / f"{stamp}-holdout-verileak.md"
    with open(json_path, "x", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(doc, indent=1) + "\n")
    with open(md_path, "x", encoding="utf-8", newline="") as fh:
        fh.write(render_md(doc))
    # Privacy check: no planted value may appear in a result file.
    written = json_path.read_text(encoding="utf-8") + md_path.read_text(encoding="utf-8")
    for case in manifest["cases"]:
        for value in case["values"]:
            if value in written or value.casefold() in written.casefold():
                json_path.unlink()
                md_path.unlink()
                raise SystemExit(f"privacy check failed for {case['id']}; result files removed")
    print(json.dumps({k: v for k, v in doc["summary"].items() if k != "by_family"}, indent=1))
    print(md_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
