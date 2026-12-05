"""Tests for expected values, keyed fingerprints and budgets."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from verileak.budget import Budget, Limits
from verileak.errors import ConfigError, LimitExceeded, TargetTimeout
from verileak.expected import ExpectedValues
from verileak.fingerprint import FingerprintKey

CANARY = "Zara Testperson"


def test_parse_kinds_comments_and_raw(tmp_path: Path) -> None:
    f = tmp_path / "expected.txt"
    f.write_text(
        "﻿# synthetic values\n\nZara Testperson\nnino_uk: QQ 12 34 56 C\n"
        "raw: name: with colon\nunknownkind: stays literal\n",
        encoding="utf-8",
    )
    ev = ExpectedValues.from_file(f)
    items = list(ev)
    assert [i.kind for i in items] == [None, "nino_uk", None, None]
    assert [i.ref for i in items] == [
        "expected:file1:3",
        "expected:file1:4",
        "expected:file1:5",
        "expected:file1:6",
    ]
    assert items[1].value == "QQ 12 34 56 C"
    assert items[2].value == "name: with colon"
    assert items[3].value == "unknownkind: stays literal"


def test_repr_and_str_never_show_values() -> None:
    ev = ExpectedValues.from_iterable([CANARY])
    item = next(iter(ev))
    for text in (repr(ev), str(ev), repr(item), str(item)):
        assert CANARY not in text
    assert len(ev) == 1


def test_duplicates_after_normalisation_removed() -> None:
    ev = ExpectedValues.from_iterable([CANARY, "ZARA TESTPERSON"])
    assert len(ev) == 1


@pytest.mark.parametrize("value", ["abc", "12345", "1-2-3-4-5", " ​ x "])
def test_short_or_low_entropy_refused(value: str) -> None:
    with pytest.raises(ConfigError, match="too short") as info:
        ExpectedValues.from_iterable([value])
    assert value not in str(info.value)


def test_short_allowed_when_explicit() -> None:
    assert len(ExpectedValues.from_iterable(["12345"], allow_short=True)) == 1


def test_six_digit_value_accepted() -> None:
    assert len(ExpectedValues.from_iterable(["123456"])) == 1


def test_invalid_utf8_rejected(tmp_path: Path) -> None:
    f = tmp_path / "bad.txt"
    f.write_bytes(b"\xff\xfeZ\x00")
    with pytest.raises(ConfigError, match="UTF-8"):
        ExpectedValues.from_file(f)


def test_missing_file_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        ExpectedValues.from_file(tmp_path / "nope.txt")


def test_too_many_values(tmp_path: Path) -> None:
    f = tmp_path / "many.txt"
    f.write_text("\n".join(f"value-{i:06d}" for i in range(5)), encoding="utf-8")
    with pytest.raises(ConfigError, match="too many"):
        ExpectedValues.from_file(f, max_values=3)


def test_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "e.txt"
    f.write_text(CANARY, encoding="utf-8")
    monkeypatch.setenv("VERILEAK_EXPECTED_FILE", str(f))
    ev = ExpectedValues.from_env()
    assert next(iter(ev)).ref == "expected:env1:1"
    monkeypatch.delenv("VERILEAK_EXPECTED_FILE")
    with pytest.raises(ConfigError, match="not set"):
        ExpectedValues.from_env()


def test_fingerprints_keyed_per_run_and_normalised() -> None:
    k1, k2 = FingerprintKey.random(), FingerprintKey.random()
    fp = k1.fingerprint("QQ 12 34 56 C")
    assert fp.startswith("fp:")
    assert len(fp) == 19
    assert fp == k1.fingerprint("qq 12 34 56 c")
    assert fp != k2.fingerprint("QQ 12 34 56 C")


def test_fingerprint_is_not_an_unsalted_hash() -> None:
    value = "1234567"
    fp = FingerprintKey.random().fingerprint(value)[3:]
    for algo in ("sha256", "sha1", "md5"):
        assert fp not in hashlib.new(algo, value.encode()).hexdigest()


def test_stable_key_from_file(tmp_path: Path) -> None:
    f = tmp_path / "key"
    f.write_bytes(b"k" * 32)
    a, b = FingerprintKey.from_file(f), FingerprintKey.from_file(f)
    assert a.stable
    assert a.fingerprint(CANARY) == b.fingerprint(CANARY)
    assert "k" * 32 not in repr(a)


def test_key_too_short_or_missing(tmp_path: Path) -> None:
    f = tmp_path / "key"
    f.write_bytes(b"short")
    with pytest.raises(ConfigError, match="at least"):
        FingerprintKey.from_file(f)
    with pytest.raises(ConfigError, match="cannot read"):
        FingerprintKey.from_file(tmp_path / "missing")


def test_limits_reject_non_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        Limits(max_file_bytes=0)


def test_budget_decompression_limits() -> None:
    b = Budget(Limits(max_decompressed_bytes_per_stream=10, max_decompressed_bytes_per_target=15))
    b.charge_decompressed(10)
    with pytest.raises(LimitExceeded) as info:
        b.charge_decompressed(11)
    assert info.value.kind == "decompressed_bytes_per_stream"
    with pytest.raises(LimitExceeded) as info:
        b.charge_decompressed(6)
    assert info.value.kind == "decompressed_bytes_per_target"


def test_budget_surface_limits() -> None:
    b = Budget(Limits(max_text_chars_per_surface=5, max_surfaces_per_target=1))
    b.charge_surface(5)
    with pytest.raises(LimitExceeded, match="surfaces_per_target"):
        b.charge_surface(1)
    with pytest.raises(LimitExceeded, match="text_chars_per_surface"):
        b.charge_surface(6)


def test_budget_timeout_uses_clock() -> None:
    now = [0.0]
    b = Budget(Limits(timeout_seconds_per_target=1.0), clock=lambda: now[0])
    b.check_time()
    now[0] = 1.5
    with pytest.raises(TargetTimeout):
        b.check_time()
