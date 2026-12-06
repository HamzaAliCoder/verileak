"""Detector protocol (oracle 2: values the user did not list)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

from verileak.model import EvidenceClass, Severity, View


@dataclass(frozen=True, slots=True)
class Detection:
    """A detector hit as a half-open span in the detector's view text."""

    start: int
    end: int
    evidence_class: EvidenceClass


class Detector(Protocol):
    id: str
    entity_type: str
    view: View

    def find(self, text: str) -> Iterator[Detection]:
        """Yield detections in ``text`` (already normalised to ``self.view``)."""
        ...


SEVERITY: dict[EvidenceClass, Severity] = {
    EvidenceClass.KNOWN_EXACT: "high",
    EvidenceClass.KNOWN_NORMALIZED: "high",
    EvidenceClass.KNOWN_CONFUSABLE: "medium",
    EvidenceClass.DETECTED_VALIDATED: "high",
    EvidenceClass.DETECTED_FORMAT: "medium",
    EvidenceClass.DETECTED_CONTEXT: "low",
    EvidenceClass.DETECTED_MODEL: "low",
}
