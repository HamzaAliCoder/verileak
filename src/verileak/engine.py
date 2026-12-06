"""Verification engine: matching, channel bookkeeping and report assembly.

The engine enforces two invariants that adapters cannot bypass:

* **Declared before inspected (FC-6).** An adapter opens a channel with
  :meth:`TargetContext.channel` before extracting anything from it. The
  channel is recorded as ``PENDING`` and only becomes ``INSPECTED`` when its
  block finishes normally. An exception turns it into ``NOT_INSPECTED_ERROR``
  (or ``_LIMIT``/``_TIMEOUT``/``_ENCRYPTED``/``_UNSUPPORTED``), so a channel
  that fails can never disappear from the coverage record.
* **No values in results.** Matches are converted to findings that carry a
  reference (``expected:...`` or a keyed fingerprint) and a location. Raw
  values only live in memory, inside the scanner and the output guard.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import TracebackType
from typing import Self

from verileak._version import __version__
from verileak.budget import Budget, Limits
from verileak.detectors import SEVERITY, Detector
from verileak.errors import LimitExceeded, TargetTimeout
from verileak.expected import ExpectedValues
from verileak.fingerprint import FingerprintKey
from verileak.guard import OutputGuard
from verileak.matching import Backend, Matcher, build_matcher
from verileak.model import (
    CoverageRecord,
    CoverageState,
    Diagnostic,
    EvidenceClass,
    Finding,
    Location,
    Observation,
    Report,
    TargetReport,
    View,
    combine,
)
from verileak.normalize import build_views, normalize
from verileak.policy import Policy
from verileak.status import ERROR_PREFIX, apply_acceptance, resolve

#: Minimum skeleton length for V3/V4 (skeleton) matching of expected values.
MIN_SKELETON_LEN = 6


class EncryptedContent(Exception):
    """Raised inside a channel block when content is encrypted."""


class UnsupportedContent(Exception):
    """Raised inside a channel block when content cannot be decoded."""


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _boundary_ok(source: str, start: int, end: int) -> bool:
    if start > 0 and _is_word(source[start]) and _is_word(source[start - 1]):
        return False
    return not (end < len(source) and _is_word(source[end - 1]) and _is_word(source[end]))


@dataclass(frozen=True, slots=True)
class Hit:
    start: int
    end: int
    rule: str
    evidence_class: EvidenceClass
    view: View
    ref: str
    entity_type: str | None


class Scanner:
    """Matches expected values and runs detectors over one surface at a time."""

    def __init__(
        self,
        expected: ExpectedValues | None,
        detectors: Sequence[Detector],
        fingerprint_key: FingerprintKey,
        guard: OutputGuard,
        backend: Backend = "auto",
    ) -> None:
        self._values = list(expected or ())
        self._detectors = list(detectors)
        self._fp = fingerprint_key
        self._guard = guard
        self._matchers: dict[View, tuple[Matcher, list[list[int]]]] = {}
        for view in View:
            by_pattern: dict[str, list[int]] = {}
            for idx, ev in enumerate(self._values):
                pattern = normalize(ev.value, view)
                if not pattern or (view.rank >= 3 and len(pattern) < MIN_SKELETON_LEN):
                    continue
                by_pattern.setdefault(pattern, []).append(idx)
            if by_pattern:
                patterns = list(by_pattern)
                self._matchers[view] = (
                    build_matcher(patterns, backend),
                    [by_pattern[p] for p in patterns],
                )
        self._views = frozenset(self._matchers) | {d.view for d in self._detectors}

    @property
    def backend(self) -> str:
        return next((m.backend for m, _ in self._matchers.values()), "none")

    def scan(self, source: str) -> list[Hit]:
        if not source or not self._views:
            return []
        views = build_views(source, self._views)
        hits: list[Hit] = []
        best: dict[int, list[tuple[int, int, View]]] = {}
        for view in sorted(self._matchers, key=lambda v: v.rank):
            matcher, owners = self._matchers[view]
            vt = views[view]
            for vs, ve, pid in matcher.iter_matches(vt.text):
                s, e = vt.source_span(vs, ve)
                for idx in owners[pid]:
                    ev = self._values[idx]
                    if ev.boundary == "word" and not _boundary_ok(source, s, e):
                        continue
                    spans = best.setdefault(idx, [])
                    if any(s < pe and ps < e for ps, pe, _ in spans):
                        continue  # same occurrence already found in a stricter view
                    spans.append((s, e, view))
                    hits.append(
                        Hit(
                            s,
                            e,
                            "known-value",
                            EvidenceClass.KNOWN_EXACT
                            if view is View.V0
                            else EvidenceClass.KNOWN_CONFUSABLE
                            if view is View.V4
                            else EvidenceClass.KNOWN_NORMALIZED,
                            view,
                            ev.ref,
                            ev.kind,
                        )
                    )
        for det in self._detectors:
            vt = views[det.view]
            for d in det.find(vt.text):
                s, e = vt.source_span(d.start, d.end)
                value = source[s:e]
                self._guard.add([value])
                hits.append(
                    Hit(
                        s,
                        e,
                        det.id,
                        d.evidence_class,
                        det.view,
                        self._fp.fingerprint(value),
                        det.entity_type,
                    )
                )
        return hits


@dataclass(slots=True)
class _Coverage:
    location: Location
    state: CoverageState = CoverageState.PENDING
    paths: list[str] = field(default_factory=list)


class ChannelHandle:
    """Context manager for one discovered channel instance."""

    def __init__(self, ctx: TargetContext, record: _Coverage) -> None:
        self._ctx = ctx
        self._rec = record
        self._partial = False

    def __enter__(self) -> Self:
        return self

    def emit(
        self,
        text: str,
        where: str = "",
        path: str = "P1",
        accept: Callable[[int, int], bool] | None = None,
    ) -> None:
        """Scan one extracted surface of this channel.

        ``accept`` optionally filters hits by source span; adapters use it to
        report only matches that a finer-grained surface could not see (for
        example a name split across two CSV cells).
        """
        self._ctx.budget.charge_surface(len(text))
        if path not in self._rec.paths:
            self._rec.paths.append(path)
        loc = replace(self._rec.location, instance=where or self._rec.location.instance)
        for hit in self._ctx.scanner.scan(text):
            if accept is None or accept(hit.start, hit.end):
                self._ctx.add_hit(hit, loc, path)

    def mark_partial(self) -> None:
        self._partial = True

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        rec = self._rec
        if exc is None:
            rec.state = (
                CoverageState.INSPECTED_PARTIAL if self._partial else CoverageState.INSPECTED
            )
            return False
        if not isinstance(exc, Exception):
            return False  # KeyboardInterrupt, SystemExit: propagate untouched
        if isinstance(exc, TargetTimeout):
            rec.state = CoverageState.NOT_INSPECTED_TIMEOUT
        elif isinstance(exc, LimitExceeded):
            rec.state = CoverageState.NOT_INSPECTED_LIMIT
            self._ctx.diagnose(f"limit.{exc.kind}", rec.location)
        elif isinstance(exc, EncryptedContent):
            rec.state = CoverageState.NOT_INSPECTED_ENCRYPTED
        elif isinstance(exc, UnsupportedContent):
            rec.state = CoverageState.NOT_INSPECTED_UNSUPPORTED
        else:
            rec.state = CoverageState.NOT_INSPECTED_ERROR
            self._ctx.diagnose("adapter.exception", rec.location, exc)
        return True  # contained: other channels continue (fail closed via coverage)


class ChannelGroup:
    """Several channel handles filled by one extraction pass.

    Nesting ``with a, b, c:`` would be wrong here: the innermost handle would
    absorb an exception and the others would be marked as inspected. A group
    applies the same outcome to every member.
    """

    def __init__(self, handles: list[ChannelHandle]) -> None:
        self.handles = handles

    def __enter__(self) -> tuple[ChannelHandle, ...]:
        return tuple(self.handles)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        results = [h.__exit__(exc_type, exc, tb) for h in self.handles]
        return all(results) if exc is not None else False


class TargetContext:
    """Collects everything one target produces."""

    def __init__(self, raw_target: str, display: str, scanner: Scanner, budget: Budget) -> None:
        self.raw_target = raw_target
        self.display = display
        self.scanner = scanner
        self.budget = budget
        self.format: str | None = None
        self.empty_allowed = False
        self._coverage: list[_Coverage] = []
        self._findings: dict[tuple[str, str, str, str], Finding] = {}
        self._observations: list[Observation] = []
        self._diagnostics: list[Diagnostic] = []
        self.children: list[TargetReport] = []
        self.depth = 0

    def location(
        self,
        channel: str,
        instance: str = "",
        *,
        revisions: tuple[int, ...] = (),
        in_latest: bool | None = None,
    ) -> Location:
        return Location(self.display, channel, instance, revisions, in_latest)

    def channel(
        self,
        channel: str,
        instance: str = "",
        *,
        revisions: tuple[int, ...] = (),
        in_latest: bool | None = None,
    ) -> ChannelHandle:
        """Declare a channel instance (PENDING) and return a handle to inspect it."""
        rec = _Coverage(self.location(channel, instance, revisions=revisions, in_latest=in_latest))
        self._coverage.append(rec)
        return ChannelHandle(self, rec)

    def channels(
        self,
        *names: str,
        instance: str = "",
        revisions: tuple[int, ...] = (),
        in_latest: bool | None = None,
    ) -> ChannelGroup:
        """Declare several channels inspected by one pass; a failure applies to all."""
        return ChannelGroup(
            [self.channel(n, instance, revisions=revisions, in_latest=in_latest) for n in names]
        )

    def declare(self, channel: str, state: CoverageState, instance: str = "") -> None:
        """Record a channel instance that is known but deliberately not inspected."""
        self._coverage.append(_Coverage(self.location(channel, instance), state))

    def observe(self, obs_id: str, channel: str = "", instance: str = "", detail: str = "") -> None:
        self._observations.append(Observation(obs_id, self.location(channel, instance), detail))

    def diagnose(
        self, code: str, location: Location | None = None, exc: BaseException | None = None
    ) -> None:
        # Only the exception *type* is kept: messages may quote document content.
        self._diagnostics.append(Diagnostic(code, location, type(exc).__name__ if exc else None))

    def add_hit(self, hit: Hit, loc: Location, path: str) -> None:
        # Revisions are merged into one finding: "found in revisions 0 and 2".
        key = (hit.rule, hit.ref, loc.channel, loc.instance)
        old = self._findings.get(key)
        if old is None:
            self._findings[key] = Finding(
                rule=hit.rule,
                evidence_class=hit.evidence_class,
                entity_type=hit.entity_type,
                location=loc,
                view=hit.view,
                ref=hit.ref,
                severity=SEVERITY[hit.evidence_class],
                seen_by=(path,),
            )
            return
        seen = old.seen_by if path in old.seen_by else (*old.seen_by, path)
        stricter = hit.view.rank < old.view.rank
        in_latest = old.location.in_latest
        if loc.in_latest is not None:
            in_latest = bool(in_latest) or loc.in_latest
        location = replace(
            old.location,
            revisions=tuple(sorted(set(old.location.revisions) | set(loc.revisions))),
            in_latest=in_latest,
        )
        self._findings[key] = replace(
            old,
            location=location,
            seen_by=seen,
            view=hit.view if stricter else old.view,
            evidence_class=hit.evidence_class if stricter else old.evidence_class,
        )

    def child(self, name: str) -> TargetContext:
        """A context for a document embedded in this one (shares the budget)."""
        sub = TargetContext(
            f"{self.raw_target}::{name}", f"{self.display}::{name}", self.scanner, self.budget
        )
        sub.depth = self.depth + 1
        return sub

    def add_child(self, child: TargetContext) -> None:
        # Finished strictly here; the parent's finish() applies the run policy.
        self.children.append(child.finish(Policy.strict()))

    def absorb(self, result: TargetReport) -> None:
        """Merge a worker's (already validated) result into this context."""
        self.format = result.format
        self._coverage.extend(
            _Coverage(c.location, c.state, list(c.paths)) for c in result.coverage
        )
        for f in result.findings:
            self._findings[(f.rule, f.ref, f.location.channel, f.location.instance)] = f
        self._observations.extend(result.observations)
        self._diagnostics.extend(result.diagnostics)
        self.children.extend(result.children)

    def finish(self, policy: Policy) -> TargetReport:
        findings = []
        allow = policy.active_allowlist()
        for f in self._findings.values():
            entry = next((i for i, e in allow if e.matches(f, self.raw_target)), None)
            findings.append(f if entry is None else replace(f, allowlisted_by=f"allow#{entry}"))
        if policy.expired_count():
            self.diagnose("warn.allowlist_expired")
        coverage = apply_acceptance(
            (CoverageRecord(c.location, c.state, tuple(c.paths)) for c in self._coverage),
            policy.accept_incomplete,
        )
        children = tuple(_refinish(c, policy) for c in self.children)
        status = resolve(
            findings,
            self._diagnostics,
            coverage,
            [c.status for c in children],
            empty_allowed=self.empty_allowed,
        )
        return TargetReport(
            target=self.display,
            format=self.format,
            status=status,
            findings=tuple(findings),
            observations=tuple(self._observations),
            diagnostics=tuple(self._diagnostics),
            coverage=coverage,
            children=children,
        )


def _refinish(t: TargetReport, policy: Policy) -> TargetReport:
    """Apply the run policy to an embedded target that was finished strictly."""
    allow = policy.active_allowlist()
    findings = []
    for f in t.findings:
        entry = next((i for i, e in allow if e.matches(f, t.target)), None)
        findings.append(f if entry is None else replace(f, allowlisted_by=f"allow#{entry}"))
    # Children are finished with the strict policy, so nothing is excluded yet.
    coverage = apply_acceptance(t.coverage, policy.accept_incomplete)
    children = tuple(_refinish(c, policy) for c in t.children)
    empty = any(o.id == "target.empty" for o in t.observations)
    status = resolve(
        findings, t.diagnostics, coverage, [c.status for c in children], empty_allowed=empty
    )
    return replace(t, findings=tuple(findings), coverage=coverage, children=children, status=status)


class Run:
    """One verification run: shared key, guard and scanner across targets."""

    def __init__(
        self,
        *,
        expected: ExpectedValues | None = None,
        detectors: Sequence[Detector] = (),
        policy: Policy | None = None,
        limits: Limits | None = None,
        fingerprint_key: FingerprintKey | None = None,
        backend: Backend = "auto",
    ) -> None:
        self.policy = policy or Policy.strict()
        self.expected = expected
        self.limits = limits or Limits()
        self.fp_key = fingerprint_key or FingerprintKey.random()
        self.guard = OutputGuard(ev.value for ev in expected or ())
        self.scanner = Scanner(expected, detectors, self.fp_key, self.guard, backend)
        self.targets: list[TargetReport] = []
        self._started = datetime.now(UTC)
        self._t0 = time.perf_counter()

    def display_name(self, raw: str) -> str:
        if self.policy.path_style == "hashed":
            return "target:" + self.fp_key.fingerprint(raw)[3:]
        return raw.replace("\\", "/")

    def context(self, raw_target: str) -> TargetContext:
        return TargetContext(
            raw_target, self.display_name(raw_target), self.scanner, Budget(self.limits)
        )

    def target_error(self, raw_target: str, exc: BaseException, fmt: str | None = None) -> None:
        """Record a target that failed outside any channel (engine-level ERROR)."""
        ctx = self.context(raw_target)
        ctx.format = fmt
        ctx.diagnose(ERROR_PREFIX + "engine", None, exc)
        self.targets.append(ctx.finish(self.policy))

    def iter_contexts(self, raw_targets: Sequence[str]) -> Iterator[TargetContext]:
        for raw in raw_targets:
            ctx = self.context(raw)
            yield ctx
            self.targets.append(ctx.finish(self.policy))

    def report(self) -> Report:
        targets = tuple(_sanitize_target(t, self.guard) for t in self.targets)
        return Report(
            tool_version=__version__,
            status=combine([t.status for t in targets]),
            targets=targets,
            started_utc=self._started.isoformat(timespec="seconds"),
            duration_s=time.perf_counter() - self._t0,
            policy_summary=self.policy.summary(),
            limits=self.limits.to_dict(),
            guard=self.guard,
        )


def _sanitize_location(loc: Location | None, guard: OutputGuard) -> Location | None:
    if loc is None:
        return None
    return replace(
        loc,
        target=guard.sanitize_path(loc.target),
        instance=guard.sanitize_path(loc.instance, separators="/"),
    )


def _sanitize_target(t: TargetReport, guard: OutputGuard) -> TargetReport:
    def loc(x: Location) -> Location:
        return replace(
            x,
            target=guard.sanitize_path(x.target),
            instance=guard.sanitize_path(x.instance, separators="/"),
        )

    return replace(
        t,
        target=guard.sanitize_path(t.target),
        findings=tuple(replace(f, location=loc(f.location)) for f in t.findings),
        observations=tuple(replace(o, location=loc(o.location)) for o in t.observations),
        diagnostics=tuple(
            replace(d, location=_sanitize_location(d.location, guard)) for d in t.diagnostics
        ),
        coverage=tuple(replace(c, location=loc(c.location)) for c in t.coverage),
        children=tuple(_sanitize_target(c, guard) for c in t.children),
    )
