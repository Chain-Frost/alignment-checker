"""Verify affine formation event discovery against analytic controls and local sections."""

from dataclasses import replace
from fractions import Fraction
from math import pi

import pytest
from corridor_control import ASSET, DEM, FRAME, model_for, ref, round_trip, section_at
from shapely import MultiPolygon, Polygon

from alignment_checker.contracts import RuleStatus
from alignment_checker.events import (
    AffineWitness,
    EventIssue,
    EventKind,
    FormationPartition,
    PointTrack,
    ProbeTrack,
    UnresolvedEvents,
    WitnessScope,
    discover_formation_events,
)
from alignment_checker.formation import (
    HeightBand,
    HeightCondition,
    Side,
    StationSpan,
    Transition,
    TransitionKind,
    ZoneCondition,
    ZonePredicate,
    ZoneScope,
)
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.sections import SectionModel, SideLeg, SideTransition, ZoneBinding, evaluate_section
from alignment_checker.spatial import FramedPolygon
from alignment_checker.vertical import GradeLine

_CATALOGUE = ref("zones")


def _box(x0: float, y0: float, x1: float, y1: float) -> Polygon:
    return Polygon(((x0, y0), (x1, y0), (x1, y1), (x0, y1)))


def _discover(
    model: SectionModel, witnesses: tuple[AffineWitness, ...], zones: tuple[ZoneBinding, ...] = ()
) -> FormationPartition:
    return discover_formation_events(
        round_trip().geometry, model, ASSET, terrain=DEM, zone_catalogue=_CATALOGUE, witnesses=witnesses, zones=zones
    )


def test_independent_signed_thresholds_authored_events_and_rule_reversals() -> None:
    """Resolve rising left and falling right probe bands and retain coincident sources."""
    original = model_for()
    left, right = original.rules
    probe = original.probes[0]
    right_probe = replace(probe, ref=ref("right probe"), u_m=-2)
    treatment = replace(original.treatments[0], ref=ref("benched treatment"))
    rule = replace(left, condition=HeightCondition.CUT, height_band=HeightBand(2, 4, True))
    right = replace(
        right, height_probe=right_probe.ref, height_band=HeightBand(1, 3), stations=StationSpan(0, 55, False)
    )
    level = replace(left, ref=ref("left level"), condition=HeightCondition.LEVEL, height_band=None)
    transition = Transition(
        ref("treatment break"), left.treatment, treatment.ref, 25, 25, TransitionKind.ABRUPT, ref("endpoints"), None
    )
    model = replace(
        original,
        rules=(rule, right, level),
        probes=(probe, right_probe),
        treatments=(*original.treatments, treatment),
        transitions=(SideTransition(Side.LEFT, transition),),
        endpoint_policy=transition.endpoint_policy,
    )
    record = round_trip()
    profile = replace(record.geometry.profile, elements=(GradeLine("a", 0, 80, 11, 0), GradeLine("b", 80, 100, 11, 0)))
    geometry = replace(record.geometry, profile=profile)
    result = discover_formation_events(
        geometry,
        model,
        ASSET,
        terrain=DEM,
        zone_catalogue=_CATALOGUE,
        witnesses=(
            AffineWitness(
                ref("ramps"),
                WitnessScope(geometry, model, ASSET, DEM, _CATALOGUE),
                0,
                100,
                (ProbeTrack(probe.ref, (-2, 6)), ProbeTrack(right_probe.ref, (2, -6))),
            ),
        ),
        declared_stations_m=(50, 95),
    )
    # H_left=-2+0.08s, H_right=2-0.08s. Right upper threshold at 62.5 m
    # lies beyond its activation interval. Left zero meets the authored break.
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (0, 25, 37.5, 50, 55, 75, 80, 95, 100)
    assert {item.kind for item in result.events if item.s_m == 25} == {EventKind.TRANSITION, EventKind.HEIGHT_THRESHOLD}
    assert {item.source for item in result.events if item.s_m == 25 and item.kind is EventKind.HEIGHT_THRESHOLD} == {
        rule.ref,
        right.ref,
        level.ref,
    }
    assert model.rule_set in result.sources


def test_partition_threshold_matches_independent_section_treatment_checks() -> None:
    """A fill depth crossing 2 m at station 50 changes only the left treatment."""
    record = round_trip()
    profile = replace(record.geometry.profile, elements=(GradeLine("rising", 0, 100, 11, 0.02),))
    record = replace(record, geometry=replace(record.geometry, profile=profile))
    original = model_for()
    baseline = replace(original.treatments[0], legs=(SideLeg("batter", 6, -3, True),))
    wide = replace(baseline, ref=ref("wide fill"), width_m=3, legs=(SideLeg("batter", 5, -3, True),))
    left, right = original.rules
    shallow = replace(left, height_band=HeightBand(0, 2))
    deep = replace(left, ref=ref("deep left"), treatment=wide.ref, height_band=HeightBand(2, None))
    model = replace(original, treatments=(baseline, wide), rules=(shallow, deep, right))
    witness = AffineWitness(
        ref("uniform ground"),
        WitnessScope(record.geometry, model, ASSET, DEM, _CATALOGUE),
        0,
        100,
        (ProbeTrack(left.height_probe, (-1, -3)),),
    )
    result = discover_formation_events(
        record.geometry, model, ASSET, terrain=DEM, zone_catalogue=_CATALOGUE, witnesses=(witness,)
    )
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (0, 50, 100)

    for station, expected in ((49, shallow), (50, deep), (51, deep)):
        entry = section_at(record, station, Approach.FROM_HIGHER_S)
        section = evaluate_section(
            record.geometry.project,
            entry.request,
            entry.terrain,
            model,
            trace_ref=entry.trace_ref,
            zones=(),
            max_candidates=2,
        )
        assert section.result.status is RuleStatus.PASS
        assert [side.rules for side in section.result.sides] == [(expected.ref,), (right.ref,)]


def test_zone_hole_thin_island_and_survey_gap() -> None:
    """Find every entry and exit even when geographic endpoint states agree."""
    model = model_for()
    left, right = model.rules
    area = Polygon(_box(10, -3, 40, 3).exterior, (_box(20, -1, 30, 1).exterior,))
    zone = FramedPolygon(ref("zones with holes"), FRAME, MultiPolygon((area, _box(70, -1, 70.125, 1))))
    coverage = FramedPolygon(ref("fragmented survey"), FRAME, MultiPolygon((_box(0, -5, 45, 5), _box(60, -5, 100, 5))))
    binding = ZoneBinding(_CATALOGUE, zone, coverage)
    left = replace(left, zone=ZoneCondition(zone.ref, FRAME.ref, ZoneScope.CENTRELINE, ZonePredicate.STRICTLY_WITHIN))
    model = replace(model, rules=(left, right))
    witness = AffineWitness(
        ref("axis"),
        WitnessScope(round_trip().geometry, model, ASSET, DEM, _CATALOGUE),
        0,
        100,
        (ProbeTrack(left.height_probe, (-1, -1)),),
        PointTrack((0, 0), (100, 0)),
    )
    result = _discover(model, (witness,), (binding,))
    assert [event.s_m for event in result.events if event.kind is EventKind.ZONE_BOUNDARY] == [
        10,
        20,
        30,
        40,
        70,
        Fraction("70.125"),
    ]
    assert result.split_stations_m == (0, 10, 20, 30, 40, 45, 60, 70, 70.125, 100)
    assert result.status is RuleStatus.UNVERIFIED
    assert result.unresolved == (
        UnresolvedEvents(Fraction(45), Fraction(60), EventIssue.INCOMPLETE_ZONE_COVERAGE, left.ref),
    )


@pytest.mark.parametrize("direction", [1, -1])
def test_grazing_collinear_and_probe_only_contacts(direction: int) -> None:
    """Retain a vertex touch and boundary run in either track direction."""
    model = model_for()
    left, right = model.rules
    y = 2 * direction
    shapes = MultiPolygon((Polygon(((5, y), (6, 2 * y), (4, 2 * y))), _box(20, min(y, 2 * y), 25, max(y, 2 * y))))
    zone = FramedPolygon(ref("edge contacts"), FRAME, shapes)
    coverage = FramedPolygon(ref("survey"), FRAME, _box(0, -4, 100, 4))
    binding = ZoneBinding(_CATALOGUE, zone, coverage)
    probe = replace(model.probes[0], ref=ref("left offset"), u_m=2)
    left = replace(
        left,
        height_probe=probe.ref,
        zone=ZoneCondition(zone.ref, FRAME.ref, ZoneScope.SIDE_PROBE, ZonePredicate.INTERSECTS_INCLUDING_BOUNDARY),
    )
    geometry = round_trip().geometry
    if direction > 0:
        start, end = (0, 2), (100, 2)
        expected = [5, 20, 25]
    else:
        start, end = (100, -2), (0, -2)
        plan = replace(geometry.plan, elements=(HorizontalElement("west", HorizontalKind.TANGENT, 0, 100, 100, 0, pi),))
        geometry = replace(geometry, plan=plan)
        expected = [75, 80, 95]
    model = replace(model, probes=(*model.probes, probe), rules=(left, right))
    witness = AffineWitness(
        ref("offset track"),
        WitnessScope(geometry, model, ASSET, DEM, _CATALOGUE),
        0,
        100,
        (ProbeTrack(probe.ref, (-1, -1), PointTrack(start, end)), ProbeTrack(right.height_probe, (-1, -1))),
    )
    partition = discover_formation_events(
        geometry,
        model,
        ASSET,
        terrain=DEM,
        zone_catalogue=_CATALOGUE,
        witnesses=(witness,),
        zones=(binding,),
    )
    assert partition.status is RuleStatus.PASS
    assert [event.s_m for event in partition.events if event.kind is EventKind.ZONE_BOUNDARY] == expected


def test_unrepresentable_roots_are_distinct_and_never_snapped() -> None:
    """Detect and retain the exact root at 100/3 m."""
    model = model_for()
    left, right = model.rules
    witness = AffineWitness(
        ref("rational"),
        WitnessScope(round_trip().geometry, model, ASSET, DEM, _CATALOGUE),
        0,
        100,
        (ProbeTrack(left.height_probe, (-1, 2)),),
    )
    partition = _discover(model, (witness,))
    assert partition.status is RuleStatus.UNVERIFIED
    assert partition.exact_stations_m == (Fraction(0), Fraction(100, 3), Fraction(100))
    assert set(partition.unresolved) == {
        UnresolvedEvents(Fraction(100, 3), Fraction(100, 3), EventIssue.UNREPRESENTABLE_STATION, rule.ref)
        for rule in (left, right)
    }
    with pytest.raises(ValueError, match="unrepresentable"):
        _ = partition.split_stations_m


def test_unknowns_and_discontinuous_witness_limits() -> None:
    """Mark missing spans and unsupported zone dependencies independently."""
    model = model_for()
    left, right = model.rules
    zone = ref("unknown zone")
    left = replace(left, zone=ZoneCondition(zone, FRAME.ref, ZoneScope.SWEPT_FOOTPRINT, ZonePredicate.COVERED_BY))
    right = replace(right, zone=ZoneCondition(zone, FRAME.ref, ZoneScope.CENTRELINE, ZonePredicate.COVERED_BY))
    scope = replace(model, rules=(left, right))
    basis = WitnessScope(round_trip().geometry, scope, ASSET, DEM, _CATALOGUE)
    a = AffineWitness(ref("below"), basis, 0, 25, (ProbeTrack(left.height_probe, (-1, -1)),))
    b = AffineWitness(ref("above"), basis, 25, 50, (ProbeTrack(left.height_probe, (1, 1)),))
    result = _discover(scope, (a, b))
    assert result.status is RuleStatus.UNVERIFIED
    assert result.split_stations_m == (0, 25, 50, 100)
    assert not any(event.kind is EventKind.HEIGHT_THRESHOLD for event in result.events)
    assert {item.issue for item in result.unresolved} == {
        EventIssue.MISSING_HEIGHT,
        EventIssue.MISSING_ZONE,
        EventIssue.UNSUPPORTED_ZONE_SCOPE,
    }
    assert UnresolvedEvents(Fraction(50), Fraction(100), EventIssue.MISSING_HEIGHT, left.ref) in result.unresolved
    with pytest.raises(ValueError, match="nonoverlapping"):
        _discover(scope, (a, replace(b, start_m=20)))
    binding = ZoneBinding(
        _CATALOGUE,
        FramedPolygon(zone, FRAME, _box(0, 0, 10, 10)),
        FramedPolygon(ref("survey"), FRAME, _box(0, 0, 100, 100)),
    )
    assert EventIssue.MISSING_POINT_TRACK in {item.issue for item in _discover(scope, (a, b), (binding,)).unresolved}
    with pytest.raises(ValueError, match="requested catalogue"):
        _discover(scope, (a, b), (replace(binding, catalogue=ref("other catalogue")),))


def test_witness_scope_rejects_stale_terrain_model_catalogue_and_geometry() -> None:
    """Revised terrain changes the split while retaining the probe and alignment identities."""
    geometry = round_trip().geometry
    original = model_for()
    left, right = original.rules
    model = replace(
        original,
        rules=(
            replace(left, height_band=HeightBand(0, 2)),
            replace(left, ref=ref("deep"), height_band=HeightBand(2, None)),
            right,
        ),
    )
    basis = WitnessScope(geometry, model, ASSET, DEM, _CATALOGUE)
    original_witness = AffineWitness(ref("flat"), basis, 0, 100, (ProbeTrack(left.height_probe, (-1, -1)),))
    assert _discover(model, (original_witness,)).split_stations_m == (0, 100)
    terrain_changed = replace(DEM, revision_id="2")
    catalogue_changed = replace(_CATALOGUE, revision_id="2")
    model_changed = replace(model, rules=(replace(model.rules[0], height_band=HeightBand(0, 1.5)), *model.rules[1:]))
    profile_changed = replace(geometry.profile, elements=(GradeLine("level", 0, 100, 12, 0),))
    geometry_changed = replace(geometry, profile=profile_changed)
    for current, rules, terrain, catalogue in (
        (geometry, model, terrain_changed, _CATALOGUE),
        (geometry, model, DEM, catalogue_changed),
        (geometry, model_changed, DEM, _CATALOGUE),
        (geometry_changed, model, DEM, _CATALOGUE),
    ):
        with pytest.raises(ValueError, match="witness scope conflicts"):
            discover_formation_events(
                current, rules, ASSET, terrain=terrain, zone_catalogue=catalogue, witnesses=(original_witness,)
            )

    revised_witness = AffineWitness(
        ref("falling terrain"),
        replace(basis, terrain=terrain_changed),
        0,
        100,
        (ProbeTrack(left.height_probe, (-1, -3)),),
    )
    result = discover_formation_events(
        geometry, model, ASSET, terrain=terrain_changed, zone_catalogue=_CATALOGUE, witnesses=(revised_witness,)
    )
    assert result.split_stations_m == (0, 50, 100)
    assert result.status is RuleStatus.PASS
