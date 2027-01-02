"""Coordinate route proposals, bounded profile edits and fresh corridor assessment."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from alignment_checker._validation import finite_number
from alignment_checker.assessment import Evidence, Scan, Scope, Stop, frontier, reassess
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.project import SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.routes import Route, Waypoint, accepts_plan, ranked_plans
from alignment_checker.vertical_opt import VerticalOptimisation, VerticalStop, optimise_vertical

if TYPE_CHECKING:
    from alignment_checker.corridor_criteria import CorridorCriteria


@dataclass(frozen=True, slots=True)
class CorridorControls:
    """Route-specific engineering controls and bounded vertical edits."""

    baseline: AlignmentGeometry
    waypoints: tuple[Waypoint, ...]
    limits: ProfileLimits
    level_shift_bounds_m: tuple[float, float]
    grade_change_bounds: tuple[float, float] = (0.0, 0.0)
    seeds: tuple[tuple[float, float], ...] = ()


@dataclass(frozen=True, slots=True)
class RouteAssessment:
    """Keep the independent plan check separate from vertical termination."""

    plan: RevisionRef
    geometry: RuleStatus
    vertical: VerticalOptimisation | None


@dataclass(frozen=True, slots=True)
class JointResult:
    """Report the outer loop separately from each solver and assessment budget."""

    scope: Scope
    order: tuple[RevisionRef, ...]
    stop: Stop
    attempts: tuple[RouteAssessment, ...]
    frontier: tuple[RevisionRef, ...]


def search_corridors(
    routes: tuple[Route, ...],
    scope: Scope,
    controls: Callable[[HorizontalAlignment], CorridorControls],
    proposal: Callable[[AlignmentGeometry], float],
    assess: Callable[[AlignmentGeometry], Evidence],
    *,
    frame: RevisionRef,
    plan_rule: RevisionRef,
    profile_rule: RevisionRef,
    footprint_rule: RevisionRef,
    haul_rule: RevisionRef,
    max_abs_curvature_per_m: float,
    route_budget: int,
    evaluations_per_route: int,
    assessments_per_route: int,
    cancelled: Callable[[], bool] | None = None,
    criteria: CorridorCriteria | None = None,
) -> JointResult:
    """Search profile edits within each selected horizontal alternative.

    Parameters
    ----------
    routes, scope : tuple of Route, Scope
        Generated alternatives and one pinned comparison basis.
    controls : callable
        Resolve plan-specific stationing, locks and initial source profile.
        Each source level revision must identify one plan only.
    proposal : callable
        Scalar minimisation proxy, independent of final eligibility.
    assess : callable
        Rebuild engineering evidence including the full footprint and haul
        allocation for each shortlisted geometry. Key it by level revision.
        The coordinator supplies the plan and profile rule outcomes.
    frame, plan_rule, profile_rule, footprint_rule, haul_rule : RevisionRef
        Common ground frame and distinct applicable hard rules.
    max_abs_curvature_per_m : float
        Uniform curvature magnitude limit.
    route_budget, evaluations_per_route, assessments_per_route : int
        Positive caps on plans and per-plan proposal and assessment calls.
    criteria : CorridorCriteria, optional
        Resolve and enforce candidate-specific limits during proposal and reassessment.
    cancelled : callable, optional
        Cooperative stop checked at plan and candidate boundaries.

    Returns
    -------
    JointResult
        Eligible non-dominated level revisions across completed assessments.
        Outer completion does not imply convergence or exhaustive search.
    """
    rules = (plan_rule, profile_rule, footprint_rule, haul_rule)
    if len(set(rules)) != 4 or not set(rules) <= set(scope.required):
        raise ValueError("Distinct plan, profile, footprint and haul rules are required")
    if criteria is not None and (criteria.rule in rules or criteria.rule not in scope.required):
        raise ValueError("Require a distinct mandatory corridor criteria rule")
    if frame.project_id != scope.basis.project_id:
        raise ValueError("Frame outside comparison project")
    if any(type(b) is not int or b <= 0 for b in (route_budget, evaluations_per_route, assessments_per_route)):
        raise ValueError("Budgets must be positive integers")
    if finite_number(max_abs_curvature_per_m, "curvature") < 0:
        raise ValueError("Invalid curvature limit")
    plans = ranked_plans(routes, frame)
    attempts: list[RouteAssessment] = []
    completed: list[Evidence] = []
    levels: set[RevisionRef] = set()
    common_frame: SpatialContext | None = None
    stop = Stop.COMPLETE

    def verify(candidate: AlignmentGeometry) -> Evidence:
        row = assess(candidate)
        if type(row) is not Evidence or type(row.checks) is not tuple:
            raise TypeError("Expected immutable corridor evidence")
        return replace(row, checks=((plan_rule, RuleStatus.PASS), *row.checks))

    for plan in plans:
        if len(attempts) == route_budget:
            stop = Stop.CAPPED
            break
        if cancelled is not None and cancelled():
            stop = Stop.CANCELLED
            break
        ref = plan.domain.ref
        control = controls(plan)
        initial = control.baseline
        if initial.plan != plan or control.limits.rule != profile_rule:
            raise ValueError("Controls do not match the proposed plan or profile rule")
        _, resolved = initial.project.resolve(EngineeringLocation(ref, frame, 0))
        if common_frame is None:
            common_frame = resolved
        elif resolved != common_frame:
            raise ValueError("Conflicting definitions for the comparison frame")
        if initial.profile.level_model in levels:
            raise ValueError("A level revision cannot identify multiple plans")
        levels.add(initial.profile.level_model)
        if not accepts_plan(plan, control.waypoints, max_abs_curvature_per_m):
            attempts.append(RouteAssessment(ref, RuleStatus.FAIL, None))
            continue
        run = optimise_vertical(
            initial,
            control.limits,
            scope,
            proposal,
            verify,
            level_shift_bounds_m=control.level_shift_bounds_m,
            grade_change_bounds=control.grade_change_bounds,
            seeds=control.seeds,
            max_evaluations=evaluations_per_route,
            assessment_budget=assessments_per_route,
            cancelled=cancelled,
            criteria=criteria,
        )
        attempts.append(RouteAssessment(ref, RuleStatus.PASS, run))
        if run.scan is not None:
            completed.extend(run.scan.evaluated)
        if run.stop is VerticalStop.CANCELLED or (run.scan is not None and run.scan.stop is Stop.CANCELLED):
            stop = Stop.CANCELLED
            break
    return JointResult(
        scope, tuple(p.domain.ref for p in plans), stop, tuple(attempts), frontier(scope, tuple(completed))
    )


def verify_catalogue(
    scope: Scope, inventory: tuple[RevisionRef, ...], submitted: Scan, evaluate: Callable[[RevisionRef], Evidence]
) -> bool:
    """Check a finite complete claim by independent exact replay.

    Compare the external inventory with the reported order, all rule and
    objective records, and the complete non-dominated set. The verifier
    requires exact replay on this basis, with no unresolved alternatives.
    Neither solver convergence nor continuous optimality is certified.
    """
    if (
        submitted.scope != scope
        or submitted.stop is not Stop.COMPLETE
        or type(inventory) is not tuple
        or not inventory
        or any(type(r) is not RevisionRef or r.project_id != scope.basis.project_id for r in inventory)
        or len(set(inventory)) != len(inventory)
        or len(submitted.order) != len(inventory)
        or set(submitted.order) != set(inventory)
        or type(submitted.budget) is not int
        or submitted.budget < len(inventory)
        or (submitted.seed is not None and type(submitted.seed) is not int)
        or tuple(e.candidate for e in submitted.evaluated) != submitted.order
    ):
        return False
    replay = reassess(scope, inventory, evaluate, budget=len(inventory), seed=submitted.seed)
    return (
        replay.order == submitted.order
        and replay.evaluated == submitted.evaluated
        and replay.frontier == submitted.frontier
        and all(e.status(scope) is not RuleStatus.UNVERIFIED for e in replay.evaluated)
    )
