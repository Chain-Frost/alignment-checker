"""Verify fixed-offset daylight events with analytic and independent section controls."""

from dataclasses import replace
from fractions import Fraction

import pytest
from corridor_control import ASSET, DEM, FRAME, model_for, ref, round_trip, section_at

from alignment_checker.contracts import RuleStatus
from alignment_checker.daylight import (
    DaylightContact,
    DaylightIssue,
    DaylightKnot,
    DaylightSide,
    DaylightWitness,
    discover_daylight_events,
)
from alignment_checker.events import AffineWitness, EventKind, ProbeTrack, WitnessScope, discover_formation_events
from alignment_checker.formation import HeightCondition, SectionPoint, Side
from alignment_checker.geometry import Approach
from alignment_checker.sections import SideLeg, TerrainProfile, evaluate_section

_ZONE = ref("zones")


def _knots(*points: tuple[float, float, float]) -> tuple[DaylightKnot, ...]:
    return tuple(DaylightKnot(*point) for point in points)


def test_asymmetric_first_hit_switch_and_tangency_match_sections() -> None:
    """An early fill intersection vanishes at a tangent without changing the cut side."""
    record = round_trip()
    original = model_for()
    (fill,) = original.treatments
    cut = replace(fill, ref=ref("cut batter"), legs=(SideLeg("batter", 4, 2, True),))
    left_rule, right_rule = original.rules
    right_probe = replace(original.probes[0], ref=ref("right probe"), u_m=-2)
    right_rule = replace(right_rule, height_probe=right_probe.ref, condition=HeightCondition.CUT, treatment=cut.ref)
    model = replace(
        original, treatments=(fill, cut), rules=(left_rule, right_rule), probes=(*original.probes, right_probe)
    )
    scope = WitnessScope(record.geometry, model, ASSET, DEM, _ZONE)
    left = DaylightSide(Side.LEFT, fill.ref, (_knots((0, -1, -1), (2, -1, -1), (3, 1, -1), (4, -1, -1), (6, 1, 1)),))
    right = DaylightSide(Side.RIGHT, cut.ref, (_knots((0, -1, -1), (2, 1, 1), (6, -3, -3)),))
    witness = DaylightWitness(ref("ground across corridor"), scope, 0, 100, (left, right))
    result = discover_daylight_events(scope, (witness,))

    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (0, 50, 100)
    assert [(event.s_m, event.side, event.offset_m) for event in result.events if event.side] == [(50, Side.LEFT, 3)]
    left_cells = {(cell.start_m, cell.end_m): cell.first for cell in result.cells if cell.side is Side.LEFT}
    assert left_cells[(Fraction(0), Fraction(50))] == DaylightContact("batter", 2, 3)
    assert left_cells[(Fraction(50), Fraction(50))] == DaylightContact("batter", 3, 3)
    assert left_cells[(Fraction(50), Fraction(100))] == DaylightContact("batter", 4, 6)
    assert {cell.first for cell in result.cells if cell.side is Side.RIGHT} == {DaylightContact("batter", 2, 6)}

    # Absolute terrain levels are specified independently at the same test
    # stations. The left direct intersections are u = 2.5, 3 and 5 m.
    for station, ridge_level, left_hit in ((0, 11.5, 2.5), (50, 10.5, 3), (100, 9.5, 5)):
        approach = Approach.FROM_LOWER_S if station == 100 else Approach.FROM_HIGHER_S
        entry = section_at(record, station, approach)
        ground = ((-6, 10), (-2, 12), (0, 10), (2, 10), (3, ridge_level), (4, 9), (6, 10))
        terrain = TerrainProfile(DEM, entry.terrain.sample, FRAME, (tuple(SectionPoint(*point) for point in ground),))
        section = evaluate_section(
            record.geometry.project,
            entry.request,
            terrain,
            model,
            trace_ref=entry.trace_ref,
            zones=(),
            max_candidates=2,
        )
        assert section.result.status is RuleStatus.PASS
        hits = {
            side.side: next(hit.point.u_m for hit in side.daylight_candidates if hit.ref == side.daylight_selected)
            for side in section.result.sides
        }
        assert hits == {Side.LEFT: left_hit, Side.RIGHT: -3}

    formation = discover_formation_events(
        record.geometry,
        model,
        ASSET,
        terrain=DEM,
        zone_catalogue=_ZONE,
        witnesses=(
            AffineWitness(
                ref("probe slopes"),
                scope,
                0,
                100,
                (ProbeTrack(left_rule.height_probe, (-1, -1)), ProbeTrack(right_probe.ref, (1, 1))),
            ),
        ),
        declared_stations_m=result.split_stations_m,
    )
    assert formation.status is RuleStatus.PASS
    assert {(event.s_m, event.kind) for event in formation.events if event.s_m == 50} == {(50, EventKind.DECLARED)}


def test_missing_witness_and_gaps_inhibit_unknown_first_hit() -> None:
    """Preserve a known first hit before a tail gap and withhold a hit after a gap."""
    model = model_for()
    treatment = model.treatments[0]
    scope = WitnessScope(round_trip().geometry, model, ASSET, DEM, _ZONE)
    left = DaylightSide(Side.LEFT, treatment.ref, (_knots((0, -1, -1), (2, -1, -1), (3, 0, 0)),))
    right = DaylightSide(Side.RIGHT, treatment.ref, (_knots((0, -1, -1), (2, -1, -1)), _knots((4, -1, -1), (6, 1, 1))))
    witness = DaylightWitness(ref("gaps"), scope, 0, 80, (left, right))
    partition = discover_daylight_events(scope, (witness,))
    assert partition.status is RuleStatus.UNVERIFIED
    assert partition.split_stations_m == (0, 80, 100)
    states = {
        (cell.start_m, cell.end_m, cell.side): (cell.first, cell.issue)
        for cell in partition.cells
        if cell.start_m < cell.end_m
    }
    assert states == {
        (0, 80, Side.LEFT): (DaylightContact("batter", 3, 3), DaylightIssue.TERRAIN_GAP),
        (0, 80, Side.RIGHT): (None, DaylightIssue.TERRAIN_GAP),
        (80, 100, Side.LEFT): (None, DaylightIssue.MISSING_WITNESS),
        (80, 100, Side.RIGHT): (None, DaylightIssue.MISSING_WITNESS),
    }


def test_unrepresentable_appearance_preserves_exact_root_and_point_contact() -> None:
    """No daylight before 100/3 m, boundary contact at the root, then a crossing."""
    model = model_for()
    scope = WitnessScope(round_trip().geometry, model, ASSET, DEM, _ZONE)
    left = DaylightSide(Side.LEFT, model.treatments[0].ref, (_knots((0, -1, -1), (2, -1, -1), (6, -1, 2)),))
    witness = DaylightWitness(ref("single ramp"), scope, 0, 100, (left,))
    partition = discover_daylight_events(scope, (witness,))
    root = Fraction(100, 3)
    assert partition.status is RuleStatus.UNVERIFIED
    assert partition.unrepresentable_stations_m == (root,)
    assert partition.exact_stations_m == (0, root, 100)
    left_cells = {
        (cell.start_m, cell.end_m): (cell.first, cell.issue) for cell in partition.cells if cell.side is Side.LEFT
    }
    assert left_cells[(Fraction(0), root)] == (None, DaylightIssue.NO_DAYLIGHT)
    assert left_cells[(root, root)] == (DaylightContact("batter", 6, 6), None)
    assert left_cells[(root, Fraction(100))] == (DaylightContact("batter", 2, 6), None)
    with pytest.raises(ValueError, match="unrepresentable"):
        _ = partition.split_stations_m


def test_stale_witness_and_omitted_design_knots_are_rejected() -> None:
    """Reject stale terrain and model bindings, and panels spanning a design vertex."""
    model = model_for()
    scope = WitnessScope(round_trip().geometry, model, ASSET, DEM, _ZONE)
    side = DaylightSide(Side.LEFT, model.treatments[0].ref, (_knots((0, -1, -1), (6, 1, 1)),))
    witness = DaylightWitness(ref("missing platform edge"), scope, 0, 100, (side,))
    for stale in (
        replace(scope, terrain=ref("new terrain")),
        replace(scope, zone_catalogue=ref("new zone catalogue")),
        replace(scope, model=replace(model, treatments=(replace(model.treatments[0], width_m=3),))),
    ):
        with pytest.raises(ValueError, match="scope conflicts"):
            discover_daylight_events(stale, (witness,))
    with pytest.raises(ValueError, match="treatment breakpoint"):
        discover_daylight_events(scope, (witness,))


def test_coincident_panel_and_discontinuous_witness_limits() -> None:
    """An identically zero panel preserves its inner contact and the seam's two limits."""
    model = model_for()
    scope = WitnessScope(round_trip().geometry, model, ASSET, DEM, _ZONE)
    treatment = model.treatments[0].ref
    first = DaylightSide(Side.LEFT, treatment, (_knots((0, -1, -1), (2, 0, 0), (4, 0, 0), (6, 1, 1)),))
    second = DaylightSide(Side.LEFT, treatment, (_knots((0, -1, -1), (2, -1, -1), (4, -1, -1), (6, 1, 1)),))
    witnesses = (
        DaylightWitness(ref("under platform"), scope, 0, 40, (first, replace(first, side=Side.RIGHT))),
        DaylightWitness(ref("beyond platform"), scope, 40, 100, (second, replace(second, side=Side.RIGHT))),
    )
    partition = discover_daylight_events(scope, witnesses)
    assert partition.status is RuleStatus.PASS
    assert partition.split_stations_m == (0, 40, 100)
    assert {cell.first for cell in partition.cells if cell.start_m == cell.end_m == 40} == {
        DaylightContact("batter", 2, 2),
        DaylightContact("batter", 4, 6),
    }


@pytest.mark.parametrize(("start", "end"), [(1, -1), (-1, 1)])
def test_conflicting_centreline_limits_are_rejected(start: float, end: float) -> None:
    """Reject a contradiction at either limit even when both sides have daylight."""
    model = model_for()
    scope = WitnessScope(round_trip().geometry, model, ASSET, DEM, _ZONE)
    treatment = model.treatments[0].ref
    left = DaylightSide(Side.LEFT, treatment, (_knots((0, -1, -1), (2, -1, -1), (6, 1, 1)),))
    right = DaylightSide(Side.RIGHT, treatment, (_knots((0, start, end), (2, -1, -1), (6, 1, 1)),))
    with pytest.raises(ValueError, match="disagree on the centreline heights"):
        DaylightWitness(ref("inconsistent centreline"), scope, 0, 100, (left, right))
