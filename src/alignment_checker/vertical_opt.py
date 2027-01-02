"""Generate bounded continuous vertical proposals for independent assessment."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from hashlib import sha256
from math import fma, isfinite
from time import perf_counter
from typing import TYPE_CHECKING

from alignment_checker._validation import finite_number
from alignment_checker.assessment import Evidence, Scan, Scope
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach
from alignment_checker.profile_search import LevelLock, ProfileLimits, mapped_revisions, search_profiles
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import (
    GradeLine,
    ParabolicCurve,
    VerticalElement,
    VerticalError,
    VerticalErrorCode,
    VerticalProfile,
)

if TYPE_CHECKING:
    from alignment_checker.corridor_criteria import CorridorCheck, CorridorCriteria


type _Pair = tuple[float, float]


class VerticalStop(StrEnum):
    """Termination of proposal generation, independent of final assessment."""

    FIXED = auto()
    CONVERGED = auto()
    CAPPED = auto()
    CANCELLED = auto()
    SOLVER_FAILED = auto()
    PROVEN_INFEASIBLE = auto()


@dataclass(frozen=True, slots=True)
class ElementResidual:
    """Report minimum engineering slack per element, with negative values failing."""

    element_id: str
    start_m: float
    end_m: float
    extremum_station_m: float | None
    lower_level_slack_m: float
    upper_level_slack_m: float
    grade_slack: float
    grade_rate_slack_per_m: float


@dataclass(frozen=True, slots=True)
class LockResidual:
    """Report the selected approach, signed elevation error and remaining tolerance."""

    station_m: float
    approach: Approach
    element_id: str
    error_m: float
    slack_m: float


@dataclass(frozen=True, slots=True)
class VerticalCandidate:
    """Retain a materialised profile and its search diagnostics."""

    level_shift_m: float
    grade_change: float
    profile: VerticalProfile
    elements: tuple[ElementResidual, ...]
    locks: tuple[LockResidual, ...]
    score: float | None
    criteria_check: CorridorCheck | None = None

    @property
    def criteria_status(self) -> RuleStatus | None:
        """Expose the trial decision without discarding its supporting evidence."""
        return None if self.criteria_check is None else self.criteria_check.status


@dataclass(frozen=True, slots=True)
class VerticalOptimisation:
    """Retain proposal termination and completed independent assessment evidence."""

    stop: VerticalStop
    message: str
    evaluations: int
    candidates: tuple[VerticalCandidate, ...]
    scan: Scan | None
    elapsed_s: float
    rechecks: tuple[CorridorCheck, ...] = ()


class _Halt(Exception):
    def __init__(self, stop: VerticalStop) -> None:
        self.stop = stop


def _bounds(values: _Pair, name: str) -> _Pair:
    if type(values) is not tuple or len(values) != 2:
        raise ValueError(f"{name} must be a lower and upper bound")
    low, high = (finite_number(v, name) for v in values)
    if low > high:
        raise ValueError(f"{name} is reversed")
    finite_number(high - low, f"{name} span")
    return low, high


def _materialise(source: VerticalProfile, lineage: bytes, shift_m: float, grade_change: float) -> VerticalProfile:
    if shift_m == 0 and grade_change == 0:
        return source

    elements: list[VerticalElement] = []
    for index, element in enumerate(source.elements):
        start = element.z_start_m + shift_m
        if index and element.z_start_m == source.elements[index - 1].z_end_m:
            start = elements[-1].z_end_m
        grade = element.grade_start_dz_ds + grade_change
        if not isfinite(start) or not isfinite(grade):
            raise VerticalError(VerticalErrorCode.NUMERICAL_RANGE, "Vertical edit exceeds the finite float range")
        if isinstance(element, GradeLine):
            new = replace(element, z_start_m=start, grade_start_dz_ds=grade)
        else:
            new = replace(element, z_start_m=start)
        elements.append(new)

    if tuple(elements) == source.elements:
        return source
    key = lineage + repr(elements).encode()
    model = replace(source.level_model, revision_id=f"vertical-{sha256(key).hexdigest()}")
    offsets = mapped_revisions(source, model)
    return replace(source, level_model=model, elements=tuple(elements), reference_offsets=offsets)


def _element_residual(element: VerticalElement, limits: ProfileLimits) -> ElementResidual:
    peak = element.interior_extremum() if isinstance(element, ParabolicCurve) else None
    levels = (element.z_start_m, element.z_end_m)
    if peak is not None:
        levels = (*levels, peak.elevation_m)
    return ElementResidual(
        element.element_id,
        element.s_start_m,
        element.s_end_m,
        None if peak is None else peak.s_m,
        min(levels) - limits.minimum_m,
        limits.maximum_m - max(levels),
        limits.max_abs_grade - max(abs(element.grade_start_dz_ds), abs(element.grade_end_dz_ds)),
        limits.max_abs_grade_rate_per_m - abs(element.grade_rate_per_m),
    )


def _lock_residual(profile: VerticalProfile, lock: LevelLock) -> LockResidual:
    point = profile.evaluate(lock.station_m, lock.approach)
    error = point.elevation_m - lock.elevation_m
    return LockResidual(lock.station_m, lock.approach, point.profile_element_id, error, lock.tolerance_m - abs(error))


def _slacks(candidate: VerticalCandidate) -> tuple[float, ...]:
    return (
        *(
            slack
            for element in candidate.elements
            for slack in (
                element.lower_level_slack_m,
                element.upper_level_slack_m,
                element.grade_slack,
                element.grade_rate_slack_per_m,
            )
        ),
        *(lock.slack_m for lock in candidate.locks),
        *(
            (1.0 if candidate.criteria_status is RuleStatus.PASS else -1.0,)
            if candidate.criteria_status is not None
            else ()
        ),
    )


def _conflict(source: VerticalProfile, limits: ProfileLimits) -> str | None:
    boundaries = {0.0, *(element.s_end_m for element in source.elements)}
    for lock in limits.locks:
        if lock.station_m not in boundaries:
            continue
        nearest = min(limits.maximum_m, max(limits.minimum_m, lock.elevation_m))
        if abs(nearest - lock.elevation_m) > lock.tolerance_m:
            return (
                f"Lock at {lock.station_m} m ({lock.approach}) requires {lock.elevation_m} m "
                f"± {lock.tolerance_m} m outside the permitted [{limits.minimum_m}, {limits.maximum_m}] m interval"
            )
    return None


def optimise_vertical(
    baseline: AlignmentGeometry,
    limits: ProfileLimits,
    scope: Scope,
    proposal_objective: Callable[[AlignmentGeometry], float],
    assess: Callable[[AlignmentGeometry], Evidence],
    *,
    level_shift_bounds_m: _Pair,
    grade_change_bounds: _Pair = (0.0, 0.0),
    max_evaluations: int,
    assessment_budget: int,
    seeds: tuple[_Pair, ...] = (),
    cancelled: Callable[[], bool] | None = None,
    criteria: CorridorCriteria | None = None,
) -> VerticalOptimisation:
    """Search local level and grade edits on a fixed plan using SciPy COBYLA.

    Parameters
    ----------
    baseline : AlignmentGeometry
        Immutable plan, project, source profile and reference context.
    limits : ProfileLimits
        Approved native level, grade, grade-rate and lock limits.
    scope : Scope
        Independent comparison basis including the geometric rule and at
        least one additional hard rule.
    proposal_objective : callable
        Return a finite scalar to minimise for a materialised profile. It
        may receive proposals violating limits and must handle those inputs.
    assess : callable
        Recompute required evidence on each shortlisted geometry, with no
        reuse of proxy results. See `search_profiles`.
    level_shift_bounds_m : pair of float
        Signed additive start-level change in metres. A uniform shift
        applies to multi-element profiles and to individual curves.
    grade_change_bounds : pair of float
        Signed additive grade change (m/m). Nonzero bounds require a
        single grade line. Station limits and element IDs remain fixed.
    max_evaluations, assessment_budget : int
        Cap on distinct attempted edits and on independent assessments.
    seeds : tuple of pairs
        Optional in-bounds level shift (m) and grade change (m/m) probes.
        Include known treatment or crossing threshold cases where appropriate.
    criteria : CorridorCriteria, optional
        Check terrain and project rules per trial and independently before costing.
        The aggregate rule must be mandatory in the comparison.
    cancelled : callable, optional
        Polled between proposals and between independent assessments.

    Returns
    -------
    VerticalOptimisation
        Completed editable candidates, proposal diagnostics and an independent
        scan of geometrically admissible proposals ordered by proxy score.
        Local convergence and an empty shortlist carry no global certificate.
    """
    started = perf_counter()
    if limits.rule not in scope.required or len(scope.required) < 2:
        raise ValueError("Require geometry and independent engineering rules")
    if criteria is not None and (criteria.rule not in scope.required or criteria.rule == limits.rule):
        raise ValueError("Require a distinct mandatory corridor criteria rule")
    source = baseline.profile
    if scope.basis.project_id != source.alignment.project_id:
        raise ValueError("Comparison basis belongs to another project")
    if type(max_evaluations) is not int or max_evaluations <= 0:
        raise ValueError("max_evaluations must be a positive integer")
    if type(assessment_budget) is not int or assessment_budget <= 0:
        raise ValueError("assessment_budget must be a positive integer")
    bounds = (_bounds(level_shift_bounds_m, "level shifts"), _bounds(grade_change_bounds, "grade changes"))
    if bounds[1] != (0.0, 0.0) and (len(source.elements) != 1 or not isinstance(source.elements[0], GradeLine)):
        raise ValueError("Grade changes require a single grade line")
    if type(seeds) is not tuple:
        raise TypeError("Expected an immutable seed inventory")
    for seed in seeds:
        if type(seed) is not tuple or len(seed) != 2:
            raise ValueError("Each seed requires a level shift and grade change")
        if any(
            not low <= finite_number(value, "seed") <= high for value, (low, high) in zip(seed, bounds, strict=True)
        ):
            raise ValueError("Seed is outside the edit bounds")
    for lock in limits.locks:
        source.evaluate(lock.station_m, lock.approach)

    conflict = _conflict(source, limits)
    if conflict is not None:
        return VerticalOptimisation(VerticalStop.PROVEN_INFEASIBLE, conflict, 0, (), None, perf_counter() - started)

    lineage = sha256(repr((baseline.project.ref, baseline.plan, source)).encode()).digest()
    trials: dict[_Pair, VerticalCandidate | None] = {}
    cancelled_latched = False
    slack_count = 4 * len(source.elements) + len(limits.locks) + int(criteria is not None)

    def stop_requested() -> bool:
        nonlocal cancelled_latched
        cancelled_latched = cancelled_latched or (cancelled is not None and cancelled())
        return cancelled_latched

    def trial(edits: _Pair) -> VerticalCandidate | None:
        if stop_requested():
            raise _Halt(VerticalStop.CANCELLED)
        if edits in trials:
            return trials[edits]
        if len(trials) >= max_evaluations:
            raise _Halt(VerticalStop.CAPPED)
        try:
            profile = _materialise(source, lineage, *edits)
        except VerticalError:
            trials[edits] = None
            return None
        elements = tuple(_element_residual(e, limits) for e in profile.elements)
        locks = tuple(_lock_residual(profile, lock) for lock in limits.locks)
        geometry = replace(baseline, profile=profile)
        report = criteria.evaluate(geometry) if criteria is not None else None
        score = None
        if report is None or report.status is RuleStatus.PASS:
            score = finite_number(proposal_objective(geometry), "proposal objective")
        result = VerticalCandidate(*edits, profile, elements, locks, score, report)
        trials[edits] = result
        return result

    free = tuple(index for index, (low, high) in enumerate(bounds) if low < high)
    start = (min(bounds[0][1], max(bounds[0][0], 0.0)), min(bounds[1][1], max(bounds[1][0], 0.0)))
    stop, message = VerticalStop.FIXED, "Both edit intervals are fixed"
    try:
        for edits in (start, *seeds):
            trial(edits)
        if free:
            # Import only for a continuous solve. Finite enumeration and fixed
            # edits do not require the optional SciPy installation.
            import numpy as np
            from numpy.typing import NDArray
            from scipy.optimize import minimize

            def from_unit(x: NDArray[np.float64]) -> _Pair:
                values = [low for low, _ in bounds]
                for index, coordinate in zip(free, x, strict=True):
                    low, high = bounds[index]
                    coordinate = max(0.0, min(1.0, float(coordinate)))
                    values[index] = high if coordinate == 1.0 else min(high, max(low, fma(coordinate, high - low, low)))
                return values[0], values[1]

            def objective(x: NDArray[np.float64]) -> float:
                candidate = trial(from_unit(x))
                return candidate.score if candidate is not None and candidate.score is not None else 0.0

            def constraint(x: NDArray[np.float64]) -> NDArray[np.float64]:
                candidate = trial(from_unit(x))
                slacks = (-1.0,) * slack_count if candidate is None else _slacks(candidate)
                # Saturate extreme magnitudes while preserving the sign and
                # exact zero accepted by the underlying engineering rule.
                return np.asarray(np.clip(slacks, -1e100, 1e100))

            x0 = [(start[index] - bounds[index][0]) / (bounds[index][1] - bounds[index][0]) for index in free]
            solved = minimize(
                objective,
                np.asarray(x0),
                method="COBYLA",
                bounds=tuple((0.0, 1.0) for _ in free),
                constraints=({"type": "ineq", "fun": constraint},),
                options={"maxiter": max(max_evaluations, len(free) + 2), "tol": 1e-8, "catol": 1e-10, "rhobeg": 0.25},
            )
            stop = (
                VerticalStop.CONVERGED
                if solved.success
                else VerticalStop.CAPPED
                if len(trials) >= max_evaluations or solved.nfev >= max(max_evaluations, len(free) + 2)
                else VerticalStop.SOLVER_FAILED
            )
            message = str(solved.message)
    except _Halt as halt:
        stop, message = halt.stop, halt.stop.value

    candidates = tuple(candidate for candidate in trials.values() if candidate is not None)
    if len(trials) != len(candidates):
        message += f"; {len(trials) - len(candidates)} editable profiles could not be materialised"
    shortlist: dict[RevisionRef, VerticalProfile] = {}
    for _, candidate in sorted(
        ((c.score, c) for c in candidates if c.score is not None),
        key=lambda pair: (pair[0], pair[1].level_shift_m, pair[1].grade_change),
    ):
        if min(_slacks(candidate)) >= 0:
            shortlist.setdefault(candidate.profile.level_model, candidate.profile)

    rechecks: list[CorridorCheck] = []

    def verify(geometry: AlignmentGeometry) -> Evidence:
        if criteria is None:
            return assess(geometry)
        report = criteria.evaluate(geometry)
        rechecks.append(report)
        status = report.status
        check = (criteria.rule, status)
        if status is not RuleStatus.PASS:
            return Evidence(geometry.profile.level_model, scope.basis, (check,), ())
        row = assess(geometry)
        if type(row) is not Evidence or type(row.checks) is not tuple:
            raise TypeError("Expected immutable downstream evidence")
        return replace(row, checks=(check, *row.checks))

    scan = None
    if shortlist:
        scan = search_profiles(
            baseline,
            tuple(shortlist.values()),
            limits,
            scope,
            verify,
            budget=assessment_budget,
            cancelled=stop_requested,
        )
    return VerticalOptimisation(stop, message, len(trials), candidates, scan, perf_counter() - started, tuple(rechecks))
