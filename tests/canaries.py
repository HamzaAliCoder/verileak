"""Synthetic canary values. Any of these in captured test output is a privacy bug.

All values are synthetic: a fictional name, an RFC 2606 e-mail domain, an
unallocated National Insurance prefix (QQ), an Ofcom drama number and a
documented card test number assembled at runtime.
"""

from __future__ import annotations

NAME = "Zara Testperson"
EMAIL = "zara.testperson@example.com"
NINO = "QQ 12 34 56 C"
PHONE = "07700 900123"
CARD = "".join(["4111", "1111", "1111", "1111"])

ALL = (NAME, EMAIL, NINO, PHONE, CARD)
