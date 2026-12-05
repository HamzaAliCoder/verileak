"""Fail if any installed distribution in this environment has a copyleft licence.

Run inside a clean environment that contains only VeriLeak and its runtime
dependencies (see the CI "package" job). Prints one line per distribution.
"""

from __future__ import annotations

import re
import sys
from importlib.metadata import Distribution, distributions

ALLOWED = re.compile(
    r"\b(MIT|BSD|Apache|PSF|Python Software Foundation|ISC|Public[- ]Domain|Unlicense|MPL-2\.0)",
    re.IGNORECASE,
)
FORBIDDEN = re.compile(r"\b(A?GPL|LGPL|GNU (Affero |Lesser )?General Public)", re.IGNORECASE)
IGNORED = {"pip", "setuptools", "wheel"}


def licence_of(dist: Distribution) -> str:
    meta = dist.metadata
    parts = [meta.get("License-Expression") or "", meta.get("License") or ""]
    parts += [c for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return " | ".join(p.strip() for p in parts if p and p.strip() and len(p) < 300)


def main() -> int:
    bad = 0
    for dist in sorted(distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        if name.lower() in IGNORED:
            continue
        lic = licence_of(dist) or "UNKNOWN"
        ok = bool(ALLOWED.search(lic)) and not FORBIDDEN.search(lic)
        bad += not ok
        print(f"{'ok ' if ok else 'BAD'}  {name} {dist.version}: {lic}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
