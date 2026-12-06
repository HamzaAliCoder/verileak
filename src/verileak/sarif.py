"""SARIF 2.1.0 output, for code-scanning tools.

Mapping:

* every finding is a ``result``; ``ruleId`` is the finding's rule
  (``known-value`` or a detector ID), the level follows the severity;
* the location is the file (``artifactLocation``) plus a logical location
  naming the channel, instance and, for embedded documents, the path inside
  the container;
* every channel instance that was not fully inspected, and every error, is a
  ``toolExecutionNotification``, so a code-scanning UI cannot show a file as
  clean when part of it was not read; ``executionSuccessful`` is false when
  the status is ``ERROR``;
* allowlisted findings carry a ``suppression``.

Like every other format, the output contains no values (only references
such as ``expected:file1:3`` and keyed fingerprints) and passes through the
output guard before it is returned.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import quote, unquote

from verileak.model import CoverageState, Finding, Location, Report, Status, TargetReport

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
_LEVEL = {"high": "error", "medium": "warning", "low": "note"}
_RULES = {
    "known-value": (
        "Expected value present",
        "A value from the expected-values list is still present in the file.",
    ),
}
_DRIVE = re.compile(r"^[A-Za-z]:/")


def _split(target: str) -> tuple[str, str]:
    """Split ``a.docx::word/x.docx`` into the file and the path inside it."""
    head, sep, rest = target.partition("::")
    return head, rest if sep else ""


def _uri(path: str) -> str:
    path = path.replace("\\", "/")
    if path.startswith("target:"):  # --path-style hashed: an opaque identifier
        return quote(path, safe=":")
    if _DRIVE.match(path):
        return "file:///" + quote(path, safe="/:")
    if path.startswith("/"):
        return "file://" + quote(path, safe="/")
    return quote(path, safe="/")


def _logical(loc: Location) -> dict[str, Any]:
    _, inner = _split(loc.target)
    name = loc.channel + (f"/{loc.instance}" if loc.instance else "")
    full = f"{inner}::{name}" if inner else name
    return {"name": loc.channel, "fullyQualifiedName": full, "kind": "member"}


def _location(loc: Location) -> dict[str, Any]:
    file, _ = _split(loc.target)
    return {
        "physicalLocation": {"artifactLocation": {"uri": _uri(file)}},
        "logicalLocations": [_logical(loc)],
    }


def _result(f: Finding) -> dict[str, Any]:
    loc = f.location
    key = "\x1f".join((f.rule, f.ref, loc.target, loc.channel, loc.instance))
    result: dict[str, Any] = {
        "ruleId": f.rule,
        "level": _LEVEL[f.severity],
        "message": {
            "text": f"{f.ref} found in channel {loc.channel}"
            + (f" (revisions {', '.join(map(str, loc.revisions))})" if loc.revisions else "")
            + "."
        },
        "locations": [_location(loc)],
        "partialFingerprints": {"verileakFinding/v1": hashlib.sha256(key.encode()).hexdigest()},
        "properties": {
            "evidenceClass": f.evidence_class.value,
            "view": f.view.value,
            "reference": f.ref,
            "entityType": f.entity_type,
            "revisions": list(loc.revisions),
            "inLatestRevision": loc.in_latest,
        },
    }
    if f.allowlisted_by:
        result["suppressions"] = [{"kind": "external", "justification": f.allowlisted_by}]
    return result


def _walk(targets: tuple[TargetReport, ...]) -> list[TargetReport]:
    out: list[TargetReport] = []
    stack = list(reversed(targets))
    while stack:
        t = stack.pop()
        out.append(t)
        stack.extend(reversed(t.children))
    return out


def _notifications(targets: list[TargetReport]) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    for t in targets:
        for d in t.diagnostics:
            loc = d.location or Location(t.target, "target")
            notes.append(
                {
                    "level": "error" if d.code.startswith("error.") else "warning",
                    "descriptor": {"id": d.code},
                    "message": {"text": f"{d.code} in {loc.channel}."},
                    "locations": [_location(loc)],
                }
            )
        for c in t.coverage:
            if c.state is CoverageState.INSPECTED:
                continue
            level = {
                CoverageState.NOT_INSPECTED_ERROR: "error",
                CoverageState.EXCLUDED_BY_POLICY: "note",  # accepted on purpose; still shown
            }.get(c.state, "warning")
            notes.append(
                {
                    "level": level,
                    "descriptor": {"id": f"coverage.{c.state.value}"},
                    "message": {
                        "text": f"Channel {c.location.channel} was not fully inspected: "
                        f"{c.state.value}."
                    },
                    "locations": [_location(c.location)],
                }
            )
    return notes


def _rules(findings: list[Finding]) -> list[dict[str, Any]]:
    rules = []
    for rule in sorted({f.rule for f in findings}):
        name, text = _RULES.get(rule, (rule, f"Detector {rule} matched."))
        rules.append(
            {
                "id": rule,
                "name": name,
                "shortDescription": {"text": name},
                "fullDescription": {"text": text},
            }
        )
    return rules


def to_sarif_dict(report: Report) -> dict[str, Any]:
    targets = _walk(report.targets)
    findings = [f for t in targets for f in t.findings]
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "VeriLeak",
                        "semanticVersion": report.tool_version,
                        "rules": _rules(findings),
                    }
                },
                "invocations": [
                    {
                        "executionSuccessful": report.status is not Status.ERROR,
                        "exitCode": report.exit_code(),
                        "toolExecutionNotifications": _notifications(targets),
                    }
                ],
                "results": [_result(f) for f in findings],
                "properties": {
                    "verileakStatus": report.status.value,
                    "verileakSchema": report.schema,
                    "noFindingsIsNotAGuarantee": True,
                },
            }
        ],
    }


def render_sarif(report: Report) -> str:
    from verileak.report import _guarded

    text = json.dumps(to_sarif_dict(report), ensure_ascii=False, indent=2) + "\n"
    # URIs are percent-encoded ("a%20b"), which would hide a value from the
    # guard; check the decoded form as well.
    _guarded(report, unquote(text))
    return _guarded(report, text)
