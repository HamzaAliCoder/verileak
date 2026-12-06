"""Keyed fingerprints for detected values.

Reports must let a reader correlate findings ("the same value appears in the
title and in an old revision") without revealing the value. A plain hash does
not achieve that for low-entropy identifiers: a 7-digit number has only ten
million candidates and its SHA-256 can be reversed by trying them all in
seconds. VeriLeak therefore uses HMAC-SHA-256 with a secret key:

* by default a fresh random 32-byte key per run, never written anywhere, so
  fingerprints are unlinkable across runs;
* optionally a stable key read from a file (needed for fingerprint-based
  allowlists); that file is as sensitive as the values themselves.

The digest is truncated to 64 bits, enough to tell values apart within a run.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

from verileak.errors import ConfigError
from verileak.model import View
from verileak.normalize import normalize

KEY_BYTES = 32


class FingerprintKey:
    __slots__ = ("_key", "stable")

    def __init__(self, key: bytes, *, stable: bool) -> None:
        if len(key) < KEY_BYTES:
            raise ConfigError(f"fingerprint key must be at least {KEY_BYTES} bytes")
        self._key = key
        self.stable = stable

    @classmethod
    def random(cls) -> FingerprintKey:
        return cls(secrets.token_bytes(KEY_BYTES), stable=False)

    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> FingerprintKey:
        try:
            data = Path(path).read_bytes().strip()
        except OSError as exc:
            raise ConfigError("cannot read fingerprint key file") from exc
        return cls(data, stable=True)

    def material(self) -> bytes:
        """The key bytes, for handing to an isolated worker over a pipe only."""
        return self._key

    def fingerprint(self, value: str) -> str:
        """Return ``fp:<16 hex>`` for the V2-normalised form of ``value``."""
        canonical = normalize(value, View.V2).encode("utf-8")
        digest = hmac.new(self._key, canonical, hashlib.sha256).hexdigest()
        return "fp:" + digest[:16]

    def __repr__(self) -> str:
        return f"FingerprintKey(stable={self.stable})"
