"""Synthetic analytic and discontinuity controls for continuous vertical proposals."""

from dataclasses import replace

import pytest
from test_profile_search import BASE, COST, CROSS, LIMITS, PROFILES, SCOPE, WORKS

from alignment_checker.assessment import Evidence, Interval, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.profile_search import LevelLock, search_profiles
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, ParabolicCurve, ReferenceOffset
from alignment_checker.vertical_opt import VerticalStop, optimise_vertical


def _levels(geometry: AlignmentGeometry) -> tuple[float, float]:
    return (
        geometry.profile.evaluate(0, Approach.FROM_HIGHER_S).elevation_m,
        geometry.profile.evaluate(10, Approach.FROM_LOWER_S).elevation_m,
    )


def _crossing_cost(geometry: AlignmentGeometry) -> Evidence:
    z, _ = _levels(geometry)
    # Unit-width earthworks strip over 1 m ground, at AUD 2/m³.
    works = abs(z - 1) * 10 * 2
    crossing = 30 if z < 2 else 0
    return Evidence(
        geometry.profile.level_model,
        SCOPE.basis,
        ((WORKS, RuleStatus.PASS), (CROSS, RuleStatus.PASS)),
        (Interval(COST, works + crossing, works + crossing),),
    )


def _smooth(geometry: AlignmentGeometry) -> float:
    start, end = _levels(geometry)
    return (start - 1.25) ** 2 + (end - 2.5) ** 2


def _smooth_evidence(geometry: AlignmentGeometry) -> Evidence:
    # Expand the integral-free synthetic objective in independent start/grade
    # coordinates. The analytic stationary point is z0=1.25 and g=0.125.
    line = geometry.profile.elements[0]
    start_error = line.z_start_m - 1.25
    grade_error = 10 * (line.grade_start_dz_ds - 0.125)
    total = start_error**2 + (start_error + grade_error) ** 2
    return replace(_crossing_cost(geometry), values=(Interval(COST, total, total),))


def test_smooth_two_variable_search() -> None:
    """Recover an analytic level and grade on the pinned fixed plan."""
    search = optimise_vertical(
        BASE,
        LIMITS,
        SCOPE,
        _smooth,
        _smooth_evidence,
        level_shift_bounds_m=(0, 3),
        grade_change_bounds=(-0.5, 0.5),
        max_evaluations=200,
        assessment_budget=3,
    )
    assert search.stop is VerticalStop.CONVERGED
    assert search.scan is not None
    assert len(search.scan.frontier) == 1
    winner = next(row for row in search.candidates if row.profile.level_model == search.scan.frontier[0])
    assert winner.profile.elements[0].z_start_m == pytest.approx(1.25, abs=5e-5)
    assert winner.profile.elements[0].grade_start_dz_ds == pytest.approx(0.125, abs=5e-6)
    assert search.scan.evaluated[0].values[0].low == pytest.approx(0, abs=1e-7)
    assert winner.profile.alignment == BASE.profile.alignment
    assert winner.profile.level_model != BASE.profile.level_model
    assert winner.elements[0].grade_slack >= 0


def test_mapped_level_revisions() -> None:
    """Mapped level identities follow changed candidates through independent reassessment."""
    road = ReferenceOffset(RevisionRef("p", "road-level", "1"), ReferenceKind.FINISHED_SURFACE, "axis", 0.25)
    baseline = replace(BASE, profile=replace(BASE.profile, reference_offsets=(road,)))
    search = optimise_vertical(
        baseline,
        LIMITS,
        SCOPE,
        _smooth,
        _smooth_evidence,
        level_shift_bounds_m=(0, 3),
        grade_change_bounds=(-0.5, 0.5),
        max_evaluations=200,
        assessment_budget=3,
    )
    assert search.scan is not None
    assert search.scan.frontier
    winner = next(row.profile for row in search.candidates if row.profile.level_model == search.scan.frontier[0])
    mapped = winner.reference_offsets[0]
    assert mapped.level_model != road.level_model
    assert replace(mapped, level_model=road.level_model) == road


def test_discontinuity_shortlist_is_fresh_and_matches_exhaustive_reference() -> None:
    """Recheck an exact crossing seed, a biased proxy and an unverified rival."""
    assessments: list[float] = []

    def proxy(geometry: AlignmentGeometry) -> float:
        # Omits a crossing premium, so its favourite is the zero-cost earthwork.
        z, _ = _levels(geometry)
        return 20 * abs(z - 1)

    def assess(geometry: AlignmentGeometry) -> Evidence:
        z, _ = _levels(geometry)
        assessments.append(z)
        report = _crossing_cost(geometry)
        if z == 1:
            return replace(report, checks=((WORKS, RuleStatus.PASS),))
        return report

    search = optimise_vertical(
        BASE,
        LIMITS,
        SCOPE,
        proxy,
        assess,
        level_shift_bounds_m=(0, 3),
        seeds=((1, 0), (2, 0), (3, 0)),
        max_evaluations=4,
        assessment_budget=4,
    )
    finite = search_profiles(BASE, PROFILES, LIMITS, SCOPE, _crossing_cost, budget=4)
    assert search.stop is VerticalStop.CAPPED
    assert search.evaluations == 4
    assert search.scan is not None
    assert search.scan.stop is Stop.COMPLETE
    assert assessments == [1, 0, 2, 3]
    respective = next(row for row in search.scan.evaluated if row.candidate == search.scan.frontier[0])
    exhaustive = next(row for row in finite.evaluated if row.candidate == finite.frontier[0])
    assert respective.values[0].low == exhaustive.values[0].low == 20
    assert next(row for row in search.candidates if row.profile.level_model == respective.candidate).level_shift_m == 2


def test_conflict_and_budget_are_distinct() -> None:
    """Only an independently conflicting interval proves infeasibility."""
    lock = LevelLock(0, Approach.FROM_HIGHER_S, 4, 0.25)
    conflict = optimise_vertical(
        BASE,
        replace(LIMITS, locks=(lock,)),
        SCOPE,
        _smooth,
        _smooth_evidence,
        level_shift_bounds_m=(0, 3),
        max_evaluations=1,
        assessment_budget=1,
    )
    assert conflict.stop is VerticalStop.PROVEN_INFEASIBLE
    assert "0.25 m outside" in conflict.message
    assert conflict.evaluations == 0
    assert conflict.scan is None
    capped = optimise_vertical(
        BASE,
        replace(LIMITS, locks=(replace(lock, elevation_m=2),)),
        SCOPE,
        _smooth,
        _smooth_evidence,
        level_shift_bounds_m=(0, 3),
        max_evaluations=1,
        assessment_budget=1,
    )
    assert capped.stop is VerticalStop.CAPPED
    assert capped.scan is None
    assert capped.candidates[0].locks[0].error_m == -2
    assert capped.candidates[0].locks[0].slack_m == -1.75


def test_exact_lock_and_interior_crest_residual() -> None:
    """Assess an exact lock while refusing an alternative with a hidden crest."""
    profile = replace(BASE.profile, elements=(ParabolicCurve("crest", 0, 10, 0, 1, -1),))
    baseline = replace(BASE, profile=profile)
    limits = replace(LIMITS, locks=(LevelLock(0, Approach.FROM_HIGHER_S, 0.5, 0),))
    search = optimise_vertical(
        baseline,
        limits,
        SCOPE,
        _smooth,
        _smooth_evidence,
        level_shift_bounds_m=(0, 1),
        seeds=((0.5, 0), (1, 0)),
        max_evaluations=3,
        assessment_budget=1,
    )
    assert search.scan is not None
    assert len(search.scan.frontier) == 1
    selected = next(row for row in search.candidates if row.profile.level_model == search.scan.frontier[0])
    assert selected.level_shift_m == 0.5
    assert selected.locks[0].error_m == 0
    assert selected.elements[0].extremum_station_m == 5
    assert selected.elements[0].upper_level_slack_m == 0
    assert search.candidates[-1].elements[0].upper_level_slack_m == -0.5
    assert search.candidates[-1].locks[0].slack_m == -0.5


def test_cancellation_retains_completed_independent_assessment() -> None:
    """Stop at assessment boundaries and keep completed candidate evidence."""
    independently_assessed: list[float] = []

    def assess(geometry: AlignmentGeometry) -> Evidence:
        independently_assessed.append(_levels(geometry)[0])
        return _crossing_cost(geometry)

    search = optimise_vertical(
        BASE,
        LIMITS,
        SCOPE,
        _smooth,
        assess,
        level_shift_bounds_m=(0, 3),
        seeds=((1, 0), (2, 0)),
        max_evaluations=3,
        assessment_budget=3,
        cancelled=lambda: bool(independently_assessed),
    )
    assert search.stop is VerticalStop.CAPPED
    assert search.scan is not None
    assert search.scan.stop is Stop.CANCELLED
    assert len(search.scan.evaluated) == len(search.scan.frontier) == len(independently_assessed) == 1


def test_grade_edits_require_one_grade_line() -> None:
    """Reject a grade edit that would require changing the curve topology."""
    profile = replace(BASE.profile, elements=(GradeLine("a", 0, 5, 0, 0), GradeLine("b", 5, 10, 0, 0)))
    with pytest.raises(ValueError, match="single grade line"):
        optimise_vertical(
            replace(BASE, profile=profile),
            LIMITS,
            SCOPE,
            _smooth,
            _smooth_evidence,
            level_shift_bounds_m=(0, 1),
            grade_change_bounds=(0, 0.5),
            max_evaluations=10,
            assessment_budget=1,
        )


def test_candidate_revision_binds_actual_plan() -> None:
    """Different fixed plans must produce distinct changed-profile revisions."""
    moved_plan = replace(BASE.plan, elements=(replace(BASE.plan.elements[0], north_m=1),))
    refs: list[RevisionRef] = []
    for baseline in (BASE, replace(BASE, plan=moved_plan), BASE):
        search = optimise_vertical(
            baseline,
            LIMITS,
            SCOPE,
            _smooth,
            _smooth_evidence,
            level_shift_bounds_m=(1, 1),
            max_evaluations=1,
            assessment_budget=1,
        )
        assert search.stop is VerticalStop.FIXED
        refs.append(search.candidates[0].profile.level_model)
    assert refs[0] == refs[2]
    assert refs[0] != refs[1]
