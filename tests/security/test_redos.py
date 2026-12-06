"""Regular-expression denial of service: detector patterns on hostile input.

Every built-in detector must scan 200,000 characters of adversarial text
(long runs that almost match, nested label structures, repeated prefixes)
well within a generous bound. Python's ``re`` backtracks, so a pattern with
nested or overlapping quantifiers could take exponential or polynomial time;
this test catches such a change. Measured locally: below 20 ms per case at
50,000 characters; the bound leaves room for slow CI runners.
"""

from __future__ import annotations

import time

import pytest

from verileak.detectors import default_detectors

N = 200_000
BOUND_SECONDS = 3.0

HOSTILE = {
    "digits": "1" * N,
    "digit_space": "1 " * (N // 2),
    "digit_dash": "1-" * (N // 2),
    "letters": "a" * N,
    "email_labels": "a@" + "a." * (N // 2),
    "email_hyphen": "a@" + "a-" * (N // 2),
    "email_local": "a" * N + "@",
    "at_runs": "a@a" * (N // 3),
    "key_repeated": "token=" * (N // 6),
    "key_long_value": "api_key: " + "a" * N + "!",
    "secret_prefix": "sk-" * (N // 3),
    "phone_paren": "(0" * (N // 2),
    "phone_plus": "+1 " * (N // 3),
    "iban_like": "de12 " + "a " * (N // 2),
    "nino": "ab 12 " * (N // 6),
    "cnic": "12345-" * (N // 6),
    "mixed": "ab12 34-5 6@x." * (N // 14),
}


@pytest.mark.parametrize("detector", default_detectors(), ids=lambda d: d.id)
def test_detector_is_fast_on_hostile_input(detector: object) -> None:
    slow = []
    for name, text in HOSTILE.items():
        start = time.perf_counter()
        for _ in detector.find(text):  # type: ignore[attr-defined]
            pass
        elapsed = time.perf_counter() - start
        if elapsed > BOUND_SECONDS:
            slow.append(f"{name}: {elapsed:.2f} s")
    assert not slow, slow
