"""Conservative centreline stream-contact and peak-clearance screening."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import pairwise
from math import factorial, inf, isfinite

from shapely import LineString, Point, Polygon

from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Criterion
from alignment_checker.curved_peak import (
    ArcPeakLevel,
    CurvedPeakScreen,
    _add,  # pyright: ignore[reportPrivateUsage]
    _arc_sampler,  # pyright: ignore[reportPrivateUsage]
    _ArcSample,  # pyright: ignore[reportPrivateUsage]
    _contacts,  # pyright: ignore[reportPrivateUsage]
    _evaluate_inventory,  # pyright: ignore[reportPrivateUsage]
    _outward,  # pyright: ignore[reportPrivateUsage]
    _Point,  # pyright: ignore[reportPrivateUsage]
    _product,  # pyright: ignore[reportPrivateUsage]
    _project,  # pyright: ignore[reportPrivateUsage]
    _scale,  # pyright: ignore[reportPrivateUsage]
    _scope,  # pyright: ignore[reportPrivateUsage]
    _series,  # pyright: ignore[reportPrivateUsage]
    _sign,  # pyright: ignore[reportPrivateUsage]
    _subtract,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.formation import AssetKind, Coverage
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import AreaGeometry
from alignment_checker.waterways import XY, ContactType, DrainageNetwork

type _Hit = tuple[Fraction, Fraction, ContactType]
type _Sampler = Callable[[Fraction], _ArcSample]
type _Box = tuple[Fraction, Fraction, Fraction, Fraction]


def _clothoid_sampler(element: HorizontalElement, length: Fraction) -> _Sampler:
    """Integrate the exact Taylor polynomial of the local direction."""
    heading = Fraction(element.heading_rad)
    east, north = Fraction(element.east_m), Fraction(element.north_m)
    a = Fraction(element.start_curvature_per_m) * length
    b = Fraction(element.end_curvature_per_m) * length / 2 - a / 2
    c0, s0 = _series(heading, Fraction(1), 0), _series(heading, heading, 1)
    cosine, sine = [Fraction(0)] * 33, [Fraction(0)] * 33
    power = [Fraction(1)]
    for order in range(17):
        coefficients = (cosine, sine)[order % 2]
        factor = Fraction((-1) ** (order // 2), factorial(order))
        for degree, value in enumerate(power):
            coefficients[degree] += factor * value / (degree + 1)
        next_power = [Fraction(0)] * (len(power) + 2)
        for degree, value in enumerate(power):
            next_power[degree + 1] += a * value
            next_power[degree + 2] += b * value
        power = next_power

    # On the supported span |a*t + b*t²| <= 1. Taylor's remainder
    # bounds both components by 1/17! pointwise and hence after integration.
    error = Fraction(1, factorial(17))

    def rotate(x: tuple[Fraction, Fraction], y: tuple[Fraction, Fraction]) -> _Point:
        return _subtract(_product(c0, x), _product(s0, y)), _add(_product(s0, x), _product(c0, y))

    @lru_cache(maxsize=1024)
    def sample(station: Fraction) -> _ArcSample:
        t = station / length
        x = y = Fraction(0)
        for c, s in zip(reversed(cosine), reversed(sine), strict=True):
            x, y = x * t + c, y * t + s
        dx, dy = rotate((x - error, x + error), (y - error, y + error))
        angle = t * (a + b * t)
        return (
            (_add((east, east), _scale(dx, station)), _add((north, north), _scale(dy, station))),
            rotate(_series(angle, Fraction(1), 0), _series(angle, angle, 1)),
        )

    return sample


@dataclass(frozen=True, slots=True)
class _Trace:
    start: Fraction
    end: Fraction
    curvature: Fraction
    bounds: _Box
    sample: _Sampler | None


def _trace(element: HorizontalElement) -> _Trace:
    start, end, length = map(Fraction, (element.start_s_m, element.end_s_m, element.length_m))
    curvature = max(abs(Fraction(element.start_curvature_per_m)), abs(Fraction(element.end_curvature_per_m)))
    if end - start != length or curvature * length > 1:
        # A unit-speed trace stays within this distance of its start, even
        # when the authored end chainage and physical length differ.
        radius = max(length, end - start)
        east, north = Fraction(element.east_m), Fraction(element.north_m)
        return _Trace(start, end, curvature, (east - radius, north - radius, east + radius, north + radius), None)
    sample = _clothoid_sampler(element, length) if element.kind is HorizontalKind.CLOTHOID else _arc_sampler(element)
    radius = length / 2
    (east_box, north_box), _ = sample(radius)
    bounds = (east_box[0] - radius, north_box[0] - radius, east_box[1] + radius, north_box[1] + radius)
    return _Trace(start, end, curvature, bounds, sample)


def _possible(bounds: _Box, a: XY, b: XY) -> bool:
    west, south, east, north = bounds
    return max(a[0], b[0]) >= west and min(a[0], b[0]) <= east and max(a[1], b[1]) >= south and min(a[1], b[1]) <= north


def _join_envelopes(
    traces: tuple[_Trace, ...], elements: tuple[HorizontalElement, ...]
) -> Iterator[tuple[Fraction, _Box]]:
    for left, next_element in zip(traces[:-1], elements[1:], strict=True):
        x, y = Fraction(next_element.east_m), Fraction(next_element.north_m)
        bounds = left.bounds
        if left.sample is not None:
            (east, north), _ = left.sample(left.end - left.start)
            if east == (x, x) and north == (y, y):
                continue
            bounds = east[0], north[0], east[1], north[1]
        west, south, east_edge, north_edge = bounds
        yield left.end, (min(west, x), min(south, y), max(east_edge, x), max(north_edge, y))


def _covered(mask: AreaGeometry, bounds: _Box) -> bool:
    west, south, east, north = (
        _outward(edge, direction) for edge, direction in zip(bounds, (-inf, -inf, inf, inf), strict=True)
    )
    if not all(map(isfinite, (west, south, east, north))):
        return False
    if west == east or south == north:
        return bool(mask.covers(LineString([(west, south), (east, north)])))
    return bool(mask.covers(Polygon([(west, south), (east, south), (east, north), (west, north)])))


def _through_join(left: _Trace, right: _Trace, a: XY, b: XY) -> bool:
    if left.sample is None or right.sample is None:
        return False
    lp, lt = left.sample(left.end - left.start)
    rp, rt = right.sample(Fraction(0))
    if lp != rp or any(lo != hi for lo, hi in lp):
        return False
    dx, dy = Fraction(b[0]) - Fraction(a[0]), Fraction(b[1]) - Fraction(a[1])
    direction = _sign(_project(lt, dy, -dx))
    # A stream vertex can have multiple branches. Certify only an interior
    # contact on this same segment and with the same sign on both sides.
    along = _project(lp, dx, dy)[0] - (dx * Fraction(a[0]) + dy * Fraction(a[1]))
    return direction != 0 and direction == _sign(_project(rt, dy, -dx)) and 0 < along < dx * dx + dy * dy


def _segment_hits(traces: tuple[_Trace, ...], a: XY, b: XY, depth: int) -> Iterator[_Hit]:
    pending: _Hit | None = None
    for index, trace in enumerate(traces):
        local: list[_Hit] = []
        if _possible(trace.bounds, a, b):
            if trace.sample is None:
                local.append((trace.start, trace.end, ContactType.AMBIGUOUS))
            else:
                roots = _contacts(trace.sample, trace.end - trace.start, trace.curvature, a, b, depth, exact_roots=True)
                local.extend(sorted({(trace.start + lo, trace.start + hi, kind) for lo, hi, kind in roots}))
        if pending is not None:
            if local and pending[0] == pending[1] == local[0][0] == local[0][1] == trace.start:
                if _through_join(traces[index - 1], trace, a, b):
                    pending = (trace.start, trace.start, ContactType.TRANSVERSE)
                    local.pop(0)
            yield pending
        pending = local.pop() if local else None
        yield from local
    if pending is not None:
        yield pending


def screen_compound_peak_levels(
    geometry: AlignmentGeometry,
    network: DrainageNetwork,
    *,
    asset: AssetKind,
    formation: RevisionRef,
    criterion: Criterion,
    events: tuple[RevisionRef, ...],
    evidence: tuple[ArcPeakLevel, ...],
    subdivision_depth: int,
) -> CurvedPeakScreen:
    """Screen reviewed event clearance over a complete compound centreline.

    Parameters
    ----------
    geometry, network
        Resolved candidate and stream catalogue in the same ground-metre
        frame. The plan can contain tangents, arcs and clothoids.
    asset, formation, criterion
        Asset, treatment revision and applicable hard minimum clearance in
        metres for the profile's reference component.
    events, evidence
        Required event revisions and reviewed absolute level intervals. Call
        with empty evidence to issue the contact brackets and review scope.
    subdivision_depth
        Maximum binary subdivisions per element and stream segment (0 through 24).
        A separate 128-box budget per pair also limits the search. Possible
        contacts that cannot be proven remain ambiguous.
    """
    scope = _scope(geometry, network, asset, formation, criterion, events, subdivision_depth)
    elements = geometry.plan.elements
    traces = tuple(map(_trace, elements))
    joins = tuple(_join_envelopes(traces, elements))
    mask = network.basis.stream_coverage.geometry
    coverage = Coverage.UNKNOWN
    if any(mask.covers(Point(element.east_m, element.north_m)) for element in elements):
        coverage = Coverage.PARTIAL
    if all(_covered(mask, trace.bounds) for trace in traces) and all(_covered(mask, bounds) for _, bounds in joins):
        coverage = Coverage.COMPLETE

    def segment_hits(a: XY, b: XY) -> Iterator[_Hit]:
        yield from _segment_hits(traces, a, b, subdivision_depth)
        for station, bounds in joins:
            if _possible(bounds, a, b):
                yield station, station, ContactType.AMBIGUOUS

    hits = (sorted(hit for a, b in pairwise(reach.vertices) for hit in segment_hits(a, b)) for reach in network.reaches)
    return _evaluate_inventory(scope, coverage, hits, formation, criterion, events, evidence)
