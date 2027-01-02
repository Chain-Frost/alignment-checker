"""Check continuous moving daylight against analytic and section controls."""

from dataclasses import replace
from fractions import Fraction

import pytest
from corridor_control import ASSET, DEM, model_for, ref, round_trip, section_at

from alignment_checker.contracts import RuleStatus
from alignment_checker.daylight import DaylightIssue
from alignment_checker.events import WitnessScope
from alignment_checker.formation import HeightCondition, SectionPoint, Side, Transition, TransitionKind
from alignment_checker.geometry import Approach
from alignment_checker.interchange import EditableAlignment
from alignment_checker.moving_daylight import (
    MovingDaylightWitness,
    MovingKnot,
    MovingSide,
    discover_moving_daylight,
)
from alignment_checker.sections import SideLeg, SideTransition, evaluate_section


def _model(record: EditableAlignment) -> WitnessScope:
    original = model_for(record.geometry.profile.level_model)
    (fill,) = original.treatments
    wide = replace(fill, ref=ref("wide"), width_m=4)
    cut = replace(fill, ref=ref("cut"), legs=(SideLeg("batter", 4, 2, True),))
    left, right = original.rules
    right_probe = replace(original.probes[0], ref=ref("right probe"), u_m=-2)
    method, policy = ref("linear treatment"), ref("inward policy")
    transition = Transition(ref("widening"), fill.ref, wide.ref, 0, 100, TransitionKind.CONTINUOUS, policy, method)
    model = replace(
        original,
        treatments=(fill, wide, cut),
        rules=(left, replace(right, treatment=cut.ref, condition=HeightCondition.CUT, height_probe=right_probe.ref)),
        probes=(*original.probes, right_probe),
        transitions=(SideTransition(Side.LEFT, transition),),
        linear_method=method,
        endpoint_policy=policy,
    )
    return WitnessScope(record.geometry, model, ASSET, DEM, ref("zones"))


def _sides(scope: WitnessScope) -> tuple[MovingSide, MovingSide]:
    fill, _, cut = scope.model.treatments
    left = MovingSide(
        Side.LEFT,
        fill.ref,
        (
            (
                MovingKnot((0, 0), (-1, -1)),
                MovingKnot((2, 4), (-1, -1)),
                MovingKnot((3, 5), (1, -1)),
                MovingKnot((4, 6), (-1, -1)),
                MovingKnot((6, 8), (1, 1)),
            ),
        ),
    )
    right = MovingSide(
        Side.RIGHT,
        cut.ref,
        ((MovingKnot((0, 0), (-1, -1)), MovingKnot((2, 2), (1, 1)), MovingKnot((6, 6), (-3, -3))),),
    )
    return left, right


def test_asymmetric_contact_through_moving_ridge_and_width_transition() -> None:
    """Find the early crossing, ridge tangency and far crossing at exact offsets."""
    record = round_trip()
    scope = _model(record)
    witness = MovingDaylightWitness(ref("moving ridge"), scope, 0, 100, _sides(scope))
    result = discover_moving_daylight(scope, (witness,))
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (0, 50, 100)
    assert [(event.s_m, event.side, event.offset_m) for event in result.events if event.side] == [(50, Side.LEFT, 4)]
    left = {(cell.start_m, cell.end_m): cell for cell in result.cells if cell.side is Side.LEFT}
    assert left[Fraction(0), Fraction(0)].offset_at(0) == Fraction(5, 2)
    assert left[Fraction(0), Fraction(50)].offset_at(25) == Fraction(19, 6)
    assert left[Fraction(50), Fraction(50)].offset_at(50) == 4
    assert left[Fraction(50), Fraction(100)].offset_at(75) == Fraction(13, 2)
    assert left[Fraction(100), Fraction(100)].offset_at(100) == 7
    right = next(cell for cell in result.cells if cell.side is Side.RIGHT and cell.start_m < cell.end_m)
    assert right.offset_at(50) == 3
    with pytest.raises(ValueError, match="outside this daylight cell"):
        left[Fraction(0), Fraction(50)].offset_at(50)

    # Compare directly constructed absolute ground sections using independently
    # specified platform dimensions. These three controls are exactly binary64.
    for station, width, ridge_level, left_contact in ((0, 2, 11.5, 2.5), (50, 3, 10.5, 4), (100, 4, 9.5, 7)):
        approach = Approach.FROM_LOWER_S if station == 100 else Approach.FROM_HIGHER_S
        entry = section_at(record, station, approach)
        ground = ((-6, 10), (-2, 12), (0, 10), (width, 10), (width + 1, ridge_level), (width + 2, 9), (width + 4, 10))
        terrain = replace(entry.terrain, runs=(tuple(SectionPoint(*point) for point in ground),))
        fill, wide, cut = scope.model.treatments
        effective = replace(scope.model, treatments=(replace(fill, width_m=width), wide, cut), transitions=())
        section = evaluate_section(
            record.geometry.project,
            entry.request,
            terrain,
            effective,
            trace_ref=entry.trace_ref,
            zones=(),
            max_candidates=2,
        )
        assert section.result.status is RuleStatus.PASS
        assert {
            side.side: next(hit.point.u_m for hit in side.daylight_candidates if hit.ref == side.daylight_selected)
            for side in section.result.sides
        } == {Side.LEFT: left_contact, Side.RIGHT: -3}


def test_crossing_tracks_require_separate_affirmative_panels() -> None:
    """Reject a crossing inventory, then accept ordered supports meeting at a seam."""
    scope = _model(round_trip())
    left, _ = _sides(scope)
    origin = MovingKnot((0, 0), (-1, -1))
    kink = MovingKnot((3, 3), (-1, -1))
    edge = MovingKnot((2, 4), (-1, -1))
    far = MovingKnot((6, 8), (1, 1))
    with pytest.raises(ValueError, match="strictly ordered"):
        replace(left, runs=((origin, edge, kink, far),))
    crossing = replace(left, runs=((origin, kink, far),))
    with pytest.raises(ValueError, match="cross within"):
        discover_moving_daylight(
            scope, (MovingDaylightWitness(ref("unresolved crossing"), scope, 0, 100, (crossing,)),)
        )

    before = replace(left, runs=((origin, MovingKnot((2, 3), (-1, -1)), kink, MovingKnot((6, 7), (1, 1))),))
    after = replace(left, runs=((origin, kink, MovingKnot((3, 4), (-1, -1)), MovingKnot((7, 8), (1, 1))),))
    _, right = _sides(scope)
    result = discover_moving_daylight(
        scope,
        (
            MovingDaylightWitness(ref("before crossing"), scope, 0, 50, (before, right)),
            MovingDaylightWitness(ref("after crossing"), scope, 50, 100, (after, right)),
        ),
    )
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (0, 50, 100)
    assert [
        cell.offset_at(50) for cell in result.cells if cell.side is Side.LEFT and cell.start_m == cell.end_m == 50
    ] == [5, 5]


def test_gaps_preserve_only_a_first_contact_with_covered_approach() -> None:
    """Separate missing span evidence from pre-contact and post-contact terrain gaps."""
    scope = _model(round_trip())
    left, right = _sides(scope)
    first = tuple(
        replace(
            knot,
            offsets_m=(knot.offsets_m[0], sum(knot.offsets_m) / 2),
            signed_heights_m=(knot.signed_heights_m[0], sum(knot.signed_heights_m) / 2),
        )
        for knot in left.runs[0][:3]
    )
    left = replace(left, runs=(first,))
    right = replace(right, runs=(right.runs[0][1:],))
    witness = MovingDaylightWitness(ref("gaps"), scope, 0, 50, (left, right))
    result = discover_moving_daylight(scope, (witness,))
    assert result.status is RuleStatus.UNVERIFIED
    open_cells = [cell for cell in result.cells if cell.start_m < cell.end_m]
    assert [(cell.side, cell.issue) for cell in open_cells] == [
        (Side.LEFT, DaylightIssue.TERRAIN_GAP),
        (Side.RIGHT, DaylightIssue.TERRAIN_GAP),
        (Side.LEFT, DaylightIssue.MISSING_WITNESS),
        (Side.RIGHT, DaylightIssue.MISSING_WITNESS),
    ]
    assert [cell.offset_at(25) for cell in open_cells[:2]] == [Fraction(19, 6), None]


def test_stale_witness_and_nonbinary_event_are_visible() -> None:
    """Keep exact event positions and refuse stale scope or rounded handoff."""
    scope = _model(round_trip())
    left, right = _sides(scope)
    centre, edge, ridge, bank, far = left.runs[0]
    ridge = replace(ridge, signed_heights_m=(1, -2))
    witness = MovingDaylightWitness(
        ref("fractional root"),
        scope,
        0,
        100,
        (replace(left, runs=((centre, edge, ridge, bank, far),)), right),
    )
    for stale in (replace(scope, terrain=ref("next terrain")), replace(scope, zone_catalogue=ref("next zones"))):
        with pytest.raises(ValueError, match="scope conflicts"):
            discover_moving_daylight(stale, (witness,))
    result = discover_moving_daylight(scope, (witness,))
    station = Fraction(100, 3)
    assert result.status is RuleStatus.UNVERIFIED
    assert result.unrepresentable_stations_m == (station,)
    point = next(cell for cell in result.cells if cell.side is Side.LEFT and cell.start_m == cell.end_m == station)
    assert point.offset_at(station) == Fraction(11, 3)
    with pytest.raises(ValueError, match="unrepresentable"):
        _ = result.split_stations_m


def test_incompatible_transition_leaves_unverified_evidence() -> None:
    """Keep evidence unknown when the witness crosses a transition boundary."""
    scope = _model(round_trip())
    (binding,) = scope.model.transitions
    model = replace(scope.model, transitions=(replace(binding, transition=replace(binding.transition, start_m=25)),))
    scope = replace(scope, model=model)
    result = discover_moving_daylight(
        scope, (MovingDaylightWitness(ref("incompatible"), scope, 0, 100, _sides(scope)),)
    )
    assert result.status is RuleStatus.UNVERIFIED
    (left,) = tuple(cell for cell in result.cells if cell.side is Side.LEFT)
    assert left.issue is DaylightIssue.UNSUPPORTED_TREATMENT
    assert left.offset_at(50) is None


def test_gap_that_closes_at_witness_limit_preserves_point_contact() -> None:
    """A positive gap inside the span has no width at the inward endpoint."""
    scope = _model(round_trip())
    left, right = _sides(scope)
    centre, edge, _, _, far = left.runs[0]
    left = replace(
        left,
        runs=(
            (centre, edge, MovingKnot((3, 5), (-1, -1))),
            (MovingKnot((4, 5), (-1, -1)), far),
        ),
    )
    witness = MovingDaylightWitness(ref("closing gap"), scope, 0, 100, (left, right))
    result = discover_moving_daylight(scope, (witness,))
    assert result.status is RuleStatus.UNVERIFIED
    cells = [cell for cell in result.cells if cell.side is Side.LEFT]
    interior = next(cell for cell in cells if cell.start_m < cell.end_m)
    endpoint = next(cell for cell in cells if cell.start_m == cell.end_m == 100)
    assert interior.issue is DaylightIssue.TERRAIN_GAP
    assert interior.offset_at(75) is None
    assert endpoint.issue is None
    assert endpoint.offset_at(100) == Fraction(13, 2)
