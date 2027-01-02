"""Enclose a continuous formation strip on one tangent or circular element."""

from dataclasses import dataclass
from enum import StrEnum, auto
from fractions import Fraction
from itertools import pairwise
from math import factorial, inf, isfinite, nextafter, pi

from shapely import GEOSException, MultiPoint, Polygon

from ._validation import finite_number
from .contracts import EngineeringLocation, RevisionRef, RuleStatus
from .horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from .project import ProjectSnapshot, SpatialContext
from .spatial import ExclusionContact, ExclusionIndex, FramedPolygon

type _XY = tuple[float, float]
type _ExactXY = tuple[Fraction, Fraction]


@dataclass(frozen=True, slots=True)
class SweepSection:
    """An authored endpoint in canonical metres with signed offsets positive left."""

    s_m: float
    right_m: float
    left_m: float

    def __post_init__(self) -> None:
        """Require an ordered positive-width interval and finite coordinates."""
        for field in ("s_m", "right_m", "left_m"):
            object.__setattr__(self, field, finite_number(getattr(self, field), field))
        if self.s_m < 0 or self.right_m >= self.left_m:
            raise ValueError("Sweep section needs nonnegative chainage and positive width")


class SweepStop(StrEnum):
    """Reason for stopping enclosure refinement."""

    TARGET_MET = auto()
    PANEL_LIMIT = auto()
    NUMERICAL_LIMIT = auto()
    UNSUPPORTED = auto()


@dataclass(frozen=True, slots=True)
class SweepPanel:
    """Guaranteed inner and outer polygon bounds, sharing the source revision."""

    start_s_m: float
    end_s_m: float
    inner: FramedPolygon | None
    outer: FramedPolygon


@dataclass(frozen=True, slots=True)
class SweepBounds:
    """Enclosures and an upper bound on their unclassified area in square metres."""

    source: RevisionRef
    snapshot: RevisionRef
    alignment: RevisionRef
    frame: SpatialContext
    start: SweepSection
    end: SweepSection
    area_gap_limit_m2: float
    max_panels: int
    stop: SweepStop
    panels: tuple[SweepPanel, ...] = ()
    area_gap_m2: float | None = None


class SweepCoverage(StrEnum):
    """Coverage evidence for the complete continuous sweep."""

    COVERED = auto()
    UNCOVERED = auto()
    UNVERIFIED = auto()


@dataclass(frozen=True, slots=True)
class SweepExclusions:
    """References supported or still possible under the declared contact rule."""

    status: RuleStatus
    coverage: SweepCoverage
    survey: RevisionRef
    contact: ExclusionContact
    definite_hits: tuple[RevisionRef, ...]
    possible_hits: tuple[RevisionRef, ...]


@dataclass(frozen=True, slots=True)
class _Interval:
    lo: float
    hi: float

    def __post_init__(self) -> None:
        if not (isfinite(self.lo) and isfinite(self.hi)):
            raise ArithmeticError("Sweep arithmetic exceeded finite bounds")

    @classmethod
    def rounded(cls, lo: float, hi: float) -> _Interval:
        return cls(nextafter(lo, -inf), nextafter(hi, inf))

    def __add__(self, other: _Interval) -> _Interval:
        if self == _ZERO or other == _ZERO:
            return other if self == _ZERO else self
        return self.rounded(self.lo + other.lo, self.hi + other.hi)

    def __neg__(self) -> _Interval:
        return _Interval(-self.hi, -self.lo)

    def __sub__(self, other: _Interval) -> _Interval:
        return self + -other

    def __mul__(self, other: _Interval) -> _Interval:
        if self == _ZERO or other == _ZERO:
            return _ZERO
        if self == _ONE or other == _ONE:
            return other if self == _ONE else self
        products = (self.lo * other.lo, self.lo * other.hi, self.hi * other.lo, self.hi * other.hi)
        return self.rounded(min(products), max(products))

    def __truediv__(self, other: _Interval) -> _Interval:
        if other.lo <= 0 <= other.hi:
            raise ArithmeticError("Sweep denominator may include zero")
        return self * self.rounded(1 / other.hi, 1 / other.lo)


def _scalar(x: float) -> _Interval:
    return _Interval(x, x)


def _exact_interval(x: Fraction) -> _Interval:
    rounded = float(x)
    return _Interval(
        nextafter(rounded, -inf) if rounded > x else rounded, nextafter(rounded, inf) if rounded < x else rounded
    )


_ONE = _scalar(1)
_ZERO = _scalar(0)
# Taylor degree 33 for sine and 32 for cosine. For |angle| <= 4,
# Lagrange's theorem bounds the two remainders by 4**34/34! and 4**33/33!.
_SIN_ERROR = _exact_interval(Fraction(4**34, factorial(34))).hi
_COS_ERROR = _exact_interval(Fraction(4**33, factorial(33))).hi


def _trig(angle: _Interval) -> tuple[_Interval, _Interval]:
    if angle == _ZERO:
        return _ZERO, _ONE
    if max(abs(angle.lo), abs(angle.hi)) > 4:
        raise ArithmeticError("Angle exceeds the trigonometric calculation domain")
    minus_square = -(angle * angle)
    sine, cosine = _ONE, _ONE
    for k in range(16, 0, -1):
        sine = _ONE + minus_square * sine / _scalar((2 * k) * (2 * k + 1))
        cosine = _ONE + minus_square * cosine / _scalar((2 * k) * (2 * k - 1))
    return angle * sine + _Interval(-_SIN_ERROR, _SIN_ERROR), cosine + _Interval(-_COS_ERROR, _COS_ERROR)


def _corners(vertex: tuple[_Interval, _Interval]) -> tuple[_XY, ...]:
    x, y = vertex
    return ((x.lo, y.lo), (x.lo, y.hi), (x.hi, y.lo), (x.hi, y.hi))


def _exact(point: _XY) -> _ExactXY:
    return Fraction(point[0]), Fraction(point[1])


def _cross(a: _ExactXY, b: _ExactXY, c: _ExactXY) -> Fraction:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _area(polygon: Polygon) -> Fraction:
    vertices = [_exact((x, y)) for x, y in polygon.exterior.coords]
    return abs(sum((_cross(vertices[0], a, b) for a, b in pairwise(vertices[1:])), Fraction())) / 2


def _verified_outer(points: list[_XY]) -> Polygon:
    outer = MultiPoint(points).convex_hull
    if not isinstance(outer, Polygon) or not outer.is_valid or not 0 < outer.area < inf:
        raise ArithmeticError("Outer polygon collapsed at working precision")
    vertices = tuple(_exact((x, y)) for x, y in outer.exterior.coords)
    orientation = sum((_cross(vertices[0], a, b) for a, b in pairwise(vertices[1:])), Fraction())
    sign = 1 if orientation > 0 else -1
    if not orientation or any(sign * _cross(a, b, p) < 0 for a, b in pairwise(vertices) for p in map(_exact, points)):
        raise ArithmeticError("Outer hull does not enclose every vertex box")
    return outer


def _inner_polygon(vertices: tuple[tuple[_Interval, _Interval], ...]) -> Polygon | None:
    # Propose a homothety of the nominal polygon. Verify the result with
    # exact edge tests accounting for every point in the vertex boxes.
    nominal = tuple((x.lo + (x.hi - x.lo) / 2, y.lo + (y.hi - y.lo) / 2) for x, y in vertices)
    exact = tuple(map(_exact, nominal))
    boxes = tuple(tuple(map(_exact, _corners(vertex))) for vertex in vertices)
    center = (sum((v[0] for v in exact), Fraction()) / 4, sum((v[1] for v in exact), Fraction()) / 4)
    # For each edge the cross product at any proposed vertex is bilinear
    # in its uncertain endpoints, so it suffices to check their box corners.
    edge_pairs = tuple((a, b) for i, box in enumerate(boxes) for a in box for b in boxes[(i + 1) % 4])
    contraction = Fraction()
    for a, b in edge_pairs:
        at_center = _cross(a, b, center)
        if at_center <= 0:
            return None
        for vertex in exact:
            at_vertex = _cross(a, b, vertex)
            if at_vertex < 0:
                contraction = max(contraction, -at_vertex / (at_center - at_vertex))
    contraction = min(2 * contraction, Fraction(1, 2))
    inset = tuple(
        (float(x + contraction * (center[0] - x)), float(y + contraction * (center[1] - y))) for x, y in exact
    )
    if any(_cross(a, b, v) < 0 for v in map(_exact, inset) for a, b in edge_pairs):
        return None
    polygon = Polygon(inset)
    return polygon if polygon.is_valid and 0 < polygon.area < inf else None


def _transform(
    element: HorizontalElement, heading: tuple[_Interval, _Interval], x: _Interval, y: _Interval
) -> tuple[_Interval, _Interval]:
    sin_heading, cos_heading = heading
    return (
        _scalar(element.east_m) + (cos_heading * x - sin_heading * y),
        _scalar(element.north_m) + (sin_heading * x + cos_heading * y),
    )


def _vertex(
    element: HorizontalElement,
    heading: tuple[_Interval, _Interval],
    section: tuple[_Interval, _Interval],
    offset: _Interval,
    cap: _Interval,
) -> tuple[_Interval, _Interval]:
    sin_turn, cos_turn = section
    k = _scalar(element.start_curvature_per_m)
    # The signed radius is 1/k-u. Directly form the point relative to the
    # element start instead of constructing and subtracting a remote centre.
    radius = _ONE / k - offset
    x = radius * cap * sin_turn
    y = offset + radius * (_ONE - cap * cos_turn)
    return _transform(element, heading, x, y)


def _panel(
    element: HorizontalElement,
    heading: tuple[_Interval, _Interval],
    a: float,
    b: float,
    local_a: Fraction,
    local_b: Fraction,
    offsets: tuple[Fraction, Fraction, Fraction, Fraction],
    source: RevisionRef,
    frame: SpatialContext,
) -> tuple[SweepPanel, Fraction]:
    right_a, left_a, right_b, left_b = offsets
    if element.kind is HorizontalKind.TANGENT:
        ideal = tuple(
            (_exact_interval(Fraction(element.east_m) + s), _exact_interval(Fraction(element.north_m) + u))
            if element.heading_rad == 0
            else _transform(element, heading, _exact_interval(s), _exact_interval(u))
            for s, u in ((local_a, right_a), (local_b, right_b), (local_b, left_b), (local_a, left_a))
        )
        inner_vertices = outer_vertices = ideal
    else:
        k = Fraction(element.start_curvature_per_m)
        first, last = (_trig(_exact_interval(s * k)) for s in (local_a, local_b))
        _, cosine = _trig(_exact_interval((local_b - local_a) * k / 2))
        cap = _ONE / cosine

        def vertices(
            right: Fraction, left: Fraction, right_cap: _Interval, left_cap: _Interval
        ) -> tuple[tuple[_Interval, _Interval], ...]:
            return tuple(
                _vertex(element, heading, angle, _exact_interval(u), scale)
                for angle, u, scale in (
                    (first, right, right_cap),
                    (last, right, right_cap),
                    (last, left, left_cap),
                    (first, left, left_cap),
                )
            )

        right_tangent, left_tangent = (cap, _ONE) if k > 0 else (_ONE, cap)
        outer_vertices = vertices(min(right_a, right_b), max(left_a, left_b), right_tangent, left_tangent)
        inner_vertices = vertices(max(right_a, right_b), min(left_a, left_b), left_tangent, right_tangent)
    inner = _inner_polygon(inner_vertices)
    outer = _verified_outer([point for vertex in outer_vertices for point in _corners(vertex)])
    inner_record = FramedPolygon(source, frame, inner) if inner is not None else None
    outer_record = FramedPolygon(source, frame, outer)
    gap = _area(outer) - (_area(inner) if inner is not None else 0)
    if gap < 0:
        raise ArithmeticError("Inner area exceeds its outer bound")
    return SweepPanel(a, b, inner_record, outer_record), gap


def bound_sweep(
    project: ProjectSnapshot,
    plan: HorizontalAlignment,
    source: RevisionRef,
    start: SweepSection,
    end: SweepSection,
    *,
    area_gap_limit_m2: float,
    max_panels: int,
) -> SweepBounds:
    """Bound a declared continuous strip between two affine offset controls.

    Offsets and station are canonical ground metres. Supply a revision for
    the supported intervening formation and explicit numerical gap and panel
    budgets. A reach may use a tangent or one circular element limited to a
    half-turn. Convergence is a polygon area enclosure check in square metres.
    """
    if type(project) is not ProjectSnapshot or type(plan) is not HorizontalAlignment:
        raise TypeError("Expected a project snapshot and horizontal alignment")
    if type(source) is not RevisionRef or type(start) is not SweepSection or type(end) is not SweepSection:
        raise TypeError("Expected a footprint source revision and sweep sections")
    if type(max_panels) is not int or max_panels < 1:
        raise ValueError("Sweep panel budget must be a positive integer")
    limit = finite_number(area_gap_limit_m2, "Area gap limit")
    if limit < 0 or start.s_m >= end.s_m:
        raise ValueError("Sweep requires a nonnegative gap limit and an increasing reach")
    domain, frame = project.resolve(EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, start.s_m))
    if domain != plan.domain or source.project_id != project.project_id or end.s_m > domain.length_m:
        raise ValueError("Sweep reach, plan and source must belong to the pinned project domain")

    def result(stop: SweepStop, panels: tuple[SweepPanel, ...] = (), gap: float | None = None) -> SweepBounds:
        return SweepBounds(source, project.ref, domain.ref, frame, start, end, limit, max_panels, stop, panels, gap)

    element = next((e for e in plan.elements if e.start_s_m <= start.s_m < end.s_m <= e.end_s_m), None)
    if element is None or element.kind is HorizontalKind.CLOTHOID:
        return result(SweepStop.UNSUPPORTED)
    first, last = Fraction(start.s_m), Fraction(end.s_m)
    origin = Fraction(element.start_s_m)
    length = Fraction(element.length_m)
    # A complete constant strip follows the physical element, including
    # its stored local endpoint, just as HorizontalAlignment.evaluate does.
    local_end = last - origin
    if end.s_m == element.end_s_m and local_end != length:
        if first != origin or (start.right_m, start.left_m) != (end.right_m, end.left_m):
            return result(SweepStop.NUMERICAL_LIMIT)
        local_end = length
    elif local_end > length:
        return result(SweepStop.NUMERICAL_LIMIT)
    k = Fraction(element.start_curvature_per_m)
    if (
        abs(k) * length > nextafter(pi, -inf)
        or min(1 - k * Fraction(u) for u in (start.right_m, start.left_m, end.right_m, end.left_m)) <= 0
    ):
        return result(SweepStop.UNSUPPORTED)

    def offsets(s: Fraction) -> tuple[Fraction, Fraction]:
        t = (s - first) / (last - first)
        return (
            (1 - t) * Fraction(start.right_m) + t * Fraction(end.right_m),
            (1 - t) * Fraction(start.left_m) + t * Fraction(end.left_m),
        )

    previous = result(SweepStop.NUMERICAL_LIMIT)
    n = 1
    try:
        heading = _trig(_scalar(element.heading_rad))
        while True:
            # Split before the circular cap projection approaches a singularity.
            if abs(k) * (local_end - (first - origin)) <= 2 * n:
                stations = tuple(float(first + (last - first) * i / n) for i in range(n + 1))
                if any(a >= b for a, b in pairwise(stations)):
                    return previous
                panels: list[SweepPanel] = []
                gap = Fraction()
                for a, b in pairwise(stations):
                    a_exact, b_exact = Fraction(a), Fraction(b)
                    local_a = a_exact - origin
                    local_b = local_end if b == end.s_m else b_exact - origin
                    if local_a >= local_b or local_b > length:
                        return previous
                    panel, panel_gap = _panel(
                        element,
                        heading,
                        a,
                        b,
                        local_a,
                        local_b,
                        (*offsets(a_exact), *offsets(b_exact)),
                        source,
                        frame,
                    )
                    panels.append(panel)
                    gap += panel_gap
                achieved = _exact_interval(gap).hi
                if gap <= limit:
                    return result(SweepStop.TARGET_MET, tuple(panels), achieved)
                previous = result(SweepStop.NUMERICAL_LIMIT, tuple(panels), achieved)
            if n == max_panels:
                return result(SweepStop.PANEL_LIMIT, previous.panels, previous.area_gap_m2)
            n = min(2 * n, max_panels)
    except ArithmeticError, GEOSException:
        return previous


def assess_sweep_exclusions(bounds: SweepBounds, index: ExclusionIndex, contact: ExclusionContact) -> SweepExclusions:
    """Require outer coverage for clearance and use inner polygons to witness hits."""
    if type(bounds) is not SweepBounds or type(index) is not ExclusionIndex or type(contact) is not ExclusionContact:
        raise TypeError("Expected sweep bounds, exclusion index and explicit contact rule")
    if bounds.frame != index.coverage.frame:
        raise ValueError("Sweep and exclusion survey must use the same pinned frame")
    covered = bool(bounds.panels)
    uncovered = False
    definite: set[RevisionRef] = set()
    possible: set[RevisionRef] = set()
    for panel in bounds.panels:
        outer = index.assess(panel.outer, contact)
        covered &= outer.covered
        possible.update(hit.exclusion for hit in outer.hits)
        if panel.inner is not None:
            inner = index.assess(panel.inner, contact)
            uncovered |= not inner.covered
            definite.update(hit.exclusion for hit in inner.hits)
    coverage = SweepCoverage.COVERED if covered else SweepCoverage.UNVERIFIED
    if uncovered:
        coverage = SweepCoverage.UNCOVERED
    status = RuleStatus.UNVERIFIED
    if definite:
        status = RuleStatus.FAIL
    elif covered and not possible and bounds.stop is SweepStop.TARGET_MET:
        status = RuleStatus.PASS
    return SweepExclusions(
        status,
        coverage,
        index.coverage.ref,
        contact,
        tuple(sorted(definite, key=lambda ref: ref.entity_id)),
        tuple(sorted(possible - definite, key=lambda ref: ref.entity_id)),
    )
