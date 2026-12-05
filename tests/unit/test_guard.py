"""Output guard and path sanitising."""

from __future__ import annotations

import pytest

from verileak.guard import OutputGuard

import canaries


@pytest.mark.parametrize(
    "text",
    [
        f"x {canaries.NAME} y",
        canaries.NAME.upper(),
        "Ｚａｒａ Ｔｅｓｔｐｅｒｓｏｎ",
        "Zara​ Testperson",
        f"prefix{canaries.EMAIL}suffix",  # no word boundary: guard is strict
    ],
)
def test_detects_guarded_values_in_any_guard_view(text: str) -> None:
    assert OutputGuard(canaries.ALL).contains_guarded(text)


@pytest.mark.parametrize("text", ["", "harmless report text", "QQ-12-34-56-C"])
def test_ignores_other_text(text: str) -> None:
    # V3 (digit skeleton) is deliberately not used by the guard.
    assert not OutputGuard([canaries.NAME, canaries.NINO]).contains_guarded(text)


def test_empty_guard_and_blank_values() -> None:
    g = OutputGuard(["   ", ""])
    assert len(g) == 0
    assert not g.contains_guarded("anything")
    assert g.sanitize_path("a/b") == "a/b"


def test_values_added_later_are_guarded() -> None:
    g = OutputGuard()
    assert not g.contains_guarded(canaries.PHONE)
    g.add([canaries.PHONE])
    assert g.contains_guarded(f"call {canaries.PHONE}")


def test_sanitize_path_is_stable_and_positional() -> None:
    g = OutputGuard([canaries.NAME])
    a = g.sanitize_path(rf"in/{canaries.NAME}/x\{canaries.NAME}.txt")
    assert canaries.NAME not in a
    assert a.startswith(r"in/<segment#1>/x\<segment#2>")
    assert g.sanitize_path(f"{canaries.NAME}/y") == "<segment#1>/y"


def test_repr_hides_values() -> None:
    assert canaries.NAME not in repr(OutputGuard([canaries.NAME]))
