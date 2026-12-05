"""Report rendering (JSON and human-readable text), always through the output guard."""

from __future__ import annotations

import json
from collections import Counter

from verileak.errors import OutputGuardError
from verileak.model import CoverageState, Report, Status, TargetReport

NO_FINDINGS_NOTE = (
    "No findings within the inspected scope. This is not a guarantee that the "
    "file contains no sensitive data: only the channels listed as inspected were "
    "checked, with the values and detectors supplied."
)
STATUS_NOTES = {
    Status.LEAK_DETECTED: "Sensitive values were found. Values are never printed; see references.",
    Status.INCOMPLETE: "Verification did not complete; some channels were not inspected.",
    Status.UNSUPPORTED: "Some content is not supported and was not inspected.",
    Status.ERROR: "Verification failed with an error; treat the result as unknown.",
    Status.NO_FINDINGS_WITHIN_SCOPE: NO_FINDINGS_NOTE,
}


def _guarded(report: Report, text: str) -> str:
    guard = report.guard
    if guard is not None and guard.contains_guarded(text):
        raise OutputGuardError
    return text


def render_json(report: Report) -> str:
    return _guarded(report, json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")


def _target_lines(t: TargetReport, indent: str = "") -> list[str]:
    lines = [f"{indent}{t.target}  [{t.format or 'unknown'}]  {t.status.value}"]
    pad = indent + "  "
    for f in t.findings:
        loc = f.location
        extra = []
        if loc.revisions:
            extra.append("rev=" + ",".join(map(str, loc.revisions)))
        if loc.in_latest is False:
            extra.append("only in superseded revisions")
        if f.seen_by:
            extra.append("seen_by=" + ",".join(f.seen_by))
        if f.allowlisted_by:
            extra.append(f"allowlisted ({f.allowlisted_by})")
        lines.append(
            f"{pad}{f.severity:<6}  {f.evidence_class.value:<18}  {f.rule:<14}  "
            f"{loc.channel}  {loc.instance or '-'}  {f.ref}"
            + (f"  ({'; '.join(extra)})" if extra else "")
        )
    for o in t.observations:
        where = " ".join(x for x in (o.location.channel, o.location.instance) if x)
        lines.append(f"{pad}note    {o.id}  {where}".rstrip())
    for d in t.diagnostics:
        lines.append(
            f"{pad}diag    {d.code}" + (f" ({d.exception_type})" if d.exception_type else "")
        )
    states = Counter(c.state for c in t.coverage)
    inspected = states[CoverageState.INSPECTED]
    gaps = [c for c in t.coverage if c.state is not CoverageState.INSPECTED]
    lines.append(f"{pad}coverage: {inspected} channel instance(s) inspected, {len(gaps)} other")
    for c in gaps:
        inst = f" {c.location.instance}" if c.location.instance else ""
        lines.append(f"{pad}  - {c.location.channel}{inst}: {c.state.value}")
    for child in t.children:
        lines.extend(_target_lines(child, pad))
    return lines


def render_text(report: Report, *, color: bool = False) -> str:
    del color  # reserved; plain text keeps logs and tests deterministic
    lines: list[str] = []
    for t in report.targets:
        lines.extend(_target_lines(t))
        lines.append("")
    counts = Counter(t.status for t in report.targets)
    summary = ", ".join(f"{n} {s.value}" for s, n in sorted(counts.items()))
    lines.append(f"Targets: {len(report.targets)} ({summary or 'none'})")
    lines.append(f"Status: {report.status.value} (exit {report.exit_code()})")
    lines.append(STATUS_NOTES[report.status])
    return _guarded(report, "\n".join(lines) + "\n")
