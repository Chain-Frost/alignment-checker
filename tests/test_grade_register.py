"""Analytic grade controls for independent register assessment and search."""

from dataclasses import replace
from datetime import date

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Departure, DesignBasis, Observation, Severity, Source
from alignment_checker.criteria import Scope as RuleScope
from alignment_checker.geometry import ReferenceKind
from alignment_checker.grade_register import (
    GRADE_UNIT,
    MAXIMUM_GRADE,
    MINIMUM_GRADE,
    assess_profile_grade,
    search_registered_profiles,
)
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.register import ProfileObservations, ProjectRegister
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("project", name, "1")


FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(_ref("axis"), FRAME.ref, 8)
BASE = AlignmentGeometry(
    ProjectSnapshot(_ref("snapshot"), (FRAME,), (DOMAIN,)),
    HorizontalAlignment(DOMAIN, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 8, 0, 0, 0),), 0, 0),
    VerticalProfile(
        DOMAIN.ref,
        FRAME.ref,
        8,
        "local Z",
        _ref("base"),
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("line", 0, 8, 0, 0),),
    ),
)
SOURCE = Source("synthetic authority", "analytic fixture", "1", "1", "binary fractions", "approved fixture")
LOW = Criterion(_ref("low"), SOURCE, "road", MINIMUM_GRADE, GRADE_UNIT, Bound.MINIMUM, -0.125, Severity.HARD)
HIGH = Criterion(_ref("high"), SOURCE, "road", MAXIMUM_GRADE, GRADE_UNIT, Bound.MAXIMUM, 0.125, Severity.HARD)
PREFER = replace(HIGH, ref=_ref("prefer"), limit=0.0625, severity=Severity.SOFT)
RULE_SCOPE = RuleScope(DOMAIN.ref, _ref("scenario"), "concept", "base", "road")
AS_OF = date(2027, 1, 1)
PROJECT = ProjectRegister(DesignBasis(_ref("design"), (LOW, HIGH, PREFER)), RULE_SCOPE, AS_OF, ((PREFER.ref, 8),))
LIMITS = ProfileLimits(_ref("geometry"), -2, 2, 0.5, 0.5, ())
WORKS = _ref("works")
COST, PENALTY = Objective("cost", "AUD"), Objective("grade preference", "points")
SCOPE = Scope(_ref("comparison"), (LIMITS.rule, LOW.ref, HIGH.ref, WORKS), (COST, PENALTY))


def _profile(name: str, start: float, end: float) -> VerticalProfile:
    return replace(
        BASE.profile,
        level_model=_ref(name),
        elements=(ParabolicCurve("curve", 0, 8, 0, start, end),),
    )


def _cost(geometry: AlignmentGeometry) -> Evidence:
    high = geometry.profile.grade_bounds()[1]
    value = 1.0 if high > 0.0625 else 2.0
    return Evidence(
        geometry.profile.level_model, SCOPE.basis, ((WORKS, RuleStatus.PASS),), (Interval(COST, value, value),)
    )


def test_grade_frontier_and_budget() -> None:
    """A hard grade failure cannot win and soft preference remains an objective."""
    steep = _profile("steep", 0, 0.25)
    boundary = _profile("boundary", -0.125, 0.125)
    preferred = _profile("preferred", -0.0625, 0.0625)
    evaluated: list[RevisionRef] = []

    def cost(geometry: AlignmentGeometry) -> Evidence:
        evaluated.append(geometry.profile.level_model)
        return _cost(geometry)

    run = search_registered_profiles(
        BASE, (steep, boundary, preferred), LIMITS, PROJECT, SCOPE, cost, budget=3, penalty_objective=PENALTY
    )
    assert evaluated == [boundary.level_model, preferred.level_model]
    assert run.scan.frontier == (boundary.level_model, preferred.level_model)
    assert [row.status(SCOPE) for row in run.scan.evaluated] == [RuleStatus.FAIL, RuleStatus.PASS, RuleStatus.PASS]
    assert [result.penalty for _, result in run.grades] == [None, 0.5, 0]
    assert [item.effective.status for item in run.grades[1][1].report.results] == [
        RuleStatus.PASS,
        RuleStatus.PASS,
        RuleStatus.FAIL,
    ]
    capped = search_registered_profiles(
        BASE, (steep, boundary, preferred), LIMITS, PROJECT, SCOPE, cost, budget=1, penalty_objective=PENALTY
    )
    assert capped.scan.stop is Stop.CAPPED
    assert not capped.scan.frontier


def test_scope_exact_departure_and_join_extrema() -> None:
    """Both sides of a grade break count and a departure retains the original failure."""
    profiles = replace(
        BASE.profile,
        level_model=_ref("break"),
        elements=(GradeLine("first", 0, 4, 0, -0.25), GradeLine("second", 4, 8, -1, 0.125)),
        grade_breaks_m=(4,),
    )
    change = Departure(
        _ref("departure"), LOW.ref, RULE_SCOPE, SOURCE.authority, "permit", "control", AS_OF, AS_OF, -0.25
    )
    register = replace(PROJECT, basis=replace(PROJECT.basis, departures=(change,)))
    result = assess_profile_grade(profiles, register)
    assert result.eligible
    minimum, maximum, _ = result.report.results
    assert minimum.original.status is RuleStatus.FAIL
    assert minimum.effective.status is RuleStatus.PASS
    assert minimum.departure == change
    assert maximum.effective.margins == (0, 0)
    assert not assess_profile_grade(profiles, replace(register, as_of=date(2027, 1, 2))).eligible
    with pytest.raises(ValueError, match="subject"):
        assess_profile_grade(profiles, replace(PROJECT, scope=replace(RULE_SCOPE, subject=_ref("other axis"))))


def test_missing_evidence_blocks_comparison() -> None:
    """A required measure that the grade adapter cannot supply remains unverified."""
    other = replace(LOW, ref=_ref("other"), metric="curve.radius", unit="m")
    register = replace(PROJECT, basis=replace(PROJECT.basis, rules=(*PROJECT.basis.rules, other)))
    scope = replace(SCOPE, required=(*SCOPE.required, other.ref))
    run = search_registered_profiles(
        BASE, (BASE.profile,), LIMITS, register, scope, _cost, budget=1, penalty_objective=PENALTY
    )
    assert run.scan.evaluated[0].status(scope) is RuleStatus.UNVERIFIED
    assert run.grades[0][1].report.results[-1].effective.reason == "missing_measurement"
    with pytest.raises(ValueError, match="hard rules"):
        search_registered_profiles(BASE, (BASE.profile,), LIMITS, register, SCOPE, _cost, budget=1)


def test_supplementary_register_measurements_follow_grade_screen() -> None:
    """Additional evidence serves its own rule, after the hard grade check."""
    other = replace(LOW, ref=_ref("other"), metric="clearance", unit="m", limit=1)
    register = replace(PROJECT, basis=replace(PROJECT.basis, rules=(*PROJECT.basis.rules, other)))
    scope = replace(SCOPE, required=(*SCOPE.required, other.ref))
    observed: list[RevisionRef] = []

    def observe(geometry: AlignmentGeometry) -> ProfileObservations:
        ref = geometry.profile.level_model
        observed.append(ref)
        return ProfileObservations(
            ref, register.basis.ref, (Observation(_ref("measurement"), RULE_SCOPE, other.metric, other.unit, 1, 1),)
        )

    run = search_registered_profiles(
        BASE,
        (_profile("steep", 0, 0.25), BASE.profile),
        LIMITS,
        register,
        scope,
        _cost,
        budget=2,
        penalty_objective=PENALTY,
        additional_observations=observe,
    )
    assert observed == [BASE.profile.level_model]
    assert run.scan.frontier == (BASE.profile.level_model,)
    falsified = Observation(BASE.profile.level_model, RULE_SCOPE, MAXIMUM_GRADE, GRADE_UNIT, 0, 0)
    with pytest.raises(ValueError, match="replace grade"):
        assess_profile_grade(
            BASE.profile,
            register,
            additional_observations=ProfileObservations(BASE.profile.level_model, register.basis.ref, (falsified,)),
        )


def test_missing_weighted_measurement_preserves_downstream_hard_failure() -> None:
    """Absent preference evidence prevents ranking and still permits hard checks."""
    preference = replace(PREFER, metric="clearance", unit="m")
    register = replace(PROJECT, basis=replace(PROJECT.basis, rules=(LOW, HIGH, preference)))

    def fail(geometry: AlignmentGeometry) -> Evidence:
        return replace(_cost(geometry), checks=((WORKS, RuleStatus.FAIL),))

    for evaluate, expected in ((_cost, RuleStatus.UNVERIFIED), (fail, RuleStatus.FAIL)):
        run = search_registered_profiles(
            BASE, (BASE.profile,), LIMITS, register, SCOPE, evaluate, budget=1, penalty_objective=PENALTY
        )
        assert run.grades[0][1].eligible
        assert run.grades[0][1].penalty is None
        assert not run.scan.frontier
        assert run.scan.evaluated[0].status(SCOPE) is expected


def test_stale_batter_evidence_cannot_qualify_a_different_level_model() -> None:
    """Only the original candidate can use a cached passing section on the same axis."""
    other = replace(LOW, ref=_ref("batter"), metric="batter.cut.minimum", unit="H:V", limit=1)
    register = replace(PROJECT, basis=replace(PROJECT.basis, rules=(*PROJECT.basis.rules, other)))
    scope = replace(SCOPE, required=(*SCOPE.required, other.ref))
    obs = Observation(_ref("section"), RULE_SCOPE, other.metric, other.unit, 2, 2)
    cached = ProfileObservations(BASE.profile.level_model, register.basis.ref, (obs,))
    edited = _profile("edited", 0, 0.125)
    run = search_registered_profiles(
        BASE,
        (BASE.profile, edited),
        LIMITS,
        register,
        scope,
        _cost,
        budget=2,
        penalty_objective=PENALTY,
        additional_observations=lambda _: cached,
    )
    assert run.scan.frontier == (BASE.profile.level_model,)
    assert run.scan.evaluated[1].status(scope) is RuleStatus.UNVERIFIED
    assert run.grades[1][1].report.results[-1].observation is None
    stale_policy = replace(cached, basis=_ref("previous basis"))
    assert not assess_profile_grade(BASE.profile, register, additional_observations=stale_policy).eligible
