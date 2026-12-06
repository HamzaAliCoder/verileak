"""The sealed-corpus runner (benchmarks/sealed): manifest checks and privacy."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

import canaries

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "benchmarks" / "sealed" / "run.py"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("sealed_run", RUNNER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sealed = _load()


def _case(corpus: Path, cid: str, label: str, text: str, values: list[str]) -> dict[str, Any]:
    data = text.encode("utf-8")
    (corpus / f"{cid}.txt").write_bytes(data)
    case: dict[str, Any] = {
        "id": cid,
        "label": label,
        "file": f"{cid}.txt",
        "sha256": hashlib.sha256(data).hexdigest(),
        "values": values,
        "family": "plain-text",
    }
    if label == "positive":
        case["channel"] = "text.body"
    return case


def _corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "sealed"
    corpus.mkdir()
    cases = [
        _case(corpus, "S-001", "positive", f"memo for {canaries.NAME}\n", [canaries.NAME]),
        _case(corpus, "S-002", "negative", "nothing to see here\n", [canaries.EMAIL]),
    ]
    manifest = {"schema": sealed.SCHEMA, "name": "unit", "built_by": "test", "cases": cases}
    (corpus / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return corpus


def _manifest(corpus: Path) -> dict[str, Any]:
    return json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_valid_manifest_has_no_errors(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    assert sealed.validate(_manifest(corpus), corpus) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema": "other/1"}, "schema must be"),
        ({"cases": []}, "cases must be a non-empty list"),
    ],
)
def test_top_level_errors(tmp_path: Path, change: dict[str, Any], message: str) -> None:
    corpus = _corpus(tmp_path)
    manifest = {**_manifest(corpus), **change}
    assert any(message in e for e in sealed.validate(manifest, corpus))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("id", "../x", "id must match"),
        ("label", "maybe", "label must be one of"),
        ("values", [], "values must be a non-empty list"),
        ("values", ["ab"], "too short"),
        ("values", [canaries.NAME, canaries.NAME.upper()], "distinct"),
        ("channel", None, "needs a channel"),
        ("family", 3, "family must be a string"),
        ("file", "../outside.txt", "relative path inside the corpus"),
        ("file", "C:/x.txt", "relative path inside the corpus"),
        ("file", r"dir\x.txt", "relative path inside the corpus"),
        ("sha256", "ABC", "64 lowercase hex"),
        ("sha256", "0" * 64, "does not match sha256"),
        ("file", "missing.txt", "file not found"),
    ],
)
def test_case_errors_name_the_case_not_the_value(
    tmp_path: Path, field: str, value: Any, message: str
) -> None:
    corpus = _corpus(tmp_path)
    manifest = _manifest(corpus)
    manifest["cases"][0][field] = value
    errors = sealed.validate(manifest, corpus)
    assert any(message in e for e in errors), errors
    assert all(canaries.NAME.casefold() not in e.casefold() for e in errors)


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    manifest = _manifest(corpus)
    manifest["cases"][1]["id"] = "S-001"
    assert any("duplicate id" in e for e in sealed.validate(manifest, corpus))


def test_check_mode_does_not_scan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    corpus = _corpus(tmp_path)
    assert sealed.main(["--corpus", str(corpus), "--check"]) == 0
    assert "manifest ok: 2 cases" in capsys.readouterr().out


def test_invalid_manifest_exits_2(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    (corpus / "manifest.json").write_text("{", encoding="utf-8")
    assert sealed.main(["--corpus", str(corpus), "--check"]) == 2


def test_run_scores_and_never_writes_values(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    out = tmp_path / "results"
    code = sealed.main(["--corpus", str(corpus), "--out", str(out), "--isolation", "none"])
    assert code == 0
    (json_file,) = out.glob("*-sealed-verileak.json")
    (md_file,) = out.glob("*-sealed-verileak.md")
    doc = json.loads(json_file.read_text(encoding="utf-8"))
    assert doc["schema"] == "verileak-sealed-result/1"
    assert {r["id"]: r["outcome"] for r in doc["results"]} == {"S-001": "TP", "S-002": "TN"}
    assert doc["summary"]["silent_miss_rate"]["k"] == 0
    text = (json_file.read_text(encoding="utf-8") + md_file.read_text(encoding="utf-8")).casefold()
    for value in canaries.ALL:
        assert value.casefold() not in text
    assert md_file.read_text(encoding="utf-8").startswith("# Sealed corpus result")
