"""Analytic controls for the vertical geometry boundary in ADR 0001."""

from dataclasses import replace
from math import inf, nan, nextafter

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.vertical import (
    GradeLine,
    ParabolicCurve,
    ReferenceOffset,
    VerticalError,
    VerticalErrorCode,
    VerticalProfile,
)

# Predeclared small, local binary64 oracle tolerances from docs/VERTICAL.md.
METRE_ATOL = 1e-9
GRADE_ATOL = 1e-12
RATE_ATOL_PER_M = 1e-12

ALIGNMENT = RevisionRef("p", "alignment", "a1")
FRAME = RevisionRef("p", "frame", "f2")
FINISHED = RevisionRef("p", "finished", "f3")
SUBGRADE = RevisionRef("p", "subgrade", "s1")
DATUM = "synthetic vertical datum"
LOWER = Approach.FROM_LOWER_S
HIGHER = Approach.FROM_HIGHER_S


@pytest.fixture
def linear() -> VerticalProfile:
    """Construct the 100 m finished-surface reference grade line."""
    return VerticalProfile(
        ALIGNMENT,
        FRAME,
        100,
        DATUM,
        FINISHED,
        ReferenceKind.FINISHED_SURFACE,
        "centreline",
        (GradeLine("line", 0, 100, 10, 0.02),),
        reference_offsets=(ReferenceOffset(SUBGRADE, ReferenceKind.SUBGRADE, "centreline", -0.45),),
    )


@pytest.fixture
def crest(linear: VerticalProfile) -> VerticalProfile:
    """Construct the reviewed analytic 20 to 60 m parabola between two lines."""
    return replace(
        linear,
        elements=(
            GradeLine("approach", 0, 20, 10, 0.05),
            ParabolicCurve("crest", 20, 60, 11, 0.05, -0.03),
            GradeLine("departure", 60, 100, 11.4, -0.03),
        ),
    )


def test_line_terminal_tie_and_reverse(linear: VerticalProfile) -> None:
    """Verify the canonical and reverse level, grade and endpoint identity."""
    forward = linear.evaluate(40, HIGHER)
    reverse = linear.evaluate(60, LOWER, reverse=True)
    assert forward.location == reverse.location == EngineeringLocation(ALIGNMENT, FRAME, 40)
    assert forward.profile_element_id == reverse.profile_element_id == "line"
    assert forward.elevation_m == pytest.approx(10.8, rel=0, abs=METRE_ATOL)
    assert reverse.elevation_m == forward.elevation_m
    assert forward.grade_dz_ds == pytest.approx(0.02, rel=0, abs=GRADE_ATOL)
    assert reverse.grade_dz_ds == -forward.grade_dz_ds
    assert forward.grade_rate_per_m == reverse.grade_rate_per_m == 0
    reverse_tie = linear.evaluate(0, HIGHER, reverse=True)
    assert reverse_tie.s_m == 100
    assert reverse_tie.elevation_m == pytest.approx(12, rel=0, abs=METRE_ATOL)
    assert reverse_tie.grade_dz_ds == pytest.approx(-0.02, rel=0, abs=GRADE_ATOL)
    assert linear.evaluate(100, LOWER).elevation_m == reverse_tie.elevation_m
    assert linear.evaluate(0, HIGHER).elevation_m == 10
    assert linear.evaluate(100, LOWER, reverse=True).s_m == 0


def test_station_equation_keeps_both_levels(linear: VerticalProfile) -> None:
    """Resolve repeat display labels to their own canonical physical levels."""
    stations = StationMap(ALIGNMENT, FRAME, (StationBranch("back", 0, 50, 0), StationBranch("ahead", 50, 100, 40)))
    matches = stations.inverse(45)
    assert [(match.branch_id, match.location.s_m) for match in matches] == [("back", 45), ("ahead", 55)]
    for match, expected_level in zip(matches, (10.9, 11.1), strict=True):
        request = SampleQuery(match.location, FINISHED, ReferenceKind.FINISHED_SURFACE, "centreline", DATUM, LOWER)
        sample = linear.sample(request)
        assert sample.location == match.location
        assert sample.elevation_m == pytest.approx(expected_level, rel=0, abs=METRE_ATOL)
        assert linear.evaluate(100 - sample.s_m, HIGHER, reverse=True).location == match.location


def test_mapping_and_context(linear: VerticalProfile) -> None:
    """Require exact pinned identities, datum and an explicit target mapping."""
    location = EngineeringLocation(ALIGNMENT, FRAME, 40)
    request = SampleQuery(location, SUBGRADE, ReferenceKind.SUBGRADE, "centreline", DATUM, HIGHER)
    mapped = linear.sample(request)
    assert mapped.elevation_m == pytest.approx(10.35, rel=0, abs=METRE_ATOL)
    assert mapped.grade_dz_ds == pytest.approx(0.02, rel=0, abs=GRADE_ATOL)
    assert mapped.grade_rate_per_m == 0
    assert mapped.profile_element_id == "line"

    for bad_context in (
        replace(request, vertical_datum="other datum"),
        replace(request, location=replace(location, alignment=replace(ALIGNMENT, revision_id="a2"))),
        replace(request, location=replace(location, spatial_context=replace(FRAME, revision_id="f3"))),
    ):
        with pytest.raises(VerticalError) as caught:
            linear.sample(bad_context)
        assert caught.value.code is VerticalErrorCode.INCOMPATIBLE_CONTEXT

    for missing in (
        replace(request, kind=ReferenceKind.RAILHEAD),
        replace(request, component_id="other"),
        replace(request, level_model=replace(SUBGRADE, revision_id="s2")),
    ):
        with pytest.raises(VerticalError) as caught:
            linear.sample(missing)
        assert caught.value.code is VerticalErrorCode.MISSING_REFERENCE_MAPPING

    with pytest.raises(VerticalError) as caught:
        replace(linear, reference_offsets=linear.reference_offsets * 2)
    assert caught.value.code is VerticalErrorCode.INCOMPATIBLE_CONTEXT
    with pytest.raises(VerticalError) as caught:
        replace(linear, reference_offsets=(ReferenceOffset(FINISHED, ReferenceKind.FINISHED_SURFACE, "centreline", 0),))
    assert caught.value.code is VerticalErrorCode.INCOMPATIBLE_CONTEXT
    with pytest.raises(VerticalError) as caught:
        replace(
            linear,
            reference_offsets=(
                ReferenceOffset(replace(SUBGRADE, project_id="q"), ReferenceKind.SUBGRADE, "centreline", 0),
            ),
        )
    assert caught.value.code is VerticalErrorCode.INCOMPATIBLE_CONTEXT


@pytest.mark.parametrize(
    ("station", "approach", "reverse", "code"),
    [
        (-1, HIGHER, False, VerticalErrorCode.OUTSIDE_DOMAIN),
        (101, LOWER, False, VerticalErrorCode.OUTSIDE_DOMAIN),
        (-1, HIGHER, True, VerticalErrorCode.OUTSIDE_DOMAIN),
        (101, LOWER, True, VerticalErrorCode.OUTSIDE_DOMAIN),
        (0, LOWER, False, VerticalErrorCode.UNAVAILABLE_APPROACH),
        (100, HIGHER, False, VerticalErrorCode.UNAVAILABLE_APPROACH),
        (0, LOWER, True, VerticalErrorCode.UNAVAILABLE_APPROACH),
        (100, HIGHER, True, VerticalErrorCode.UNAVAILABLE_APPROACH),
        (nextafter(0.0, inf), HIGHER, True, VerticalErrorCode.NUMERICAL_RANGE),
    ],
)
def test_invalid_queries(
    linear: VerticalProfile, station: float, approach: Approach, reverse: bool, code: VerticalErrorCode
) -> None:
    """Reject extrapolation, unavailable approaches and reversal endpoint aliasing."""
    with pytest.raises(VerticalError) as caught:
        linear.evaluate(station, approach, reverse=reverse)
    assert caught.value.code is code


@pytest.mark.parametrize(
    ("station", "left_id", "right_id", "elevation", "grade", "left_rate", "right_rate"),
    [
        (20, "approach", "crest", 11, 0.05, 0, -0.002),
        (60, "crest", "departure", 11.4, -0.03, -0.002, 0),
    ],
)
def test_parabolic_joins(
    crest: VerticalProfile,
    station: float,
    left_id: str,
    right_id: str,
    elevation: float,
    grade: float,
    left_rate: float,
    right_rate: float,
) -> None:
    """Compare both analytic join limits and verify derivative side reversal."""
    lower, higher = crest.evaluate(station, LOWER), crest.evaluate(station, HIGHER)
    assert lower.profile_element_id == left_id
    assert higher.profile_element_id == right_id
    for sample, rate in ((lower, left_rate), (higher, right_rate)):
        assert sample.elevation_m == pytest.approx(elevation, rel=0, abs=METRE_ATOL)
        assert sample.grade_dz_ds == pytest.approx(grade, rel=0, abs=GRADE_ATOL)
        assert sample.grade_rate_per_m == pytest.approx(rate, rel=0, abs=RATE_ATOL_PER_M)
    for approach, forwards in ((HIGHER, lower), (LOWER, higher)):
        reverse = crest.evaluate(100 - station, approach, reverse=True)
        assert reverse.location == forwards.location
        assert reverse.profile_element_id == forwards.profile_element_id
        assert reverse.elevation_m == forwards.elevation_m
        assert reverse.grade_dz_ds == -forwards.grade_dz_ds
        assert reverse.grade_rate_per_m == forwards.grade_rate_per_m
    assert crest.evaluate(nextafter(station, -inf), HIGHER).profile_element_id == left_id
    assert crest.evaluate(nextafter(station, inf), LOWER).profile_element_id == right_id


@pytest.mark.parametrize("mirror", [1, -1])
def test_analytic_curve_and_extremum(crest: VerticalProfile, mirror: int) -> None:
    """Use an independent local polynomial for the crest and its mirrored sag."""
    curve = ParabolicCurve("curve", 20, 60, 11, mirror * 0.05, mirror * -0.03)
    for s_m in (20.0, 26.0, 40.0, 45.0, 54.0, 60.0):
        x = s_m - 20
        expected_elevation = 11 + mirror * (0.05 * x - 0.001 * x**2)
        expected_grade = mirror * (0.05 - 0.002 * x)
        z, grade = curve.ordinates_at(s_m)
        assert z == pytest.approx(expected_elevation, rel=0, abs=METRE_ATOL)
        assert grade == pytest.approx(expected_grade, rel=0, abs=GRADE_ATOL)

    extremum = curve.interior_extremum()
    assert extremum is not None
    assert extremum.is_crest is (mirror > 0)
    assert extremum.s_m == pytest.approx(45, rel=0, abs=METRE_ATOL)
    assert extremum.elevation_m == pytest.approx(11 + mirror * 0.625, rel=0, abs=METRE_ATOL)
    assert curve.grade_rate_per_m == pytest.approx(mirror * -0.002, rel=0, abs=RATE_ATOL_PER_M)
    low, high = crest.grade_bounds()
    assert low == pytest.approx(-0.03, rel=0, abs=GRADE_ATOL)
    assert high == pytest.approx(0.05, rel=0, abs=GRADE_ATOL)
    # Synthetic externally supplied grade limits with exact inclusive comparisons.
    assert -0.03 <= low
    assert high <= 0.05
    assert high > nextafter(0.05, -inf)


@pytest.mark.parametrize(("g0", "g1"), [(0, 0.01), (0.01, 0), (0.01, 0.03), (-0.01, -0.03)])
def test_no_interior_stationary_point(g0: float, g1: float) -> None:
    """Distinguish end zeros and same-sign grades from interior extrema."""
    assert ParabolicCurve("no_root", 0, 100, 10, g0, g1).interior_extremum() is None


@pytest.mark.parametrize(
    "elements",
    [
        (),
        (GradeLine("nonzero_start", 1, 100, 10, 0.02),),
        (GradeLine("short", 0, 99, 10, 0.02),),
        (GradeLine("long", 0, 101, 10, 0.02),),
        (GradeLine("first", 0, 50, 10, 0.02), GradeLine("gap", 51, 100, 11, 0.02)),
        (GradeLine("first", 0, 50, 10, 0.02), GradeLine("overlap", 49, 100, 11, 0.02)),
        (GradeLine("duplicate", 0, 50, 10, 0.02), GradeLine("duplicate", 50, 100, 11, 0.02)),
    ],
)
def test_profile_partition(linear: VerticalProfile, elements: tuple[GradeLine, ...]) -> None:
    """Reject invalid coverage even when elevations and grades meet."""
    with pytest.raises(VerticalError) as caught:
        replace(linear, elements=elements)
    assert caught.value.code is VerticalErrorCode.INVALID_PARTITION


def test_join_tolerances_and_declared_break(linear: VerticalProfile) -> None:
    """Keep elevation and grade continuity separate; retain actual limits."""
    first = GradeLine("first", 0, 50, 10, 0.02)
    high = GradeLine("high", 50, 100, 11.25, 0.02)
    with pytest.raises(VerticalError) as caught:
        replace(linear, elements=(first, high))
    assert caught.value.code is VerticalErrorCode.DISCONTINUOUS_ELEVATION
    allowed = replace(linear, elements=(first, high), elevation_tolerance_m=0.25)
    assert allowed.evaluate(50, LOWER).elevation_m == 11
    assert allowed.evaluate(50, HIGHER).elevation_m == 11.25
    with pytest.raises(VerticalError) as caught:
        replace(allowed, elevation_tolerance_m=nextafter(0.25, -inf), grade_breaks_m=(50,))
    assert caught.value.code is VerticalErrorCode.DISCONTINUOUS_ELEVATION

    slope = GradeLine("slope", 50, 100, 11, -0.04)
    with pytest.raises(VerticalError) as caught:
        replace(linear, elements=(first, slope))
    assert caught.value.code is VerticalErrorCode.DISCONTINUOUS_GRADE
    permitted = replace(linear, elements=(first, slope), grade_breaks_m=(50,))
    assert permitted.evaluate(50, LOWER).grade_dz_ds == 0.02
    assert permitted.evaluate(50, HIGHER).grade_dz_ds == -0.04
    assert permitted.evaluate(50, HIGHER, reverse=True).grade_dz_ds == -0.02
    assert permitted.evaluate(50, LOWER, reverse=True).grade_dz_ds == 0.04
    assert permitted.grade_bounds() == (-0.04, 0.02)
    assert replace(linear, elements=(first, slope), grade_tolerance=0.06).grade_bounds() == (-0.04, 0.02)
    for invalid_breaks in ((50, 50), (0,), (49,), (100,)):
        with pytest.raises(VerticalError) as caught:
            replace(permitted, grade_breaks_m=invalid_breaks)
        assert caught.value.code is VerticalErrorCode.INVALID_PARTITION


@pytest.mark.parametrize("value", [nan, inf, -inf, 2**53 + 1])
def test_invalid_numeric_inputs(linear: VerticalProfile, value: float) -> None:
    """Reject nonfinite or lossy numerical inputs at their public entry points."""
    with pytest.raises(ValueError, match="representable"):
        GradeLine("line", 0, 100, value, 0.02)
    with pytest.raises(ValueError, match="representable"):
        ParabolicCurve("curve", 0, 100, 10, 0.02, value)
    with pytest.raises(ValueError, match="representable"):
        linear.evaluate(value, HIGHER)


def test_malformed_and_degenerate_geometry(linear: VerticalProfile) -> None:
    """Reject Boolean numbers, nonpositive lengths and collapsed parabolas."""
    with pytest.raises(TypeError, match="built-in"):
        GradeLine("line", 0, True, 10, 0.02)
    with pytest.raises(ValueError, match="nonempty"):
        GradeLine(" ", 0, 100, 10, 0.02)
    with pytest.raises(VerticalError) as caught:
        GradeLine("line", 10, 10, 10, 0.02)
    assert caught.value.code is VerticalErrorCode.INVALID_PARTITION
    with pytest.raises(VerticalError) as caught:
        ParabolicCurve("curve", 0, 100, 10, 0.02, 0.02)
    assert caught.value.code is VerticalErrorCode.UNSUPPORTED_GEOMETRY
    with pytest.raises(ValueError, match="nonnegative"):
        replace(linear, elevation_tolerance_m=-1)
    with pytest.raises(VerticalError) as caught:
        linear.elements[0].ordinates_at(101)
    assert caught.value.code is VerticalErrorCode.OUTSIDE_DOMAIN


def test_extreme_finite_parameters_and_derived_overflow(linear: VerticalProfile) -> None:
    """Retain finite cancellation and fail explicit unrepresentable outputs."""
    assert GradeLine("line", 0, 2, -1e308, 1e308).z_end_m == 1e308
    parabola = ParabolicCurve("curve", 0, 4, 0, 1e308, -1e308)
    assert parabola.grade_rate_per_m == -5e307
    assert parabola.ordinates_at(2) == (1e308, 0)
    with pytest.raises(VerticalError) as caught:
        GradeLine("line", 0, 2, 1e308, 1e308)
    assert caught.value.code is VerticalErrorCode.NUMERICAL_RANGE
    with pytest.raises(VerticalError) as caught:
        ParabolicCurve("curve", 0, 1, 0, 1e308, -1e308)
    assert caught.value.code is VerticalErrorCode.NUMERICAL_RANGE
    with pytest.raises(VerticalError) as caught:
        ParabolicCurve("curve", 0, 10, 0, 1e308, -1e308)
    assert caught.value.code is VerticalErrorCode.NUMERICAL_RANGE

    large = replace(
        linear,
        elements=(GradeLine("line", 0, 100, 1e308, 0),),
        reference_offsets=(ReferenceOffset(SUBGRADE, ReferenceKind.SUBGRADE, "centreline", 1e308),),
    )
    query = SampleQuery(
        EngineeringLocation(ALIGNMENT, FRAME, 0), SUBGRADE, ReferenceKind.SUBGRADE, "centreline", DATUM, HIGHER
    )
    with pytest.raises(VerticalError) as caught:
        large.sample(query)
    assert caught.value.code is VerticalErrorCode.NUMERICAL_RANGE
