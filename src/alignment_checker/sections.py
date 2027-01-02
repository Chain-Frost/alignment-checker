"""Deterministic piecewise-linear formation sections in engineering metres."""

from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from enum import StrEnum, auto
from itertools import pairwise
from math import cos, fsum, isfinite, sin

from shapely import LineString, Point

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.formation import (
    AssetKind,
    ComponentOperator,
    Coverage,
    DaylightHit,
    Footprint,
    FormationEvidence,
    HeightCondition,
    MaterialPolygon,
    SectionBreakline,
    SectionPoint,
    SectionRequest,
    SectionResult,
    Side,
    SideSection,
    TemplateRevision,
    Transition,
    TransitionKind,
    TreatmentRule,
    ZonePredicate,
    ZoneScope,
)
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind
from alignment_checker.project import DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.spatial import FramedPolygon

type XY = tuple[float, float]


def _project(project_id: str, *refs: RevisionRef) -> None:
    if any(type(ref) is not RevisionRef or ref.project_id != project_id for ref in refs):
        raise ValueError("Expected revision references in the same project")


def _positive(value: float, name: str) -> float:
    value = finite_number(value, name)
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _lerp(a: float, b: float, fraction: float) -> float:
    if fraction == 0 or fraction == 1 or a == b:
        return b if fraction == 1 else a
    if (a < 0 < b) or (b < 0 < a):
        return (1 - fraction) * a + fraction * b
    return a + fraction * (b - a)


def _fraction(value: float, start: float, end: float) -> float:
    if not isfinite(end - start):
        # A difference of finite endpoints can overflow before division.
        value, start, end = value * 0.5, start * 0.5, end * 0.5
    return (value - start) / (end - start)


@dataclass(frozen=True, slots=True)
class TerrainProfile:
    """Piecewise-linear ground traces with explicit gaps between measured runs.

    Each run contains at least two points with increasing signed offset in metres.
    Separate runs have a strictly positive uncovered gap. The location and
    approach pin the exact transverse plane and underlying alignment sample.
    """

    ref: RevisionRef
    sample: AlignmentSample
    frame: SpatialContext
    runs: tuple[tuple[SectionPoint, ...], ...]
    _offsets: tuple[float, ...] = field(init=False, repr=False, compare=False)
    _levels: tuple[float, ...] = field(init=False, repr=False, compare=False)
    _gaps_after: frozenset[int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Index validated support without interpolation through gaps."""
        _project(self.ref.project_id, self.sample.query.location.alignment, self.frame.ref)
        if (
            self.sample.query.location.spatial_context != self.frame.ref
            or self.sample.query.vertical_datum != self.frame.vertical_datum
            or (self.frame.horizontal_unit, self.frame.vertical_unit) != ("m", "m")
            or self.frame.distance_basis is not DistanceBasis.GROUND
        ):
            raise ValueError("Terrain profile requires the sample's resolved ground metre frame and datum")
        if type(self.runs) is not tuple or any(type(run) is not tuple or len(run) < 2 for run in self.runs):
            raise ValueError("Terrain runs require immutable tuples of at least two points")
        points = tuple(point for run in self.runs for point in run)
        if any(type(point) is not SectionPoint for point in points):
            raise TypeError("Terrain ordinates must be SectionPoint records")
        offsets = tuple(point.u_m for point in points)
        if any(a >= b for a, b in pairwise(offsets)):
            raise ValueError("Terrain points and runs require strictly increasing offsets")
        gaps: set[int] = set()
        length = 0
        for run in self.runs[:-1]:
            length += len(run)
            gaps.add(length - 1)
        object.__setattr__(self, "_offsets", offsets)
        object.__setattr__(self, "_levels", tuple(point.z_m for point in points))
        object.__setattr__(self, "_gaps_after", frozenset(gaps))

    def elevation(self, u_m: float) -> float | None:
        """Return the supported level in metres, or None outside a covered run."""
        offset = finite_number(u_m, "terrain query offset")
        index = bisect_left(self._offsets, offset)
        if index < len(self._offsets) and self._offsets[index] == offset:
            return self._levels[index]
        if index == 0 or index == len(self._offsets) or index - 1 in self._gaps_after:
            return None
        start, end = self._offsets[index - 1 : index + 1]
        return _lerp(self._levels[index - 1], self._levels[index], _fraction(offset, start, end))

    def intervals(self, start: float, end: float) -> Iterator[tuple[float, float, bool]]:
        """Yield consecutive signed-offset pairs and whether each pair is covered."""
        finite_number(start, "interval start")
        finite_number(end, "interval end")
        if start == end:
            return
        lower, upper = sorted((start, end))
        inner = self._offsets[bisect_right(self._offsets, lower) : bisect_left(self._offsets, upper)]
        knots = (lower, *inner, upper) if start < end else (upper, *reversed(inner), lower)
        for u, v in pairwise(knots):
            index = bisect_right(self._offsets, min(u, v)) - 1
            covered = 0 <= index < len(self._offsets) - 1 and index not in self._gaps_after
            yield u, v, covered


@dataclass(frozen=True, slots=True)
class HeightProbe:
    """Bind a signed side offset to a project-approved reference plane.

    The plane follows the request crossfall and is shifted vertically by
    `reference_offset_m`. Signed probe height is terrain minus this plane.
    """

    ref: RevisionRef
    reference: RevisionRef
    u_m: float
    reference_offset_m: float

    def __post_init__(self) -> None:
        """Check finite probe ordinates and project identity."""
        _project(self.ref.project_id, self.reference)
        finite_number(self.u_m, "probe offset")
        finite_number(self.reference_offset_m, "probe reference shift")


@dataclass(frozen=True, slots=True)
class SideLeg:
    """Resolved component segment with positive outwards run and signed rise.

    A drain can contain multiple successive legs. `daylight` authorises first
    contact on this leg. The evaluator supports terminal daylight on batters
    and intermediate daylight on explicitly authorised batters or benches.
    """

    slot: str
    run_m: float
    rise_m: float
    daylight: bool

    def __post_init__(self) -> None:
        """Check finite dimensions and explicit contact authorisation."""
        validate_identifier(self.slot)
        _positive(self.run_m, "component run")
        finite_number(self.rise_m, "component rise")
        if type(self.daylight) is not bool:
            raise TypeError("Daylight authorisation must be boolean")


@dataclass(frozen=True, slots=True)
class SideTreatment:
    """Resolved platform half-width and outer component path for one treatment.

    The final leg must carry authorised daylight. Legs collectively define
    the full authorised search extent in metres, with no implicit extension.
    """

    ref: RevisionRef
    platform_slot: str
    width_m: float
    legs: tuple[SideLeg, ...]

    def __post_init__(self) -> None:
        """Require positive width and an explicitly bounded terminal search."""
        validate_identifier(self.platform_slot)
        _positive(self.width_m, "platform half-width")
        if type(self.legs) is not tuple or any(type(leg) is not SideLeg for leg in self.legs):
            raise TypeError("Expected immutable resolved side legs")
        if not self.legs or not self.legs[-1].daylight:
            raise ValueError("The final side leg must authorise daylight")


@dataclass(frozen=True, slots=True)
class QuantityScope:
    """Bind an item and measured material state in the project inventory."""

    item: RevisionRef
    material_state: RevisionRef

    def __post_init__(self) -> None:
        """Require compatible project references."""
        _project(self.item.project_id, self.material_state)


@dataclass(frozen=True, slots=True)
class LayerBinding:
    """Bind a platform layer, stacked bottom first using vertical thickness."""

    slot: str
    quantity: QuantityScope
    thickness_m: float

    def __post_init__(self) -> None:
        """Validate slot identity and positive vertical thickness."""
        validate_identifier(self.slot)
        _positive(self.thickness_m, "layer thickness")


@dataclass(frozen=True, slots=True)
class SideTransition:
    """Bind a declared transition to an independently evaluated side."""

    side: Side
    transition: Transition


@dataclass(frozen=True, slots=True)
class SectionModel:
    """Project-resolved bindings for the supported declarative section operators.

    Resolvers bind template parameter schemas and attachments into the typed
    inputs here. The kernel checks template slot/operator compatibility and
    evaluates individual station sections. Approval and schema interpretation
    belong to the project resolver. Linear transitions require an explicitly
    bound method revision and endpoint policy.
    """

    template: TemplateRevision
    rule_set: RevisionRef
    stage: RevisionRef
    operating_case: RevisionRef
    assessment_policy: RevisionRef
    evaluator: RevisionRef
    tolerance_policy: RevisionRef
    treatments: tuple[SideTreatment, ...]
    probes: tuple[HeightProbe, ...]
    rules: tuple[TreatmentRule, ...]
    layers: tuple[LayerBinding, ...]
    cut: QuantityScope
    fill: QuantityScope
    transitions: tuple[SideTransition, ...]
    linear_method: RevisionRef | None
    endpoint_policy: RevisionRef | None

    def __post_init__(self) -> None:
        """Check bindings, ownership and consistent versioned model identity."""
        project = self.template.ref.project_id
        _project(
            project,
            self.rule_set,
            self.stage,
            self.operating_case,
            self.assessment_policy,
            self.evaluator,
            self.tolerance_policy,
            self.cut.item,
            self.fill.item,
        )
        for records in (self.treatments, self.probes, self.rules, self.layers, self.transitions):
            if type(records) is not tuple:
                raise TypeError("Resolved model collections must be tuples")
        for records_with_refs in (self.treatments, self.probes, self.rules):
            refs = [record.ref for record in records_with_refs]
            _project(project, *refs)
            if len(set(refs)) != len(refs):
                raise ValueError("Model bindings require unique revision references")
        probes = {probe.ref: probe for probe in self.probes}
        operators = {part.slot: part.component.operator for part in self.template.components}
        permitted = {
            ComponentOperator.SHOULDER,
            ComponentOperator.DRAIN,
            ComponentOperator.BATTER,
            ComponentOperator.BENCH,
            ComponentOperator.BERM,
            ComponentOperator.WALL,
        }
        for treatment in self.treatments:
            if operators.get(treatment.platform_slot) is not ComponentOperator.PLATFORM:
                raise ValueError("Each treatment needs a resolved platform slot")
            for leg in treatment.legs:
                operator = operators.get(leg.slot)
                if operator not in permitted:
                    raise ValueError("Each side leg needs a resolved outside-platform slot")
                if leg.daylight and operator not in {
                    ComponentOperator.BATTER,
                    ComponentOperator.BENCH,
                    ComponentOperator.WALL,
                }:
                    raise ValueError("Only batter or bench geometry supports daylight")
        treatment_refs = {treatment.ref for treatment in self.treatments}
        side_slots: dict[tuple[Side, AssetKind], str] = {}
        for rule in self.rules:
            slot = side_slots.setdefault((rule.side, rule.asset), rule.component_slot)
            if rule.component_slot != slot:
                raise ValueError("This evaluator supports one treatment selection slot per side and asset")
            probe = probes.get(rule.height_probe)
            if (
                probe is None
                or rule.height_reference != probe.reference
                or rule.treatment not in treatment_refs
                or rule.component_slot not in operators
                or rule.criteria != self.template.criteria
                or rule.stage != self.stage
            ):
                raise ValueError("Treatment rule does not match the resolved template, stage or probe")
            if (probe.u_m < 0 and rule.side is Side.LEFT) or (probe.u_m > 0 and rule.side is Side.RIGHT):
                raise ValueError("Height probe lies on the opposite side to its treatment rule")
        items: set[RevisionRef] = set()
        slots: set[str] = set()
        for layer in self.layers:
            _project(project, layer.quantity.item)
            if (
                operators.get(layer.slot) is not ComponentOperator.LAYER
                or layer.slot in slots
                or layer.quantity.item in items | {self.cut.item, self.fill.item}
            ):
                raise ValueError("Each platform layer needs a disjoint item and layer slot")
            slots.add(layer.slot)
            items.add(layer.quantity.item)
        _project(project, *(ref for ref in (self.linear_method, self.endpoint_policy) if ref is not None))
        for side in (Side.LEFT, Side.RIGHT):
            intervals = sorted(
                (binding.transition.start_m, binding.transition.end_m)
                for binding in self.transitions
                if binding.side is side
            )
            if any(right[0] <= left[1] for left, right in pairwise(intervals)):
                raise ValueError("A side cannot have overlapping transition domains")
        for binding in self.transitions:
            transition = binding.transition
            _project(project, transition.ref)
            if transition.source not in treatment_refs or transition.target not in treatment_refs:
                raise ValueError("Transition treatments must be present in the resolved model")

    def station_boundaries(self) -> tuple[float, ...]:
        """Return authored rule/transition stations requiring longitudinal splits."""
        return tuple(
            sorted(
                {
                    *(s for rule in self.rules for s in (rule.stations.start_m, rule.stations.end_m)),
                    *(
                        s
                        for binding in self.transitions
                        for s in (binding.transition.start_m, binding.transition.end_m)
                    ),
                }
            )
        )


class SectionIssue(StrEnum):
    """Diagnostic reasons scoped to this section evaluator."""

    MISSING_RULE = auto()
    RULE_CONFLICT = auto()
    UNKNOWN_ELIGIBILITY = auto()
    NO_SELF_CONSISTENT_TREATMENT = auto()
    CANDIDATE_BUDGET_EXHAUSTED = auto()
    TERRAIN_GAP = auto()
    NO_DAYLIGHT = auto()
    UNSUPPORTED_OPERATOR = auto()
    INCOMPLETE_DAYLIGHT_INVENTORY = auto()
    UNSUPPORTED_TRANSITION = auto()


@dataclass(frozen=True, slots=True)
class SectionDiagnostic:
    """Preserve the side and possible treatment behind an assessment issue."""

    issue: SectionIssue
    side: Side
    treatment: RevisionRef | None = None


@dataclass(frozen=True, slots=True)
class SectionTrace:
    """Actual transverse plan extent, in the request frame and metre axes."""

    geometry: RevisionRef
    location: EngineeringLocation
    min_u_m: float
    max_u_m: float
    right_xy: XY
    left_xy: XY

    @property
    def spatial_context(self) -> RevisionRef:
        """Return the revision of the plan support's spatial context."""
        return self.location.spatial_context


@dataclass(frozen=True, slots=True)
class EvaluatedSection:
    """Assessed section, separate placed-layer geometry and trace.

    `result.materials` measures gross cut and fill to subgrade.
    `layers` records disjoint layers above the formed platform separately.
    `diagnostics` includes issues in rejected or unresolved alternatives.
    """

    result: SectionResult
    layers: tuple[MaterialPolygon, ...]
    trace: SectionTrace | None
    diagnostics: tuple[SectionDiagnostic, ...]
    sample: AlignmentSample


@dataclass(frozen=True, slots=True)
class ZoneBinding:
    """One pinned zone polygon and its affirmative spatial coverage."""

    catalogue: RevisionRef
    zone: FramedPolygon
    coverage: FramedPolygon

    def __post_init__(self) -> None:
        """Require consistent metadata across the zone and coverage."""
        _project(self.zone.ref.project_id, self.catalogue, self.coverage.ref)
        if self.zone.frame != self.coverage.frame or not self.coverage.geometry.covers(self.zone.geometry):
            raise ValueError("Zone geometry requires compatible, complete coverage of its known geometry")


@dataclass(frozen=True, slots=True)
class _Panel:
    start: SectionPoint
    end: SectionPoint
    ground_start: float
    ground_end: float

    @property
    def differences(self) -> tuple[float, float]:
        return (
            finite_number(self.ground_start - self.start.z_m, "ground-platform difference"),
            finite_number(self.ground_end - self.end.z_m, "ground-platform difference"),
        )

    def crossing(self) -> SectionPoint | None:
        first, last = self.differences
        if (first < 0 < last) or (last < 0 < first):
            a, b = abs(first), abs(last)
            scale = max(a, b)
            fraction = (a / scale) / (a / scale + b / scale)
            u = _lerp(self.start.u_m, self.end.u_m, fraction)
            if u in (self.start.u_m, self.end.u_m):
                raise ValueError("Contact cannot be represented at the working precision")
            return SectionPoint(u, _lerp(self.start.z_m, self.end.z_m, fraction))
        return None

    def contacts(self) -> tuple[SectionPoint, ...]:
        crossing = self.crossing()
        if crossing is not None:
            return (crossing,)
        first, last = self.differences
        return tuple(point for point, difference in ((self.start, first), (self.end, last)) if difference == 0)

    def split(self) -> tuple[_Panel, ...]:
        crossing = self.crossing()
        if crossing is None:
            return (self,)
        return (
            _Panel(self.start, crossing, self.ground_start, crossing.z_m),
            _Panel(crossing, self.end, crossing.z_m, self.ground_end),
        )

    def polygon(self, cut: QuantityScope, fill: QuantityScope) -> MaterialPolygon | None:
        first, last = self.differences
        if first == 0 and last == 0:
            return None
        area = (abs(first) * 0.5 + abs(last) * 0.5) * abs(self.end.u_m - self.start.u_m)
        is_cut = first > 0 or last > 0
        scope = cut if is_cut else fill
        condition = HeightCondition.CUT if is_cut else HeightCondition.FILL
        top = (SectionPoint(self.start.u_m, self.ground_start), SectionPoint(self.end.u_m, self.ground_end))
        perimeter = (self.start, self.end, *reversed(top))
        distinct = tuple(dict.fromkeys(perimeter))
        return MaterialPolygon(scope.item, scope.material_state, condition, (*distinct, distinct[0]), area)


def _panels(terrain: TerrainProfile, start: SectionPoint, end: SectionPoint) -> Iterator[_Panel | None]:
    def design(offset: float) -> SectionPoint:
        fraction = _fraction(offset, start.u_m, end.u_m)
        return SectionPoint(offset, _lerp(start.z_m, end.z_m, fraction))

    for u, v, covered in terrain.intervals(start.u_m, end.u_m):
        if not covered:
            yield None
            continue
        first, last = terrain.elevation(u), terrain.elevation(v)
        if first is None or last is None:
            raise RuntimeError("Covered ground interval lacks endpoint elevations")
        yield _Panel(design(u), design(v), first, last)


def _design_at(request: SectionRequest, offset: float) -> SectionPoint:
    pivot = request.design_pivot
    return SectionPoint(offset, pivot.z_m + (offset - pivot.u_m) * request.crossfall)


def _plan_point(sample: AlignmentSample, offset: float) -> XY:
    return (
        finite_number(sample.east_m - sin(sample.heading_rad) * offset, "trace easting"),
        finite_number(sample.north_m + cos(sample.heading_rad) * offset, "trace northing"),
    )


@dataclass(frozen=True, slots=True)
class _SideGeometry:
    breaklines: tuple[SectionBreakline, ...]
    candidates: tuple[SectionPoint, ...]
    daylight: SectionPoint | None
    polygons: tuple[MaterialPolygon, ...]
    issue: SectionIssue | None
    daylight_slot: str | None = None
    inventory_complete: bool = True


def _side_geometry(
    request: SectionRequest,
    terrain: TerrainProfile,
    model: SectionModel,
    side: Side,
    treatment: SideTreatment,
) -> _SideGeometry:
    sign = 1 if side is Side.LEFT else -1
    centre = _design_at(request, 0)
    edge = _design_at(request, sign * treatment.width_m)
    operators = {part.slot: part.component.operator for part in model.template.components}
    if any(operators[leg.slot] is ComponentOperator.WALL for leg in treatment.legs):
        return _SideGeometry((), (), None, (), SectionIssue.UNSUPPORTED_OPERATOR)

    points = [(treatment.platform_slot, centre, edge, False)]
    cursor = edge
    for leg in treatment.legs:
        outer = SectionPoint(cursor.u_m + sign * leg.run_m, cursor.z_m + leg.rise_m)
        if cursor.u_m == outer.u_m or (leg.rise_m != 0 and cursor.z_m == outer.z_m):
            raise ValueError("Component dimensions collapse at the working precision")
        points.append((leg.slot, cursor, outer, leg.daylight))
        cursor = outer

    daylight: SectionPoint | None = None
    contacts: list[SectionPoint] = []
    lines: list[SectionBreakline] = []
    polygons: list[MaterialPolygon] = []
    gap_before_hit = False
    has_tail_gap = False
    daylight_slot = None
    for slot, start, end, authorised in points:
        entry = terrain.elevation(start.u_m)
        if authorised and entry == start.z_m:
            contacts.append(start)
            if daylight is None and not gap_before_hit:
                daylight = start
                daylight_slot = slot
        reached = start
        for panel in _panels(terrain, start, end):
            if panel is None:
                if daylight is None:
                    gap_before_hit = True
                else:
                    has_tail_gap = True
                continue
            first_contact = daylight
            if authorised:
                intersections = panel.contacts()
                contacts.extend(intersections)
                if daylight is None and not gap_before_hit and intersections:
                    first_contact = intersections[0]
            if daylight is None and not gap_before_hit:
                for part in panel.split():
                    if part.start == first_contact:
                        break
                    polygon = part.polygon(model.cut, model.fill)
                    if polygon is not None:
                        polygons.append(polygon)
                    reached = part.end
                    if reached == first_contact:
                        break
                daylight = first_contact
                if daylight is not None:
                    daylight_slot = slot
        if reached != start:
            lines.append(SectionBreakline(slot, (start, reached)))
    issue = None
    if daylight is None:
        issue = SectionIssue.TERRAIN_GAP if gap_before_hit else SectionIssue.NO_DAYLIGHT
    return _SideGeometry(
        tuple(lines), tuple(dict.fromkeys(contacts)), daylight, tuple(polygons), issue, daylight_slot, not has_tail_gap
    )


@dataclass(frozen=True, slots=True)
class _Candidate:
    treatment: SideTreatment
    geometry: _SideGeometry
    rules: tuple[TreatmentRule, ...]
    priority: int | None
    possibly_eligible: int | None
    conflict: bool


def _active_transition(model: SectionModel, side: Side, station: float) -> Transition | None:
    return next(
        (
            binding.transition
            for binding in model.transitions
            if binding.side is side and binding.transition.start_m <= station <= binding.transition.end_m
        ),
        None,
    )


def _transition_treatment(
    model: SectionModel,
    transition: Transition,
    station: float,
) -> SideTreatment | None:
    treatments = {treatment.ref: treatment for treatment in model.treatments}
    source, target = treatments[transition.source], treatments[transition.target]
    if (
        transition.method != model.linear_method
        or source.platform_slot != target.platform_slot
        or tuple((leg.slot, leg.daylight) for leg in source.legs)
        != tuple((leg.slot, leg.daylight) for leg in target.legs)
    ):
        return None
    fraction = (station - transition.start_m) / (transition.end_m - transition.start_m)
    legs = tuple(
        replace(a, run_m=_lerp(a.run_m, b.run_m, fraction), rise_m=_lerp(a.rise_m, b.rise_m, fraction))
        for a, b in zip(source.legs, target.legs, strict=True)
    )
    return replace(source, width_m=_lerp(source.width_m, target.width_m, fraction), legs=legs)


def _height_matches(rule: TreatmentRule, height: float | None) -> bool | None:
    if height is None:
        return None
    condition = HeightCondition.CUT if height > 0 else HeightCondition.FILL if height < 0 else HeightCondition.LEVEL
    if rule.condition is not condition:
        return False
    band = rule.height_band
    if band is None:
        return True
    magnitude = abs(height)
    return magnitude >= band.lower_m and (
        band.upper_m is None or magnitude < band.upper_m or (band.includes_upper and magnitude == band.upper_m)
    )


def _zone_matches(
    rule: TreatmentRule,
    probe: HeightProbe,
    terrain: TerrainProfile,
    zones: dict[RevisionRef, ZoneBinding],
    geometry: _SideGeometry,
) -> bool | None:
    condition = rule.zone
    if condition is None:
        return True
    binding = zones.get(condition.zone)
    if binding is None or condition.scope is ZoneScope.SWEPT_FOOTPRINT:
        return None
    if condition.scope is ZoneScope.CENTRELINE:
        support = Point(_plan_point(terrain.sample, 0))
    elif condition.scope is ZoneScope.SIDE_PROBE:
        support = Point(_plan_point(terrain.sample, probe.u_m))
    else:
        if geometry.daylight is None:
            return None
        matching = tuple(
            point for line in geometry.breaklines if line.component_slot == rule.component_slot for point in line.points
        )
        if not matching:
            # Daylight at the component entrance has a point-sized envelope.
            if geometry.daylight_slot != rule.component_slot:
                return False
            matching = (geometry.daylight,)
        u_min = min(point.u_m for point in matching)
        u_max = max(point.u_m for point in matching)
        a, b = _plan_point(terrain.sample, u_min), _plan_point(terrain.sample, u_max)
        if a == b and u_min != u_max:
            return None
        support = Point(a) if a == b else LineString((a, b))

    polygon = binding.zone.geometry
    match condition.predicate:
        case ZonePredicate.INTERSECTS_INCLUDING_BOUNDARY:
            result = polygon.intersects(support)
        case ZonePredicate.INTERIOR_INTERSECTS:
            result = polygon.relate_pattern(support, "T********")
        case ZonePredicate.COVERED_BY:
            result = polygon.covers(support)
        case ZonePredicate.STRICTLY_WITHIN:
            result = polygon.contains_properly(support)
    if result:
        return True
    return False if binding.coverage.geometry.covers(support) else None


def _rank_candidate(
    treatment: SideTreatment,
    geometry: _SideGeometry,
    evaluations: tuple[tuple[TreatmentRule, bool | None], ...],
) -> _Candidate:
    definite = tuple(rule for rule, match in evaluations if match is True)
    highest = max((rule.priority for rule in definite), default=None)
    leaders = tuple(rule for rule in definite if rule.priority == highest)
    own = tuple(rule for rule in leaders if rule.treatment == treatment.ref)
    conflict = len({rule.treatment for rule in leaders}) > 1
    challengers = tuple(
        rule
        for rule, match in evaluations
        if match is None and rule.treatment != treatment.ref and (highest is None or rule.priority >= highest)
    )
    eligible = highest if own and not conflict and not challengers else None
    possible = max(
        (
            rule.priority
            for rule, match in evaluations
            if rule.treatment == treatment.ref and match is not False and (highest is None or rule.priority >= highest)
        ),
        default=None,
    )
    return _Candidate(treatment, geometry, own, eligible, possible, conflict)


def _ref_key(ref: RevisionRef) -> tuple[str, str]:
    return ref.entity_id, ref.revision_id


def _select(
    request: SectionRequest,
    terrain: TerrainProfile,
    model: SectionModel,
    side: Side,
    zones: dict[RevisionRef, ZoneBinding],
    max_candidates: int,
    *,
    inward: bool = False,
) -> tuple[_Candidate | None, tuple[SectionDiagnostic, ...], RevisionRef | None]:
    station = request.location.s_m
    transition = _active_transition(model, side, station)
    approach = terrain.sample.query.approach
    abrupt = transition is not None and transition.kind is TransitionKind.ABRUPT
    lower_limit = (abrupt or inward) and approach is Approach.FROM_LOWER_S
    transition_ref = transition.ref if transition is not None else None

    def unresolved(issue: SectionIssue) -> tuple[None, tuple[SectionDiagnostic, ...], RevisionRef | None]:
        return None, (SectionDiagnostic(issue, side),), transition_ref

    probes = {probe.ref: probe for probe in model.probes}
    potential: list[tuple[TreatmentRule, bool | None]] = []
    for rule in model.rules:
        stations = rule.stations
        in_range = stations.start_m < station <= stations.end_m if lower_limit else stations.contains(station)
        if inward and not lower_limit:
            in_range = stations.start_m <= station < stations.end_m
        if rule.side is not side or rule.asset is not request.asset or not in_range:
            continue
        probe = probes[rule.height_probe]
        ground = terrain.elevation(probe.u_m)
        height = (
            finite_number(ground - (_design_at(request, probe.u_m).z_m + probe.reference_offset_m), "probe height")
            if ground is not None
            else None
        )
        matches = _height_matches(rule, height)
        if matches is not False:
            potential.append((rule, matches))
    if not potential:
        return unresolved(SectionIssue.MISSING_RULE)
    refs = {rule.treatment for rule, _ in potential}
    if len(refs) > max_candidates:
        return unresolved(SectionIssue.CANDIDATE_BUDGET_EXHAUSTED)

    expected = None
    blend = None
    if transition is not None:
        if transition.endpoint_policy != model.endpoint_policy:
            return unresolved(SectionIssue.UNSUPPORTED_TRANSITION)
        if abrupt:
            expected = transition.source if lower_limit else transition.target
        else:
            if station == transition.start_m:
                expected = transition.source
            elif station == transition.end_m:
                expected = transition.target
            blend = _transition_treatment(model, transition, station)
            if blend is None:
                return unresolved(SectionIssue.UNSUPPORTED_TRANSITION)

    diagnostics: list[SectionDiagnostic] = []
    candidates: list[_Candidate] = []
    for treatment in sorted(model.treatments, key=lambda item: _ref_key(item.ref)):
        if treatment.ref not in refs:
            continue
        active_blend = transition is not None and treatment.ref in (transition.source, transition.target)
        resolved = blend if blend is not None and active_blend else treatment
        geometry = _side_geometry(request, terrain, model, side, resolved)
        if geometry.issue is not None:
            diagnostics.append(SectionDiagnostic(geometry.issue, side, treatment.ref))
        if not geometry.inventory_complete:
            diagnostics.append(SectionDiagnostic(SectionIssue.INCOMPLETE_DAYLIGHT_INVENTORY, side, treatment.ref))
        evaluations: list[tuple[TreatmentRule, bool | None]] = []
        for rule, height_match in potential:
            zone_match = _zone_matches(rule, probes[rule.height_probe], terrain, zones, geometry)
            match = False if zone_match is False else (True if zone_match is True and height_match is True else None)
            evaluations.append((rule, match))
        if any(rule.treatment == treatment.ref and match is None for rule, match in evaluations):
            diagnostics.append(SectionDiagnostic(SectionIssue.UNKNOWN_ELIGIBILITY, side, treatment.ref))
        candidates.append(_rank_candidate(treatment, geometry, tuple(evaluations)))

    best = max((candidate.priority for candidate in candidates if candidate.priority is not None), default=None)
    winners = tuple(candidate for candidate in candidates if best is not None and candidate.priority == best)
    if len(winners) == 1:
        chosen = winners[0]
        if not any(
            candidate is not chosen
            and candidate.possibly_eligible is not None
            and best is not None
            and candidate.possibly_eligible >= best
            for candidate in candidates
        ):
            if transition is not None and (
                chosen.treatment.ref not in (transition.source, transition.target)
                or (expected is not None and chosen.treatment.ref != expected)
            ):
                diagnostics.append(SectionDiagnostic(SectionIssue.UNSUPPORTED_TRANSITION, side, chosen.treatment.ref))
                return None, tuple(diagnostics), transition_ref
            if any(
                candidate is not chosen and candidate.possibly_eligible is not None and candidate.priority is None
                for candidate in candidates
            ):
                diagnostics.append(SectionDiagnostic(SectionIssue.UNKNOWN_ELIGIBILITY, side))
            return chosen, tuple(diagnostics), transition_ref
    if len(winners) > 1 or any(candidate.conflict for candidate in candidates):
        issue = SectionIssue.RULE_CONFLICT
    elif any(candidate.possibly_eligible is not None for candidate in candidates):
        issue = SectionIssue.UNKNOWN_ELIGIBILITY
    elif any(rule.zone is not None and rule.zone.scope is ZoneScope.COMPONENT_ENVELOPE for rule, _ in potential):
        issue = SectionIssue.NO_SELF_CONSISTENT_TREATMENT
    else:
        issue = SectionIssue.MISSING_RULE
    diagnostics.append(SectionDiagnostic(issue, side))
    return None, tuple(diagnostics), transition_ref


def _section_side(
    side: Side,
    candidate: _Candidate,
    evidence: FormationEvidence,
    identity: RevisionRef,
) -> SideSection:
    geometry = candidate.geometry
    hits = tuple(
        DaylightHit(
            RevisionRef(identity.project_id, f"{identity.entity_id}/{side}/{index}", identity.revision_id), point
        )
        for index, point in enumerate(geometry.candidates)
    )
    return SideSection(
        side,
        tuple(sorted((rule.ref for rule in candidate.rules), key=_ref_key)),
        geometry.breaklines,
        hits,
        next((hit.ref for hit in hits if hit.point == geometry.daylight), None),
        evidence,
    )


def _layer_polygons(
    request: SectionRequest,
    left: SideSection,
    right: SideSection,
    layers: tuple[LayerBinding, ...],
) -> tuple[MaterialPolygon, ...]:
    left_edge = left.breaklines[0].points[-1].u_m
    right_edge = right.breaklines[0].points[-1].u_m
    low, high = _design_at(request, right_edge), _design_at(request, left_edge)
    polygons: list[MaterialPolygon] = []
    for layer in layers:
        top_low = SectionPoint(low.u_m, low.z_m + layer.thickness_m)
        top_high = SectionPoint(high.u_m, high.z_m + layer.thickness_m)
        low_thickness, high_thickness = top_low.z_m - low.z_m, top_high.z_m - high.z_m
        if min(low_thickness, high_thickness) <= 0:
            raise ValueError("Layer thickness collapses at the working precision")
        area = (high.u_m - low.u_m) * (low_thickness * 0.5 + high_thickness * 0.5)
        polygons.append(
            MaterialPolygon(
                layer.quantity.item,
                layer.quantity.material_state,
                HeightCondition.FILL,
                (low, high, top_high, top_low, low),
                area,
            )
        )
        low, high = top_low, top_high
    return tuple(polygons)


def evaluate_section(
    project: ProjectSnapshot,
    request: SectionRequest,
    terrain: TerrainProfile,
    model: SectionModel,
    *,
    trace_ref: RevisionRef,
    zones: tuple[ZoneBinding, ...],
    max_candidates: int,
    reach_endpoint: bool = False,
) -> EvaluatedSection:
    """Evaluate gross areas, daylight, rules, layered platform and a plan trace.

    Parameters
    ----------
    project, request, terrain, model
        Resolved snapshot, requested subgrade and model. Terrain is bound to
        an alignment sample at the requested station and in the same datum.
    trace_ref : RevisionRef
        Caller-owned identity of this exact section and one-sided approach.
    zones : tuple[ZoneBinding, ...]
        Pinned polygons and their affirmative survey coverage. Missing zone
        responses and predicates needing a corridor sweep remain unverified.
    max_candidates : int
        Explicit maximum number of alternative treatments examined per side.
    reach_endpoint : bool
        At a rule seam, retain the inward rule provenance only if it
        independently selects the same treatment as the exact station.
        Explicit transitions retain their own endpoint semantics.

    Returns
    -------
    EvaluatedSection
        The local-section assessment, optional plan trace and separately
        owned layer polygons. A candidate must have known first daylight,
        and known coverage between the centreline and that contact, to
        contribute quantified gross areas.

    Raises
    ------
    ValueError
        Incompatible identity/frame, malformed model or unrepresentable
        derived geometry. Coverage gaps instead return unverified evidence.
    """
    _, frame = project.resolve(request.location)
    sample = project.sample(lambda _: terrain.sample, terrain.sample.query)
    query = sample.query
    if (
        terrain.frame != frame
        or query.location != request.location
        or terrain.ref != request.terrain
        or query.kind not in (ReferenceKind.SUBGRADE, ReferenceKind.TRACK_FORMATION)
        or query.level_model != request.reference_level
        or query.vertical_datum != frame.vertical_datum
        or sample.elevation_m != _design_at(request, 0).z_m
    ):
        raise ValueError("Terrain, geometry and design reference must match the exact resolved request")
    if (
        request.template != model.template.ref
        or request.rule_set != model.rule_set
        or request.stage != model.stage
        or request.operating_case != model.operating_case
        or request.assessment_policy != model.assessment_policy
        or request.asset not in model.template.assets
    ):
        raise ValueError("Section request does not match the resolved model or template applicability")
    _project(project.project_id, trace_ref)
    if type(max_candidates) is not int or max_candidates < 1:
        raise ValueError("Candidate budget must be a positive integer")
    if type(zones) is not tuple:
        raise TypeError("Zone bindings must be supplied as a tuple")
    zone_index: dict[RevisionRef, ZoneBinding] = {}
    for binding in zones:
        if binding.catalogue != request.zone_context or binding.zone.frame != frame or binding.zone.ref in zone_index:
            raise ValueError("Zone bindings require the requested catalogue and metre frame and unique revisions")
        zone_index[binding.zone.ref] = binding
    if any(rule.zone is not None and rule.zone.spatial_context != frame.ref for rule in model.rules):
        raise ValueError("Zone rule and assessment spatial context differ")

    sources = (
        project.ref,
        request.terrain,
        request.zone_context,
        request.template,
        request.rule_set,
        model.template.criteria,
        request.stage,
        request.operating_case,
        request.assessment_policy,
    )
    sides: list[SideSection] = []
    all_diagnostics: list[SectionDiagnostic] = []
    materials: list[MaterialPolygon] = []
    statuses: list[RuleStatus] = []
    transitions: list[RevisionRef] = []
    for side in (Side.LEFT, Side.RIGHT):
        selected, diagnostics, transition = _select(request, terrain, model, side, zone_index, max_candidates)
        if (
            reach_endpoint
            and transition is None
            and selected is not None
            and any(
                rule.side is side and request.location.s_m in (rule.stations.start_m, rule.stations.end_m)
                for rule in model.rules
            )
        ):
            limit, extra, _ = _select(request, terrain, model, side, zone_index, max_candidates, inward=True)
            if limit is None or limit.treatment.ref != selected.treatment.ref:
                diagnostics = (*diagnostics, *extra, SectionDiagnostic(SectionIssue.UNSUPPORTED_TRANSITION, side))
                selected = None
            else:
                selected, diagnostics = limit, extra
        all_diagnostics.extend(diagnostics)
        if transition is not None:
            transitions.append(transition)
        if selected is None:
            statuses.append(RuleStatus.UNVERIFIED)
            continue
        issue = selected.geometry.issue
        source_refs = (*sources, selected.treatment.ref, *(rule.ref for rule in selected.rules))
        if transition is not None:
            source_refs = (*source_refs, transition)
        coverage = Coverage.COMPLETE if issue in (None, SectionIssue.NO_DAYLIGHT) else Coverage.PARTIAL
        sides.append(
            _section_side(
                side,
                selected,
                FormationEvidence(
                    model.evaluator,
                    source_refs,
                    model.tolerance_policy,
                    coverage,
                    issue.value if issue is not None else None,
                ),
                trace_ref,
            )
        )
        if issue is None:
            statuses.append(RuleStatus.PASS)
            materials.extend(selected.geometry.polygons)
        else:
            statuses.append(RuleStatus.FAIL if issue is SectionIssue.NO_DAYLIGHT else RuleStatus.UNVERIFIED)

    status = (
        RuleStatus.FAIL
        if RuleStatus.FAIL in statuses
        else (RuleStatus.PASS if all(value is RuleStatus.PASS for value in statuses) else RuleStatus.UNVERIFIED)
    )
    complete = all(value is not RuleStatus.UNVERIFIED for value in statuses)
    evidence = FormationEvidence(
        model.evaluator,
        tuple(dict.fromkeys((*sources, *transitions, *(ref for side in sides for ref in side.evidence.sources)))),
        model.tolerance_policy,
        Coverage.COMPLETE if complete else Coverage.PARTIAL,
        None if complete else "incomplete_section",
    )
    footprint = None
    trace = None
    layers: tuple[MaterialPolygon, ...] = ()
    if status is RuleStatus.PASS:
        left, right = sides
        left_u = left.breaklines[-1].points[-1].u_m
        right_u = right.breaklines[-1].points[-1].u_m
        right_xy, left_xy = _plan_point(sample, right_u), _plan_point(sample, left_u)
        if right_xy == left_xy:
            raise ValueError("Section trace collapses at the working precision")
        trace = SectionTrace(trace_ref, request.location, right_u, left_u, right_xy, left_xy)
        footprint = Footprint(trace_ref, request, left.rules, right.rules, None, evidence)
        layers = _layer_polygons(request, left, right, model.layers)
    result = SectionResult(request, tuple(sides), tuple(materials), footprint, evidence, status)
    return EvaluatedSection(result, layers, trace, tuple(all_diagnostics), sample)


def gross_area(section: SectionResult, condition: HeightCondition) -> float:
    """Sum gross measured cut or fill in m² for a fully evidenced section."""
    if section.status is not RuleStatus.PASS or condition not in (HeightCondition.CUT, HeightCondition.FILL):
        raise ValueError("Gross area requires a passing section and explicit cut or fill")
    return fsum(polygon.area_m2 for polygon in section.materials if polygon.condition is condition)
