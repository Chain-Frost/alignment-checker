"""Finite refined route checks with independent strip intersection."""

from dataclasses import replace
from math import tau

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scan, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain
from alignment_checker.routes import Route, Waypoint, screen_routes


def _r(name: str) -> RevisionRef:
    return RevisionRef("p", name, "1")


FRAME, GEOM, FOOT = map(_r, ("frame", "geometry", "footprint"))
COST = Objective("score", "1")
SCOPE = Scope(_r("case"), (GEOM, FOOT), (COST,))
START = Waypoint(0, Approach.FROM_HIGHER_S, 0, 0, tau, 4, 0)


def _route(name: str, family: str, y: float, a: float, b: float) -> Route:
    domain = AlignmentDomain(_r(name), FRAME, 10)
    plan = HorizontalAlignment(domain, (HorizontalElement("leg", HorizontalKind.TANGENT, 0, 10, 0, y, 0),), 0, 0)
    return Route(family, plan, (a, b))


ROUTES = (
    _route("a", "south", 0, 0, 1),
    _route("b", "south", 1, 1, 0),
    _route("c", "north", 3, 8, 9),
    _route("d", "north", 2, 10, 12),
)


def _audit(plan: HorizontalAlignment) -> Evidence:
    (element,) = plan.elements
    y = element.north_m
    # Strip spans [0,10]. Exclusion at 4.9 to 5.1 m spans y=0.4 to 0.6 m.
    overlap = min(y + 0.5, 0.6) > max(y - 0.5, 0.4)
    status = RuleStatus.FAIL if overlap else RuleStatus.PASS
    return Evidence(plan.domain.ref, SCOPE.basis, ((FOOT, status),), (Interval(COST, y, y),))


def _scan(routes: tuple[Route, ...], budget: int = 4, *, missing: bool = False) -> Scan:
    def evaluate(plan: HorizontalAlignment) -> Evidence:
        row = _audit(plan)
        return replace(row, checks=()) if missing else row

    return screen_routes(
        routes,
        SCOPE,
        evaluate,
        geometry_rule=GEOM,
        footprint_rule=FOOT,
        frame=FRAME,
        waypoints=(START,),
        max_abs_curvature_per_m=0.1,
        budget=budget,
    )


def test_family_refinement() -> None:
    """Recheck all four paths, including the deceptively low proxy score."""
    scan = _scan(ROUTES)
    assert scan.order == tuple(map(_r, "bcad"))
    assert scan.frontier == (_r("d"),)
    assert scan.stop is Stop.COMPLETE
    limited = _scan(tuple(reversed(ROUTES)), 2)
    assert limited.order == scan.order
    assert limited.frontier == (_r("c"),)
    assert limited.stop is Stop.CAPPED
    unresolved = _scan(ROUTES, missing=True)
    assert not unresolved.frontier
    assert not unresolved.all_failed


def test_plan_violations() -> None:
    """Detect a waypoint miss, tangent error and excessive end curvature."""
    original = ROUTES[0]
    plan = original.plan
    (e,) = plan.elements
    for wrong in (
        replace(e, north_m=4.01),
        replace(e, heading_rad=0.01),
        replace(e, kind=HorizontalKind.CLOTHOID, end_curvature_per_m=0.11),
    ):
        bad = replace(original, plan=replace(plan, elements=(wrong,)))
        assert _scan((bad,)).evaluated[0].checks == ((GEOM, RuleStatus.FAIL),)
    assert not replace(START, station_m=11).matches(plan)
    with pytest.raises(ValueError, match="duplicate"):
        _scan((original, original))
    with pytest.raises(ValueError, match="resolution"):
        _scan((original, replace(ROUTES[1], estimates=(1, 2, 3))))


def test_cancelled_invalid_controls() -> None:
    """Cancellation must not suppress malformed mandatory waypoint errors."""
    with pytest.raises(ValueError, match="mandatory waypoints"):
        screen_routes(
            ROUTES,
            SCOPE,
            _audit,
            geometry_rule=GEOM,
            footprint_rule=FOOT,
            frame=FRAME,
            waypoints=(),
            max_abs_curvature_per_m=1,
            budget=1,
            cancelled=lambda: True,
        )
