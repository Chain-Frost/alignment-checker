"""Measure authored retaining footprints and account for separate structural items."""

from dataclasses import replace

import pytest
from corridor_control import FRAME, ROAD, STAGE, model_for, ref, round_trip, section_at
from shapely import Polygon

from alignment_checker.contracts import EngineeringLocation, RuleStatus
from alignment_checker.corridor import assess_reach
from alignment_checker.earthworks import EarthworksReach, QuantityKey
from alignment_checker.formation import HeightCondition, Side, StationSpan
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.retaining import RetainingWall, WallCourse, measure_retaining_wall
from alignment_checker.sections import QuantityScope
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.structures import StructureKind, account_replacements
from alignment_checker.sweep import SweepStop, assess_sweep_exclusions

_WALL = RetainingWall(
    ref("wall event"),
    ref("wall"),
    EngineeringLocation(ROAD, FRAME.ref, 4),
    StationSpan(4, 8, False),
    Side.LEFT,
    FRAME.vertical_datum,
    STAGE,
    ref("case"),
    ref("wall criteria"),
    ref("wall footprint"),
    WallCourse(3, 3.5, 10, 13, QuantityScope(ref("stem"), ref("cast concrete")), ref("stem measurement")),
    WallCourse(2, 4, 9.5, 10, QuantityScope(ref("footing"), ref("cast concrete")), ref("footing measurement")),
)
_LAYER = QuantityKey(ref("base"), ref("placed"), HeightCondition.FILL, True)
_FILL = QuantityKey(ref("fill"), ref("compacted"), HeightCondition.FILL, False)


@pytest.mark.parametrize("side", tuple(Side))
def test_wall_prism_union_and_footing_only_exclusion(side: Side) -> None:
    """The geometry includes the footing's extra lateral extent on either side."""
    geom = round_trip().geometry
    result = measure_retaining_wall(
        geom.project, geom.plan, replace(_WALL, side=side), area_gap_limit_m2=0, max_panels=1
    )
    assert result.status is RuleStatus.PASS
    assert result.footprint is not None
    assert result.snapshot == geom.project.ref
    assert result.footprint.frame == FRAME
    assert result.footprint.area_gap_m2 == 0
    (panel,) = result.footprint.panels
    assert panel.inner is not None
    y0, y1 = (2, 4) if side is Side.LEFT else (-4, -2)
    footprint = Polygon(((4, y0), (8, y0), (8, y1), (4, y1)))
    assert panel.inner.geometry.equals(footprint)
    assert panel.outer.geometry.equals(footprint)
    stem, footing = (Polygon([(point.u_m, point.z_m) for point in ring]) for ring in result.rings)
    assert not stem.relate_pattern(footing, "T********")
    assert (stem.area, footing.area) == pytest.approx((1.5, 1), abs=1e-9, rel=0)
    assert [item.volume_m3 for item in result.volumes] == pytest.approx((6, 4), abs=1e-9, rel=0)
    assert [item.item for item in result.volumes] == [ref("stem"), ref("footing")]
    y = 2.25 if side is Side.LEFT else -2.5
    exclusion = FramedPolygon(ref("footing exclusion"), FRAME, Polygon(((5, y), (6, y), (6, y + 0.25), (5, y + 0.25))))
    index = ExclusionIndex(
        FramedPolygon(ref("coverage"), FRAME, Polygon(((0, -10), (10, -10), (10, 10), (0, 10)))), (exclusion,)
    )
    hits = assess_sweep_exclusions(result.footprint, index, ExclusionContact.POSITIVE_AREA)
    assert hits.status is RuleStatus.FAIL
    assert hits.definite_hits == (exclusion.ref,)


def test_explicit_displacement_reconciles_baseline_without_double_counting() -> None:
    """Only an independently partitioned layer is displaced by the two wall items."""
    record = round_trip()
    geom = record.geometry
    wall = measure_retaining_wall(geom.project, geom.plan, _WALL, area_gap_limit_m2=0, max_panels=1)
    event = wall.replacement_event((_LAYER,))
    assert event.displaced_keys == (_LAYER,)
    assert event.kind is StructureKind.RETAINING_WALL
    reaches: list[EarthworksReach] = []
    for low, high in ((0, 4), (4, 8), (8, 10)):
        assessed = assess_reach(
            geom,
            model_for(),
            (section_at(record, low, Approach.FROM_HIGHER_S), section_at(record, high, Approach.FROM_LOWER_S)),
            zones=(),
            owner=ref("embankment"),
            envelope=ref(f"baseline {low}"),
            max_candidates=4,
            area_tolerance_m2=1e-9,
        )
        assert assessed.quantities is not None
        reaches.append(assessed.quantities)
    ledger = account_replacements(tuple(reaches), (event,), start_m=0, end_m=10)
    assert {x.key: x.volume_m3 for x in ledger.baseline} == pytest.approx({_FILL: 60, _LAYER: 10}, abs=1e-9, rel=0)
    assert {x.key: x.volume_m3 for x in ledger.retained} == pytest.approx({_FILL: 60, _LAYER: 6}, abs=1e-9, rel=0)
    assert {x.key: x.volume_m3 for x in ledger.displaced} == pytest.approx({_LAYER: 4}, abs=1e-9, rel=0)
    assert ledger.events == (event,)
    with pytest.raises(ValueError, match="event boundary"):
        account_replacements(tuple(reaches), (replace(event, span=StationSpan(4, 7, False)),), start_m=0, end_m=10)


def test_invalid_geometry_and_unresolved_footprint_are_withheld() -> None:
    """Reject invalid authored supports and withhold ownership on unsupported or unresolved sweeps."""
    geom = round_trip().geometry
    with pytest.raises(ValueError, match="seated"):
        replace(_WALL, stem=replace(_WALL.stem, bottom_m=9.75))
    with pytest.raises(ValueError, match="vertical datum"):
        measure_retaining_wall(
            geom.project, geom.plan, replace(_WALL, vertical_datum="wrong datum"), area_gap_limit_m2=0, max_panels=1
        )
    with pytest.raises(ValueError, match="separately owned"):
        replace(_WALL, stem=replace(_WALL.stem, quantity=_WALL.footing.quantity))

    domain = geom.plan.domain
    arc = HorizontalAlignment(
        domain, (HorizontalElement("arc", HorizontalKind.ARC, 0, 100, 0, 0, 0, 0.01, 0.01),), 0, 0
    )
    unresolved = measure_retaining_wall(geom.project, arc, _WALL, area_gap_limit_m2=0, max_panels=1)
    assert unresolved.status is RuleStatus.UNVERIFIED
    assert unresolved.footprint is None
    assert unresolved.volumes == ()
    with pytest.raises(ValueError, match="resolved wall"):
        unresolved.replacement_event((_LAYER,))

    rotated = HorizontalAlignment(
        domain, (HorizontalElement("tangent", HorizontalKind.TANGENT, 0, 100, 0, 0, 0.3),), 0, 0
    )
    capped = measure_retaining_wall(geom.project, rotated, _WALL, area_gap_limit_m2=0, max_panels=1)
    assert capped.status is RuleStatus.UNVERIFIED
    assert capped.footprint is not None
    assert capped.footprint.stop is SweepStop.PANEL_LIMIT
    assert capped.volumes == ()
    converged = measure_retaining_wall(geom.project, rotated, _WALL, area_gap_limit_m2=1e-9, max_panels=1)
    assert converged.status is RuleStatus.PASS
    assert [item.volume_m3 for item in converged.volumes] == pytest.approx((6, 4), abs=1e-9, rel=0)
