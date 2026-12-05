"""Detector positives and negatives (all synthetic or documented test values)."""

from __future__ import annotations

import pytest

from verileak.detectors.builtin import (
    AadhaarDetector,
    EmailDetector,
    IbanDetector,
    PaymentCardDetector,
    PhoneDetector,
    PkCnicDetector,
    SecretDetector,
    UkNinoDetector,
    builtin_detectors,
    iban_ok,
    luhn_ok,
    verhoeff_ok,
)
from verileak.model import EvidenceClass, View
from verileak.normalize import build_views

E = EvidenceClass


def _j(*parts: str) -> str:
    """Assemble credential-shaped samples at runtime (never committed literally)."""
    return "".join(parts)


def detect(det: object, text: str) -> list[tuple[str, EvidenceClass]]:
    view: View = det.view  # type: ignore[attr-defined]
    vt = build_views(text, frozenset({view}))[view]
    out = []
    for d in det.find(vt.text):  # type: ignore[attr-defined]
        s, e = vt.source_span(d.start, d.end)
        out.append((text[s:e], d.evidence_class))
    return out


def test_known_checksum_vectors() -> None:
    assert luhn_ok("79927398713")
    assert not luhn_ok("79927398710")
    assert verhoeff_ok("2363")  # textbook Verhoeff example
    assert not verhoeff_ok("2364")
    assert iban_ok("gb82west12345698765432")
    assert not iban_ok("gb82west12345698765433")
    assert not iban_ok("xx82west12345698765432")


CASES = [
    # detector, text, expected matched source text (None = no detection), evidence
    (
        EmailDetector,
        "mail zara.testperson@example.com now",
        "zara.testperson@example.com",
        E.DETECTED_FORMAT,
    ),
    (EmailDetector, "ZARA@EXAMPLE.ORG", "ZARA@EXAMPLE.ORG", E.DETECTED_FORMAT),
    (EmailDetector, "a..b@example.com", None, None),
    (EmailDetector, "user@localhost", None, None),
    (EmailDetector, "no at sign here", None, None),
    (PhoneDetector, "call 07700 900123.", "07700 900123", E.DETECTED_FORMAT),
    (PhoneDetector, "tel +44 7700 900123", "+44 7700 900123", E.DETECTED_FORMAT),
    (PhoneDetector, "US (0)20 7946 0018", "(0)20 7946 0018", E.DETECTED_FORMAT),
    (PhoneDetector, "date 2026-12-05", None, None),
    (PhoneDetector, "short 01234", None, None),
    (PhoneDetector, "version 1.2.3", None, None),
    (
        PaymentCardDetector,
        "card 4111 1111 1111 1111 exp",
        "4111 1111 1111 1111",
        E.DETECTED_VALIDATED,
    ),
    (PaymentCardDetector, "5555-5555-5555-4444", "5555-5555-5555-4444", E.DETECTED_VALIDATED),
    (PaymentCardDetector, "amex 378282246310005", "378282246310005", E.DETECTED_VALIDATED),
    (PaymentCardDetector, "4111111111111112", None, None),  # Luhn fails
    (PaymentCardDetector, "1234567812345670", None, None),  # Luhn ok, no issuer
    (PaymentCardDetector, "order 12345", None, None),
    (
        IbanDetector,
        "IBAN GB82 WEST 1234 5698 7654 32.",
        "GB82 WEST 1234 5698 7654 32",
        E.DETECTED_VALIDATED,
    ),
    (IbanDetector, "DE89370400440532013000", "DE89370400440532013000", E.DETECTED_VALIDATED),
    (IbanDetector, "GB82WEST12345698765433", None, None),
    (IbanDetector, "AB12CDEF12345678901234", None, None),
    (UkNinoDetector, "NI: AB 12 34 56 C", "AB 12 34 56 C", E.DETECTED_FORMAT),
    (UkNinoDetector, "ab123456d", "ab123456d", E.DETECTED_FORMAT),
    (UkNinoDetector, "QQ 12 34 56 C", None, None),  # Q is never allocated
    (UkNinoDetector, "GB123456A", None, None),  # unallocated pair
    (UkNinoDetector, "AB123456E", None, None),  # suffix must be A-D
    (UkNinoDetector, "AO123456A", None, None),  # O invalid as second letter
    (PkCnicDetector, "CNIC 12345-1234567-1", "12345-1234567-1", E.DETECTED_FORMAT),
    (PkCnicDetector, "CNIC No: 1234512345671", "1234512345671", E.DETECTED_CONTEXT),
    (PkCnicDetector, "شناختی کارڈ ۱۲۳۴۵۱۲۳۴۵۶۷۱", "۱۲۳۴۵۱۲۳۴۵۶۷۱", E.DETECTED_CONTEXT),
    (PkCnicDetector, "order 1234512345671", None, None),  # no context
    (PkCnicDetector, "12345-1234567", None, None),
    (AadhaarDetector, "UID 2345 6789 0124", "2345 6789 0124", E.DETECTED_VALIDATED),
    (AadhaarDetector, "987654321012", "987654321012", E.DETECTED_VALIDATED),
    (AadhaarDetector, "2345 6789 0125", None, None),  # Verhoeff fails
    (AadhaarDetector, "1345 6789 0124", None, None),  # cannot start with 0 or 1
]


@pytest.mark.parametrize(("det", "text", "match", "evidence"), CASES)
def test_detector_cases(
    det: type, text: str, match: str | None, evidence: EvidenceClass | None
) -> None:
    found = detect(det(), text)
    if match is None:
        assert found == []
    else:
        assert found == [(match, evidence)]


@pytest.mark.parametrize(
    "text",
    [
        _j("token ", "gh", "p_", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"),
        _j("AK", "IA", "QWERTYUIOPASDFGH"),
        _j("x = '", "sk-", "ant-", "api03-abcdefghijklmnopqrstuvwxyz", "'"),
        _j("-----BEGIN ", "OPENSSH PRIVATE ", "KEY-----"),
        _j('api_key = "', "Zx8Kq2Lm9Np4Rt7Vw1Ys6Bc3", '"'),
        _j("PASSWORD: ", "hT5$"[:3], "q9WzX2mK7pL4vN8rB1"),
    ],
)
def test_secret_positives(text: str) -> None:
    assert len(detect(SecretDetector(), text)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "password = 'aaaaaaaaaaaaaaaaaaaaaaa'",  # low entropy
        "token: short",
        _j("gh", "p_", "tooShort"),
        "the secret garden",
    ],
)
def test_secret_negatives(text: str) -> None:
    assert detect(SecretDetector(), text) == []


def test_secret_assignment_reports_value_span_only() -> None:
    text = _j("api_key=", "Zx8Kq2Lm9Np4Rt7Vw1Ys6Bc3")
    ((match, _),) = detect(SecretDetector(), text)
    assert match == _j("Zx8Kq2Lm9Np4Rt7Vw1Ys6Bc3")


def test_detector_ids_are_unique() -> None:
    ids = [d.id for d in builtin_detectors()]
    assert len(ids) == len(set(ids)) == 8


def test_detectors_tolerate_obfuscation() -> None:
    text = "card ４１１１ １１１１​ １１１１ １１１１"
    assert detect(PaymentCardDetector(), text)
