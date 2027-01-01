"""Analytic fixed-end profile reconstruction and independent screening."""

from math import nextafter

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scope
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.profile_search import ProfileLimits, search_profiles
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.pvi import VerticalIntersection, rebuild_profile
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile


def _r(name: str) -> RevisionRef:
    return RevisionRef("design", name, "1")


FRAME = SpatialContext(_r("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(_r("route"), FRAME.ref, 100)
SOURCE = VerticalProfile(
    DOMAIN.ref,
    FRAME.ref,
    100,
    "local Z",
    _r("baseline"),
    ReferenceKind.SUBGRADE,
    "axis",
    (GradeLine("line", 0, 100, 10, 0),),
)


def _make(name: str, *points: VerticalIntersection) -> VerticalProfile:
    return rebuild_profile(SOURCE, _r(name), points, level_residual_m=1e-12, station_residual_m=0)


def test_crest_sag() -> None:
    """Two touching 20 m curves connect grades 0.05, -0.2 and 0.05."""
    p = _make("wave", VerticalIntersection(40, 12, 20), VerticalIntersection(60, 8, 20))
    assert [e.s_start_m for e in p.elements] == [0, 30, 50, 70]
    for s, z in [(0, 10), (30, 11.5), (34, 11.6), (40, 11.375), (50, 10), (60, 8.625), (66, 8.4), (70, 8.5), (100, 10)]:
        sample = p.evaluate(s, Approach.FROM_LOWER_S if s else Approach.FROM_HIGHER_S)
        assert sample.elevation_m == pytest.approx(z, abs=1e-12, rel=0)
    assert isinstance(p.elements[1], ParabolicCurve)
    assert p.elements[1].grade_end_dz_ds == p.elements[2].grade_start_dz_ds
    assert _make("straight").elements[0].z_end_m == 10


def test_screen() -> None:
    """Reprice candidates and reject an otherwise preferable overheight crest."""
    base = AlignmentGeometry(
        ProjectSnapshot(_r("project"), (FRAME,), (DOMAIN,)),
        HorizontalAlignment(DOMAIN, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 100, 0, 0, 0),), 0, 0),
        SOURCE,
    )
    limits = ProfileLimits(_r("limits"), 9, 12, 1, 1, ())
    metric = Objective("shortfall", "m")
    scope = Scope(_r("basis"), (limits.rule, _r("crossing")), (metric,))
    candidates = tuple(_make(f"level{z}", VerticalIntersection(50, z, 20)) for z in (11, 12, 13))

    def assess(g: AlignmentGeometry) -> Evidence:
        clearance = g.profile.evaluate(50, Approach.FROM_LOWER_S).elevation_m - 10
        value = 3 - clearance
        return Evidence(
            g.profile.level_model, scope.basis, ((_r("crossing"), RuleStatus.PASS),), (Interval(metric, value, value),)
        )

    scan = search_profiles(base, candidates, limits, scope, assess, budget=3)
    assert scan.frontier == (_r("level12"),)
    assert scan.evaluated[-1].status(scope) is RuleStatus.FAIL
    assert scan.evaluated[1].values[0].low == pytest.approx(1.2, abs=1e-12, rel=0)


@pytest.mark.parametrize(
    "points",
    [
        (VerticalIntersection(50, 12, 102),),
        (VerticalIntersection(40, 11, 30), VerticalIntersection(60, 9, 20)),
        (VerticalIntersection(50, 11, 1e-16),),
        (VerticalIntersection(50, 10, 20),),
        (VerticalIntersection(50, 11, nextafter(20.0, 21.0)),),
        (VerticalIntersection(90, 12, 10), VerticalIntersection(60, 10, 10)),
    ],
)
def test_invalid(points: tuple[VerticalIntersection, ...]) -> None:
    """Reject overlaps, collapsed or collinear curves and unresolved half-lengths."""
    with pytest.raises(ValueError, match=r"Overlapping|Use GradeLine|Half-length|strictly increasing"):
        _make("invalid", *points)


def test_revision() -> None:
    """Changing a profile requires a fresh identity."""
    with pytest.raises(ValueError, match="fresh"):
        _make("baseline", VerticalIntersection(50, 11, 20))
