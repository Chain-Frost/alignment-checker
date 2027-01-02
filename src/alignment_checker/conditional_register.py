"""Resolve project criteria for one declared engineering context."""

from dataclasses import dataclass
from datetime import date

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.conditions import Condition, Context
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Criterion, DesignBasis, Scope, Severity
from alignment_checker.register import ProjectRegister


@dataclass(frozen=True, slots=True)
class CriteriaConfig:
    """Keep the full approved inventory separate from each local selection.

    Conditions and weights target exact rule revisions. Omitted conditions
    are unconditional within the rule's asset. Approval identifiers remain
    external evidence, as for the underlying design basis.
    """

    basis: DesignBasis
    conditions: tuple[tuple[RevisionRef, Condition], ...] = ()
    weights: tuple[tuple[RevisionRef, float], ...] = ()

    def __post_init__(self) -> None:
        """Reject stale and duplicate references even on inactive rules."""
        if type(self.basis) is not DesignBasis:
            raise TypeError("Expected a design basis")
        rules = {rule.ref: rule for rule in self.basis.rules}
        for entries in (self.conditions, self.weights):
            if type(entries) is not tuple:
                raise TypeError("Expected immutable rule bindings")
            seen: set[RevisionRef] = set()
            for item in entries:
                if type(item) is not tuple or len(item) != 2 or type(item[0]) is not RevisionRef:
                    raise TypeError("Expected revision and value pairs")
                ref = item[0]
                if ref not in rules or ref in seen:
                    raise ValueError(f"Unknown or duplicate rule binding: {ref}")
                seen.add(ref)
        for _, condition in self.conditions:
            if type(condition) is not Condition:
                raise TypeError("Expected Condition")
        for ref, weight in self.weights:
            if rules[ref].severity is not Severity.SOFT or finite_number(weight, "weight") <= 0:
                raise ValueError(f"Only soft rules accept positive weights: {ref}")

    def resolve(
        self, scope: Scope, as_of: date, context: Context, *, required_metrics: tuple[str, ...] = ()
    ) -> ProjectRegister:
        """Intersect all matching rules without fallback or implicit precedence.

        Parameters
        ----------
        scope : Scope
            Pinned alignment and scenario identifying this evaluation domain.
        as_of : date
            Date for approved departures, including both validity endpoints.
        context : Context
            Known conditions at one canonical station or a uniform domain.
        required_metrics : tuple of str
            Mandatory hard metrics from the independent project manifest.
            Reject gaps even if unrelated hard rules are active.

        Returns
        -------
        ProjectRegister
            Local inventory retaining the basis revision and applicable weights.
        """
        if type(scope) is not Scope or type(context) is not Context or type(required_metrics) is not tuple:
            raise TypeError("Expected scope, context and immutable metric inventory")
        conditions = dict(self.conditions)
        selected: list[Criterion] = []
        for rule in self.basis.rules:
            if rule.asset != scope.asset:
                continue
            # An observed batter has exactly one orientation. Never discard
            # unrelated rules or infer an orientation when evidence is absent.
            if context.earthwork is not None:
                opposite = "cut" if context.earthwork == "fill" else "fill"
                if rule.metric in (f"batter.{opposite}.minimum", f"batter.{opposite}.maximum"):
                    continue
            condition = conditions.get(rule.ref)
            if condition is not None:
                try:
                    if not condition.matches(context):
                        continue
                except ValueError as error:
                    raise ValueError(f"Rule {rule.ref.entity_id}: {error}") from error
            selected.append(rule)
        hard = {rule.metric for rule in selected if rule.severity is Severity.HARD}
        for metric in required_metrics:
            validate_identifier(metric)
            if metric not in hard:
                raise ValueError(f"Missing required hard metric: {metric}")
        if not hard:
            raise ValueError("Missing applicable hard inventory")
        active = {rule.ref for rule in selected}
        departures = tuple(d for d in self.basis.departures if d.target in active)
        weights = tuple(pair for pair in self.weights if pair[0] in active)
        return ProjectRegister(DesignBasis(self.basis.ref, tuple(selected), departures), scope, as_of, weights)
