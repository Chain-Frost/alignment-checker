"""Assess pinned polygon exclusions and mandatory geometric tie-ins."""

from dataclasses import dataclass, field
from enum import StrEnum, auto
from math import hypot, pi, remainder

from numpy import isfinite
from shapely import MultiPolygon, Polygon, STRtree, get_coordinates, has_m

from ._validation import finite_number
from .contracts import RevisionRef, RuleStatus
from .geometry import AlignmentSample, Approach, SampleQuery
from .project import ProjectSnapshot, SpatialContext

type AreaGeometry = Polygon | MultiPolygon


def validate_metre_frame(frame: SpatialContext) -> None:
    """Require a resolved frame declaring metre axes."""
    if type(frame) is not SpatialContext:
        raise TypeError("Expected a SpatialContext")
    if (frame.horizontal_unit, frame.vertical_unit) != ("m", "m"):
        raise ValueError("Frame axes must use metres")


def validate_area_geometry(geometry: object) -> None:
    """Require a valid, finite, positive-area XY polygon or multipolygon."""
    if not isinstance(geometry, (Polygon, MultiPolygon)):
        raise TypeError("Expected a polygon or multipolygon")
    if geometry.has_z or has_m(geometry) or not isfinite(get_coordinates(geometry)).all():
        raise ValueError("Geometry requires finite XY")
    if geometry.is_empty or not geometry.is_valid or not 0 < geometry.area < float("inf"):
        raise ValueError("Geometry requires a finite, valid, positive area")


@dataclass(frozen=True, slots=True)
class FramedPolygon:
    """Versioned, finite XY area in a resolved metre-based spatial frame.

    The geometry may include holes and disconnected polygons. Carry an
    authoritative revision for a footprint, exclusion or coverage area.
    """

    ref: RevisionRef
    frame: SpatialContext
    geometry: AreaGeometry

    def __post_init__(self) -> None:
        """Check project identity and polygon topology."""
        validate_metre_frame(self.frame)
        if type(self.ref) is not RevisionRef:
            raise TypeError("Expected a polygon revision")
        if self.ref.project_id != self.frame.ref.project_id:
            raise ValueError("Polygon and frame must belong to the same project")
        validate_area_geometry(self.geometry)


class ExclusionContact(StrEnum):
    """Rule input controlling the classification of boundary contact."""

    ANY_CONTACT = auto()
    POSITIVE_AREA = auto()


@dataclass(frozen=True, slots=True)
class ExclusionHit:
    """Exclusion revision and intersection area in square frame metres."""

    exclusion: RevisionRef
    area_m2: float


@dataclass(frozen=True, slots=True)
class ExclusionResult:
    """Outcome and coverage of one complete-footprint query.

    Bounding box candidates counts the STRtree results before exact filtering.
    Coverage and a demonstrated failure can be reported together.
    """

    status: RuleStatus
    covered: bool
    footprint: RevisionRef
    coverage: RevisionRef
    contact: ExclusionContact
    hits: tuple[ExclusionHit, ...]
    bounding_box_candidates: int


@dataclass(frozen=True, slots=True)
class ExclusionIndex:
    """Index pinned exclusions over an explicitly declared survey coverage area.

    An empty catalogue is usable where coverage is affirmatively declared.
    Supplied exclusions can provide affirmative evidence of failure even if
    the coverage is insufficient to clear the whole footprint.
    """

    coverage: FramedPolygon
    exclusions: tuple[FramedPolygon, ...]
    _tree: STRtree = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Check frame binding and build an immutable spatial index."""
        if type(self.coverage) is not FramedPolygon or type(self.exclusions) is not tuple:
            raise TypeError("Expected a coverage polygon and a tuple of exclusion polygons")
        refs = {self.coverage.ref.entity_id}
        for exclusion in self.exclusions:
            if type(exclusion) is not FramedPolygon:
                raise TypeError("Expected exclusion polygons")
            if exclusion.frame != self.coverage.frame:
                raise ValueError("Exclusion and coverage must use the same pinned frame")
            if exclusion.ref.entity_id in refs:
                raise ValueError("Duplicate polygon entity in exclusion catalogue")
            refs.add(exclusion.ref.entity_id)
        object.__setattr__(self, "_tree", STRtree([exclusion.geometry for exclusion in self.exclusions]))

    def assess(self, footprint: FramedPolygon, contact: ExclusionContact) -> ExclusionResult:
        """Apply the declared contact rule to the actual supplied footprint."""
        if type(footprint) is not FramedPolygon or type(contact) is not ExclusionContact:
            raise TypeError("Expected a framed footprint and an explicit contact rule")
        if footprint.frame != self.coverage.frame:
            raise ValueError("Footprint and coverage must use the same pinned frame")
        covered = self.coverage.geometry.covers(footprint.geometry)
        candidates = self._tree.query(footprint.geometry)  # pyright: ignore[reportUnknownMemberType]
        hits: list[ExclusionHit] = []
        for index in candidates:
            exclusion = self.exclusions[int(index)]
            if not footprint.geometry.intersects(exclusion.geometry):
                continue
            area = footprint.geometry.intersection(exclusion.geometry).area  # pyright: ignore[reportUnknownMemberType]
            if area > 0 or contact is ExclusionContact.ANY_CONTACT:
                hits.append(ExclusionHit(exclusion.ref, area))
        hits.sort(key=lambda hit: (hit.exclusion.entity_id, hit.exclusion.revision_id))
        status = RuleStatus.UNVERIFIED
        if hits:
            status = RuleStatus.FAIL
        elif covered:
            status = RuleStatus.PASS
        return ExclusionResult(status, covered, footprint.ref, self.coverage.ref, contact, tuple(hits), len(candidates))


@dataclass(frozen=True, slots=True)
class TieInResult:
    """Mandatory tie result with residuals in metres, radians and rise/run."""

    status: RuleStatus
    requirement: RevisionRef
    query: SampleQuery
    horizontal_residual_m: float | None = None
    vertical_residual_m: float | None = None
    heading_residual_rad: float | None = None
    grade_residual: float | None = None


@dataclass(frozen=True, slots=True)
class TieIn:
    """Mandatory three-dimensional tie to a specified geometry sample.

    The query binds station, approach, physical reference and datum. Targets
    use east/north/up metres. Horizontal tolerance is radial and vertical
    tolerance is absolute. Optional heading (radians CCW from east) and grade
    (uphill rise/run) each require a target and an absolute tolerance. Every
    tolerance is supplied by the requirement owner and the limit is inclusive.
    """

    ref: RevisionRef
    query: SampleQuery
    east_m: float
    north_m: float
    elevation_m: float
    horizontal_tolerance_m: float
    vertical_tolerance_m: float
    heading_rad: float | None = None
    heading_tolerance_rad: float | None = None
    grade: float | None = None
    grade_tolerance: float | None = None

    def __post_init__(self) -> None:
        """Check requirement identity and complete finite target/tolerance pairs."""
        if type(self.ref) is not RevisionRef or type(self.query) is not SampleQuery:
            raise TypeError("Expected a tie-in revision and sample query")
        if self.ref.project_id != self.query.location.alignment.project_id:
            raise ValueError("Tie-in and alignment must belong to the same project")
        for target in (self.east_m, self.north_m, self.elevation_m):
            finite_number(target, "Tie-in coordinate")
        for limit in (self.horizontal_tolerance_m, self.vertical_tolerance_m):
            if finite_number(limit, "Tie-in tolerance") < 0:
                raise ValueError("Tie-in tolerance must be nonnegative")
        for target, tolerance in ((self.heading_rad, self.heading_tolerance_rad), (self.grade, self.grade_tolerance)):
            if (target is None) != (tolerance is None):
                raise ValueError("Optional tie-in targets require explicit tolerances")
            if target is not None and tolerance is not None:
                finite_number(target, "Tie-in derivative target")
                if finite_number(tolerance, "Tie-in derivative tolerance") < 0:
                    raise ValueError("Tie-in derivative tolerance must be nonnegative")
        if self.heading_tolerance_rad is not None and self.heading_tolerance_rad > pi:
            raise ValueError("Heading tolerance must be at most pi radians")

    def assess(self, project: ProjectSnapshot, sample: AlignmentSample | None) -> TieInResult:
        """Verify the actual sample or preserve missing required evidence."""
        # Use project.sample for its datum, endpoint and provider identity checks.
        if sample is None:
            domain, frame = project.resolve(self.query.location)
            if frame.vertical_datum != self.query.vertical_datum:
                raise ValueError("Tie-in datum differs from the assigned frame")
            s = self.query.location.s_m
            if (s == 0 and self.query.approach is Approach.FROM_LOWER_S) or (
                s == domain.length_m and self.query.approach is Approach.FROM_HIGHER_S
            ):
                raise ValueError("Requested approach lies outside the alignment")
            return TieInResult(RuleStatus.UNVERIFIED, self.ref, self.query)

        actual = project.sample(lambda _: sample, self.query)
        horizontal = hypot(actual.east_m - self.east_m, actual.north_m - self.north_m)
        vertical = abs(actual.elevation_m - self.elevation_m)
        heading = None
        grade = None
        if self.heading_rad is not None:
            period = 2 * pi
            heading = abs(
                remainder(remainder(actual.heading_rad, period) - remainder(self.heading_rad, period), period)
            )
        if self.grade is not None:
            grade = abs(actual.grade_dz_ds - self.grade)
        pairs = (
            (horizontal, self.horizontal_tolerance_m),
            (vertical, self.vertical_tolerance_m),
            (heading, self.heading_tolerance_rad),
            (grade, self.grade_tolerance),
        )
        status = RuleStatus.PASS
        if any(residual > limit for residual, limit in pairs if residual is not None and limit is not None):
            status = RuleStatus.FAIL
        return TieInResult(status, self.ref, self.query, horizontal, vertical, heading, grade)
