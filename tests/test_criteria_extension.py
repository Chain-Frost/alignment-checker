"""End-to-end controls for mapped curves and adaptive criteria assessment."""

from dataclasses import replace

import numpy as np
from corridor_control import FRAME, ref
from shapely import Polygon
from test_adaptive_criteria import _depression  # pyright: ignore[reportPrivateUsage]
from test_corridor_criteria import BASE, GROUND, policy

from alignment_checker.adaptive_criteria import AdaptiveCriteria
from alignment_checker.conditions import Condition
from alignment_checker.contracts import RuleStatus
from alignment_checker.criteria_zones import CriteriaMap, CurveRefinement, ZoneClass
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.review import Terrain
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain import RasterGrid, RasterTile

ADAPTIVE = AdaptiveCriteria(max_station_spacing_m=25, interpolation_tolerance_m=1e-8, max_stations=257, max_depth=10)


def test_hidden_band_and_budget() -> None:
    """An eligible endpoint-only proposal becomes ineligible after true midpoint sampling."""
    gate = replace(policy(Condition(min_height_m=1.5)), terrain=_depression(50))
    assert gate.evaluate(BASE).status is RuleStatus.PASS
    refined = replace(gate, adaptive=ADAPTIVE).evaluate(BASE)
    assert refined.status is RuleStatus.FAIL, refined.issues
    assert any(row.station_m == 50 and row.context.height_m == 2 and not row.result.eligible for row in refined.checks)
    capped = replace(gate, adaptive=replace(ADAPTIVE, max_stations=2)).evaluate(BASE)
    assert capped.status is RuleStatus.UNVERIFIED
    assert any("budget" in issue for issue in capped.issues)


def test_curve_and_adaptive_screen() -> None:
    """A 100 m radius arc reaches a restrictive polygon away from its chord."""
    shape = (101, 121)
    tile = RasterTile(ref("padded"), 0, 0, np.full(shape, 10.0), np.ones(shape, dtype=np.bool_))
    surface = replace(GROUND.regional, grid=RasterGrid(*shape, (-10, -10), (1, 0), (0, 1)), tiles=(tile,))
    part = HorizontalElement("arc", HorizontalKind.ARC, 0, 100, 0, 0, 0, 0.01, 0.01)
    geometry = replace(BASE, plan=replace(BASE.plan, elements=(part,)))
    area = Polygon([(-5, -5), (105, -5), (105, 60), (-5, 60)])
    contact = Polygon([(47, 12), (49, 12), (49, 13), (47, 13)])
    geology = CriteriaMap(
        FramedPolygon(ref("survey"), FRAME, area),
        (
            ZoneClass("base", FramedPolygon(ref("base"), FRAME, area)),
            ZoneClass("rock", FramedPolygon(ref("rock"), FRAME, contact)),
        ),
        curve_refinement=CurveRefinement(
            max_chord_error_m=0.1, max_station_span_m=10, evaluation_error_m=1e-9, max_panels=64
        ),
    )
    gate = replace(policy(Condition(geology="rock")), terrain=Terrain(surface), geology=geology, adaptive=ADAPTIVE)
    assert gate.evaluate(BASE).status is RuleStatus.PASS
    result = gate.evaluate(geometry)
    assert result.status is RuleStatus.FAIL, result.issues
    assert any(
        row.station_m == 50 and row.context.geology == "rock" and not row.result.eligible for row in result.checks
    )
    # The first panel overlaps this polygon, but the actual arc misses it.
    near = Polygon([(0.001, 0.009), (0.002, 0.009), (0.002, 0.010), (0.001, 0.010)])
    uncertain = replace(
        geology, classes=(geology.classes[0], ZoneClass("rock", FramedPolygon(ref("near"), FRAME, near)))
    )
    screened = replace(gate, geology=uncertain).evaluate(geometry)
    assert screened.status is RuleStatus.UNVERIFIED
    assert any(not row.confirmed and not row.result.eligible for row in screened.checks)
