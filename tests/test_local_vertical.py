"""Compare local grade alternatives with an independent synthetic control."""

from dataclasses import replace
from itertools import product

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.local_vertical import LocalInterval, LocalSearch, search_local_profiles
from alignment_checker.profile_search import LevelLock, ProfileLimits
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, ParabolicCurve, ReferenceOffset, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("p", name, "1")


FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(_ref("road"), FRAME.ref, 32)
BASE = AlignmentGeometry(
    ProjectSnapshot(_ref("project"), (FRAME,), (DOMAIN,)),
    HorizontalAlignment(DOMAIN, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 32, 0, 0, 0),), 0, 0),
    VerticalProfile(
        _ref("road"),
        FRAME.ref,
        32,
        "local Z",
        _ref("level"),
        ReferenceKind.SUBGRADE,
        "axis",
        (
            GradeLine("first", 0, 4, 10, 0),
            GradeLine("local-0-0", 4, 12, 10, 0),
            GradeLine("fixed", 12, 20, 10, 0),
            GradeLine("edit", 20, 28, 10, 0),
            GradeLine("last", 28, 32, 10, 0),
        ),
    ),
)
FROM_HIGHER = Approach.FROM_HIGHER_S
FROM_LOWER = Approach.FROM_LOWER_S
RULE, EARTHWORKS, CROSSINGS = map(_ref, ("limits", "earthworks", "crossings"))
COST = Objective("total", "AUD")
SCOPE = Scope(_ref("basis"), (RULE, EARTHWORKS, CROSSINGS), (COST,))
LIMITS = ProfileLimits(RULE, 8, 12, 1, 0.5, (LevelLock(16, FROM_HIGHER, 10, 0),))
WINDOWS = (LocalInterval(4, 12, (0, 1, 2)), LocalInterval(20, 28, (0, 1, 2)))


def _cost(geometry: AlignmentGeometry) -> Evidence:
    assert geometry.plan is BASE.plan
    profile = geometry.profile

    def level(s: float) -> float:
        approach = FROM_LOWER if s == profile.plan_length_m else FROM_HIGHER
        return profile.evaluate(s, approach).elevation_m

    # Integrate the actual profile via Simpson quadrature on each quadratic span.
    volume = sum((level(s) + 4 * level(s + 1) + level(s + 2) - 60) / 3 for s in range(0, 32, 2))
    total = 2 * volume + 50 * ((level(8) < 11) + (level(24) < 12))
    return Evidence(
        profile.level_model,
        SCOPE.basis,
        ((EARTHWORKS, RuleStatus.PASS), (CROSSINGS, RuleStatus.PASS)),
        (Interval(COST, total, total),),
    )


def _search(limits: ProfileLimits = LIMITS, *, budget: int = 9) -> LocalSearch:
    return search_local_profiles(BASE, WINDOWS, limits, SCOPE, _cost, budget=budget)


def test_exhaustive_independent_edits() -> None:
    """Preserve immutable elements, exact ties and the analytic minimum."""
    results = _search()
    assert results.catalogue_size == 9
    assert results.scan.stop is Stop.COMPLETE
    assert results.trials[0].profile is BASE.profile
    expected: dict[tuple[float, ...], float] = {
        (a, b): 8 * (a + b) + 50 * ((a < 1) + (b < 2)) for a, b in product(range(3), repeat=2)
    }
    for trial, row in zip(results.trials, results.scan.evaluated, strict=True):
        profile = trial.profile
        assert profile is not None
        assert row.status(SCOPE) is RuleStatus.PASS
        assert row.values[0].low == pytest.approx(expected[trial.offsets_m], abs=1e-12, rel=0)
        assert all(any(part is BASE.profile.elements[i] for part in profile.elements) for i in (0, 2, 4))
        for start, shift in zip((4, 20), trial.offsets_m, strict=True):
            for tie in (start, start + 8):
                for approach in (FROM_LOWER, FROM_HIGHER):
                    sample = profile.evaluate(tie, approach)
                    assert sample.elevation_m == 10
                    assert sample.grade_dz_ds == 0
            midpoint = profile.evaluate(start + 4, FROM_HIGHER)
            quarter = profile.evaluate(start + 2, FROM_HIGHER)
            assert midpoint.elevation_m == 10 + shift
            assert midpoint.grade_dz_ds == 0
            assert abs(quarter.grade_dz_ds) == shift / 2
            assert abs(quarter.grade_rate_per_m) == shift / 4
    best = min(expected, key=lambda offsets: expected[offsets])
    winner = next(t for t in results.trials if t.offsets_m == best)
    assert best == (1, 2)
    assert results.scan.frontier == (winner.revision,)
    assert _search().scan.order == results.scan.order
    reverse_choices = tuple(replace(w, offsets_m=w.offsets_m[::-1]) for w in WINDOWS)
    reverse = search_local_profiles(BASE, reverse_choices, LIMITS, SCOPE, _cost, budget=9)
    assert reverse.scan.frontier == (winner.revision,)


def test_grade_rate_level_locks_and_missing_evidence() -> None:
    """Governing geometry yields failure before independent ranking."""
    winner = (1.0, 2.0)
    for limits in (
        replace(LIMITS, max_abs_grade=0.75),
        replace(LIMITS, max_abs_grade_rate_per_m=0.4),
        replace(LIMITS, maximum_m=11.5),
        replace(LIMITS, locks=(*LIMITS.locks, LevelLock(24, FROM_HIGHER, 10, 0))),
    ):
        results = _search(limits)
        index = [trial.offsets_m for trial in results.trials].index(winner)
        row = results.scan.evaluated[index]
        assert row.status(SCOPE) is RuleStatus.FAIL
        assert row.checks == ((RULE, RuleStatus.FAIL),)
        assert not row.values

    def unavailable(g: AlignmentGeometry) -> Evidence:
        return replace(_cost(g), checks=((EARTHWORKS, RuleStatus.PASS),))

    unknown = search_local_profiles(BASE, WINDOWS, LIMITS, SCOPE, unavailable, budget=9)
    assert all(row.status(SCOPE) is RuleStatus.UNVERIFIED for row in unknown.scan.evaluated)
    assert not unknown.scan.frontier
    assert not unknown.scan.all_failed


def test_bounded_and_cancelled_search() -> None:
    """Preserve completed evidence and distinguish exhaustion from a cap."""
    limited = _search(budget=2)
    assert limited.scan.stop is Stop.CAPPED
    assert limited.catalogue_size == 9
    assert len(limited.scan.order) == 3
    assert len(limited.trials) == len(limited.scan.evaluated) == 2
    assert not limited.scan.all_failed
    stop = iter((False, True))
    cancelled = search_local_profiles(BASE, WINDOWS, LIMITS, SCOPE, _cost, budget=9, cancelled=lambda: next(stop))
    assert cancelled.scan.stop is Stop.CANCELLED
    assert len(cancelled.trials) == 1
    assert cancelled.scan.frontier == (BASE.profile.level_model,)
    failing = replace(LIMITS, locks=(LevelLock(16, FROM_HIGHER, 11, 0),))
    assert _search(failing).scan.all_failed
    assert not _search(failing, budget=2).scan.all_failed


def test_reject_unsupported_mask_and_stale_evidence() -> None:
    """Fail closed for invalid masks, stale evidence and unresolved offsets."""
    for windows in ((LocalInterval(5, 12, (1,)),), (*WINDOWS, LocalInterval(12, 20, (1,)))):
        with pytest.raises(ValueError, match="boundaries"):
            search_local_profiles(BASE, windows, LIMITS, SCOPE, _cost, budget=9)

    break_source = replace(BASE, profile=replace(BASE.profile, grade_breaks_m=(12,)))
    with pytest.raises(ValueError, match="interior grade break"):
        search_local_profiles(break_source, (LocalInterval(4, 20, (1,)),), LIMITS, SCOPE, _cost, budget=9)

    offset = ReferenceOffset(_ref("surface"), ReferenceKind.FINISHED_SURFACE, "axis", 1)
    offset_source = replace(BASE, profile=replace(BASE.profile, reference_offsets=(offset,)))
    with pytest.raises(ValueError, match="reference offsets"):
        search_local_profiles(offset_source, WINDOWS, LIMITS, SCOPE, _cost, budget=9)

    with pytest.raises(ValueError, match="different candidate"):
        search_local_profiles(BASE, WINDOWS, LIMITS, SCOPE, lambda _: _cost(BASE), budget=2)


def test_reconstruction_failure_is_unverified() -> None:
    """A rounded-away proposal does not prove that its model is infeasible."""
    windows = (LocalInterval(4, 12, (1e-20,)),)
    result = search_local_profiles(BASE, windows, LIMITS, SCOPE, _cost, budget=1)
    assert result.scan.stop is Stop.COMPLETE
    assert result.scan.evaluated[0].status(SCOPE) is RuleStatus.UNVERIFIED
    assert not result.scan.all_failed
    assert result.trials[0].profile is None
    assert result.trials[0].build_error == "Nonzero shift is below midpoint elevation resolution"


def test_curve_and_nonzero_end_grades() -> None:
    """Reconstruct a curved source interval while retaining both source ties."""
    curve = ParabolicCurve("curve", 4, 12, 10, 0, 0.5)
    fixed = GradeLine("fixed", 12, 20, 12, 0.5)
    parts = (BASE.profile.elements[0], curve, fixed, GradeLine("end", 20, 32, 16, 0.5))
    baseline = replace(BASE, profile=replace(BASE.profile, elements=parts))
    limits = replace(LIMITS, locks=(), maximum_m=22)
    result = search_local_profiles(baseline, (LocalInterval(4, 12, (-1,)),), limits, SCOPE, _cost, budget=1)
    profile = result.trials[0].profile
    assert profile is not None
    assert profile.elements[-2] is fixed
    first, last = profile.elements[1], profile.elements[-3]
    assert first.ordinates_at(4) == curve.ordinates_at(4)
    assert last.ordinates_at(12) == curve.ordinates_at(12)
    assert profile.evaluate(8, FROM_HIGHER).elevation_m == 9.5
