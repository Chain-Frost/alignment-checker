"""Classify the canonical centreline using pinned project polygons."""

from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from math import cos, sin

from shapely import (
    GEOSException,
    Polygon,
    union_all,  # pyright: ignore[reportUnknownVariableType]
)

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation
from alignment_checker.events import PointTrack, PolygonTrack
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import FramedPolygon
from alignment_checker.sweep import _exact_interval, _verified_outer  # pyright: ignore[reportPrivateUsage]


@dataclass(frozen=True, slots=True)
class CurveRefinement:
    """Project numerical controls for a continuous curve classification.

    ``max_chord_error_m`` bounds coordinate-wise curve enclosure inflation,
    ``max_station_span_m`` caps the width of a curved station band and
    ``max_panels`` caps the total number of curved bands in the plan.
    ``evaluation_error_m`` is a project-qualified upper bound on the absolute
    error in each sampled plan coordinate, including station conversion,
    numerical evaluation and world-coordinate rounding. All distances are
    metres. Use the error bound only in its qualified project domain.
    """

    max_chord_error_m: float
    max_station_span_m: float
    evaluation_error_m: float
    max_panels: int

    def __post_init__(self) -> None:
        """Require finite limits with room for geometric chord error."""
        chord = finite_number(self.max_chord_error_m, "Criteria chord error limit")
        span = finite_number(self.max_station_span_m, "Criteria station span limit")
        error = finite_number(self.evaluation_error_m, "Criteria plan evaluation error")
        if not 0 < error < chord or span <= 0:
            raise ValueError("Criteria refinement requires 0 < evaluation error < chord limit and positive span")
        if type(self.max_panels) is not int or self.max_panels < 1:
            raise ValueError("Criteria panel budget must be a positive integer")


@dataclass(frozen=True, slots=True)
class _TangentBand:
    start: float
    end: float
    track: PointTrack


@dataclass(frozen=True, slots=True)
class _CurvedBand:
    start: float
    end: float
    classes: tuple[str, ...]
    issue: str | None = None


type _Band = _TangentBand | _CurvedBand


@dataclass(frozen=True, slots=True)
class ZoneClass:
    """Project classification identifier and its pinned polygon."""

    name: str
    area: FramedPolygon

    def __post_init__(self) -> None:
        """Validate the classification identifier and spatial evidence type."""
        validate_identifier(self.name)
        if type(self.area) is not FramedPolygon:
            raise TypeError("Expected a framed criteria class polygon")


@dataclass(frozen=True, slots=True)
class CriteriaMap:
    """One centreline classification inventory, such as geology or design zone.

    Each supplied area and the affirmative coverage use the same resolved
    frame. All polygons are closed. Several classes may apply at an overlap
    or an exact boundary point, and their criteria must all be checked.
    Polygon holes exclude the interior but include the surrounding ring.
    """

    coverage: FramedPolygon
    classes: tuple[ZoneClass, ...]
    curve_refinement: CurveRefinement | None = None

    def __post_init__(self) -> None:
        """Require unique classifications in the coverage frame."""
        if type(self.coverage) is not FramedPolygon or type(self.classes) is not tuple:
            raise TypeError("Expected a framed coverage polygon and a tuple of classes")
        if any(type(item) is not ZoneClass for item in self.classes):
            raise TypeError("Expected criteria zone classes")
        if any(item.area.frame != self.coverage.frame for item in self.classes):
            raise ValueError("Criteria classes and coverage must use the same pinned frame")
        if len({item.name for item in self.classes}) != len(self.classes):
            raise ValueError("Duplicate criteria class name")
        if self.curve_refinement is not None and type(self.curve_refinement) is not CurveRefinement:
            raise TypeError("Expected project curve refinement controls")

    def boundaries(self, geometry: AlignmentGeometry) -> tuple[float, ...]:
        """Return sorted canonical station cuts in metres.

        Include plan endpoints and seams, coverage and class polygon contacts,
        and isolated touches. An exact station outside binary64 precision
        raises ValueError so that a caller cannot split at a rounded cut.
        For curves, include the edges of conservative classification bands
        covering every possible contact. ``at`` checks coverage evidence.
        """
        cuts: set[Fraction] = set()
        for band in self._bands(geometry):
            start, end = Fraction(band.start), Fraction(band.end)
            cuts.update((start, end))
            if isinstance(band, _TangentBand):
                for area in (self.coverage, *(item.area for item in self.classes)):
                    polygon = PolygonTrack.bind(band.track, area.geometry)
                    cuts.update(start + t * (end - start) for t in polygon.parameters())
        if any(float(cut) != cut for cut in cuts):
            raise ValueError("Criteria polygon boundary station is not exactly representable")
        return tuple(float(cut) for cut in sorted(cuts))

    def at(self, geometry: AlignmentGeometry, station_m: float | Fraction) -> tuple[str, ...]:
        """Return all applicable classes at a canonical station in map order.

        A rational station supports exact evaluation inside an open band.
        A station outside the alignment, outside map coverage or without
        any applicable class raises ValueError. Curved bands return every
        possible class in the band, including adjacent bands at a shared end.
        A band with unresolved coverage or classification raises ValueError.
        """
        station = (
            station_m if isinstance(station_m, Fraction) else Fraction(finite_number(station_m, "Criteria station"))
        )
        if not 0 <= station <= geometry.plan.domain.length_m:
            raise ValueError("Criteria station is outside the alignment domain")
        bands = self._bands(geometry)
        index = bisect_right(bands, station, key=lambda band: band.start) - 1
        band = bands[index]
        if index and station == band.start:
            previous = bands[index - 1]
            if isinstance(previous, _CurvedBand) or isinstance(band, _CurvedBand):
                names = set(self._band_classes(previous, station)) | set(self._band_classes(band, station))
                return tuple(item.name for item in self.classes if item.name in names)
            band = previous
        return self._band_classes(band, station)

    def confirmed_at(
        self, geometry: AlignmentGeometry, selector: float, station: float, approach: Approach
    ) -> tuple[str, ...]:
        """Confirm membership for a measurement, preserving tangent inward limits."""
        bands = self._bands(geometry)
        index = bisect_right(bands, selector, key=lambda band: band.start) - 1
        if index < 0 or selector > bands[-1].end:
            raise ValueError("Criteria station is outside the alignment domain")
        if isinstance(bands[index], _TangentBand) and not (
            index and selector == bands[index].start and isinstance(bands[index - 1], _CurvedBand)
        ):
            return self.at(geometry, selector)
        controls = self.curve_refinement
        if controls is None:
            raise ValueError("Missing curve controls")
        point = _sample(geometry.plan, station, approach)
        try:
            box = _enclosure(point, point, Fraction(controls.evaluation_error_m), controls.max_chord_error_m)
            return tuple(item.name for item in self.classes if item.area.geometry.covers(box))
        except GEOSException as exc:
            raise ValueError("Could not confirm class at measurement station") from exc

    def _band_classes(self, band: _Band, station: Fraction) -> tuple[str, ...]:
        if isinstance(band, _CurvedBand):
            if band.issue is not None:
                raise ValueError(band.issue)
            return band.classes
        start, end, track = Fraction(band.start), Fraction(band.end), band.track
        parameter = (station - start) / (end - start)
        if not PolygonTrack.bind(track, self.coverage.geometry).contains(parameter, boundary=True):
            raise ValueError(f"Criteria station {station} m is outside map coverage")
        matches = tuple(
            item.name
            for item in self.classes
            if PolygonTrack.bind(track, item.area.geometry).contains(parameter, boundary=True)
        )
        if not matches:
            raise ValueError(f"Criteria station {station} m has no mapped class")
        return matches

    def _bands(self, geometry: AlignmentGeometry) -> tuple[_Band, ...]:
        plan = geometry.plan
        domain = plan.domain
        _, frame = geometry.project.resolve(EngineeringLocation(domain.ref, domain.spatial_context, 0))
        if self.coverage.frame != frame:
            raise ValueError("Criteria map and alignment must use the same pinned frame")
        return _plan_bands(self, plan)


@lru_cache(maxsize=8)
def _plan_bands(mapping: CriteriaMap, plan: HorizontalAlignment) -> tuple[_Band, ...]:
    curves = sum(part.kind is not HorizontalKind.TANGENT for part in plan.elements)
    controls = mapping.curve_refinement
    if curves and controls is None:
        raise ValueError("Criteria map requires a tangent plan or explicit curve refinement")
    remaining_splits = controls.max_panels - curves if controls is not None else 0
    if remaining_splits < 0:
        raise ValueError("Criteria curve refinement panel budget exhausted")

    bands: list[_Band] = []
    previous_end = None
    try:
        mapped = union_all([item.area.geometry for item in mapping.classes]) if curves else None
        for part in plan.elements:
            origin = part.east_m, part.north_m
            endpoint = _sample(plan, part.end_s_m, Approach.FROM_LOWER_S)
            if part.kind is HorizontalKind.TANGENT:
                band = _tangent_band(part, endpoint)
                if previous_end is not None and origin != previous_end:
                    kind = "plan" if curves else "tangent"
                    raise ValueError(f"Criteria map requires exact {kind} continuity at {part.element_id}")
                bands.append(band)
                previous_end = endpoint
                continue
            if previous_end is not None and origin != previous_end:
                raise ValueError(f"Criteria map requires exact plan continuity at {part.element_id}")
            if controls is None or mapped is None:
                raise ValueError("Criteria map requires a tangent plan or explicit curve refinement")
            panels = _curve_panels(plan, part, endpoint, controls, remaining_splits + 1)
            remaining_splits -= len(panels) - 1
            for start, end, deviation, first, last in panels:
                region = _enclosure(first, last, deviation, controls.max_chord_error_m)
                issue = None
                if not mapping.coverage.geometry.covers(region):
                    issue = f"Criteria curve band [{start}, {end}] m has unresolved map coverage"
                elif not mapped.covers(region):
                    issue = f"Criteria curve band [{start}, {end}] m has unresolved mapped class coverage"
                matches = tuple(item.name for item in mapping.classes if item.area.geometry.intersects(region))
                if not matches:
                    issue = issue or f"Criteria curve band [{start}, {end}] m has no mapped class"
                bands.append(_CurvedBand(start, end, matches, issue))
            previous_end = endpoint
    except GEOSException as exc:
        raise ValueError("Criteria curve polygon operation could not establish coverage") from exc
    return tuple(bands)


type _XY = tuple[float, float]


def _sample(plan: HorizontalAlignment, station: float, approach: Approach) -> _XY:
    location = EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, station)
    point = plan.evaluate(location, approach=approach)
    return point.east_m, point.north_m


def _tangent_band(part: HorizontalElement, endpoint: _XY) -> _TangentBand:
    start, end = Fraction(part.start_s_m), Fraction(part.end_s_m)
    origin = part.east_m, part.north_m
    if end - start != part.length_m or any(
        Fraction(b) - Fraction(a) != (end - start) * Fraction(direction)
        for a, b, direction in zip(origin, endpoint, (cos(part.heading_rad), sin(part.heading_rad)), strict=True)
    ):
        raise ValueError(f"Criteria map cannot resolve rounded tangent displacement or span for {part.element_id}")
    return _TangentBand(part.start_s_m, part.end_s_m, PointTrack(origin, endpoint))


def _curve_panels(
    plan: HorizontalAlignment,
    part: HorizontalElement,
    endpoint: _XY,
    controls: CurveRefinement,
    budget: int,
) -> tuple[tuple[float, float, Fraction, _XY, _XY], ...]:
    origin, length = Fraction(part.start_s_m), Fraction(part.length_m)
    k0, k1 = Fraction(part.start_curvature_per_m), Fraction(part.end_curvature_per_m)
    error = Fraction(controls.evaluation_error_m)
    stack = [(part.start_s_m, part.end_s_m, (part.east_m, part.north_m), endpoint)]
    panels: list[tuple[float, float, Fraction, _XY, _XY]] = []
    while stack:
        start, end, first, last = stack.pop()
        a = Fraction(start) - origin
        b = length if end == part.end_s_m else Fraction(end) - origin
        if not 0 <= a < b <= length:
            raise ArithmeticError(f"Criteria curve local station span is unresolved for {part.element_id}")
        curvature = max(abs(k0 + local * (k1 - k0) / length) for local in (a, b))
        # The linear interpolation residual for each unit-speed coordinate
        # is bounded by max |coordinate''| times the squared span divided by 8.
        deviation = curvature * (b - a) ** 2 / 8 + error
        if deviation <= controls.max_chord_error_m and Fraction(end) - Fraction(start) <= controls.max_station_span_m:
            panels.append((start, end, deviation, first, last))
            continue
        if len(stack) + len(panels) + 2 > budget:
            raise ValueError(f"Criteria curve refinement panel budget exhausted at {part.element_id}")
        mid = start + (end - start) / 2
        if not start < mid < end:
            raise ArithmeticError(f"Criteria curve refinement cannot resolve an interior station for {part.element_id}")
        point = _sample(plan, mid, Approach.FROM_HIGHER_S)
        stack.extend(((mid, end, point, last), (start, mid, first, point)))
    return tuple(panels)


def _enclosure(first: _XY, last: _XY, deviation: Fraction, limit: float) -> Polygon:
    corners: list[_XY] = []
    for point in (first, last):
        east, north = (Fraction(value) for value in point)
        x = (_exact_interval(east - deviation).lo, _exact_interval(east + deviation).hi)
        y = (_exact_interval(north - deviation).lo, _exact_interval(north + deviation).hi)
        if max(east - Fraction(x[0]), Fraction(x[1]) - east, north - Fraction(y[0]), Fraction(y[1]) - north) > limit:
            raise ArithmeticError("Criteria curve enclosure exceeds its chord limit at working precision")
        corners.extend((px, py) for px in x for py in y)
    return _verified_outer(corners)
