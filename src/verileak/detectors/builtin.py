"""Built-in detectors with honest validation levels.

Evidence classes say how strong a detection is:

* ``DETECTED_VALIDATED``: format plus a checksum or allocation rule
  (payment card Luhn + issuer prefix, IBAN mod-97, Aadhaar Verhoeff);
* ``DETECTED_FORMAT``: the shape is right, but no checksum exists or none is
  public (e-mail, phone, UK NINO, Pakistan CNIC with separators, secrets);
* ``DETECTED_CONTEXT``: an ambiguous shape accepted only because a keyword is
  nearby (13 bare digits next to "CNIC").

Rule sources: ISO/IEC 7812 (Luhn), ISO 13616 (IBAN), HMRC National Insurance
Manual NIM39110 (NINO prefixes), UIDAI (Aadhaar Verhoeff check digit). No
detector claims real-world precision; see the benchmark for measurements.

Detectors run on a normalisation view (usually V2: NFKC, case-folded, without
zero-width characters). ``re`` ``\\d`` matches digits of every script; matched
digits are converted with ``unicodedata.decimal`` before validation.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator

from verileak.detectors.base import Detection
from verileak.model import EvidenceClass, View

V = EvidenceClass


def _digits(s: str) -> str:
    return "".join(
        str(unicodedata.decimal(c)) for c in s if unicodedata.decimal(c, None) is not None
    )


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_ok(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


# ISO 13616 IBAN lengths for a representative set of countries (SWIFT IBAN registry).
IBAN_LENGTHS = {
    "ad": 24, "ae": 23, "at": 20, "be": 16, "bg": 22, "ch": 21, "cy": 28, "cz": 24,
    "de": 22, "dk": 18, "ee": 20, "es": 24, "fi": 18, "fr": 27, "gb": 22, "gr": 27,
    "hr": 21, "hu": 28, "ie": 22, "is": 26, "it": 27, "li": 21, "lt": 20, "lu": 20,
    "lv": 21, "mt": 31, "nl": 18, "no": 15, "pk": 24, "pl": 28, "pt": 25, "ro": 24,
    "sa": 24, "se": 24, "si": 19, "sk": 24, "tr": 26,
}  # fmt: skip


def iban_ok(compact: str) -> bool:
    compact = compact.lower()
    if IBAN_LENGTHS.get(compact[:2]) != len(compact):
        return False
    rearranged = compact[4:] + compact[:4]
    number = "".join(str(int(c, 36)) for c in rearranged)
    return int(number) % 97 == 1


def _card_issuer_ok(d: str) -> bool:
    two, three, four = int(d[:2]), int(d[:3]), int(d[:4])
    return (
        d[0] == "4"
        or 51 <= two <= 55
        or 2221 <= four <= 2720
        or two in (34, 37)
        or d.startswith(("6011", "65"))
        or 644 <= three <= 649
        or 3528 <= four <= 3589
        or two in (36, 38, 39)
        or 300 <= three <= 305
        or two == 62
    )


class _Regex:
    id: str
    entity_type: str
    view: View = View.V2
    pattern: re.Pattern[str]

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        raise NotImplementedError

    def find(self, text: str) -> Iterator[Detection]:
        for m in self.pattern.finditer(text):
            ev = self.check(m, text)
            if ev is not None:
                yield Detection(m.start(), m.end(), ev)


class EmailDetector(_Regex):
    id = "email"
    entity_type = "email"
    pattern = re.compile(
        r"(?<![\w.+-])[a-z0-9][a-z0-9._%+-]{0,63}@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?![\w-])"
    )

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        local = m.group(0).split("@", 1)[0]
        return None if ".." in local or local.endswith(".") else V.DETECTED_FORMAT


class PhoneDetector(_Regex):
    """International (+CC) or national (leading 0) numbers with 10-15 digits."""

    id = "phone"
    entity_type = "phone"
    pattern = re.compile(r"(?<![\w+])(?:\+|00|0|\(0)[\d ()./-]{8,20}\d(?!\w)")

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        raw = m.group(0)
        digits = _digits(raw)
        if not 10 <= len(digits) <= 15 or raw.count("/") > 1 or raw.count(".") > 3:
            return None
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", raw):  # ISO dates
            return None
        return V.DETECTED_FORMAT


class PaymentCardDetector(_Regex):
    id = "payment_card"
    entity_type = "payment_card"
    pattern = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        d = _digits(m.group(0))
        if 13 <= len(d) <= 19 and _card_issuer_ok(d) and luhn_ok(d):
            return V.DETECTED_VALIDATED
        return None


class IbanDetector(_Regex):
    id = "iban"
    entity_type = "iban"
    pattern = re.compile(r"(?<!\w)[a-z]{2}\d{2}(?: ?[a-z0-9]){11,30}(?!\w)")

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        compact = m.group(0).replace(" ", "")
        if not compact.isascii():
            return None
        return V.DETECTED_VALIDATED if iban_ok(compact) else None


class UkNinoDetector(_Regex):
    """HMRC NIM39110: two prefix letters, six digits, suffix A-D. No checksum exists."""

    id = "nino_uk"
    entity_type = "nino_uk"
    pattern = re.compile(r"(?<!\w)([a-z])([a-z]) ?\d{2} ?\d{2} ?\d{2} ?[a-d](?!\w)")
    _invalid_pairs = frozenset({"bg", "gb", "kn", "nk", "nt", "tn", "zz"})

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        first, second = m.group(1), m.group(2)
        if first in "dfiquv" or second in "dfioquv" or first + second in self._invalid_pairs:
            return None
        if not m.group(0).isascii():
            return None
        return V.DETECTED_FORMAT


class PkCnicDetector(_Regex):
    """Pakistan CNIC: 13 digits as 5-7-1. No public checksum has been verified."""

    id = "cnic_pk"
    entity_type = "cnic_pk"
    pattern = re.compile(r"(?<![\w-])\d{5}(-?)\d{7}\1\d(?![\w-])")
    _context = re.compile(r"cnic|\bnic\b|nadra|identity card|شناختی|شناختى", re.IGNORECASE)

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        if m.group(1) == "-":
            return V.DETECTED_FORMAT
        window = text[max(0, m.start() - 40) : m.start()]
        return V.DETECTED_CONTEXT if self._context.search(window) else None


class AadhaarDetector(_Regex):
    """India Aadhaar: 12 digits, first digit 2-9, Verhoeff check digit."""

    id = "aadhaar_in"
    entity_type = "aadhaar_in"
    pattern = re.compile(r"(?<![\w-])\d{4}([ -]?)\d{4}\1\d{4}(?![\w-])")

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        d = _digits(m.group(0))
        if len(d) == 12 and d[0] not in "01" and verhoeff_ok(d):
            return V.DETECTED_VALIDATED
        return None


def _entropy(s: str) -> float:
    counts = Counter(s)
    return -sum(n / len(s) * math.log2(n / len(s)) for n in counts.values())


class SecretDetector(_Regex):
    """Credential prefixes (re-implemented, not copied) and keyed high-entropy assignments."""

    id = "secret_generic"
    entity_type = "secret"
    view = View.V0
    pattern = re.compile(
        r"(?<![A-Za-z0-9_])(?:"
        r"gh[pousr]_[A-Za-z0-9]{36,255}"
        r"|github_pat_[A-Za-z0-9_]{50,255}"
        r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
        r"|sk-ant-[A-Za-z0-9_-]{20,}"
        r"|sk-(?:proj-)?[A-Za-z0-9_-]{32,}"
        r"|AIza[0-9A-Za-z_-]{35}"
        r"|xox[abprs]-[0-9A-Za-z-]{10,}"
        r"|glpat-[0-9A-Za-z_-]{20}"
        r"|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"
        r")"
        r"|(?i:(?:api[_-]?key|secret|token|passw(?:or)?d|access[_-]?key)[\"']?\s*[:=]\s*[\"']?)"
        r"(?P<value>[A-Za-z0-9/+_=.-]{16,})"
    )

    def check(self, m: re.Match[str], text: str) -> EvidenceClass | None:
        value = m.group("value")
        if value is None:
            return V.DETECTED_FORMAT
        return V.DETECTED_FORMAT if _entropy(value) >= 3.5 else None

    def find(self, text: str) -> Iterator[Detection]:
        for m in self.pattern.finditer(text):
            if self.check(m, text) is None:
                continue
            start, end = (m.start("value"), m.end("value")) if m.group("value") else m.span()
            yield Detection(start, end, V.DETECTED_FORMAT)


def builtin_detectors() -> list[_Regex]:
    return [
        EmailDetector(),
        PhoneDetector(),
        PaymentCardDetector(),
        IbanDetector(),
        UkNinoDetector(),
        PkCnicDetector(),
        AadhaarDetector(),
        SecretDetector(),
    ]
