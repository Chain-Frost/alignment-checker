"""Reassess a finite shortlist independently of any candidate generator."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum, auto
from random import Random
from time import perf_counter

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus


class Stop(StrEnum):
    """Termination of the shortlist scan, independent of engineering status."""

    COMPLETE = auto()
    CAPPED = auto()
    CANCELLED = auto()


@dataclass(frozen=True, slots=True)
class Objective:
    """Identify a metric and unit within a pinned comparison basis."""

    name: str
    unit: str
    maximise: bool = False

    def __post_init__(self) -> None:
        """Reject ambiguous metric definitions."""
        validate_identifier(self.name)
        validate_identifier(self.unit)
        if type(self.maximise) is not bool:
            raise TypeError("Direction must be boolean")


@dataclass(frozen=True, slots=True)
class Interval:
    """Closed uncertainty bounds in the objective's declared unit."""

    objective: Objective
    low: float
    high: float

    def __post_init__(self) -> None:
        """Check finite, ordered bounds."""
        if type(self.objective) is not Objective:
            raise TypeError("Expected an objective")
        if finite_number(self.low, "low") > finite_number(self.high, "high"):
            raise ValueError("Reversed objective interval")


@dataclass(frozen=True, slots=True)
class Scope:
    """Pin assessment inputs, required applicable rules and ordered metrics.

    The basis revision resolves case, scenario, valuation, frame, stage,
    fidelity, required evidence and assessment policy in the caller's snapshot.
    """

    basis: RevisionRef
    required: tuple[RevisionRef, ...]
    objectives: tuple[Objective, ...]

    def __post_init__(self) -> None:
        """Require an unambiguous hard-rule and objective inventory."""
        if type(self.basis) is not RevisionRef:
            raise TypeError("Expected basis revision")
        _inventory(self.required, self.basis)
        if (
            type(self.objectives) is not tuple
            or not self.objectives
            or any(type(o) is not Objective for o in self.objectives)
            or len({o.name for o in self.objectives}) != len(self.objectives)
        ):
            raise ValueError("Expected distinct objectives")


def _inventory(refs: tuple[RevisionRef, ...], basis: RevisionRef) -> None:
    if (
        type(refs) is not tuple
        or not refs
        or any(type(r) is not RevisionRef or r.project_id != basis.project_id for r in refs)
        or len(set(refs)) != len(refs)
    ):
        raise ValueError("Expected distinct revisions in the basis project")


@dataclass(frozen=True, slots=True)
class Evidence:
    """Effective hard outcomes and objective bounds from a fresh evaluation."""

    candidate: RevisionRef
    basis: RevisionRef
    checks: tuple[tuple[RevisionRef, RuleStatus], ...]
    values: tuple[Interval, ...]

    def status(self, scope: Scope) -> RuleStatus:
        """Validate comparability and fail closed on absent evidence."""
        if (
            self.basis != scope.basis
            or type(self.candidate) is not RevisionRef
            or self.candidate.project_id != scope.basis.project_id
        ):
            raise ValueError("Incompatible comparison basis")
        if type(self.checks) is not tuple or type(self.values) is not tuple:
            raise TypeError("Expected immutable evidence")
        observed: dict[RevisionRef, RuleStatus] = {}
        for entry in self.checks:
            if type(entry) is not tuple or len(entry) != 2:
                raise ValueError("Malformed rule outcome")
            rule, result = entry
            if rule not in scope.required or rule in observed or type(result) is not RuleStatus:
                raise ValueError("Invalid or duplicate rule evidence")
            observed[rule] = result
        if any(type(v) is not Interval for v in self.values):
            raise TypeError("Expected objective intervals")
        if self.values and tuple(v.objective for v in self.values) != scope.objectives:
            raise ValueError("Objective order, direction or units differ")
        if RuleStatus.FAIL in observed.values():
            return RuleStatus.FAIL
        if not self.values or any(observed.get(r) is not RuleStatus.PASS for r in scope.required):
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS


def _dominates(a: Evidence, b: Evidence) -> bool:
    strict = False
    for x, y in zip(a.values, b.values, strict=True):
        worst, best = (-x.low, -y.high) if x.objective.maximise else (x.high, y.low)
        if worst > best:
            return False
        strict |= worst < best
    return strict


@dataclass(frozen=True, slots=True)
class Scan:
    """Retain all attempts and the non-dominated eligible subset."""

    scope: Scope
    order: tuple[RevisionRef, ...]
    seed: int | None
    budget: int
    stop: Stop
    evaluated: tuple[Evidence, ...]
    frontier: tuple[RevisionRef, ...]
    elapsed_s: float

    @property
    def all_failed(self) -> bool:
        """Return whether every listed alternative has a proven hard failure."""
        return (
            self.stop is Stop.COMPLETE
            and bool(self.evaluated)
            and all(e.status(self.scope) is RuleStatus.FAIL for e in self.evaluated)
        )


def reassess(
    scope: Scope,
    candidates: tuple[RevisionRef, ...],
    evaluate: Callable[[RevisionRef], Evidence],
    *,
    budget: int,
    seed: int | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Scan:
    """Recompute candidate evidence and screen by robust interval dominance.

    Parameters
    ----------
    scope : Scope
        Approved comparison basis and hard requirements.
    candidates : tuple of RevisionRef
        Finite immutable candidate inventory. Retain declared order by default.
    evaluate : callable
        Independent evaluator resolving pinned inputs without proxy results.
    budget : int
        Maximum completed candidate calls, including failed assessments.
    seed : int, optional
        Shuffle canonical revision order with a run-local generator.
    cancelled : callable, optional
        Check for cancellation before each assessment.

    Returns
    -------
    Scan
        Eligibility and frontier apply only to completed evaluations. Equal
        or overlapping outcomes retain both candidates unless another
        objective establishes strict dominance with all others no worse.
    """
    start = perf_counter()
    _inventory(candidates, scope.basis)
    if type(budget) is not int or budget <= 0 or (seed is not None and type(seed) is not int):
        raise ValueError("Expected positive integer budget and optional integer seed")
    order = list(candidates)
    if seed is not None:
        order.sort(key=_revision_key)
        Random(seed).shuffle(order)  # noqa: S311 -- reproducible sampling order
    rows: list[Evidence] = []
    stop = Stop.COMPLETE
    for ref in order:
        if len(rows) == budget:
            stop = Stop.CAPPED
            break
        if cancelled is not None and cancelled():
            stop = Stop.CANCELLED
            break
        row = evaluate(ref)
        if type(row) is not Evidence or row.candidate != ref:
            raise ValueError("Evaluator returned a different candidate")
        rows.append(row)
        row.status(scope)
    return Scan(
        scope,
        tuple(order),
        seed,
        budget,
        stop,
        tuple(rows),
        frontier(scope, tuple(rows)),
        perf_counter() - start,
    )


def _revision_key(ref: RevisionRef) -> tuple[str, str]:
    """Order revisions within one project."""
    return ref.entity_id, ref.revision_id


def frontier(scope: Scope, rows: tuple[Evidence, ...]) -> tuple[RevisionRef, ...]:
    """Combine comparable independent evaluations without rerunning solvers."""
    if rows:
        _inventory(tuple(row.candidate for row in rows), scope.basis)
    front: list[Evidence] = []
    for row in rows:
        if row.status(scope) is RuleStatus.PASS and not any(_dominates(item, row) for item in front):
            front = [item for item in front if not _dominates(row, item)]
            front.append(row)
    return tuple(sorted((e.candidate for e in front), key=_revision_key))


def dominates_values(scope: Scope, left: Evidence, right: Evidence) -> bool:
    """Compare complete interval valuations independently of eligibility.

    Require a passing left-hand incumbent. The right-hand alternative
    may still need a hard check. No eligibility is conferred by this test.
    """
    if left.status(scope) is not RuleStatus.PASS:
        raise ValueError("Only a verified incumbent can exclude an alternative")
    right.status(scope)
    return bool(right.values) and _dominates(left, right)
