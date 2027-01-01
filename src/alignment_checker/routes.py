"""Diversify coarse-to-fine route proposals before independent screening."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from math import hypot, pi, remainder, tau

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.assessment import Evidence, Scan, Scope, reassess
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, principal_heading


@dataclass(frozen=True, slots=True)
class Waypoint:
    """Required world position and tangent on a canonical approach."""

    station_m: float
    approach: Approach
    east_m: float
    north_m: float
    heading_rad: float
    radius_m: float
    angular_tolerance_rad: float

    def __post_init__(self) -> None:
        """Check explicit positional and angular limits."""
        finite_number(self.east_m, "east_m")
        finite_number(self.north_m, "north_m")
        finite_number(self.heading_rad, "heading_rad")
        if (
            type(self.approach) is not Approach
            or finite_number(self.station_m, "station_m") < 0
            or finite_number(self.radius_m, "radius_m") < 0
            or not 0 <= finite_number(self.angular_tolerance_rad, "angular_tolerance_rad") <= pi
        ):
            raise ValueError("Invalid waypoint constraints")

    def matches(self, plan: HorizontalAlignment) -> bool:
        """Check the constructed plan with wrapped heading residual."""
        domain = plan.domain
        if (
            self.station_m > domain.length_m
            or (self.station_m == domain.length_m and self.approach is Approach.FROM_HIGHER_S)
            or (self.station_m == 0 and self.approach is Approach.FROM_LOWER_S)
        ):
            return False
        sample = plan.evaluate(
            EngineeringLocation(domain.ref, domain.spatial_context, self.station_m), approach=self.approach
        )
        delta = sample.heading_rad - principal_heading(self.heading_rad)
        return (
            hypot(sample.east_m - self.east_m, sample.north_m - self.north_m) <= self.radius_m
            and abs(remainder(delta, tau)) <= self.angular_tolerance_rad
        )


@dataclass(frozen=True, slots=True)
class Route:
    """One refined plan with a family and increasing-resolution proxy scores."""

    family: str
    plan: HorizontalAlignment
    estimates: tuple[float, ...]

    def __post_init__(self) -> None:
        """Reject incomplete refinement records."""
        validate_identifier(self.family)
        if type(self.plan) is not HorizontalAlignment or type(self.estimates) is not tuple or len(self.estimates) < 2:
            raise ValueError("Expected a plan and at least two resolution levels")
        for score in self.estimates:
            finite_number(score, "estimate")


def ranked_plans(routes: tuple[Route, ...], frame: RevisionRef) -> tuple[HorizontalAlignment, ...]:
    """Interleave ranked route families without dropping any plan."""
    if type(routes) is not tuple or not routes or any(type(r) is not Route for r in routes):
        raise ValueError("Expected immutable route inventory")
    families: dict[str, list[Route]] = {}
    plans: dict[RevisionRef, HorizontalAlignment] = {}
    for route in routes:
        domain = route.plan.domain
        if domain.spatial_context != frame or len(route.estimates) != len(routes[0].estimates) or domain.ref in plans:
            raise ValueError("Incompatible frame, duplicate plan or different resolution levels")
        plans[domain.ref] = route.plan
        families.setdefault(route.family, []).append(route)
    # Each finer estimate reranks its family, with coarser scores breaking ties.
    for group in families.values():
        group.sort(key=lambda r: (r.estimates[::-1], r.plan.domain.ref.entity_id, r.plan.domain.ref.revision_id))
    ranked = sorted(families, key=lambda f: (min(r.estimates[0] for r in families[f]), f))
    interleaved = sorted(
        (i, rank, r.plan.domain.ref) for rank, f in enumerate(ranked) for i, r in enumerate(families[f])
    )
    order = tuple(ref for _, _, ref in interleaved)

    return tuple(plans[ref] for ref in order)


def _validate_limits(waypoints: tuple[Waypoint, ...], max_abs_curvature_per_m: float) -> None:
    if type(waypoints) is not tuple or not waypoints or any(type(w) is not Waypoint for w in waypoints):
        raise ValueError("Expected mandatory waypoints")
    if finite_number(max_abs_curvature_per_m, "curvature") < 0:
        raise ValueError("Invalid curvature limit")


def accepts_plan(plan: HorizontalAlignment, waypoints: tuple[Waypoint, ...], max_abs_curvature_per_m: float) -> bool:
    """Apply all mandatory position, tangent and element curvature checks."""
    _validate_limits(waypoints, max_abs_curvature_per_m)
    return not (
        any(
            max(abs(e.start_curvature_per_m), abs(e.end_curvature_per_m)) > max_abs_curvature_per_m
            for e in plan.elements
        )
        or not all(w.matches(plan) for w in waypoints)
    )


def screen_routes(
    routes: tuple[Route, ...],
    scope: Scope,
    assess: Callable[[HorizontalAlignment], Evidence],
    *,
    geometry_rule: RevisionRef,
    footprint_rule: RevisionRef,
    frame: RevisionRef,
    waypoints: tuple[Waypoint, ...],
    max_abs_curvature_per_m: float,
    budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> Scan:
    """Interleave route families, then assess actual geometry and footprint.

    Parameters
    ----------
    routes : tuple of Route
        Finite proposals with comparable proxy estimates, lower first.
    scope : Scope
        Common basis including geometry, footprint and required criteria.
    assess : callable
        Resolve full footprint and remaining rules for each supplied plan.
    geometry_rule, footprint_rule : RevisionRef
        Distinct required checks, the latter supplied by the evaluator.
    frame : RevisionRef
        Pinned ground frame for all plans and waypoints.
    waypoints : tuple of Waypoint
        Mandatory positional and tangent constraints.
    max_abs_curvature_per_m : float
        Uniform magnitude limit over each plan element.
    cancelled : callable, optional
        Stop between complete candidate assessments.
    budget : int
        Maximum actual candidates to consider, including hard failures.

    Returns
    -------
    Scan
        Only independent results can enter the frontier. Proxy estimates
        affect assessment order alone.
    """
    if geometry_rule == footprint_rule or geometry_rule not in scope.required or footprint_rule not in scope.required:
        raise ValueError("Require distinct geometry and footprint rules")
    _validate_limits(waypoints, max_abs_curvature_per_m)
    plans = {plan.domain.ref: plan for plan in ranked_plans(routes, frame)}
    order = tuple(plans)

    def check(ref: RevisionRef) -> Evidence:
        plan = plans[ref]
        if not accepts_plan(plan, waypoints, max_abs_curvature_per_m):
            return Evidence(ref, scope.basis, ((geometry_rule, RuleStatus.FAIL),), ())
        fresh = assess(plan)
        if type(fresh) is not Evidence or type(fresh.checks) is not tuple:
            raise TypeError("Expected immutable assessment evidence")
        return replace(fresh, checks=((geometry_rule, RuleStatus.PASS), *fresh.checks))

    return reassess(scope, order, check, budget=budget, cancelled=cancelled)
