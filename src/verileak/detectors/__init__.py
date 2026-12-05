"""Built-in detectors."""

from __future__ import annotations

from verileak.detectors.base import SEVERITY, Detection, Detector

__all__ = ["SEVERITY", "Detection", "Detector", "default_detectors"]


def default_detectors() -> list[Detector]:
    """Return fresh instances of the default detector set."""
    from verileak.detectors.builtin import builtin_detectors

    return list(builtin_detectors())
