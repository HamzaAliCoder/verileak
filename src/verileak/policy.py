"""Verification policy: what may be accepted, allowlisted or hidden."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any, Literal

from verileak.errors import ConfigError
from verileak.model import Finding


@dataclass(frozen=True, slots=True)
class AllowEntry:
    """Suppress matching findings. A reason and an expiry date are mandatory."""

    reason: str
    expires: dt.date
    rule: str = "*"
    path: str = "*"
    channel: str = "*"
    ref: str | None = None

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ConfigError("allowlist entry needs a reason")

    def matches(self, finding: Finding, raw_target: str) -> bool:
        return (
            fnmatchcase(finding.rule, self.rule)
            and fnmatchcase(raw_target.replace("\\", "/"), self.path)
            and fnmatchcase(finding.location.channel, self.channel)
            and (self.ref is None or self.ref == finding.ref)
        )


@dataclass(frozen=True, slots=True)
class Policy:
    """Strict by default (FC-8): nothing is accepted unless listed here."""

    accept_incomplete: tuple[str, ...] = ()
    allowlist: tuple[AllowEntry, ...] = ()
    path_style: Literal["relative", "hashed"] = "relative"
    today: dt.date | None = field(default=None, compare=False)

    @classmethod
    def strict(cls) -> Policy:
        return cls()

    def active_allowlist(self) -> tuple[tuple[int, AllowEntry], ...]:
        today = self.today or dt.datetime.now(dt.UTC).date()
        return tuple((i, e) for i, e in enumerate(self.allowlist) if e.expires >= today)

    def expired_count(self) -> int:
        return len(self.allowlist) - len(self.active_allowlist())

    def summary(self) -> dict[str, Any]:
        return {
            "accept_incomplete": list(self.accept_incomplete),
            "allowlist_entries": len(self.allowlist),
            "allowlist_expired": self.expired_count(),
            "path_style": self.path_style,
        }
