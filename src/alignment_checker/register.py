"""Compile project search limits and score independently measured candidates."""

from dataclasses import dataclass, field
from datetime import date
from math import fsum, isfinite

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, DesignBasis, Observation, Report, Scope, Severity


@dataclass(frozen=True, slots=True)
class RegisterResult:
    """Keep hard eligibility separate from the optional preference objective."""

    report: Report
    penalty: float | None

    @property
    def eligible(self) -> bool:
        """Indicate hard compliance only, even if preference evidence is missing."""
        return self.report.eligible


@dataclass(frozen=True, slots=True)
class ProjectRegister:
    """Resolve one approved project inventory for an exact domain and date.

    Parameters
    ----------
    basis : DesignBasis
        Complete applicable inventory. Equal hard endpoints fix a variable.
    scope : Scope
        Resolved subject, scenario, asset, stage and operating case.
    as_of : date
        Explicit date used for approved departures.
    weights : tuple
        Positive objective units per canonical metric unit, keyed by soft
        criterion revision. Unweighted soft criteria are advisory.
    """

    basis: DesignBasis
    scope: Scope
    as_of: date
    weights: tuple[tuple[RevisionRef, float], ...] = ()
    _plan: Report = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Reject conflicting, unapproved or ambiguous search policies before use."""
        if type(self.basis) is not DesignBasis or type(self.weights) is not tuple:
            raise TypeError("Expected DesignBasis and immutable weights")
        plan = self.basis.assess(self.scope, self.as_of, ())
        if plan.conflicts:
            raise ValueError(f"Conflicting hard bounds: {plan.conflicts}")
        active = [item.rule for item in plan.results if item.rule.asset == self.scope.asset]
        if not any(rule.severity is Severity.HARD for rule in active):
            raise ValueError("Missing applicable hard inventory")
        soft = {rule.ref for rule in active if rule.severity is Severity.SOFT}
        for pair in self.weights:
            if type(pair) is not tuple or len(pair) != 2:
                raise TypeError("Expected immutable revision and weight pair")
            ref, weight = pair
            if type(ref) is not RevisionRef or ref not in soft or finite_number(weight, "weight") <= 0:
                raise ValueError(f"Invalid or duplicate preference: {ref}")
            soft.remove(ref)
        for rule in active:
            if rule.source.approval is None and rule.ref not in soft:
                raise ValueError(f"Unapproved governing rule: {rule.ref}")
        object.__setattr__(self, "_plan", plan)
        for prefix, unit in (("profile.grade", "m/m"), ("batter.cut", "H:V"), ("batter.fill", "H:V")):
            if any(rule.metric in (f"{prefix}.minimum", f"{prefix}.maximum") for rule in active):
                self._extrema(prefix, unit)

    def bounds(self, metric: str, unit: str) -> tuple[float | None, float | None]:
        """Return inclusive effective hard endpoints, using None for an open side."""
        validate_identifier(metric)
        validate_identifier(unit)
        lower: list[float] = []
        upper: list[float] = []
        for item in self._plan.results:
            rule = item.rule
            if rule.asset == self.scope.asset and rule.metric == metric and rule.severity is Severity.HARD:
                if rule.unit != unit:
                    raise ValueError(f"Expected {rule.unit} for {metric}")
                limit = item.departure.replacement if item.departure else rule.limit
                (lower if rule.direction is Bound.MINIMUM else upper).append(limit)
        if not lower and not upper:
            raise ValueError(f"No applicable hard bounds for {metric}")
        return max(lower, default=None), min(upper, default=None)

    def assess(self, observations: tuple[Observation, ...]) -> RegisterResult:
        """Recheck all rules and sum weighted worst-endpoint shortfalls.

        A missing preference, unrepresentable shortfall or hard rejection
        supplies no ranking value. An advisory finding never affects the sum.
        """
        report = self.basis.assess(self.scope, self.as_of, observations)
        if not report.eligible:
            return RegisterResult(report, None)
        weights = dict(self.weights)
        terms: list[float] = []
        for item in report.results:
            if item.rule.ref not in weights:
                continue
            finding = item.effective
            if finding.status is RuleStatus.PASS:
                continue
            if finding.margins is None:
                return RegisterResult(report, None)
            term = -finding.margins[0] * weights[item.rule.ref]
            if not isfinite(term) or term <= 0:
                return RegisterResult(report, None)
            terms.append(term)
        try:
            return RegisterResult(report, fsum(terms))
        except OverflowError:
            return RegisterResult(report, None)

    def extrema_bounds(self, prefix: str, unit: str) -> tuple[float | None, float | None]:
        """Intersect limits on separately measured spatial minima and maxima.

        The minimum carries lower bounds and the maximum carries upper
        bounds. A single endpoint suffices for a one-sided restriction.
        """
        endpoints = self._extrema(prefix, unit)
        if endpoints == (None, None):
            raise ValueError(f"No applicable hard bounds for {prefix}")
        return endpoints

    def _extrema(self, prefix: str, unit: str) -> tuple[float | None, float | None]:
        validate_identifier(prefix)
        validate_identifier(unit)
        metrics = {f"{prefix}.minimum": Bound.MINIMUM, f"{prefix}.maximum": Bound.MAXIMUM}
        hard: set[Bound] = set()
        for rule in self.basis.rules:
            if rule.asset == self.scope.asset and rule.metric in metrics:
                if rule.unit != unit or rule.direction != metrics[rule.metric]:
                    raise ValueError(f"Wrong unit or bound direction for {rule.metric}")
                if rule.severity is Severity.HARD:
                    hard.add(rule.direction)
        low = self.bounds(f"{prefix}.minimum", unit)[0] if Bound.MINIMUM in hard else None
        high = self.bounds(f"{prefix}.maximum", unit)[1] if Bound.MAXIMUM in hard else None
        if low is not None and high is not None and low > high:
            raise ValueError(f"Conflicting extrema for {prefix}: {low} > {high} {unit}")
        return low, high


@dataclass(frozen=True, slots=True)
class ProfileObservations:
    """Bind supplementary evidence to the level model used to produce it."""

    level_model: RevisionRef
    basis: RevisionRef
    observations: tuple[Observation, ...]

    def __post_init__(self) -> None:
        """Require immutable observations from the model's project."""
        if (
            type(self.level_model) is not RevisionRef
            or type(self.basis) is not RevisionRef
            or type(self.observations) is not tuple
        ):
            raise TypeError("Expected a level revision and immutable observations")
        if self.level_model.project_id != self.basis.project_id or any(
            type(o) is not Observation or o.evidence.project_id != self.level_model.project_id
            for o in self.observations
        ):
            raise ValueError("Invalid or foreign profile observation")
