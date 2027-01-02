"""Measure authored prismatic retaining geometry and its separate quantities."""

from dataclasses import dataclass
from fractions import Fraction

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.earthworks import QuantityKey
from alignment_checker.formation import SectionPoint, Side, StationSpan
from alignment_checker.horizontal import HorizontalAlignment, HorizontalKind
from alignment_checker.project import ProjectSnapshot
from alignment_checker.sections import QuantityScope
from alignment_checker.structures import ConstructionEvent, StructuralVolume, StructureKind
from alignment_checker.sweep import SweepBounds, SweepSection, SweepStop, bound_sweep


@dataclass(frozen=True, slots=True)
class WallCourse:
    """One rectangular stem or footing in ground metres.

    Offsets are nonnegative distances outwards from the centreline on the
    declared side. Elevations are absolute in the declared wall datum.
    Each course owns one item, material state and measurement revision.
    """

    inner_m: float
    outer_m: float
    bottom_m: float
    top_m: float
    quantity: QuantityScope
    measurement: RevisionRef

    def __post_init__(self) -> None:
        """Validate positive dimensions and pinned quantity metadata."""
        for name in ("inner_m", "outer_m", "bottom_m", "top_m"):
            object.__setattr__(self, name, finite_number(getattr(self, name), name))
        if not 0 <= self.inner_m < self.outer_m or self.bottom_m >= self.top_m:
            raise ValueError("Wall course requires positive dimensions on the declared side")
        if type(self.quantity) is not QuantityScope or type(self.measurement) is not RevisionRef:
            raise TypeError("Expected a typed wall quantity and measurement revision")
        if self.quantity.item.project_id != self.measurement.project_id:
            raise ValueError("Wall course measurement and quantity require the same project")


@dataclass(frozen=True, slots=True)
class RetainingWall:
    """Authored straight wall prism with separate stem and footing items.

    The whole event uses one constant section, stage and case. Its footprint
    is the union of the two course projections. The stem is fully seated on
    the footing. Use the assigned alignment frame and its vertical datum.
    """

    event: RevisionRef
    owner: RevisionRef
    start: EngineeringLocation
    span: StationSpan
    side: Side
    vertical_datum: str
    stage: RevisionRef
    operating_case: RevisionRef
    criteria: RevisionRef
    footprint_ref: RevisionRef
    stem: WallCourse
    footing: WallCourse

    def __post_init__(self) -> None:
        """Check one event scope and an exactly joined, disjoint stem and footing."""
        if type(self.start) is not EngineeringLocation or type(self.span) is not StationSpan:
            raise TypeError("Expected a canonical start and wall station span")
        if type(self.side) is not Side or type(self.stem) is not WallCourse or type(self.footing) is not WallCourse:
            raise TypeError("Expected a canonical side and two wall courses")
        validate_identifier(self.vertical_datum)
        if self.span.start_m != self.start.s_m:
            raise ValueError("Wall location and station span disagree")
        project = self.start.alignment.project_id
        refs = (
            self.event,
            self.owner,
            self.stage,
            self.operating_case,
            self.criteria,
            self.footprint_ref,
            self.stem.measurement,
            self.footing.measurement,
        )
        if any(type(ref) is not RevisionRef or ref.project_id != project for ref in refs):
            raise ValueError("Wall evidence requires revisions in the alignment project")
        if self.event.entity_id == self.owner.entity_id:
            raise ValueError("Wall event and work owner require distinct identities")
        if (
            self.stem.measurement.entity_id == self.footing.measurement.entity_id
            or self.stem.quantity.item.entity_id == self.footing.quantity.item.entity_id
        ):
            raise ValueError("Stem and footing require separately owned items and measurements")
        if not (
            self.stem.bottom_m == self.footing.top_m
            and self.footing.inner_m <= self.stem.inner_m < self.stem.outer_m <= self.footing.outer_m
        ):
            raise ValueError("Wall stem must be fully seated at the declared footing top")


@dataclass(frozen=True, slots=True)
class RetainingAssessment:
    """Measured prism geometry and item volumes under one project snapshot.

    Section rings are closed, in stem then footing order, with canonical
    signed horizontal offsets and absolute elevations. The footprint bounds
    cover the whole wall, including the footing.
    """

    snapshot: RevisionRef
    wall: RetainingWall
    status: RuleStatus
    rings: tuple[tuple[SectionPoint, ...], ...] = ()
    footprint: SweepBounds | None = None
    volumes: tuple[StructuralVolume, ...] = ()

    def replacement_event(self, displaced_keys: tuple[QuantityKey, ...]) -> ConstructionEvent:
        """Bind explicit displacement to measured items for the #72 ledger."""
        if self.status is not RuleStatus.PASS:
            raise ValueError("Wall replacement requires resolved wall geometry and quantities")
        wall = self.wall
        return ConstructionEvent(
            wall.event,
            wall.owner,
            StructureKind.RETAINING_WALL,
            wall.start,
            wall.span,
            wall.stage,
            wall.operating_case,
            displaced_keys,
            self.volumes,
        )


def _signed_bounds(course: WallCourse, side: Side) -> tuple[float, float]:
    if side is Side.LEFT:
        return course.inner_m, course.outer_m
    return -course.outer_m, -course.inner_m


def measure_retaining_wall(
    project: ProjectSnapshot,
    plan: HorizontalAlignment,
    wall: RetainingWall,
    *,
    area_gap_limit_m2: float,
    max_panels: int,
) -> RetainingAssessment:
    """Measure a constant stem and footing on one tangent.

    Parameters
    ----------
    project, plan, wall
        Pinned project, ground-distance plan and authored wall geometry.
    area_gap_limit_m2, max_panels
        Explicit numerical limits for continuous plan footprint enclosures.

    Returns
    -------
    RetainingAssessment
        Authored geometry, bound plan extents and volumes in cubic metres.
        A pass concerns geometric measurement only. Unsupported plan
        support or unconverged footprint bounds yields unverified.
    """
    domain, frame = project.resolve(wall.start)
    start, end = wall.span.start_m, wall.span.end_m
    if plan.domain != domain or end > domain.length_m or wall.vertical_datum != frame.vertical_datum:
        raise ValueError("Wall requires the exact pinned plan domain and vertical datum")
    limit = finite_number(area_gap_limit_m2, "Area gap limit")
    if limit < 0 or type(max_panels) is not int or max_panels < 1:
        raise ValueError("Wall footprint needs a nonnegative gap limit and positive panel budget")
    element = next((e for e in plan.elements if e.start_s_m <= start < end <= e.end_s_m), None)
    if element is None or element.kind is not HorizontalKind.TANGENT:
        return RetainingAssessment(project.ref, wall, RuleStatus.UNVERIFIED)

    right, left = _signed_bounds(wall.footing, wall.side)
    bounds = bound_sweep(
        project,
        plan,
        wall.footprint_ref,
        SweepSection(start, right, left),
        SweepSection(end, right, left),
        area_gap_limit_m2=limit,
        max_panels=max_panels,
    )
    if bounds.stop is not SweepStop.TARGET_MET:
        return RetainingAssessment(project.ref, wall, RuleStatus.UNVERIFIED, footprint=bounds)

    if (start, end) == (element.start_s_m, element.end_s_m):
        length = Fraction(element.length_m)
    else:
        length = Fraction(end) - Fraction(start)
    rings: list[tuple[SectionPoint, ...]] = []
    volumes: list[StructuralVolume] = []
    for course in (wall.stem, wall.footing):
        right, left = _signed_bounds(course, wall.side)
        bottom, top = course.bottom_m, course.top_m
        rings.append(
            (
                SectionPoint(right, bottom),
                SectionPoint(left, bottom),
                SectionPoint(left, top),
                SectionPoint(right, top),
                SectionPoint(right, bottom),
            )
        )
        area = (Fraction(left) - Fraction(right)) * (Fraction(top) - Fraction(bottom))
        volumes.append(
            StructuralVolume(
                course.measurement,
                course.quantity.item,
                course.quantity.material_state,
                float(area * length),
            )
        )
    return RetainingAssessment(project.ref, wall, RuleStatus.PASS, tuple(rings), bounds, tuple(volumes))
