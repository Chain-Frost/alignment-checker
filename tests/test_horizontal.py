"""Synthetic controls predeclared in docs/HORIZONTAL.md."""

from dataclasses import replace
from fractions import Fraction
from math import cos, factorial, inf, pi, remainder, sin, sqrt, tau
from typing import cast

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import (
    HorizontalAlignment,
    HorizontalElement,
    HorizontalError,
    HorizontalErrorCode,
    HorizontalKind,
)
from alignment_checker.project import AlignmentDomain
from alignment_checker.stationing import StationBranch, StationError, StationErrorCode, StationMap

_ALIGNMENT = RevisionRef("project", "plan", "1")
_FRAME = RevisionRef("project", "engineering-frame", "2")
_POS = 1e-9
_ANGLE = 1e-12
_K = 1e-12
_QUARTER = 25 * pi / 2


def _plan(*elements: HorizontalElement, length: float | None = None) -> HorizontalAlignment:
    if length is None:
        length = elements[-1].end_s_m
    return HorizontalAlignment(AlignmentDomain(_ALIGNMENT, _FRAME, length), elements, _POS, _ANGLE)


def _loc(s: float) -> EngineeringLocation:
    return EngineeringLocation(_ALIGNMENT, _FRAME, s)


def _tangent(start: float = 0, length: float = 100, east: float = 0, name: str = "T") -> HorizontalElement:
    return HorizontalElement(name, HorizontalKind.TANGENT, start, length, east, 0, 0)


def _arc(sign: int, length: float = _QUARTER) -> HorizontalElement:
    return HorizontalElement("A", HorizontalKind.ARC, 0, length, 0, 0, 0, sign / 25, sign / 25)


def _assert_xy(a: tuple[float, float], b: tuple[float, float]) -> None:
    assert a == pytest.approx(b, abs=_POS, rel=0)


def _assert_heading(a: float, b: float) -> None:
    assert remainder(a - b, tau) == pytest.approx(0, abs=_ANGLE, rel=0)


def test_tangent_and_reversal() -> None:
    """Keep canonical identity while reversing the tangent."""
    alignment = _plan(_tangent())
    forward = alignment.evaluate(_loc(40))
    reverse = alignment.evaluate_reversed(60)
    assert forward.location == reverse.location == _loc(40)
    assert forward.element_id == reverse.element_id == "T"
    assert reverse.approach is Approach.FROM_LOWER_S
    _assert_xy((forward.east_m, forward.north_m), (40, 0))
    _assert_xy((reverse.east_m, reverse.north_m), (40, 0))
    _assert_heading(forward.heading_rad, 0)
    _assert_heading(reverse.heading_rad, pi)
    assert forward.curvature_per_m == reverse.curvature_per_m == 0
    assert alignment.evaluate_reversed(0).location == _loc(100)
    assert alignment.evaluate_reversed(100).location == _loc(0)


@pytest.mark.parametrize("sign", [1, -1])
def test_quarter_arc_signed_curvature_and_inverse(sign: int) -> None:
    """Compare each turn direction with circle geometry."""
    alignment = _plan(_arc(sign))
    end = alignment.evaluate(_loc(_QUARTER))
    _assert_xy((end.east_m, end.north_m), (25, sign * 25))
    _assert_heading(end.heading_rad, sign * pi / 2)
    reverse = alignment.evaluate_reversed(0)
    _assert_heading(reverse.heading_rad, sign * pi / 2 + pi)
    assert reverse.curvature_per_m == pytest.approx(-sign / 25, abs=_K, rel=0)

    radius_at_query = 20 / sqrt(2)
    (result,) = alignment.inverse(
        radius_at_query,
        sign * (25 - radius_at_query),
        spatial_context=_FRAME,
        station_tolerance_m=_POS,
        distance_tolerance_m=_POS,
    )
    assert result.sample.location.s_m == pytest.approx(_QUARTER / 2, abs=_POS, rel=0)
    assert result.distance_m == pytest.approx(5, abs=_POS, rel=0)
    assert result.left_offset_m == pytest.approx(sign * 5, abs=_POS, rel=0)


def _quadratic_heading_series(a: Fraction, b: Fraction, t: Fraction, *, sine: bool) -> float:
    # Integrate powers of (a*t + b*t²) term by term using exact rationals.
    # Incomplete sums through degree 23 certify these small-angle fixtures.
    total = Fraction()
    polynomial = [Fraction(1)]
    for n in range(24):
        if n % 2 == int(sine):
            integral = sum(term * t ** (i + 1) / (i + 1) for i, term in enumerate(polynomial))
            total += (-1) ** (n // 2) * integral / factorial(n)
        product = [Fraction()] * (len(polynomial) + 2)
        for i, coefficient in enumerate(polynomial):
            product[i + 1] += a * coefficient
            product[i + 2] += b * coefficient
        polynomial = product
    return float(total)


@pytest.mark.parametrize(("k0", "k1"), [(0, Fraction(1, 50)), (Fraction(1, 100), Fraction(-1, 50))])
def test_clothoid_against_independent_power_series(k0: Fraction | int, k1: Fraction) -> None:
    """Compare positions and derivatives with separate series controls."""
    length = 50
    a, b = length * Fraction(k0), length * (k1 - k0) / 2
    alignment = _plan(HorizontalElement("C", HorizontalKind.CLOTHOID, 0, length, 0, 0, 0, float(k0), float(k1)))
    for t in [Fraction(), Fraction(2, 5), Fraction(1)]:
        s = float(t * length)
        expected = (
            length * _quadratic_heading_series(a, b, t, sine=False),
            length * _quadratic_heading_series(a, b, t, sine=True),
        )
        sample = alignment.evaluate(_loc(s))
        _assert_xy((sample.east_m, sample.north_m), expected)
        _assert_heading(sample.heading_rad, float(a * t + b * t * t))
        assert sample.curvature_per_m == pytest.approx(float(k0 + t * (k1 - k0)), abs=_K, rel=0)
        reverse = alignment.evaluate_reversed(length - s)
        _assert_xy((reverse.east_m, reverse.north_m), expected)
        _assert_heading(reverse.heading_rad, sample.heading_rad + pi)
        assert reverse.curvature_per_m == -sample.curvature_per_m


def test_clothoid_inverse_perpendicular_foot() -> None:
    """Recover a transition station from an independently placed normal offset."""
    # At t = 1/2 the independent series gives the foot and heading = 1/8.
    half = Fraction(1, 2)
    east = 50 * _quadratic_heading_series(Fraction(), half, half, sine=False)
    north = 50 * _quadratic_heading_series(Fraction(), half, half, sine=True)
    alignment = _plan(HorizontalElement("C", HorizontalKind.CLOTHOID, 0, 50, 0, 0, 0, 0, 0.02))
    (root,) = alignment.inverse(
        east - 4 * sin(1 / 8),
        north + 4 * cos(1 / 8),
        spatial_context=_FRAME,
        station_tolerance_m=_POS,
        distance_tolerance_m=_POS,
    )
    assert root.sample.location.s_m == pytest.approx(25, abs=_POS, rel=0)
    assert root.left_offset_m == pytest.approx(4, abs=_POS, rel=0)
    assert root.distance_m == pytest.approx(4, abs=_POS, rel=0)


def test_station_jump_and_monotone_evaluation() -> None:
    """Keep repeated labels separate through monotone and reverse evaluation."""
    plan = _plan(_tangent(length=50), _tangent(50, 50, 50, "T2"))
    stations = StationMap(_ALIGNMENT, _FRAME, (StationBranch("A", 0, 50, 0), StationBranch("B", 50, 100, 40)))
    matches = stations.inverse(45)
    assert [(m.branch_id, m.location.s_m) for m in matches] == [("A", 45), ("B", 55)]
    for match in matches:
        canonical = plan.evaluate(match.location)
        reverse = plan.evaluate_reversed(100 - match.location.s_m)
        assert canonical.location == reverse.location
        assert stations.forward(reverse.location) == match
    with pytest.raises(StationError) as e:
        stations.inverse_one(45)
    assert e.value.code is StationErrorCode.AMBIGUOUS_STATION
    assert stations.forward(_loc(50)).station_m == 40
    assert stations.forward(_loc(50), back=True).station_m == 50
    points = tuple(map(_loc, (0, 20, 50, 50, 100)))
    assert plan.evaluate_many(points) == tuple(map(plan.evaluate, points))
    with pytest.raises(ValueError, match="nondecreasing"):
        plan.evaluate_many(reversed(points))


def test_wrapped_heading_and_one_sided_curvature() -> None:
    """Preserve incoming and outgoing derivatives at an exact join."""
    tangent = _tangent(length=10)
    arc = replace(_arc(1), start_s_m=10, east_m=10, heading_rad=tau)
    plan = _plan(tangent, arc)
    left = plan.evaluate(_loc(10), approach=Approach.FROM_LOWER_S)
    right = plan.evaluate(_loc(10))
    assert (left.element_id, right.element_id) == ("T", "A")
    assert (left.curvature_per_m, right.curvature_per_m) == (0, 1 / 25)
    reverse = plan.evaluate_reversed(plan.domain.length_m - 10)
    assert reverse.approach is Approach.FROM_LOWER_S
    assert reverse.element_id == "T"
    _assert_xy((left.east_m, left.north_m), (right.east_m, right.north_m))
    for point, side in ((0, Approach.FROM_LOWER_S), (plan.domain.length_m, Approach.FROM_HIGHER_S)):
        with pytest.raises(HorizontalError) as e:
            plan.evaluate(_loc(point), approach=side)
        assert e.value.code is HorizontalErrorCode.APPROACH_UNAVAILABLE


@pytest.mark.parametrize(
    ("elements", "length", "code"),
    [
        ((_tangent(length=50), _tangent(51, 49, 50, "T2")), 100, HorizontalErrorCode.STATION_GAP),
        ((_tangent(length=50), _tangent(49, 51, 50, "T2")), 100, HorizontalErrorCode.STATION_OVERLAP),
        ((_tangent(1, 99),), 100, HorizontalErrorCode.STATION_GAP),
        ((_tangent(),), 101, HorizontalErrorCode.STATION_GAP),
        ((_tangent(),), 99, HorizontalErrorCode.STATION_OVERLAP),
        ((_tangent(length=50), _tangent(50, 50, 51, "T2")), 100, HorizontalErrorCode.POSITION_DISCONTINUITY),
        (
            (_tangent(length=50), replace(_tangent(50, 50, 50, "T2"), heading_rad=0.1)),
            100,
            HorizontalErrorCode.HEADING_DISCONTINUITY,
        ),
        ((_tangent(length=50), _tangent(50, 50, 50)), 100, HorizontalErrorCode.INVALID_ELEMENT),
    ],
)
def test_invalid_alignment(elements: tuple[HorizontalElement, ...], length: float, code: HorizontalErrorCode) -> None:
    """Reject malformed intervals even if their geometry meets in plan."""
    with pytest.raises(HorizontalError) as e:
        _plan(*elements, length=length)
    assert e.value.code is code


def test_unsupported_geometry_and_invalid_elements() -> None:
    """Raise a typed outcome for unsupported families and degeneracies."""
    with pytest.raises(HorizontalError) as e:
        replace(_tangent(), kind=cast(HorizontalKind, "bloss"))
    assert e.value.code is HorizontalErrorCode.UNSUPPORTED_GEOMETRY
    with pytest.raises(HorizontalError) as e:
        _tangent(length=0)
    assert e.value.code is HorizontalErrorCode.INVALID_ELEMENT
    with pytest.raises(HorizontalError) as e:
        replace(_arc(1), kind=HorizontalKind.CLOTHOID)
    assert e.value.code is HorizontalErrorCode.INVALID_ELEMENT
    with pytest.raises(HorizontalError) as e:
        replace(_tangent(), kind=HorizontalKind.ARC)
    assert e.value.code is HorizontalErrorCode.INVALID_ELEMENT
    with pytest.raises(ValueError, match="finite"):
        _tangent(length=inf)
    with pytest.raises(HorizontalError) as e:
        _tangent(start=1e20, length=1)
    assert e.value.code is HorizontalErrorCode.INVALID_ELEMENT


def test_outside_domain_and_mismatched_identity() -> None:
    """Require the complete revision and canonical coverage."""
    plan = _plan(_tangent())
    with pytest.raises(HorizontalError) as e:
        plan.evaluate(_loc(100.001))
    assert e.value.code is HorizontalErrorCode.OUTSIDE_DOMAIN
    with pytest.raises(HorizontalError) as e:
        plan.evaluate_reversed(-1)
    assert e.value.code is HorizontalErrorCode.OUTSIDE_DOMAIN
    with pytest.raises(HorizontalError) as e:
        plan.evaluate(EngineeringLocation(replace(_ALIGNMENT, revision_id="2"), _FRAME, 0))
    assert e.value.code is HorizontalErrorCode.INCOMPATIBLE_CONTEXT


@pytest.mark.parametrize(
    ("east", "north", "s", "distance", "offset"), [(20, -3, 20, 3, -3), (104, 3, 100, 5, 3), (-4, 3, 0, 5, 3)]
)
def test_tangent_inverse(east: float, north: float, s: float, distance: float, offset: float) -> None:
    """Return perpendicular and clamped endpoint projections."""
    (projected,) = _plan(_tangent()).inverse(
        east,
        north,
        spatial_context=_FRAME,
        station_tolerance_m=_POS,
        distance_tolerance_m=_POS,
    )
    assert projected.sample.location == _loc(s)
    assert projected.distance_m == pytest.approx(distance, abs=_POS, rel=0)
    assert projected.left_offset_m == pytest.approx(offset, abs=_POS, rel=0)


def test_arc_inverse_retains_distinct_visits_and_reports_continuum() -> None:
    """Keep repeated loop visits and report continuum ambiguity."""
    plan = _plan(_arc(1, 2 * tau * 25))
    projections = plan.inverse(0, 0, spatial_context=_FRAME, station_tolerance_m=_POS, distance_tolerance_m=_POS)
    assert [p.sample.location.s_m for p in projections] == pytest.approx((0, tau * 25, 2 * tau * 25), abs=_POS, rel=0)
    with pytest.raises(HorizontalError) as e:
        plan.inverse(0, 25, spatial_context=_FRAME, station_tolerance_m=_POS, distance_tolerance_m=_POS)
    assert e.value.code is HorizontalErrorCode.AMBIGUOUS_PROJECTION


def test_inverse_deduplicates_shared_station_at_junction() -> None:
    """Use a single canonical station for a shared endpoint."""
    plan = _plan(_tangent(length=50), _tangent(50, 50, 50, "T2"))
    (projected,) = plan.inverse(50, 3, spatial_context=_FRAME, station_tolerance_m=_POS, distance_tolerance_m=_POS)
    assert projected.sample.location == _loc(50)
    assert projected.sample.element_id == "T2"


def test_arc_inverse_keeps_nonradial_rounding_at_final_endpoint() -> None:
    """Recover the constrained end even when the radial root rounds outside."""
    length = 130.11711666960645
    k = -0.027948596725943176
    arc = HorizontalElement("A", HorizontalKind.ARC, 0, length, 0, 0, 0, k, k)
    turn = length * k
    (projected,) = _plan(arc).inverse(
        sin(turn) / k,
        (1 - cos(turn)) / k,
        spatial_context=_FRAME,
        station_tolerance_m=_POS,
        distance_tolerance_m=_POS,
    )
    assert projected.sample.location == _loc(length)
    assert projected.distance_m == pytest.approx(0, abs=_POS, rel=0)


def test_arc_inverse_keeps_inner_foot_when_station_tolerance_is_larger_than_distance_tolerance() -> None:
    """Use the stricter tolerance when a radial foot is close to an endpoint."""
    phase = 0.05 / 25
    plan = _plan(_arc(1))
    (projected,) = plan.inverse(
        25 * sin(phase),
        25 * (1 - cos(phase)),
        spatial_context=_FRAME,
        station_tolerance_m=0.1,
        distance_tolerance_m=_POS,
    )
    assert projected.sample.location.s_m == pytest.approx(0.05, abs=_POS, rel=0)
    assert projected.distance_m == pytest.approx(0, abs=_POS, rel=0)


def test_arc_inverse_preserves_closest_inner_foot_with_loose_tolerances() -> None:
    """Report the actual radial foot even when the start also qualifies."""
    phase = 0.05 / 25
    plan = _plan(_arc(1))
    projections = plan.inverse(
        25 * sin(phase),
        25 * (1 - cos(phase)),
        spatial_context=_FRAME,
        station_tolerance_m=0.1,
        distance_tolerance_m=0.1,
    )
    assert len(projections) == 2
    start, foot = projections
    assert start.sample.location == _loc(0)
    assert start.distance_m > 0.049
    assert foot.sample.location.s_m == pytest.approx(0.05, abs=_POS, rel=0)
    assert foot.distance_m == pytest.approx(0, abs=_POS, rel=0)


def test_element_rejects_material_canonical_span_distortion() -> None:
    """A represented interval must preserve the local length even at high chainage."""
    first = _tangent(length=1e16, east=-1e16)
    second = _tangent(start=1e16, length=3, name="T2")
    assert second.end_s_m - second.start_s_m == 4
    with pytest.raises(HorizontalError) as e:
        _plan(first, second)
    assert e.value.code is HorizontalErrorCode.NUMERICAL_FAILURE


def test_decimal_length_retains_ordinary_canonical_join() -> None:
    """Accept local decimal lengths whose direct subtraction suffers rounding."""
    first = _tangent(length=100)
    length = 0.1
    outgoing = _tangent(start=100, length=length, east=100, name="T2")
    assert outgoing.end_s_m - outgoing.start_s_m != length
    domain = AlignmentDomain(_ALIGNMENT, _FRAME, outgoing.end_s_m)
    plan = HorizontalAlignment(domain, (first, outgoing), 0, 0)
    end = plan.evaluate(_loc(100.1), approach=Approach.FROM_LOWER_S)
    assert end.east_m == pytest.approx(100.1, abs=_POS, rel=0)
    assert end.element_id == "T2"
    hits = plan.inverse(100.1, 0, spatial_context=_FRAME, station_tolerance_m=_POS, distance_tolerance_m=_POS)
    assert any(hit.sample.location.s_m == 100.1 for hit in hits)


def test_computed_chainage_span_uses_declared_position_tolerance() -> None:
    """Support computed element lengths with proper local-scale accuracy."""
    start = 27340.271858007683
    length = 117.77562054801669
    first = _tangent(length=start, east=-start)
    second = _tangent(start=start, length=length, name="T2")
    assert second.end_s_m - start != length
    plan = _plan(first, second)
    assert plan.evaluate(_loc(second.end_s_m)).east_m == pytest.approx(length, abs=_POS, rel=0)
