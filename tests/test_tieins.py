"""Independent circular and finite-catalogue checks for nonparallel tie-ins."""

from dataclasses import replace
from math import atan2, cos, inf, pi, remainder, sin, tau

import pytest

import alignment_checker.tieins as tieins
from alignment_checker.assessment import Stop
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain
from alignment_checker.routes import Waypoint
from alignment_checker.tieins import TieIn, TieInProblem, TieInStatus, scan_tie_ins

POSITION_TOLERANCE_M = 1e-9
HEADING_TOLERANCE_RAD = 1e-12
CURVATURE_TOLERANCE_PER_M = 1e-12

RUN = RevisionRef("control", "tie-in corridor", "1")
FRAME = RevisionRef("control", "local ground frame", "1")
PROBLEM = TieInProblem(
    RUN,
    FRAME,
    TieIn(0, 0, 0),
    TieIn(30, 40, pi / 2),
    POSITION_TOLERANCE_M,
    HEADING_TOLERANCE_RAD,
    0.1,
)


def _station(plan: HorizontalAlignment, station_m: float) -> EngineeringLocation:
    return EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, station_m)


def test_finite_radii_match_independent_tangent_and_total_length_formula() -> None:
    """The quarter circle ties east to north within the positive approach rays."""
    radii = 5.0, 10.0, 20.0, 30.0, 31.0
    result = scan_tie_ins(PROBLEM, radii, budget=len(radii))
    assert result.stop is Stop.COMPLETE
    assert tuple(trial.radius_m for trial in result.trials) == radii
    assert [trial.status for trial in result.trials] == [
        TieInStatus.CURVATURE_REJECTED,
        TieInStatus.VERIFIED,
        TieInStatus.VERIFIED,
        TieInStatus.VERIFIED,
        TieInStatus.NO_FORWARD_GEOMETRY,
    ]
    for radius, plan in zip((10.0, 20.0, 30.0), result.plans, strict=True):
        expected_length = 30 - radius + radius * pi / 2 + 40 - radius
        assert plan.domain.length_m == pytest.approx(expected_length, abs=POSITION_TOLERANCE_M, rel=0)
        assert plan.domain.spatial_context == FRAME
        arc = next(e for e in plan.elements if e.kind is HorizontalKind.ARC)
        assert arc.start_s_m == pytest.approx(30 - radius, abs=POSITION_TOLERANCE_M, rel=0)
        assert (arc.east_m, arc.north_m) == pytest.approx((30 - radius, 0), abs=POSITION_TOLERANCE_M, rel=0)
        assert arc.start_curvature_per_m == pytest.approx(1 / radius, abs=CURVATURE_TOLERANCE_PER_M, rel=0)
        end = plan.evaluate(_station(plan, plan.domain.length_m))
        assert (end.east_m, end.north_m) == pytest.approx((30, 40), abs=POSITION_TOLERANCE_M, rel=0)
        assert end.heading_rad == pytest.approx(pi / 2, abs=HEADING_TOLERANCE_RAD, rel=0)
    # The exact feasible interval is [10, 30] m, and dL/dR = pi/2 - 2 < 0.
    assert min(result.plans, key=lambda plan: plan.domain.length_m) == result.plans[-1]
    assert tuple(e.kind for e in result.plans[-1].elements) == (HorizontalKind.ARC, HorizontalKind.TANGENT)
    assert [p.domain.ref.entity_id for p in result.plans] == [
        f"{RUN.entity_id}/tie-in/{r.hex()}" for r in (10.0, 20.0, 30.0)
    ]


@pytest.mark.parametrize("direction", [1, -1])
def test_translated_and_rotated_geometry_preserves_joins_and_curvature(direction: int) -> None:
    """Check both signed turns via an independent rigid transformation of a quarter circle."""
    heading = 2.7
    center_east, center_north = 105.0, -203.0

    def world(x: float, y: float) -> tuple[float, float]:
        return (
            center_east + x * cos(heading) - direction * y * sin(heading),
            center_north + x * sin(heading) + direction * y * cos(heading),
        )

    end_heading = remainder(heading + direction * pi / 2, tau)
    problem = replace(PROBLEM, start=TieIn(*world(0, 0), heading), end=TieIn(*world(30, 40), end_heading))
    radius = 15.0
    (trial,) = scan_tie_ins(problem, (radius,), budget=1).trials
    assert trial.status is TieInStatus.VERIFIED, trial
    plan = trial.plan
    assert plan is not None
    incoming, arc, outgoing = plan.elements
    assert arc.start_curvature_per_m == pytest.approx(direction / radius, abs=CURVATURE_TOLERANCE_PER_M, rel=0)
    for station, x, y, expected_heading in (
        (0.0, 0.0, 0.0, heading),
        (incoming.end_s_m, 15.0, 0.0, heading),
        (
            arc.start_s_m + pi * radius / 4,
            15 + radius * sin(pi / 4),
            radius * (1 - cos(pi / 4)),
            heading + direction * pi / 4,
        ),
        (arc.end_s_m, 30.0, 15.0, end_heading),
        (outgoing.end_s_m, 30.0, 40.0, end_heading),
    ):
        approach = Approach.FROM_LOWER_S if station == outgoing.end_s_m else Approach.FROM_HIGHER_S
        sample = plan.evaluate(_station(plan, station), approach=approach)
        assert (sample.east_m, sample.north_m) == pytest.approx(world(x, y), abs=POSITION_TOLERANCE_M, rel=0)
        assert remainder(sample.heading_rad - expected_heading, tau) == pytest.approx(
            0, abs=HEADING_TOLERANCE_RAD, rel=0
        )
    for element in (incoming, arc):
        station = _station(plan, element.end_s_m)
        arrive = plan.evaluate(station, approach=Approach.FROM_LOWER_S)
        depart = plan.evaluate(station, approach=Approach.FROM_HIGHER_S)
        assert (depart.east_m, depart.north_m) == pytest.approx(
            (arrive.east_m, arrive.north_m), abs=POSITION_TOLERANCE_M, rel=0
        )
        assert remainder(depart.heading_rad - arrive.heading_rad, tau) == pytest.approx(
            0, abs=HEADING_TOLERANCE_RAD, rel=0
        )
        assert abs(depart.curvature_per_m - arrive.curvature_per_m) == pytest.approx(
            1 / radius,
            abs=CURVATURE_TOLERANCE_PER_M,
            rel=0,
        )


def test_mandatory_interior_point_and_tangent_are_rechecked() -> None:
    """An analytic interior control admits one radius from the submitted catalogue."""
    control = Waypoint(
        25,
        Approach.FROM_LOWER_S,
        20 + 10 * sin(0.5),
        10 * (1 - cos(0.5)),
        0.5,
        POSITION_TOLERANCE_M,
        HEADING_TOLERANCE_RAD,
    )
    problem = replace(PROBLEM, interior=(control,))
    result = scan_tie_ins(problem, (20, 10, 30), budget=3)
    assert [trial.status for trial in result.trials] == [
        TieInStatus.INTERIOR_REJECTED,
        TieInStatus.VERIFIED,
        TieInStatus.INTERIOR_REJECTED,
    ]
    assert [trial.failed_interior for trial in result.trials] == [(0,), (), (0,)]
    (retained,) = result.plans
    assert control.matches(retained)
    wrong_heading = replace(control, heading_rad=0.51)
    (failure,) = scan_tie_ins(replace(problem, interior=(wrong_heading,)), (10,), budget=1).trials
    assert failure.status is TieInStatus.INTERIOR_REJECTED
    past_end = replace(control, station_m=retained.domain.length_m + 1)
    (failure,) = scan_tie_ins(replace(problem, interior=(past_end,)), (10,), budget=1).trials
    assert failure.status is TieInStatus.INTERIOR_REJECTED


@pytest.mark.parametrize("incoming", [True, False])
def test_short_positive_tangent_survives_broad_endpoint_tolerance(incoming: bool) -> None:
    """Keep a representable approach required by a much tighter interior control."""
    if incoming:
        end = TieIn(10.25, 18, pi / 2)
        control = Waypoint(0.125, Approach.FROM_HIGHER_S, 0.125, 0, 0, 1e-6, 1e-8)
    else:
        end = TieIn(18, 10.25, pi / 2)
        control = Waypoint(8 + 5 * pi + 0.125, Approach.FROM_LOWER_S, 18, 10.125, pi / 2, 1e-6, 1e-8)
    problem = replace(PROBLEM, end=end, position_tolerance_m=0.3, max_abs_curvature_per_m=0.2, interior=(control,))
    (trial,) = scan_tie_ins(problem, (10,), budget=1).trials
    assert trial.status is TieInStatus.VERIFIED
    assert trial.plan is not None
    element = trial.plan.elements[0 if incoming else -1]
    assert element.kind is HorizontalKind.TANGENT
    assert element.length_m == pytest.approx(0.25, abs=POSITION_TOLERANCE_M, rel=0)
    assert control.matches(trial.plan)


def test_unwrapped_endpoint_and_interior_headings_use_trigonometric_range_reduction() -> None:
    """Use independently computed sine and cosine for a 1e20-radian heading."""
    cosine, sine = 0.7639704044417283, -0.6452512852657808
    heading = 1e20
    end = TieIn(30 * cosine - 40 * sine, 30 * sine + 40 * cosine, atan2(cosine, -sine))
    control = Waypoint(
        2,
        Approach.FROM_HIGHER_S,
        2 * cosine,
        2 * sine,
        heading,
        POSITION_TOLERANCE_M,
        HEADING_TOLERANCE_RAD,
    )
    problem = replace(PROBLEM, start=TieIn(0, 0, heading), end=end, interior=(control,))
    (trial,) = scan_tie_ins(problem, (10,), budget=1).trials
    assert trial.status is TieInStatus.VERIFIED
    assert trial.plan is not None
    start = trial.plan.evaluate(_station(trial.plan, 0))
    assert (cos(start.heading_rad), sin(start.heading_rad)) == pytest.approx(
        (cosine, sine),
        abs=HEADING_TOLERANCE_RAD,
        rel=0,
    )


def test_editable_tangent_and_mandatory_waypoint_agree_for_unwrapped_headings() -> None:
    """The shared horizontal evaluator and route controls use the same reduction."""
    cosine, sine = 0.7639704044417283, -0.6452512852657808
    element = HorizontalElement("unwrapped", HorizontalKind.TANGENT, 0, 10, 0, 0, 1e20)
    domain = AlignmentDomain(RUN, FRAME, 10)
    plan = HorizontalAlignment(domain, (element,), 0, 0)
    sampled = plan.evaluate(_station(plan, 10))
    assert (sampled.east_m, sampled.north_m) == pytest.approx(
        (10 * cosine, 10 * sine),
        abs=POSITION_TOLERANCE_M,
        rel=0,
    )
    waypoint = Waypoint(10, Approach.FROM_LOWER_S, 10 * cosine, 10 * sine, 1e20, POSITION_TOLERANCE_M, 0)
    assert waypoint.matches(plan)
    for heading in (-tau, tau):
        conventional = replace(element, heading_rad=heading)
        assert conventional.heading_rad == 0
        conventional_plan = replace(plan, elements=(conventional,))
        assert Waypoint(10, Approach.FROM_LOWER_S, 10, 0, heading, 0, 0).matches(conventional_plan)


@pytest.mark.parametrize("angle", [1e-6, pi - 1e-7])
def test_half_angle_remains_resolved_near_the_principal_turn_limits(angle: float) -> None:
    """Check shallow and large turns against coordinates from the elementary arc formula."""
    radius = 10.0
    east = 10 + radius * sin(angle) + 12 * cos(angle)
    north = radius * (1 - cos(angle)) + 12 * sin(angle)
    problem = replace(PROBLEM, end=TieIn(east, north, angle))
    (trial,) = scan_tie_ins(problem, (radius,), budget=1).trials
    assert trial.status is TieInStatus.VERIFIED
    assert trial.plan is not None
    sample = trial.plan.evaluate(_station(trial.plan, trial.plan.domain.length_m))
    assert (sample.east_m, sample.north_m) == pytest.approx((east, north), abs=POSITION_TOLERANCE_M, rel=0)
    assert sample.heading_rad == pytest.approx(angle, abs=HEADING_TOLERANCE_RAD, rel=0)


def test_budget_counts_failed_trials_reproducibly() -> None:
    """Preserve evaluated and untried status separately from geometry."""
    radii = (31, 5, 30)
    result = scan_tie_ins(PROBLEM, radii, budget=2)
    assert result.stop is Stop.CAPPED
    assert [trial.radius_m for trial in result.trials] == [31, 5]
    assert result.plans == ()
    assert result == scan_tie_ins(PROBLEM, radii, budget=2)
    ordered = scan_tie_ins(PROBLEM, (10, 30), budget=2)
    reversed_order = scan_tie_ins(PROBLEM, (30, 10), budget=2)
    assert ordered.plans == reversed_order.plans[::-1]


def test_supports_a_single_arc_with_no_approach_tangents() -> None:
    """A quarter-circle boundary case yields one editable element."""
    problem = replace(PROBLEM, end=TieIn(10, 10, pi / 2))
    (trial,) = scan_tie_ins(problem, (10,), budget=1).trials
    assert trial.status is TieInStatus.VERIFIED
    assert trial.plan is not None
    (arc,) = trial.plan.elements
    assert arc.kind is HorizontalKind.ARC
    assert arc.length_m == pytest.approx(5 * pi, abs=POSITION_TOLERANCE_M, rel=0)


@pytest.mark.parametrize("heading", [0, 2 * pi, pi, -pi, HEADING_TOLERANCE_RAD / 2])
def test_parallel_or_numerically_unresolved_headings_are_explicit(heading: float) -> None:
    """Decline to infer a forward circle from parallel support lines."""
    (trial,) = scan_tie_ins(replace(PROBLEM, end=replace(PROBLEM.end, heading_rad=heading)), (10,), budget=1).trials
    assert trial.status is TieInStatus.UNSUPPORTED_HEADINGS
    assert trial.plan is None


def test_rejects_backward_geometry_and_unrepresentable_radius() -> None:
    """Separate a nonforward tangent intersection from numerical failure."""
    (trial,) = scan_tie_ins(replace(PROBLEM, end=TieIn(-20, 40, pi / 2)), (10,), budget=1).trials
    assert trial.status is TieInStatus.NO_FORWARD_GEOMETRY
    (trial,) = scan_tie_ins(PROBLEM, (5e-324,), budget=1).trials
    assert trial.status is TieInStatus.NUMERICAL_FAILURE
    assert trial.diagnostic


@pytest.mark.parametrize("radii", [(), (10, 10.0), (0,), (-1,), (inf,)])
def test_invalid_radius_catalogues_are_rejected(radii: tuple[float, ...]) -> None:
    """Reject structurally invalid budgets and catalogues before doing work."""
    with pytest.raises(ValueError, match=r"[Rr]adi"):
        scan_tie_ins(PROBLEM, radii, budget=1)
    with pytest.raises(ValueError, match="budget"):
        scan_tie_ins(PROBLEM, (10,), budget=0)


def test_fresh_closure_check_rejects_a_constructible_wrong_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Independent endpoint replay can reject an otherwise valid editable alignment."""
    wrong = scan_tie_ins(replace(PROBLEM, end=TieIn(30, 41, pi / 2)), (10,), budget=1).plans[0]

    def wrong_plan(*args: object) -> HorizontalAlignment:
        del args
        return wrong

    monkeypatch.setattr(tieins, "_make_plan", wrong_plan)
    (trial,) = scan_tie_ins(PROBLEM, (10,), budget=1).trials
    assert trial.status is TieInStatus.CLOSURE_REJECTED
    assert trial.plan is wrong
