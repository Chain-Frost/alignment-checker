"""Reproduce the #13 changed-incumbent control without relying on the solver."""

from dataclasses import replace
from math import atan, sqrt

import pytest
from shapely import Polygon

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.project import DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.refinement import Footprint, Resolution, refine_footprints
from alignment_checker.route_opt import OffsetFamily, RouteProblem, RouteShape, generate_routes
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.sweep import SweepSection


def _ref(key: str) -> RevisionRef:
    return RevisionRef("synthetic", key, "1")


FRAME = SpatialContext(_ref("frame"), "east north", "local Z", "m", "m", DistanceBasis.GROUND)
LAND, OTHER = _ref("land"), _ref("other")
AUD = Objective("haul", "AUD")
SCOPE = Scope(_ref("basis"), (LAND, OTHER), (AUD,))
INDEX = ExclusionIndex(
    FramedPolygon(_ref("survey"), FRAME, Polygon([(-10, -15), (110, -15), (110, 15), (-10, 15)])),
    (FramedPolygon(_ref("reserve"), FRAME, Polygon([(49, -0.1), (51, -0.1), (51, 0.1), (49, 0.1)])),),
)
CONTACT = ExclusionContact.ANY_CONTACT
LEVELS = (Resolution(2, 16), Resolution(0.02, 128))
UNKNOWN = RuleStatus.UNVERIFIED
OK = RuleStatus.PASS


def _fixture(d: float) -> tuple[Evidence, Footprint]:
    p = RouteProblem(
        _ref("run"), FRAME.ref, (0, 0), (100, 0), (OffsetFamily("detour", -d, -d, RouteShape.ARC),), 0, 1, 1e-9, 1e-12
    )
    plan = generate_routes(p, lambda _: 0.0, lambda _: 0.0, budget=1).trials[0].plan
    assert plan is not None
    project = ProjectSnapshot(_ref(f"snapshot-{d}"), (FRAME,), (plan.domain,))
    parts = tuple((SweepSection(e.start_s_m, -1, 1), SweepSection(e.end_s_m, -1, 1)) for e in plan.elements)
    f = Footprint(plan.domain.ref, project, plan, _ref(f"strip-{d}"), parts)
    cost = 8 * plan.domain.length_m - 300
    return Evidence(f.candidate, SCOPE.basis, ((LAND, UNKNOWN), (OTHER, OK)), (Interval(AUD, cost, cost),)), f


def test_boundary() -> None:
    """Refine near-contact strips and prove signs using the interior circular edge."""
    offsets = (1.1171875, 1.09375, 1.1015625, 1.10546875)
    fixtures = tuple(_fixture(d) for d in offsets)
    rows = tuple(r for r, _ in fixtures)
    shapes = tuple(s for _, s in fixtures)
    result = refine_footprints(SCOPE, rows, LAND, shapes, INDEX, CONTACT, LEVELS, budget=6)
    assert result.stop is Stop.COMPLETE
    assert result.initial == rows
    assert [a.evidence.status(SCOPE) for a in result.attempts] == [OK, UNKNOWN, UNKNOWN, UNKNOWN, RuleStatus.FAIL, OK]
    assert result.eligible_frontier == (rows[2].candidate,)
    assert result.latest[3].status(SCOPE) is UNKNOWN
    for d, row in zip(offsets[:3], result.latest[:3], strict=True):
        radius = (2500 + d * d) / (4 * d)
        gap = d - 1.1 - 1 / (radius - 1 + sqrt((radius - 1) ** 2 - 1))
        assert row.status(SCOPE) is (OK if gap > 0 else RuleStatus.FAIL)
        assert row.values[0].low == pytest.approx(64 * radius * atan(d / 50) - 300, rel=0, abs=1e-9)


def test_budget_and_missing() -> None:
    """Keep untouched evidence and reject partial coverage before cancellation."""
    row, f = _fixture(1.1015625)
    missing = replace(row, candidate=_ref("missing"), checks=((LAND, UNKNOWN),))
    rows = (row, missing)
    result = refine_footprints(SCOPE, rows, LAND, (f,), INDEX, CONTACT, LEVELS, budget=1)
    assert result.stop is Stop.CAPPED
    assert len(result.attempts) == 1
    assert result.latest == rows
    assert not result.eligible_frontier
    stopped = refine_footprints(SCOPE, rows, LAND, (f,), INDEX, CONTACT, LEVELS, budget=2, cancelled=lambda: True)
    assert stopped.stop is Stop.CANCELLED
    assert not stopped.attempts
    with pytest.raises(ValueError, match="Incomplete"):
        replace(f, strips=f.strips[:-1])
    with pytest.raises(ValueError, match="Missing"):
        refine_footprints(SCOPE, rows, LAND, (), INDEX, CONTACT, LEVELS, budget=2, cancelled=lambda: True)
    with pytest.raises(ValueError, match="increase"):
        refine_footprints(SCOPE, rows, LAND, (f,), INDEX, CONTACT, LEVELS[::-1], budget=1)
