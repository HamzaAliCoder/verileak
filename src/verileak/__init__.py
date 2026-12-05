"""VeriLeak: find what redaction missed.

Fail-closed verification that sensitive values are really gone from files.
"""

from verileak._version import __version__
from verileak.api import make_run, raise_for_status, scan, scan_text
from verileak.budget import Limits
from verileak.errors import (
    ConfigError,
    LeakDetected,
    OutputGuardError,
    VerificationIncomplete,
    VerileakError,
)
from verileak.expected import ExpectedValue, ExpectedValues
from verileak.fingerprint import FingerprintKey
from verileak.model import (
    CoverageRecord,
    CoverageState,
    Diagnostic,
    EvidenceClass,
    Finding,
    Location,
    Observation,
    Report,
    Status,
    TargetReport,
    View,
)
from verileak.policy import AllowEntry, Policy

__all__ = [
    "AllowEntry",
    "ConfigError",
    "CoverageRecord",
    "CoverageState",
    "Diagnostic",
    "EvidenceClass",
    "ExpectedValue",
    "ExpectedValues",
    "Finding",
    "FingerprintKey",
    "LeakDetected",
    "Limits",
    "Location",
    "Observation",
    "OutputGuardError",
    "Policy",
    "Report",
    "Status",
    "TargetReport",
    "VerificationIncomplete",
    "VerileakError",
    "View",
    "__version__",
    "make_run",
    "raise_for_status",
    "scan",
    "scan_text",
]
