"""Score VeriLeak on a sealed corpus built by someone else (see README.md).

    uv run python benchmarks/sealed/run.py --corpus /path/to/sealed --out /path/to/results

The corpus is a directory with the reviewer's files and a ``manifest.json``
(schema ``verileak-sealed-manifest/1``). The author of VeriLeak never needs
to see the files or the values: the reviewer runs this script and shares only
the result files, which contain case IDs, labels, outcomes and channel IDs,
never values. This is checked before the script ends.

``--check`` validates the manifest and the file hashes without running
VeriLeak.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import platform
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

from verileak import __version__
from verileak.errors import ConfigError
from verileak.expected import ExpectedValues

SCHEMA = "verileak-sealed-manifest/1"
LABELS = ("positive", "negative", "must_flag", "malformed")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_SHA = re.compile(r"[0-9a-f]{64}")
_CHANNEL = re.compile(r"[a-z0-9]+(\.[a-z0-9_]+)+")
_HOLDOUT_RUN = Path(__file__).resolve().parents[1] / "holdout" / "run.py"


def _holdout() -> Any:
    """Reuse the holdout scorer so both benchmarks count outcomes the same way."""
    spec = importlib.util.spec_from_file_location("holdout_run", _HOLDOUT_RUN)
    if spec is None or spec.loader is None:  # pragma: no cover - file is in the repo
        raise SystemExit(f"cannot load {_HOLDOUT_RUN}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate(manifest: Any, corpus: Path, *, hashes: bool = True) -> list[str]:
    """Return every problem in a sealed manifest; an empty list means valid.

    Messages name cases and fields, never values.
    """
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest must be a JSON object"]
    if manifest.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA!r}")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        return [*errors, "cases must be a non-empty list"]
    seen: set[str] = set()
    for n, case in enumerate(cases, 1):
        where = f"case {n}"
        if not isinstance(case, dict):
            errors.append(f"{where}: must be an object")
            continue
        cid = case.get("id")
        if not isinstance(cid, str) or not _ID.fullmatch(cid):
            errors.append(f"{where}: id must match {_ID.pattern}")
        else:
            where = f"case {cid}"
            if cid in seen:
                errors.append(f"{where}: duplicate id")
            seen.add(cid)
        label = case.get("label")
        if label not in LABELS:
            errors.append(f"{where}: label must be one of {', '.join(LABELS)}")
        values = case.get("values")
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(v, str) and v.strip() for v in values)
        ):
            errors.append(f"{where}: values must be a non-empty list of non-blank strings")
        else:
            try:
                parsed = ExpectedValues.from_iterable(values)
            except ConfigError:
                errors.append(f"{where}: a value is too short or low-entropy for VeriLeak")
            else:
                if len(parsed) != len(values):
                    errors.append(f"{where}: values must be distinct after case folding")
        if label == "positive":
            channel = case.get("channel")
            if not isinstance(channel, str) or not _CHANNEL.fullmatch(channel):
                errors.append(
                    f"{where}: a positive case needs a channel such as 'pdf.rev.page.text'"
                )
        for field in ("family", "variant"):
            if field in case and not isinstance(case[field], str):
                errors.append(f"{where}: {field} must be a string")
        rel = case.get("file")
        if not isinstance(rel, str) or not rel:
            errors.append(f"{where}: file is required")
            continue
        posix = PurePosixPath(rel)
        if posix.is_absolute() or ".." in posix.parts or "\\" in rel or ":" in rel:
            errors.append(f"{where}: file must be a relative path inside the corpus")
            continue
        sha = case.get("sha256")
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            errors.append(f"{where}: sha256 must be 64 lowercase hex digits")
            continue
        if hashes:
            path = corpus / posix
            if not path.is_file():
                errors.append(f"{where}: file not found")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                errors.append(f"{where}: file does not match sha256")
    return errors


def _normalise(case: dict[str, Any]) -> dict[str, Any]:
    return {
        **case,
        "family": case.get("family", "unspecified"),
        "generator": "sealed",
        "variant": case.get("variant", "unspecified"),
    }


def render_md(doc: dict[str, Any], holdout: Any) -> str:
    # The holdout header needs generator fields a sealed corpus does not have;
    # that header is replaced below, so placeholders are enough.
    filler = {"generator_commit": "-", "seed": "-", "generator_version": "-"}
    body = holdout.render_md({**filler, **doc}).splitlines()
    header = [
        "# Sealed corpus result (VeriLeak)",
        "",
        f"> **{doc['status']}.** Corpus {doc['corpus_name']!r} built by "
        f"{doc['built_by']!r}; VeriLeak's author has not seen the files.",
        "",
        f"- VeriLeak {doc['tool_version']} at commit `{doc['commit']}`",
        f"- {sum(doc['summary']['counts'].values())} cases {doc['summary']['counts']}",
        f"- platform: {doc['platform']}, Python {doc['python']}, isolation `{doc['isolation']}`",
    ]
    # Keep the metric table and everything after it from the holdout renderer.
    start = next(i for i, line in enumerate(body) if line.startswith("| Metric"))
    return "\n".join([*header, "", *body[start:]]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--out")
    parser.add_argument("--isolation", choices=["none", "process"], default="process")
    parser.add_argument("--check", action="store_true", help="validate only; do not scan")
    args = parser.parse_args(argv)
    corpus = Path(args.corpus)
    try:
        manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"cannot read manifest.json: {type(exc).__name__}", file=sys.stderr)
        return 2
    errors = validate(manifest, corpus)
    for line in errors:
        print(line, file=sys.stderr)
    if errors:
        return 2
    if args.check:
        print(f"manifest ok: {len(manifest['cases'])} cases")
        return 0
    if not args.out:
        parser.error("--out is required unless --check is given")
    holdout = _holdout()
    cases = [_normalise(c) for c in manifest["cases"]]
    results = [holdout.run_case(corpus, c, args.isolation) for c in cases]
    doc = {
        "schema": "verileak-sealed-result/1",
        "status": "SEALED — run by the corpus owner",
        "corpus_name": str(manifest.get("name", "unnamed")),
        "built_by": str(manifest.get("built_by", "not stated")),
        "tool_version": __version__,
        "commit": holdout._git("rev-parse", "--short", "HEAD"),
        "platform": platform.platform(terse=True),
        "python": platform.python_version(),
        "isolation": args.isolation,
        "started_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "summary": holdout.summarise(results),
        "results": results,
    }
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H%M%SZ")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"{stamp}-sealed-verileak.json"
    md_path = out / f"{stamp}-sealed-verileak.md"
    with open(json_path, "x", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(doc, indent=1) + "\n")
    with open(md_path, "x", encoding="utf-8", newline="") as fh:
        fh.write(render_md(doc, holdout))
    # Privacy check: no value may appear in a result file, in any letter case.
    written = (
        json_path.read_text(encoding="utf-8") + md_path.read_text(encoding="utf-8")
    ).casefold()
    for case in cases:
        if any(v.casefold() in written for v in case["values"]):
            json_path.unlink()
            md_path.unlink()
            print(f"privacy check failed for {case['id']}; result files removed", file=sys.stderr)
            return 3
    print(md_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
