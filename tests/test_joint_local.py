"""Check joint local edits on a synthetic 6 km corridor."""

from collections.abc import Callable
from dataclasses import replace
from math import pi, sqrt

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.joint_local import JointLocalControls, JointLocalSearch, search_joint_local
from alignment_checker.local_plan import LocalPlanOption, LocalPlanProblem, LocalPlanStatus, LocalPlanTrial
from alignment_checker.local_vertical import LocalInterval
from alignment_checker.profile_search import LevelLock, ProfileLimits
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("p", name, "1")


METRES = 1e-9  # Binary64 station and projection precision at kilometre scale.
COST_TOLERANCE = 1e-9  # AUD, for exact integration of the fixture's quadratic spans.
FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
ARC_END = 3000 + 50 * pi
PARENT = HorizontalAlignment(
    AlignmentDomain(_ref("parent"), FRAME.ref, 6000),
    (
        HorizontalElement("west", HorizontalKind.TANGENT, 0, 3000, 0, 0, 0),
        HorizontalElement("curve", HorizontalKind.ARC, 3000, 50 * pi, 3000, 0, 0, 0.01, 0.01),
        HorizontalElement("north", HorizontalKind.TANGENT, ARC_END, 6000 - ARC_END, 3100, 100, pi / 2),
    ),
    METRES,
    1e-12,
)
PROBLEM = LocalPlanProblem(PARENT, _ref("recipe"), 2800, ARC_END + 200, 0.02, 10)
OPTIONS = tuple(LocalPlanOption(str(radius), (radius,)) for radius in (80, 100, 120))
PLAN, PROFILE, FOOTPRINT, CROSSING = map(_ref, ("local-plan", "local-profile", "footprint", "crossing"))
COST, LENGTH = Objective("fill", "AUD"), Objective("length", "m")
SCOPE = Scope(_ref("basis"), (PLAN, PROFILE, FOOTPRINT, CROSSING), (COST, LENGTH))


def _bind(trial: LocalPlanTrial) -> JointLocalControls:
    plan, tie = trial.plan, trial.revised_end_s_m
    assert plan is not None
    assert tie is not None
    # Anchor levels to distances from the retained physical downstream tie.
    start, end = tie + 64, tie + 320
    extent = plan.domain.length_m
    profile = VerticalProfile(
        plan.domain.ref,
        FRAME.ref,
        extent,
        "local Z",
        _ref(f"levels/{trial.option.option_id}"),
        ReferenceKind.SUBGRADE,
        "axis",
        (
            GradeLine("before", 0, start, 10, 0),
            GradeLine("edit", start, end, 10, 0),
            GradeLine("after", end, extent, 10, 0),
        ),
    )
    snapshot = ProjectSnapshot(_ref(f"snapshot/{trial.option.option_id}"), (FRAME,), (plan.domain,))
    lock = LevelLock(tie + 384, Approach.FROM_HIGHER_S, 10, 0)
    return JointLocalControls(
        AlignmentGeometry(snapshot, plan, profile),
        (LocalInterval(start, end, (0, 1, 2)),),
        ProfileLimits(PROFILE, 8, 12, 0.1, 0.01, (lock,)),
    )


def _assess(geometry: AlignmentGeometry) -> Evidence:
    def locate(east: float, north: float) -> tuple[float, float]:
        (point,) = geometry.plan.inverse(
            east, north, spatial_context=FRAME.ref, station_tolerance_m=METRES, distance_tolerance_m=METRES
        )
        return point.sample.location.s_m, point.distance_m

    # The analytic control's footprint is a unit-width strip; check its
    # entire plan against a protected point in the middle of the R=100 arc.
    _, clearance = locate(3000 + 100 / sqrt(2), 100 - 100 / sqrt(2))
    station, crossing_offset = locate(3100, 492)
    assert crossing_offset == pytest.approx(0, abs=METRES, rel=0)
    profile = geometry.profile
    crossing_level = profile.evaluate(station, Approach.FROM_HIGHER_S).elevation_m
    # Integrate a unit-width strip above flat ground on the edited tangent.
    # Simpson integration is exact on each quadratic span.
    volume = sum(
        (part.s_end_m - part.s_start_m)
        * (part.z_start_m + 4 * part.ordinates_at((part.s_start_m + part.s_end_m) / 2)[0] + part.z_end_m - 60)
        / 6
        for part in profile.elements
    )
    cost = 2 * volume
    length = geometry.plan.domain.length_m
    return Evidence(
        profile.level_model,
        SCOPE.basis,
        (
            (FOOTPRINT, RuleStatus.PASS if clearance > 0.5 else RuleStatus.FAIL),
            (CROSSING, RuleStatus.PASS if crossing_level >= 11 else RuleStatus.FAIL),
        ),
        (Interval(COST, cost, cost), Interval(LENGTH, length, length)),
    )


def _search(
    *,
    problem: LocalPlanProblem = PROBLEM,
    options: tuple[LocalPlanOption, ...] = OPTIONS,
    bind: Callable[[LocalPlanTrial], JointLocalControls | None] = _bind,
    assess: Callable[[AlignmentGeometry], Evidence] = _assess,
    plan_budget: int = 3,
    profile_budget: int = 9,
    cancelled: Callable[[], bool] | None = None,
) -> JointLocalSearch:
    return search_joint_local(
        problem,
        options,
        SCOPE,
        bind,
        assess,
        plan_rule=PLAN,
        profile_rule=PROFILE,
        footprint_rule=FOOTPRINT,
        plan_budget=plan_budget,
        profile_budget=profile_budget,
        cancelled=cancelled,
    )


def test_joint_fixture_rebinds_control_stations_and_rebuilds_frontier() -> None:
    """Compare the full nine-pair catalogue against closed-form expectations."""
    result = _search()
    assert result.stop is Stop.COMPLETE
    assert result.plan_catalogue_size == len(result.attempts) == 3
    candidates: dict[tuple[int, float], RevisionRef] = {}
    for radius, attempt in zip((80, 100, 120), result.attempts, strict=True):
        assert attempt.controls is not None
        assert attempt.profiles is not None
        shift = (radius - 100) * (pi / 2 - 2)
        assert attempt.plan.downstream_shift_m == pytest.approx(shift, abs=METRES, rel=0)
        lock = attempt.controls.limits.locks[0]
        assert lock.station_m == pytest.approx(PROBLEM.end_s_m + shift + 384, abs=METRES, rel=0)
        run = attempt.profiles
        assert run.catalogue_size == len(run.trials) == 3
        for trial, row in zip(run.trials, run.scan.evaluated, strict=True):
            (offset,) = trial.offsets_m
            candidates[radius, offset] = trial.revision
            profile = trial.profile
            assert profile is not None
            assert profile.evaluate(lock.station_m, lock.approach).elevation_m == 10
            assert row.status(SCOPE) is (RuleStatus.PASS if radius != 100 and offset >= 1 else RuleStatus.FAIL)
            assert row.values[0].low == pytest.approx(256 * offset, abs=COST_TOLERANCE, rel=0)
            assert row.values[1].low == pytest.approx(6000 + shift, abs=METRES, rel=0)
    assert len(set(candidates.values())) == 9
    assert result.frontier == (candidates[120, 1],)
    assert _search(options=OPTIONS[::-1]).frontier == result.frontier


def test_limits_and_locks_precede_full_assessment() -> None:
    """Count plan and profile failures without invoking the engineering evaluator."""
    assessed: list[RevisionRef] = []

    def bind(trial: LocalPlanTrial) -> JointLocalControls:
        control = _bind(trial)
        interval = control.intervals[0]
        at_quarter = LevelLock(interval.start_m + 64, Approach.FROM_HIGHER_S, 10, 0)
        return replace(
            control, limits=replace(control.limits, max_abs_grade=0.02, locks=(*control.limits.locks, at_quarter))
        )

    def assess(geometry: AlignmentGeometry) -> Evidence:
        assessed.append(geometry.profile.level_model)
        return _assess(geometry)

    result = _search(
        problem=replace(PROBLEM, max_abs_curvature_per_m=0.01, max_abs_chainage_shift_m=0), bind=bind, assess=assess
    )
    assert result.stop is Stop.COMPLETE
    assert tuple(entry.plan.status for entry in result.attempts) == (
        LocalPlanStatus.CONNECTOR_REJECTED,
        LocalPlanStatus.VERIFIED,
        LocalPlanStatus.CHAINAGE_SHIFT_REJECTED,
    )
    run = result.attempts[1].profiles
    assert run is not None
    assert assessed == [run.trials[0].revision]
    assert all(row.checks == ((PROFILE, RuleStatus.FAIL),) for row in run.scan.evaluated[1:])
    assert not result.frontier


def test_preserves_completed_frontier_at_shared_caps_and_cancellation() -> None:
    """Count across plans and keep the independently assessed incumbent."""
    by_plan = _search(plan_budget=1)
    by_profile = _search(profile_budget=4)
    assert by_plan.stop is by_profile.stop is Stop.CAPPED
    assert len(by_plan.attempts) == 1
    assert len(by_profile.attempts) == 2
    second = by_profile.attempts[1].profiles
    assert second is not None
    assert second.scan.stop is Stop.CAPPED
    assert len(second.trials) == 1
    assert by_plan.frontier == by_profile.frontier
    assert len(by_plan.frontier) == 1

    assessed = 0

    def assess(geometry: AlignmentGeometry) -> Evidence:
        nonlocal assessed
        assessed += 1
        return _assess(geometry)

    cancelled = _search(assess=assess, cancelled=lambda: assessed == 2)
    assert cancelled.stop is Stop.CANCELLED
    assert assessed == 2
    assert len(cancelled.attempts) == 1
    assert cancelled.frontier == by_plan.frontier


def test_unresolved_controls_and_missing_footprint_cannot_rank() -> None:
    """Retain missing evidence and reject mismatched identities or stale rows."""

    def no_footprint(geometry: AlignmentGeometry) -> Evidence:
        row = _assess(geometry)
        return replace(row, checks=(row.checks[1],))

    result = _search(bind=lambda trial: None if trial.option.option_id == "80" else _bind(trial), assess=no_footprint)
    assert result.stop is Stop.COMPLETE
    first, _, third = result.attempts
    assert first.plan.status is LocalPlanStatus.VERIFIED
    assert first.controls is first.profiles is None
    assert third.profiles is not None
    assert third.profiles.scan.evaluated[1].status(SCOPE) is RuleStatus.UNVERIFIED
    assert result.frontier == ()

    with pytest.raises(ValueError, match="different candidate"):
        _search(assess=lambda geometry: replace(_assess(geometry), candidate=_ref("stale level")))
    with pytest.raises(ValueError, match="comparison basis"):
        _search(assess=lambda geometry: replace(_assess(geometry), basis=_ref("stale basis")))

    def alias_binding(trial: LocalPlanTrial) -> JointLocalControls:
        control = _bind(trial)
        profile = replace(control.baseline.profile, level_model=_ref("shared levels"))
        return replace(control, baseline=replace(control.baseline, profile=profile))

    with pytest.raises(ValueError, match="cannot identify multiple plans"):
        _search(bind=alias_binding)

    def wrong_binding(trial: LocalPlanTrial) -> JointLocalControls:
        assert trial.plan is not None
        return _bind(replace(trial, plan=replace(trial.plan, position_tolerance_m=2 * METRES)))

    with pytest.raises(ValueError, match="exact proposed plan"):
        _search(bind=wrong_binding)
