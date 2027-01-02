"""Classify the canonical centreline using pinned project polygons."""

from dataclasses import dataclass
from fractions import Fraction
from math import cos, sin

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation
from alignment_checker.events import PointTrack, PolygonTrack
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import FramedPolygon

type _TangentTrack = tuple[Fraction, Fraction, PointTrack]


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

    def boundaries(self, geometry: AlignmentGeometry) -> tuple[float, ...]:
        """Return sorted canonical station cuts in metres.

        Include plan endpoints and seams, coverage and class polygon contacts,
        and isolated touches. An exact station outside binary64 precision
        raises ValueError so that a caller cannot split at a rounded cut.
        Cuts describe contacts and do not establish coverage between them.
        """
        areas = (self.coverage, *(item.area for item in self.classes))
        cuts: set[Fraction] = set()
        for start, end, track in self._tracks(geometry):
            cuts.update((start, end))
            for area in areas:
                polygon = PolygonTrack.bind(track, area.geometry)
                cuts.update(start + t * (end - start) for t in polygon.parameters())
        if any(float(cut) != cut for cut in cuts):
            raise ValueError("Criteria polygon boundary station is not exactly representable")
        return tuple(float(cut) for cut in sorted(cuts))

    def at(self, geometry: AlignmentGeometry, station_m: float | Fraction) -> tuple[str, ...]:
        """Return all applicable classes at a canonical station in map order.

        A rational station supports exact evaluation inside an open band.
        A station outside the alignment, outside map coverage or without
        any applicable class raises ValueError.
        """
        station = (
            station_m if isinstance(station_m, Fraction) else Fraction(finite_number(station_m, "Criteria station"))
        )
        if not 0 <= station <= geometry.plan.domain.length_m:
            raise ValueError("Criteria station is outside the alignment domain")
        start, end, track = next(part for part in self._tracks(geometry) if part[0] <= station <= part[1])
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

    def _tracks(self, geometry: AlignmentGeometry) -> tuple[_TangentTrack, ...]:
        domain = geometry.plan.domain
        _, frame = geometry.project.resolve(EngineeringLocation(domain.ref, domain.spatial_context, 0))
        if self.coverage.frame != frame:
            raise ValueError("Criteria map and alignment must use the same pinned frame")
        if any(part.kind is not HorizontalKind.TANGENT for part in geometry.plan.elements):
            raise ValueError("Criteria map requires a tangent plan")

        tracks: list[_TangentTrack] = []
        for part in geometry.plan.elements:
            start, end = Fraction(part.start_s_m), Fraction(part.end_s_m)
            location = EngineeringLocation(domain.ref, frame.ref, part.end_s_m)
            endpoint = geometry.plan.evaluate(location, approach=Approach.FROM_LOWER_S)
            origin = (part.east_m, part.north_m)
            finish = (endpoint.east_m, endpoint.north_m)
            if end - start != part.length_m or any(
                Fraction(b) - Fraction(a) != (end - start) * Fraction(direction)
                for a, b, direction in zip(origin, finish, (cos(part.heading_rad), sin(part.heading_rad)), strict=True)
            ):
                raise ValueError(
                    f"Criteria map cannot resolve rounded tangent displacement or span for {part.element_id}"
                )
            if tracks and origin != tracks[-1][2].end_xy_m:
                raise ValueError(f"Criteria map requires exact tangent continuity at {part.element_id}")
            tracks.append((start, end, PointTrack(origin, finish)))
        return tuple(tracks)
