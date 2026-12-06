"""The internal holdout must stay apart from development fixtures (SPEC.md §2)."""

from __future__ import annotations

import ast
import importlib.util
import itertools
import re
import sys
from pathlib import Path

import canaries

ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / "benchmarks" / "holdout" / "generate.py"
FORBIDDEN_IMPORTS = {
    "verileak",
    "canaries",
    "canary_plugin",
    "pdf_fixtures",
    "docx_fixtures",
    "tests",
}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_generator_imports_nothing_from_development_code() -> None:
    assert _imports(GENERATOR).isdisjoint(FORBIDDEN_IMPORTS)
    assert "sys.path" not in GENERATOR.read_text(encoding="utf-8")


def _load_generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("holdout_generate", GENERATOR)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def test_value_pool_cannot_produce_development_canaries() -> None:
    gen = _load_generator()
    firsts = {a + b for a, b in itertools.product(gen.FIRST_A, gen.FIRST_B)}
    lasts = {a + b for a, b in itertools.product(gen.LAST_A, gen.LAST_B)}
    for canary in canaries.ALL:
        words = set(re.split(r"[\s.@]+", canary.casefold()))
        assert not words & {w.casefold() for w in firsts | lasts}, canary


def test_holdout_case_ids_never_appear_in_the_product() -> None:
    pattern = re.compile(r"HO-\d{4}")
    for path in (ROOT / "src").rglob("*.py"):
        assert not pattern.search(path.read_text(encoding="utf-8")), path


def test_corpus_directory_is_ignored_by_git() -> None:
    assert "benchmarks/holdout/.corpus/" in (ROOT / ".gitignore").read_text(encoding="utf-8")
