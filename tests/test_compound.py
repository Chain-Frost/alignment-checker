"""Analytic and boundary controls for ordered compound connectors."""

from dataclasses import replace
from math import atan2, cos, pi

import pytest

from alignment_checker.assessment import Stop
from alignment_checker.compound import CompoundProblem, CompoundStatus, scan_compound
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.tieins import TieIn, TieInStatus

POSITION_M = 1e-9
HEADING_RAD = 1e-12
CURVATURE_PER_M = 1e-12


def _problem(*controls: TieIn) -> CompoundProblem:
    return CompoundProblem(
        RevisionRef("P", "recipe", "1"),
        RevisionRef("P", "local-ground", "1"),
        controls or (TieIn(0, 0, 0), TieIn(30, 40, pi / 2), TieIn(80, 70, 0), TieIn(100, 70, 0)),
        POSITION_M,
        HEADING_RAD,
        0.1,
    )


def test_two_turns_recover_candidate_specific_control_chainage_and_catalogue_optimum() -> None:
    """Use two opposite quarter turns whose lengths follow independently from circle sectors."""
    problem = _problem()
    results = scan_compound(problem, ((10, 30), (20, 30), (None,)), budget=4)
    assert results.stop is Stop.COMPLETE
    assert tuple(trial.radii_m for trial in results.verified) == (
        (10, 20, None),
        (10, 30, None),
        (30, 20, None),
        (30, 30, None),
    )
    for trial in results.verified:
        plan = trial.plan
        r1, r2, _ = trial.radii_m
        assert plan is not None
        assert r1 is not None
        assert r2 is not None
        # Each fillet replaces two radius-long tangent pieces by a quarter circle.
        corner_delta = pi / 2 - 2
        first_control = 70 + corner_delta * r1
        second_control = first_control + (80 + corner_delta * r2)
        expected = (0, first_control, second_control, second_control + 20)
        assert tuple(location.s_m for location in trial.control_locations) == pytest.approx(
            expected, abs=POSITION_M, rel=0
        )
        assert all(location.alignment == plan.domain.ref for location in trial.control_locations)
        assert all(location.spatial_context == problem.frame for location in trial.control_locations)
        for control, location in zip(problem.controls[1:-1], trial.control_locations[1:-1], strict=True):
            for approach in Approach:
                sample = plan.evaluate(location, approach=approach)
                assert (sample.east_m, sample.north_m) == pytest.approx(
                    (control.east_m, control.north_m), abs=POSITION_M, rel=0
                )
                assert sample.heading_rad == pytest.approx(control.heading_rad, abs=HEADING_RAD, rel=0)

        arcs = tuple(element for element in plan.elements if element.kind is HorizontalKind.ARC)
        assert len(arcs) == 2
        for arc, radius, sign in zip(arcs, (r1, r2), (1, -1), strict=True):
            assert arc.length_m == pytest.approx(pi * radius / 2, abs=POSITION_M, rel=0)
            assert arc.start_curvature_per_m == pytest.approx(sign / radius, abs=CURVATURE_PER_M, rel=0)
        # Evaluate at the first arc midpoint using circle-centre coordinates.
        point = EngineeringLocation(plan.domain.ref, problem.frame, 30 - r1 + pi * r1 / 4)
        sample = plan.evaluate(point)
        diagonal = r1 * cos(pi / 4)
        assert (sample.east_m, sample.north_m) == pytest.approx(
            (30 - r1 + diagonal, r1 - diagonal), abs=POSITION_M, rel=0
        )

    assert min(results.verified, key=lambda trial: trial.control_locations[-1].s_m).radii_m == (30, 30, None)
    assert len({trial.control_locations[0].alignment for trial in results.verified}) == 4
    reordered = scan_compound(problem, ((30, 10), (30, 20), (None,)), budget=1)
    assert reordered.stop is Stop.CAPPED
    assert reordered.verified == results.verified[-1:]


def test_capped_trials_retain_failed_legs() -> None:
    """Count rejected combinations against the budget and retain their first failed leg."""
    results = scan_compound(_problem(), ((40, 30), (5, 30), (None,)), budget=3)
    assert results.stop is Stop.CAPPED
    assert results.verified == ()
    assert tuple(trial.radii_m for trial in results.trials) == ((40, 5, None), (40, 30, None), (30, 5, None))
    assert all(trial.status is CompoundStatus.LEG_REJECTED and trial.plan is None for trial in results.trials)
    assert [(trial.failed_leg, trial.leg_status) for trial in results.trials] == [
        (0, TieInStatus.NO_FORWARD_GEOMETRY),
        (0, TieInStatus.NO_FORWARD_GEOMETRY),
        (1, TieInStatus.CURVATURE_REJECTED),
    ]


def test_explicit_straight_legs_admit_aligned_headings_and_reject_unsupported_fillets() -> None:
    """Use straight legs only when selected, with exactly zero curvature."""
    problem = replace(_problem(TieIn(0, 0, 0), TieIn(30, 0, 0), TieIn(80, 0, 0)), max_abs_curvature_per_m=0)
    results = scan_compound(problem, ((None, 10), (None,)), budget=10**30)
    assert results.stop is Stop.COMPLETE
    (verified,) = results.verified
    assert tuple(location.s_m for location in verified.control_locations) == (0, 30, 80)
    assert verified.plan is not None
    assert all(element.kind is HorizontalKind.TANGENT for element in verified.plan.elements)
    assert results.trials[1].leg_status is TieInStatus.UNSUPPORTED_HEADINGS
    reversed_heading = replace(problem, controls=(*problem.controls[:-1], TieIn(80, 0, pi)))
    (failure,) = scan_compound(reversed_heading, ((None,), (None,)), budget=1).trials
    assert (failure.status, failure.failed_leg, failure.leg_status) == (
        CompoundStatus.LEG_REJECTED,
        1,
        TieInStatus.UNSUPPORTED_HEADINGS,
    )


def test_individually_admissible_straight_headings_can_fail_global_join() -> None:
    """Reject a kink above the declared join allowance even when each side passes its heading lock."""
    heading = atan2(7.5, 100)
    problem = replace(
        _problem(TieIn(0, 0, heading), TieIn(100, 7.5, 0), TieIn(200, 0, -heading)), heading_tolerance_rad=0.1
    )
    (trial,) = scan_compound(problem, ((None,), (None,)), budget=1).trials
    assert trial.status is CompoundStatus.JOIN_REJECTED
    assert trial.plan is None
    assert trial.control_locations == ()
    assert "Heading differs" in trial.diagnostic


def test_underresolved_shifted_boundary_fails_explicitly() -> None:
    """Reject an otherwise valid metre-long leg when it collapses on the combined axis."""
    problem = _problem(TieIn(-(2**54), 0, 0), TieIn(0, 0, 0), TieIn(1, 0, 0))
    (trial,) = scan_compound(problem, ((None,), (None,)), budget=1).trials
    assert trial.status is CompoundStatus.NUMERICAL_FAILURE
    assert trial.plan is None
    assert "Invalid chainage interval" in trial.diagnostic


@pytest.mark.parametrize(
    ("options", "budget", "error"),
    [
        (((10,),), 1, ValueError),
        (((10,), (), (None,)), 1, ValueError),
        (((10, 10.0), (20,), (None,)), 1, ValueError),
        (((None, None), (20,), (None,)), 1, ValueError),
        (((float("inf"),), (20,), (None,)), 1, ValueError),
        (((0,), (20,), (None,)), 1, ValueError),
        (((True,), (20,), (None,)), 1, TypeError),
        (((10,), (20,), (None,)), 0, ValueError),
        (((10,), (20,), (None,)), True, ValueError),
    ],
)
def test_invalid_catalogues_and_budget(
    options: tuple[tuple[float | None, ...], ...], budget: int, error: type[Exception]
) -> None:
    """Validate every choice before running a capped catalogue."""
    with pytest.raises(error, match=r"Expected|Radius"):
        scan_compound(_problem(), options, budget=budget)


def test_invalid_controls_and_context() -> None:
    """Require an interior control, distinct adjacent points and a same-project frame."""
    with pytest.raises(ValueError, match="interior controls"):
        _problem(TieIn(0, 0, 0), TieIn(30, 0, 0))
    with pytest.raises(ValueError, match="endpoints must be distinct"):
        _problem(TieIn(0, 0, 0), TieIn(0, 0, 0), TieIn(30, 0, 0))
    with pytest.raises(ValueError, match="same-project"):
        replace(_problem(), frame=RevisionRef("Q", "local-ground", "1"))
