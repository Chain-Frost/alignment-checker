"""Coordinate bounded local plan and profile edits with independent assessment."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from alignment_checker.assessment import Evidence, Scope, Stop, frontier
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.geometry import ReferenceKind
from alignment_checker.local_plan import (
    LocalPlanOption,
    LocalPlanProblem,
    LocalPlanStatus,
    LocalPlanTrial,
    scan_local_plan,
)
from alignment_checker.local_vertical import LocalInterval, LocalSearch, search_local_profiles
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.project import SpatialContext
from alignment_checker.provider import AlignmentGeometry


@dataclass(frozen=True, slots=True)
class JointLocalControls:
    """Bind a source profile, edit intervals and limits to one revised plan.

    Intervals and level locks use canonical metres on the proposed plan.
    Resolve their stationing and prepare the source partition before returning
    the binding. Give each source level model a plan-specific revision.
    """

    baseline: AlignmentGeometry
    intervals: tuple[LocalInterval, ...]
    limits: ProfileLimits


@dataclass(frozen=True, slots=True)
class JointLocalAttempt:
    """Preserve the plan outcome, binding and any attempted profile trials."""

    plan: LocalPlanTrial
    controls: JointLocalControls | None = None
    profiles: LocalSearch | None = None


@dataclass(frozen=True, slots=True)
class JointLocalSearch:
    """Retain attempted plans and one frontier on the common assessment basis."""

    scope: Scope
    plan_catalogue_size: int
    plan_budget: int
    profile_budget: int
    stop: Stop
    attempts: tuple[JointLocalAttempt, ...]
    frontier: tuple[RevisionRef, ...]


def search_joint_local(
    problem: LocalPlanProblem,
    options: tuple[LocalPlanOption, ...],
    scope: Scope,
    bind: Callable[[LocalPlanTrial], JointLocalControls | None],
    assess: Callable[[AlignmentGeometry], Evidence],
    *,
    plan_rule: RevisionRef,
    profile_rule: RevisionRef,
    footprint_rule: RevisionRef,
    plan_budget: int,
    profile_budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> JointLocalSearch:
    """Screen a bounded, plan-dependent catalogue of local profile edits.

    Parameters
    ----------
    problem, options
        Parent geometry, hard splice controls and ordered connector catalogue.
    scope
        One approved comparison basis for all assessments.
    bind
        Resolve each geometrically verified plan into an explicit new source
        profile and plan-specific stations, including locks. Return None
        when the mapping or required binding evidence is unresolved.
    assess
        Independently recompute all remaining applicable rules and objectives
        on the full candidate. Supply the selected-treatment footprint
        outcome and any other required project evidence, keyed by level
        revision. The coordinator supplies the two geometry outcomes.
    plan_rule, profile_rule, footprint_rule
        Distinct mandatory rules within the common comparison scope.
    plan_budget, profile_budget
        Positive global caps on attempted plans and profile combinations.
        Rejected attempts use the budget for their respective stage.
        Processing follows plan order, then per-plan Cartesian order.
    cancelled
        Optional cooperative check before each plan and profile trial.

    Returns
    -------
    JointLocalSearch
        A complete stop means the declared options were processed. Missing
        bindings and unverified assessments may remain. The frontier only
        ranks eligible assessments completed on this basis.
    """
    rules = {plan_rule, profile_rule, footprint_rule}
    if len(rules) != 3 or not rules <= set(scope.required):
        raise ValueError("Require distinct mandatory plan, profile and footprint rules")
    if type(problem) is not LocalPlanProblem or problem.run.project_id != scope.basis.project_id:
        raise ValueError("Plan problem outside the comparison project")
    if any(type(budget) is not int or budget < 1 for budget in (plan_budget, profile_budget)):
        raise ValueError("Expected positive integer budgets")
    if type(options) is not tuple or not options or any(type(option) is not LocalPlanOption for option in options):
        raise ValueError("Expected a nonempty immutable option catalogue")
    if len({option.option_id for option in options}) != len(options):
        raise ValueError("Option identifiers must be distinct")

    attempts: list[JointLocalAttempt] = []
    completed: list[Evidence] = []
    reserved_levels: set[RevisionRef] = set()
    source_plane: tuple[SpatialContext, ReferenceKind, str] | None = None
    stop = Stop.COMPLETE

    def verify(candidate: AlignmentGeometry) -> Evidence:
        if candidate.profile.level_model in reserved_levels:
            raise ValueError("A level revision cannot identify multiple plans")
        row = assess(candidate)
        if type(row) is not Evidence or type(row.checks) is not tuple:
            raise TypeError("Expected immutable engineering evidence")
        return replace(row, checks=((plan_rule, RuleStatus.PASS), *row.checks))

    for option in options:
        remaining = profile_budget - len(completed)
        if len(attempts) == plan_budget or remaining == 0:
            stop = Stop.CAPPED
            break
        if cancelled is not None and cancelled():
            stop = Stop.CANCELLED
            break
        trial = scan_local_plan(problem, (option,), budget=1).trials[0]
        plan = trial.plan
        if trial.status is not LocalPlanStatus.VERIFIED or plan is None:
            attempts.append(JointLocalAttempt(trial))
            continue
        control = bind(trial)
        if control is None:
            attempts.append(JointLocalAttempt(trial))
            continue
        baseline = control.baseline
        if baseline.plan != plan or control.limits.rule != profile_rule:
            raise ValueError("Controls must bind the exact proposed plan and profile rule")
        _, frame = baseline.project.resolve(EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, 0))
        profile = baseline.profile
        plane = frame, profile.kind, profile.component_id
        if source_plane is None:
            source_plane = plane
        elif source_plane != plane:
            raise ValueError("Conflicting comparison frame or physical profile reference")
        if profile.level_model in reserved_levels:
            raise ValueError("A level revision cannot identify multiple plans")
        run = search_local_profiles(
            baseline, control.intervals, control.limits, scope, verify, budget=remaining, cancelled=cancelled
        )
        levels = {item.revision for item in run.trials}
        if levels & reserved_levels:
            raise ValueError("A level revision cannot identify multiple plans")
        reserved_levels.update(levels)
        reserved_levels.add(profile.level_model)
        attempts.append(JointLocalAttempt(trial, control, run))
        completed.extend(run.scan.evaluated)
        if run.scan.stop is not Stop.COMPLETE:
            stop = run.scan.stop
            break

    return JointLocalSearch(
        scope, len(options), plan_budget, profile_budget, stop, tuple(attempts), frontier(scope, tuple(completed))
    )
