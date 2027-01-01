"""Evaluate approved, inclusive scalar criteria for a single resolved scope."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum, auto
from math import isfinite

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus


class Bound(StrEnum):
    """Direction of an inclusive comparison."""

    MINIMUM = auto()
    MAXIMUM = auto()


class Severity(StrEnum):
    """Only mandatory criteria control eligibility."""

    HARD = auto()
    SOFT = auto()


def _check(value: object, expected: type) -> None:
    if type(value) is not expected:
        raise TypeError(f"Expected {expected.__name__}")


@dataclass(frozen=True, slots=True)
class Scope:
    """Identify one subject, scenario, stage and operating case at pinned revisions."""

    subject: RevisionRef
    scenario: RevisionRef
    stage: str
    case: str
    asset: str | None

    def __post_init__(self) -> None:
        """Reject mixed projects and invalid classifications."""
        _check(self.subject, RevisionRef)
        _check(self.scenario, RevisionRef)
        if self.subject.project_id != self.scenario.project_id:
            raise ValueError("Scope spans projects")
        validate_identifier(self.stage)
        validate_identifier(self.case)
        if self.asset is not None:
            validate_identifier(self.asset)


@dataclass(frozen=True, slots=True)
class Source:
    """Trace a derived criterion to its edition including amendments and project approval."""

    authority: str
    document: str
    edition: str
    clause: str
    derivation: str
    approval: str | None

    def __post_init__(self) -> None:
        """Validate provenance while retaining unapproved sources for reporting."""
        for name in (self.authority, self.document, self.edition, self.clause, self.derivation):
            validate_identifier(name)
        if self.approval is not None:
            validate_identifier(self.approval)


@dataclass(frozen=True, slots=True)
class Criterion:
    """One rule on a semantic metric in its canonical unit for an asset class."""

    ref: RevisionRef
    source: Source
    asset: str
    metric: str
    unit: str
    direction: Bound
    limit: float
    severity: Severity

    def __post_init__(self) -> None:
        """Validate the comparator and scalar threshold."""
        _check(self.ref, RevisionRef)
        _check(self.source, Source)
        _check(self.direction, Bound)
        _check(self.severity, Severity)
        for name in (self.asset, self.metric, self.unit):
            validate_identifier(name)
        finite_number(self.limit, "limit")


@dataclass(frozen=True, slots=True)
class Observation:
    """Closed measurement interval with immutable evidence identity."""

    evidence: RevisionRef
    scope: Scope
    metric: str
    unit: str
    low: float
    high: float

    def __post_init__(self) -> None:
        """Reject ambiguous measurement bounds."""
        _check(self.evidence, RevisionRef)
        _check(self.scope, Scope)
        validate_identifier(self.metric)
        validate_identifier(self.unit)
        if self.scope.subject.project_id != self.evidence.project_id:
            raise ValueError("Foreign evidence")
        if finite_number(self.low, "low") > finite_number(self.high, "high"):
            raise ValueError("Reversed observation")


@dataclass(frozen=True, slots=True)
class Departure:
    """Authorised replacement limit in the target unit, valid on both named dates."""

    ref: RevisionRef
    target: RevisionRef
    scope: Scope
    authority: str
    approval: str
    rationale: str
    start: date
    end: date
    replacement: float
    revoked: bool = False

    def __post_init__(self) -> None:
        """Require explicit authority, revision, validity and reasoning."""
        _check(self.ref, RevisionRef)
        _check(self.target, RevisionRef)
        _check(self.scope, Scope)
        _check(self.revoked, bool)
        _check(self.start, date)
        _check(self.end, date)
        if self.start > self.end or self.scope.asset is None:
            raise ValueError("Invalid departure window or asset")
        for name in (self.authority, self.approval, self.rationale):
            validate_identifier(name)
        finite_number(self.replacement, "replacement")


@dataclass(frozen=True, slots=True)
class Finding:
    """Signed margin range from worst to best, in the criterion unit."""

    status: RuleStatus
    reason: str
    margins: tuple[float, float] | None = None


@dataclass(frozen=True, slots=True)
class Assessment:
    """Keep original and controlling results with their evidence."""

    rule: Criterion
    observation: Observation | None
    original: Finding
    departure: Departure | None
    effective: Finding


@dataclass(frozen=True, slots=True)
class Report:
    """Local results and conflicting effective hard lower and upper rule revisions."""

    basis: RevisionRef
    scope: Scope
    as_of: date
    results: tuple[Assessment, ...]
    conflicts: tuple[tuple[RevisionRef, RevisionRef], ...]

    @property
    def eligible(self) -> bool:
        """Indicate complete hard-rule coverage for this register and scope only."""
        return (
            bool(self.results)
            and not self.conflicts
            and all(
                item.effective.status in (RuleStatus.PASS, RuleStatus.NOT_APPLICABLE)
                for item in self.results
                if item.rule.severity is Severity.HARD
            )
        )


def _compare(rule: Criterion, limit: float, obs: Observation | None) -> Finding:
    if obs is None:
        return Finding(RuleStatus.UNVERIFIED, "missing_measurement")
    if obs.unit != rule.unit:
        raise ValueError("Measurement unit mismatch")
    limit = float(limit)
    if rule.direction is Bound.MINIMUM:
        passes, fails = obs.low >= limit, obs.high < limit
        low, high = obs.low - limit, obs.high - limit
    else:
        passes, fails = obs.high <= limit, obs.low > limit
        low, high = limit - obs.high, limit - obs.low
    margins = (low, high) if isfinite(low) and isfinite(high) else None
    if passes:
        status, reason = RuleStatus.PASS, "within_limit"
    elif fails:
        status, reason = RuleStatus.FAIL, "outside_limit"
    else:
        status, reason = RuleStatus.UNVERIFIED, "straddles_limit"
    return Finding(status, reason if margins else "margin_overflow", margins)


@dataclass(frozen=True, slots=True)
class DesignBasis:
    """Complete project inventory of scalar rules and approved scoped overrides."""

    ref: RevisionRef
    rules: tuple[Criterion, ...]
    departures: tuple[Departure, ...] = ()

    def __post_init__(self) -> None:
        """Disallow implicit ordering, incompatible units and authority changes."""
        _check(self.ref, RevisionRef)
        _check(self.rules, tuple)
        _check(self.departures, tuple)
        if not self.rules:
            raise ValueError("Empty rule inventory")
        ids = {self.ref.entity_id}
        units: dict[str, str] = {}
        targets: dict[RevisionRef, Criterion] = {}
        for rule in self.rules:
            _check(rule, Criterion)
            if rule.ref.project_id != self.ref.project_id or rule.ref.entity_id in ids:
                raise ValueError("Foreign or duplicate rule")
            ids.add(rule.ref.entity_id)
            if units.setdefault(rule.metric, rule.unit) != rule.unit:
                raise ValueError("Incompatible metric units")
            targets[rule.ref] = rule
        for change in self.departures:
            _check(change, Departure)
            if change.ref.project_id != self.ref.project_id or change.ref.entity_id in ids:
                raise ValueError("Foreign or duplicate departure")
            ids.add(change.ref.entity_id)
            target = targets.get(change.target)
            if (
                target is None
                or change.authority != target.source.authority
                or change.scope.asset != target.asset
                or change.scope.subject.project_id != self.ref.project_id
            ):
                raise ValueError("Invalid departure authority, scope or target")

    def assess(self, scope: Scope, as_of: date, observations: tuple[Observation, ...]) -> Report:
        """Evaluate the entire inventory without applying numeric slack.

        Parameters
        ----------
        scope : Scope
            Exact identity of the evidence domain.
        as_of : date
            Project assessment date for departure validity.
        observations : tuple of Observation
            At most one closed interval per metric in this scope.
            Observations for other scopes cannot fill evidence gaps.

        Returns
        -------
        Report
            Auditable original and effective results and conflict witnesses.
        """
        _check(scope, Scope)
        _check(as_of, date)
        _check(observations, tuple)
        if scope.subject.project_id != self.ref.project_id:
            raise ValueError("Foreign scope")
        data: dict[str, Observation] = {}
        for obs in observations:
            _check(obs, Observation)
            if obs.scope == scope:
                if obs.metric in data:
                    raise ValueError("Ambiguous observation")
                data[obs.metric] = obs
        active: dict[RevisionRef, Departure] = {}
        for change in self.departures:
            if change.scope == scope and not change.revoked and change.start <= as_of <= change.end:
                if change.target in active:
                    raise ValueError("Conflicting departures")
                active[change.target] = change
        results: list[Assessment] = []
        bounds: dict[tuple[str, Bound], tuple[float, RevisionRef]] = {}
        for rule in self.rules:
            obs = data.get(rule.metric)
            change = active.get(rule.ref)
            if scope.asset is None:
                original = effective = Finding(RuleStatus.UNVERIFIED, "missing_asset")
            elif rule.asset != scope.asset:
                original = effective = Finding(RuleStatus.NOT_APPLICABLE, "other_asset")
            elif rule.source.approval is None:
                original = effective = Finding(RuleStatus.UNVERIFIED, "unapproved_source")
            else:
                original = _compare(rule, rule.limit, obs)
                limit = change.replacement if change else rule.limit
                effective = _compare(rule, limit, obs) if change else original
                if rule.severity is Severity.HARD:
                    key = (rule.metric, rule.direction)
                    prior = bounds.get(key)
                    if prior is None or (limit > prior[0] if rule.direction is Bound.MINIMUM else limit < prior[0]):
                        bounds[key] = (limit, rule.ref)
            results.append(Assessment(rule, obs, original, change, effective))
        conflicts: list[tuple[RevisionRef, RevisionRef]] = []
        for (metric, direction), (limit, ref) in bounds.items():
            upper = bounds.get((metric, Bound.MAXIMUM))
            if direction is Bound.MINIMUM and upper and limit > upper[0]:
                conflicts.append((ref, upper[1]))
        return Report(self.ref, scope, as_of, tuple(results), tuple(conflicts))
