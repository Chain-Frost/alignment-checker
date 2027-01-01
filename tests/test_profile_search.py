"""Independent analytic controls for fixed-plan profile enumeration."""

from dataclasses import replace

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.profile_search import LevelLock, ProfileLimits, search_profiles
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("p", name, "1")


FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(_ref("road"), FRAME.ref, 10)
BASE = AlignmentGeometry(
    ProjectSnapshot(_ref("project"), (FRAME,), (DOMAIN,)),
    HorizontalAlignment(DOMAIN, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 10, 0, 0, 0),), 0, 0),
    VerticalProfile(
        _ref("road"),
        FRAME.ref,
        10,
        "local Z",
        _ref("base"),
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("line", 0, 10, 0, 0),),
    ),
)
RULE, WORKS, CROSS = map(_ref, ("limits", "works", "cross"))
COST = Objective("total", "AUD")
SCOPE = Scope(_ref("basis"), (RULE, WORKS, CROSS), (COST,))
LIMITS = ProfileLimits(RULE, 0, 3, 1, 1, ())
PROFILES = tuple(
    replace(BASE.profile, level_model=_ref(str(z)), elements=(GradeLine("line", 0, 10, z, 0),)) for z in range(4)
)


def _cost(geometry: AlignmentGeometry) -> Evidence:
    assert geometry.plan is BASE.plan
    profile = geometry.profile
    z = profile.evaluate(5, Approach.FROM_HIGHER_S).elevation_m
    # Level ground at one metre. Unit-width strip, AUD 2 per cubic metre.
    total = 10 * abs(z - 1) * 2 + (30 if z < 2 else 0)
    return Evidence(
        profile.level_model,
        SCOPE.basis,
        ((WORKS, RuleStatus.PASS), (CROSS, RuleStatus.PASS)),
        (Interval(COST, total, total),),
    )


def test_cost_tradeoff() -> None:
    """The crossing premium shifts the least cost level from 1 to 2 m."""
    scan = search_profiles(BASE, PROFILES, LIMITS, SCOPE, _cost, budget=4)
    assert [row.values[0].low for row in scan.evaluated] == [50, 30, 20, 40]
    assert scan.frontier == (_ref("2"),)
    assert scan.stop is Stop.COMPLETE
    short = search_profiles(BASE, PROFILES, LIMITS, SCOPE, _cost, budget=2)
    assert short.stop is Stop.CAPPED
    assert short.frontier == (_ref("1"),)

    def missing(g: AlignmentGeometry) -> Evidence:
        return replace(_cost(g), checks=((WORKS, RuleStatus.PASS),))

    unknown = search_profiles(BASE, PROFILES, LIMITS, SCOPE, missing, budget=4)
    assert not unknown.frontier
    assert not unknown.all_failed


def test_crest_limits_and_locks() -> None:
    """A level cap can be exceeded strictly between equal endpoints."""
    crest = replace(BASE.profile, level_model=_ref("crest"), elements=(ParabolicCurve("crest", 0, 10, 1, 1, -1),))
    assert not LIMITS.accepts(crest)
    assert replace(LIMITS, maximum_m=3.5).accepts(crest)
    assert not replace(LIMITS, maximum_m=4, max_abs_grade=0.99).accepts(crest)
    assert not replace(LIMITS, maximum_m=4, max_abs_grade_rate_per_m=0.19).accepts(crest)
    locked = replace(LIMITS, locks=(LevelLock(2, Approach.FROM_HIGHER_S, 1.01, 0),))
    assert search_profiles(BASE, PROFILES, locked, SCOPE, _cost, budget=4).all_failed


def test_stale_profile_and_basis() -> None:
    """Prevent a candidate from redefining a lock or reusing a revision."""
    for p in (
        replace(PROFILES[1], vertical_datum="other"),
        replace(PROFILES[1], grade_tolerance=1),
        replace(PROFILES[1], level_model=BASE.profile.level_model),
    ):
        with pytest.raises(ValueError, match=r"Fixed|revision"):
            search_profiles(BASE, (p,), LIMITS, SCOPE, _cost, budget=1)
    with pytest.raises(ValueError, match="candidate"):
        search_profiles(BASE, PROFILES, LIMITS, SCOPE, lambda _: _cost(BASE), budget=4)


def test_stop_between_profiles() -> None:
    """Preserve the first complete assessment at cancellation."""
    stop = iter((False, True))
    scan = search_profiles(BASE, PROFILES, LIMITS, SCOPE, _cost, budget=4, cancelled=lambda: next(stop))
    assert scan.stop is Stop.CANCELLED
    assert scan.frontier == (_ref("0"),)
