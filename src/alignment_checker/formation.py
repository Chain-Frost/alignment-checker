"""Declarative formation records in canonical engineering metres.

A snapshot resolver establishes revision membership, assigned spatial contexts,
project criteria and operator-specific bindings. Section evaluation, treatment
selection and integration are consumers of these records.
"""

from dataclasses import dataclass
from enum import StrEnum, auto

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus


def _require(value: object, expected: type) -> None:
    if type(value) is not expected:
        raise TypeError(f"Expected {expected.__name__}")


def _tuple_of[T](values: tuple[T, ...], member_type: type[T]) -> None:
    if type(values) is not tuple:
        raise TypeError("Collections must be immutable tuples")
    for value in values:
        _require(value, member_type)


def _same_project(project_id: str, *refs: RevisionRef) -> None:
    for ref in refs:
        _require(ref, RevisionRef)
        if ref.project_id != project_id:
            raise ValueError("References must belong to the same project")


class AssetKind(StrEnum):
    """Asset applicability uses explicit values without a fallback."""

    ROAD = auto()
    RAIL = auto()
    CONVEYOR = auto()


class Side(StrEnum):
    """Left and right are in the increasing canonical alignment direction."""

    LEFT = auto()
    RIGHT = auto()


class HeightCondition(StrEnum):
    """Sign of the declared terrain-minus-design probe measurement."""

    CUT = auto()
    FILL = auto()
    LEVEL = auto()


class ComponentOperator(StrEnum):
    """Portable vocabulary for supported declarative component intent."""

    PLATFORM = auto()
    LAYER = auto()
    SHOULDER = auto()
    DRAIN = auto()
    BATTER = auto()
    BENCH = auto()
    WALL = auto()
    BERM = auto()
    DAYLIGHT = auto()


class ParameterUnit(StrEnum):
    """Units for primitive geometric parameter values."""

    METRES = "m"
    RADIANS = "rad"
    RATIO = "ratio"


@dataclass(frozen=True, slots=True)
class ComponentParameter:
    """Bind a named finite scalar and unit to a versioned operator schema."""

    name: str
    value: float
    unit: ParameterUnit

    def __post_init__(self) -> None:
        """Validate primitive shape for later operator-specific checking."""
        validate_identifier(self.name)
        _require(self.unit, ParameterUnit)
        object.__setattr__(self, "value", finite_number(self.value, "parameter value"))


@dataclass(frozen=True, slots=True)
class ComponentSpec:
    """Declare a reusable geometry component and its named ports.

    Parameters
    ----------
    ref, operator_schema : RevisionRef
        Immutable component and parameter/port schema revisions.
    operator : ComponentOperator
        Declarative geometry intent interpreted by a qualified evaluator.
    parameters : tuple[ComponentParameter, ...]
        Named scalar bindings with explicit units.
    inputs, outputs : tuple[str, ...]
        Unique names within each port direction.
    """

    ref: RevisionRef
    operator_schema: RevisionRef
    operator: ComponentOperator
    parameters: tuple[ComponentParameter, ...]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]

    def __post_init__(self) -> None:
        """Reject malformed schemas, port names and duplicate bindings."""
        _require(self.ref, RevisionRef)
        _same_project(self.ref.project_id, self.operator_schema)
        _require(self.operator, ComponentOperator)
        _tuple_of(self.parameters, ComponentParameter)
        if len({parameter.name for parameter in self.parameters}) != len(self.parameters):
            raise ValueError("Component parameter names must be unique")
        for ports in (self.inputs, self.outputs):
            _tuple_of(ports, str)
            for port in ports:
                validate_identifier(port)
            if len(set(ports)) != len(ports):
                raise ValueError("Component port names must be unique within each direction")


@dataclass(frozen=True, slots=True)
class Attachment:
    """Bind a local input to an output of a named earlier component slot."""

    input_port: str
    upstream_slot: str
    output_port: str

    def __post_init__(self) -> None:
        """Check input, slot and output identifiers."""
        for name in (self.input_port, self.upstream_slot, self.output_port):
            validate_identifier(name)


@dataclass(frozen=True, slots=True)
class ComponentPlacement:
    """Place a reusable component in a named template slot with bound inputs."""

    slot: str
    component: ComponentSpec
    attachments: tuple[Attachment, ...]

    def __post_init__(self) -> None:
        """Require exactly one binding per declared component input port."""
        validate_identifier(self.slot)
        _require(self.component, ComponentSpec)
        _tuple_of(self.attachments, Attachment)
        bound = {attachment.input_port for attachment in self.attachments}
        if len(bound) != len(self.attachments) or bound != set(self.component.inputs):
            raise ValueError("Every component input port needs exactly one attachment")


@dataclass(frozen=True, slots=True)
class TemplateRevision:
    """Pin approved component placements and applicability in evaluation order."""

    ref: RevisionRef
    criteria: RevisionRef
    assets: tuple[AssetKind, ...]
    components: tuple[ComponentPlacement, ...]

    def __post_init__(self) -> None:
        """Require a nonempty, acyclic assembly with resolvable local ports."""
        _require(self.ref, RevisionRef)
        _same_project(self.ref.project_id, self.criteria)
        _tuple_of(self.assets, AssetKind)
        _tuple_of(self.components, ComponentPlacement)
        if not self.assets or len(set(self.assets)) != len(self.assets):
            raise ValueError("Template assets must be nonempty and unique")
        if not self.components:
            raise ValueError("A template requires at least one component")
        slots: dict[str, set[str]] = {}
        for placement in self.components:
            _same_project(self.ref.project_id, placement.component.ref)
            if placement.slot in slots:
                raise ValueError("Template slots must be unique")
            for attachment in placement.attachments:
                if attachment.output_port not in slots.get(attachment.upstream_slot, ()):
                    raise ValueError("An attachment must name an earlier slot and its declared output")
            slots[placement.slot] = set(placement.component.outputs)


@dataclass(frozen=True, slots=True)
class StationSpan:
    """Positive canonical interval in metres, with explicit terminal inclusion."""

    start_m: float
    end_m: float
    includes_end: bool

    def __post_init__(self) -> None:
        """Reject reversed intervals and positions before canonical origin."""
        start = finite_number(self.start_m, "start_m")
        end = finite_number(self.end_m, "end_m")
        _require(self.includes_end, bool)
        if not 0 <= start < end:
            raise ValueError("Expected 0 <= start_m < end_m")
        object.__setattr__(self, "start_m", start)
        object.__setattr__(self, "end_m", end)

    def contains(self, s_m: float) -> bool:
        """Check exact membership of a canonical position in metres."""
        station = finite_number(s_m, "s_m")
        return self.start_m <= station < self.end_m or (self.includes_end and station == self.end_m)


@dataclass(frozen=True, slots=True)
class HeightBand:
    """Nonnegative height magnitudes with explicit upper-end inclusion.

    The lower bound is included. `None` means the upper bound is unbounded.
    Sign and level eligibility are established by the associated height condition.
    """

    lower_m: float
    upper_m: float | None
    includes_upper: bool = False

    def __post_init__(self) -> None:
        """Reject unordered, negative or contradictory bounds."""
        lower = finite_number(self.lower_m, "lower_m")
        _require(self.includes_upper, bool)
        if lower < 0:
            raise ValueError("lower_m must be nonnegative")
        if self.upper_m is None:
            if self.includes_upper:
                raise ValueError("An unbounded band has no included upper endpoint")
        else:
            upper = finite_number(self.upper_m, "upper_m")
            if upper <= lower:
                raise ValueError("upper_m must exceed lower_m")
            object.__setattr__(self, "upper_m", upper)
        object.__setattr__(self, "lower_m", lower)


class ZoneScope(StrEnum):
    """Geometry on which an applicable zone relation is queried."""

    CENTRELINE = auto()
    SIDE_PROBE = auto()
    COMPONENT_ENVELOPE = auto()
    SWEPT_FOOTPRINT = auto()


class ZonePredicate(StrEnum):
    """Zone relation including the treatment of boundary-only contact."""

    INTERSECTS_INCLUDING_BOUNDARY = auto()
    INTERIOR_INTERSECTS = auto()
    COVERED_BY = auto()
    STRICTLY_WITHIN = auto()


@dataclass(frozen=True, slots=True)
class ZoneCondition:
    """Bind a zone geometry revision, spatial context and exact predicate."""

    zone: RevisionRef
    spatial_context: RevisionRef
    scope: ZoneScope
    predicate: ZonePredicate

    def __post_init__(self) -> None:
        """Check the reference and selector shape."""
        _require(self.zone, RevisionRef)
        _same_project(self.zone.project_id, self.spatial_context)
        _require(self.scope, ZoneScope)
        _require(self.predicate, ZonePredicate)


@dataclass(frozen=True, slots=True)
class TreatmentRule:
    """Declare one asset/stage/side selector and selected treatment revision.

    Priority is higher-first among otherwise applicable selectors. Equal
    priority can describe conflicting treatments and never acts as a tie-break.
    A missing zone names an unzoned selector. Cut/fill require a magnitude band.
    Level is the explicit zero case, with no band. The named probe supplies
    terrain minus the declared design reference elevation on the chosen side.
    """

    ref: RevisionRef
    criteria: RevisionRef
    component_slot: str
    side: Side
    asset: AssetKind
    stage: RevisionRef
    stations: StationSpan
    height_probe: RevisionRef
    height_reference: RevisionRef
    condition: HeightCondition
    height_band: HeightBand | None
    zone: ZoneCondition | None
    priority: int
    treatment: RevisionRef

    def __post_init__(self) -> None:
        """Validate selector shape, independent of applicability resolution."""
        _require(self.ref, RevisionRef)
        _same_project(
            self.ref.project_id, self.criteria, self.stage, self.height_probe, self.height_reference, self.treatment
        )
        validate_identifier(self.component_slot)
        _require(self.side, Side)
        _require(self.asset, AssetKind)
        _require(self.stations, StationSpan)
        _require(self.condition, HeightCondition)
        _require(self.priority, int)
        if (self.condition is HeightCondition.LEVEL) != (self.height_band is None):
            raise ValueError("Only the explicit level condition has no height band")
        if self.height_band is not None:
            _require(self.height_band, HeightBand)
        if self.zone is not None:
            _require(self.zone, ZoneCondition)
            _same_project(self.ref.project_id, self.zone.zone)


class TransitionKind(StrEnum):
    """Regular transition versus approved discontinuity in canonical direction."""

    CONTINUOUS = auto()
    ABRUPT = auto()


@dataclass(frozen=True, slots=True)
class Transition:
    """Declare treatment change along increasing canonical station.

    Continuous changes span a positive interval and pin a parameter
    interpolation schema or qualified adapter. An abrupt change occurs at one
    station and supplies two one-sided sections under the pinned endpoint policy.
    """

    ref: RevisionRef
    source: RevisionRef
    target: RevisionRef
    start_m: float
    end_m: float
    kind: TransitionKind
    endpoint_policy: RevisionRef
    method: RevisionRef | None

    def __post_init__(self) -> None:
        """Check interval and method presence for the declared change kind."""
        _require(self.ref, RevisionRef)
        _same_project(self.ref.project_id, self.source, self.target, self.endpoint_policy)
        _require(self.kind, TransitionKind)
        start = finite_number(self.start_m, "start_m")
        end = finite_number(self.end_m, "end_m")
        if self.source == self.target or start < 0:
            raise ValueError("A transition requires different treatments and nonnegative station")
        if self.kind is TransitionKind.CONTINUOUS:
            if end <= start or self.method is None:
                raise ValueError("A continuous transition needs a positive span and a pinned method")
            _same_project(self.ref.project_id, self.method)
        elif end != start or self.method is not None:
            raise ValueError("An abrupt transition occurs at one station without interpolation")
        object.__setattr__(self, "start_m", start)
        object.__setattr__(self, "end_m", end)


@dataclass(frozen=True, slots=True)
class SectionPoint:
    """Store horizontal offset positive left and datum elevation, both in metres."""

    u_m: float
    z_m: float

    def __post_init__(self) -> None:
        """Validate signed offsets and elevations."""
        object.__setattr__(self, "u_m", finite_number(self.u_m, "u_m"))
        object.__setattr__(self, "z_m", finite_number(self.z_m, "z_m"))


@dataclass(frozen=True, slots=True)
class SectionRequest:
    """Pin a section station, design reference, crossfall and evaluation inputs.

    `design_pivot` locates the crossfall pivot in the section frame. Crossfall
    is the dimensionless rise per horizontal metre toward canonical left.
    The spatial context referenced by the location defines the CRS and datum.
    """

    location: EngineeringLocation
    asset: AssetKind
    reference_level: RevisionRef
    design_pivot: SectionPoint
    crossfall: float
    terrain: RevisionRef
    zone_context: RevisionRef
    template: RevisionRef
    rule_set: RevisionRef
    stage: RevisionRef
    operating_case: RevisionRef
    assessment_policy: RevisionRef

    def __post_init__(self) -> None:
        """Check same-project associations and numerical shape."""
        _require(self.location, EngineeringLocation)
        _require(self.asset, AssetKind)
        _require(self.design_pivot, SectionPoint)
        _same_project(
            self.location.alignment.project_id,
            self.reference_level,
            self.terrain,
            self.zone_context,
            self.template,
            self.rule_set,
            self.stage,
            self.operating_case,
            self.assessment_policy,
        )
        object.__setattr__(self, "crossfall", finite_number(self.crossfall, "crossfall"))


class Coverage(StrEnum):
    """Completeness of the declared assessed support."""

    COMPLETE = auto()
    PARTIAL = auto()
    UNKNOWN = auto()


@dataclass(frozen=True, slots=True)
class FormationEvidence:
    """Pin the computation and source revisions for a declared support scope."""

    method: RevisionRef
    sources: tuple[RevisionRef, ...]
    tolerance_policy: RevisionRef
    coverage: Coverage
    reason: str | None = None

    def __post_init__(self) -> None:
        """Keep traceable sources and an explicit reason for coverage gaps."""
        _require(self.method, RevisionRef)
        _tuple_of(self.sources, RevisionRef)
        _same_project(self.method.project_id, self.tolerance_policy, *self.sources)
        _require(self.coverage, Coverage)
        if self.reason is not None:
            validate_identifier(self.reason)
        if self.coverage is Coverage.COMPLETE and not self.sources:
            raise ValueError("Complete evidence requires source revisions")
        if self.coverage is not Coverage.COMPLETE and self.reason is None:
            raise ValueError("Incomplete evidence requires an explicit reason")


@dataclass(frozen=True, slots=True)
class MaterialPolygon:
    """Store a closed section ring and measured area in square metres.

    `item` identifies the owned quantity scope; `material_state` pins both
    material identity and measurement state. Geometry validity and area
    agreement are evaluator checks. Ring coordinates use the section context.
    """

    item: RevisionRef
    material_state: RevisionRef
    condition: HeightCondition
    ring: tuple[SectionPoint, ...]
    area_m2: float

    def __post_init__(self) -> None:
        """Require explicit cut/fill, ring closure and positive area."""
        _require(self.item, RevisionRef)
        _same_project(self.item.project_id, self.material_state)
        _require(self.condition, HeightCondition)
        _tuple_of(self.ring, SectionPoint)
        area = finite_number(self.area_m2, "area_m2")
        if self.condition is HeightCondition.LEVEL:
            raise ValueError("Material area must be tagged as cut or fill")
        if area <= 0 or len(self.ring) < 4 or self.ring[0] != self.ring[-1] or len(set(self.ring[:-1])) < 3:
            raise ValueError("Material area requires a closed ring with three distinct vertices and positive area")
        object.__setattr__(self, "area_m2", area)


@dataclass(frozen=True, slots=True)
class DaylightHit:
    """Identify one candidate daylight intersection in section coordinates."""

    ref: RevisionRef
    point: SectionPoint

    def __post_init__(self) -> None:
        """Validate the candidate identity and bound coordinates."""
        _require(self.ref, RevisionRef)
        _require(self.point, SectionPoint)


@dataclass(frozen=True, slots=True)
class SectionBreakline:
    """Tag an ordered section polyline with its producing component slot."""

    component_slot: str
    points: tuple[SectionPoint, ...]

    def __post_init__(self) -> None:
        """Require an immutable polyline of two or more section points."""
        validate_identifier(self.component_slot)
        _tuple_of(self.points, SectionPoint)
        if len(self.points) < 2:
            raise ValueError("A breakline requires at least two points")


@dataclass(frozen=True, slots=True)
class SideSection:
    """Record one side's selected rules, tagged geometry and daylight evidence.

    Breaklines are ordered section points tagged with their component slot.
    Candidate hits may be retained even if no hit was selected.
    """

    side: Side
    rules: tuple[RevisionRef, ...]
    breaklines: tuple[SectionBreakline, ...]
    daylight_candidates: tuple[DaylightHit, ...]
    daylight_selected: RevisionRef | None
    evidence: FormationEvidence

    def __post_init__(self) -> None:
        """Check immutable breaklines and explicit intersection selection."""
        _require(self.side, Side)
        _tuple_of(self.rules, RevisionRef)
        _tuple_of(self.breaklines, SectionBreakline)
        _tuple_of(self.daylight_candidates, DaylightHit)
        _require(self.evidence, FormationEvidence)
        identifiers = {hit.ref for hit in self.daylight_candidates}
        if len(identifiers) != len(self.daylight_candidates):
            raise ValueError("Daylight candidates require unique identities")
        if self.daylight_selected is not None:
            _require(self.daylight_selected, RevisionRef)
            if self.daylight_selected not in identifiers:
                raise ValueError("Selected daylight must name a candidate intersection")


@dataclass(frozen=True, slots=True)
class Footprint:
    """Reference actual transformed plan support and its own evidence.

    The request binds the trace or sweep to the exact assessed inputs. Selected
    rule revisions bind its actual treatment on each side. A missing span
    identifies a trace at this station. An explicitly covered span identifies
    independently evaluated swept geometry. The same geometry revision can be
    referenced by other records with separately verified section bindings.
    """

    geometry: RevisionRef
    request: SectionRequest
    left_rules: tuple[RevisionRef, ...]
    right_rules: tuple[RevisionRef, ...]
    span: StationSpan | None
    evidence: FormationEvidence

    def __post_init__(self) -> None:
        """Validate the bound request, rule revisions and station membership."""
        _require(self.geometry, RevisionRef)
        _require(self.request, SectionRequest)
        _require(self.evidence, FormationEvidence)
        _tuple_of(self.left_rules, RevisionRef)
        _tuple_of(self.right_rules, RevisionRef)
        location = self.request.location
        _same_project(
            self.geometry.project_id, location.alignment, self.evidence.method, *self.left_rules, *self.right_rules
        )
        if self.span is not None:
            _require(self.span, StationSpan)
            if not self.span.contains(location.s_m):
                raise ValueError("A swept footprint must cover the section station")


@dataclass(frozen=True, slots=True)
class SectionResult:
    """Represent assessed section evidence independently of downstream volumes.

    Rule status concerns the section's declared assessment scope. A retained
    footprint trace supplies no swept corridor or clearance coverage.
    """

    request: SectionRequest
    sides: tuple[SideSection, ...]
    materials: tuple[MaterialPolygon, ...]
    footprint: Footprint | None
    evidence: FormationEvidence
    status: RuleStatus

    def __post_init__(self) -> None:
        """Check scoping and preserve failed and incomplete outcomes."""
        _require(self.request, SectionRequest)
        _tuple_of(self.sides, SideSection)
        _tuple_of(self.materials, MaterialPolygon)
        _require(self.evidence, FormationEvidence)
        _require(self.status, RuleStatus)
        context = self.request.location.spatial_context
        _same_project(context.project_id, self.evidence.method, *(polygon.item for polygon in self.materials))
        if len({section.side for section in self.sides}) != len(self.sides):
            raise ValueError("Each side can be assessed only once per section result")
        for section in self.sides:
            _same_project(
                context.project_id,
                section.evidence.method,
                *section.rules,
                *(hit.ref for hit in section.daylight_candidates),
            )
        if self.footprint is not None:
            _require(self.footprint, Footprint)
            if self.footprint.request != self.request:
                raise ValueError("Footprint evidence must belong to the exact section request")
            footprint_rules = {Side.LEFT: self.footprint.left_rules, Side.RIGHT: self.footprint.right_rules}
            if any(footprint_rules[section.side] != section.rules for section in self.sides):
                raise ValueError("Footprint evidence must match the section's selected rules")
        if self.status is RuleStatus.PASS:
            if len(self.sides) != 2 or self.evidence.coverage is not Coverage.COMPLETE:
                raise ValueError("A passing section requires both sides and complete section evidence")
            if any(
                not section.rules or not section.breaklines or section.evidence.coverage is not Coverage.COMPLETE
                for section in self.sides
            ):
                raise ValueError("A passing section requires rules, breaklines and complete evidence on each side")
            if self.footprint is None or self.footprint.evidence.coverage is not Coverage.COMPLETE:
                raise ValueError("A passing section requires a fully evidenced footprint trace or sweep")
