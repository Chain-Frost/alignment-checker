"""Analytic and failure controls for local horizontal replacements."""

from dataclasses import replace
from math import pi, sqrt, tan

import pytest

from alignment_checker.assessment import Stop
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind, PlanSample
from alignment_checker.local_plan import LocalPlanOption, LocalPlanProblem, LocalPlanStatus, scan_local_plan
from alignment_checker.project import AlignmentDomain
from alignment_checker.routes import Waypoint
from alignment_checker.tieins import TieIn

PT = 1e-9  # m, binary64 rounding of coordinates and chainage at kilometre scale
HT = 1e-12  # rad, trigonometric evaluation at the synthetic headings
FRAME = RevisionRef("P", "frame", "1")
PARENT = RevisionRef("P", "parent", "1")
RUN = RevisionRef("P", "recipe", "1")


def _bend() -> HorizontalAlignment:
    arc_end = 3000 + 50 * pi
    elements = (
        HorizontalElement("before", HorizontalKind.TANGENT, 0, 3000, 0, 0, 0),
        HorizontalElement("bend", HorizontalKind.ARC, 3000, 50 * pi, 3000, 0, 0, 0.01, 0.01),
        HorizontalElement("after", HorizontalKind.TANGENT, arc_end, 6000 - arc_end, 3100, 100, pi / 2),
    )
    return HorizontalAlignment(AlignmentDomain(PARENT, FRAME, 6000), elements, PT, HT)


def _sample(plan: HorizontalAlignment, s_m: float, approach: Approach | None = None) -> PlanSample:
    return plan.evaluate(EngineeringLocation(plan.domain.ref, FRAME, s_m), approach=approach)


def test_quarter_turn_catalogue_preserves_the_remainder_and_reports_exact_stationing_basis() -> None:
    """Compare candidate lengths and world ties with a closed-form quarter turn."""
    parent = _bend()
    end = 3200 + 50 * pi
    problem = LocalPlanProblem(parent, RUN, 2800, end, 0.02, 10)
    options = tuple(LocalPlanOption(str(radius), (radius,)) for radius in (80, 100, 120))
    scan = scan_local_plan(problem, options, budget=3)
    assert scan.stop is Stop.COMPLETE
    assert len(scan.verified) == 3
    assert len({trial.plan.domain.ref for trial in scan.verified if trial.plan is not None}) == 3
    for radius, trial in zip((80, 100, 120), scan.verified, strict=True):
        plan, revised_end, shift = trial.plan, trial.revised_end_s_m, trial.downstream_shift_m
        assert plan is not None
        assert revised_end is not None
        assert shift is not None
        expected_shift = (radius - 100) * (pi / 2 - 2)
        assert shift == pytest.approx(expected_shift, abs=PT, rel=0)
        assert revised_end == pytest.approx(end + expected_shift, abs=PT, rel=0)
        assert plan.domain.length_m == pytest.approx(6000 + expected_shift, abs=PT, rel=0)
        assert plan.elements[0] == replace(parent.elements[0], length_m=2800)
        assert plan.elements[-1].element_id == "after"
        assert _sample(plan, 2800).east_m == 2800
        end_tie = _sample(plan, revised_end, Approach.FROM_LOWER_S)
        assert (end_tie.east_m, end_tie.north_m) == pytest.approx((3100, 300), abs=PT, rel=0)
        assert end_tie.heading_rad == pytest.approx(pi / 2, abs=HT, rel=0)
        arc = next(element for element in plan.elements if element.kind is HorizontalKind.ARC)
        assert arc.start_curvature_per_m == pytest.approx(1 / radius, abs=HT, rel=0)
        for old_station in (4000, 5000, 6000):
            old = _sample(parent, old_station)
            new = _sample(plan, plan.domain.length_m if old_station == 6000 else old_station + shift)
            assert (new.east_m, new.north_m, new.heading_rad) == pytest.approx(
                (old.east_m, old.north_m, old.heading_rad), abs=PT, rel=0
            )


def test_budget_counts_failed_attempts_and_chainage_lock_filters_editable_plans() -> None:
    """Separate a truncated search from failures of hard geometry limits."""
    problem = LocalPlanProblem(_bend(), RUN, 2800, 3200 + 50 * pi, 0.01, 0)
    options = tuple(LocalPlanOption(str(radius), (radius,)) for radius in (80, 120, 100))
    limited = scan_local_plan(problem, options, budget=2)
    assert limited.stop is Stop.CAPPED
    assert tuple(trial.status for trial in limited.trials) == (
        LocalPlanStatus.CONNECTOR_REJECTED,
        LocalPlanStatus.CHAINAGE_SHIFT_REJECTED,
    )
    assert "curvature_rejected" in limited.trials[0].diagnostic
    assert not limited.verified
    full = scan_local_plan(problem, options, budget=3)
    (trial,) = full.verified
    assert trial.option.option_id == "100"
    assert trial.downstream_shift_m == 0


def test_compound_variants_with_parallel_ties_and_same_parent_element_cut_twice() -> None:
    """Retain two pieces of a straight parent while testing ordered controls."""
    domain = AlignmentDomain(PARENT, FRAME, 6000)
    parent = HorizontalAlignment(
        domain, (HorizontalElement("tangent", HorizontalKind.TANGENT, 0, 6000, 0, 0, 0),), PT, HT
    )
    problem = LocalPlanProblem(parent, RUN, 2000, 4000, 0.01, 150)
    north = LocalPlanOption("north", (100, 100), (TieIn(3000, 500, pi / 2),))
    # These headings require reverse travel for at least one tangent, so use
    # the straight baseline to exercise the unchanged stationing path.
    baseline = LocalPlanOption("straight", (None,))
    scan = scan_local_plan(problem, (north, baseline), budget=2)
    assert scan.trials[0].status is LocalPlanStatus.CONNECTOR_REJECTED
    (trial,) = scan.verified
    assert trial.plan is not None
    assert trial.downstream_shift_m == 0
    retained_head, _, retained_tail = trial.plan.elements
    assert retained_head.element_id == "tangent"
    assert retained_tail.element_id == "tangent/retained-tail"
    assert retained_tail.start_s_m == 4000
    assert retained_tail.east_m == 4000

    compound = LocalPlanOption("compound", (None, None), (TieIn(2850, 0, 0),))
    (result,) = scan_local_plan(problem, (compound,), budget=1).verified
    assert result.plan is not None
    assert result.plan.elements[1].end_s_m == 2850
    assert _sample(result.plan, 2850).east_m == 2850

    curved = LocalPlanOption("curved", (100, 100, 100), (TieIn(2600, 300, pi / 4), TieIn(3400, 300, -pi / 4)))
    (result,) = scan_local_plan(replace(problem, max_abs_chainage_shift_m=600), (curved,), budget=1).verified
    assert result.plan is not None
    expected_length = 600 + 1400 * sqrt(2) + 200 * (pi / 4 - 2 * tan(pi / 8)) + 100 * (pi / 2 - 2)
    assert result.downstream_shift_m == pytest.approx(expected_length - 2000, abs=PT, rel=0)
    junctions = [element for element in result.plan.elements if element.element_id.endswith("/incoming")]
    for junction, target in zip(junctions[1:], curved.interior, strict=True):
        for approach in Approach:
            sample = _sample(result.plan, junction.start_s_m, approach)
            assert (sample.east_m, sample.north_m) == pytest.approx((target.east_m, target.north_m), abs=PT, rel=0)
            assert sample.heading_rad == pytest.approx(target.heading_rad, abs=HT, rel=0)


def test_curved_cut_pieces_keep_original_world_shape() -> None:
    """Match original coordinates on both sides of a split circular arc."""
    parent = _bend()
    start, end = 3025, 3100
    problem = LocalPlanProblem(parent, RUN, start, end, 0.02, 5)
    (trial,) = scan_local_plan(problem, (LocalPlanOption("arc", (95,)),), budget=1).verified
    assert trial.plan is not None
    assert trial.downstream_shift_m is not None
    for station in (3000, 3010, 3110, 3130, 4000):
        before = _sample(parent, station)
        after = _sample(trial.plan, station + trial.downstream_shift_m if station > end else station)
        assert (after.east_m, after.north_m, after.heading_rad) == pytest.approx(
            (before.east_m, before.north_m, before.heading_rad), abs=PT, rel=0
        )
        assert after.curvature_per_m == before.curvature_per_m


def test_waypoint_and_catalogue_validation() -> None:
    """Reject a moved station lock and malformed option inventories."""
    parent = _bend()
    target = _sample(parent, 3050)
    waypoint = Waypoint(3050, Approach.FROM_HIGHER_S, target.east_m, target.north_m, target.heading_rad, PT, HT)
    problem = LocalPlanProblem(parent, RUN, 2800, 3200 + 50 * pi, 0.02, 10, (waypoint,))
    other, same = LocalPlanOption("other", (80,)), LocalPlanOption("same", (100,))
    scan = scan_local_plan(problem, (other, same), budget=2)
    assert scan.trials[0].status is LocalPlanStatus.WAYPOINT_REJECTED
    assert scan.verified[0].option == same
    with pytest.raises(ValueError, match="distinct"):
        scan_local_plan(problem, (other, replace(same, option_id="other")), budget=2)
    with pytest.raises(ValueError, match="positive trial budget"):
        scan_local_plan(problem, (other,), budget=0)
    with pytest.raises(ValueError, match="within parent"):
        replace(problem, start_s_m=problem.end_s_m)
    with pytest.raises(ValueError, match="finite"):
        replace(problem, max_abs_chainage_shift_m=float("inf"))
    with pytest.raises(ValueError, match="positive"):
        LocalPlanOption("bad", (-1,))
