"""Resolve rail cant geometry and screen explicit conveyor transfer evidence."""

from dataclasses import dataclass
from enum import StrEnum, auto
from math import atan, cos, remainder, sin, tau

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.project import ProjectSnapshot


class Traversal(StrEnum):
    """Direction relative to increasing canonical horizontal chainage."""

    FORWARD = auto()
    REVERSE = auto()


def _project(project_id: str, *refs: RevisionRef) -> None:
    if any(type(ref) is not RevisionRef or ref.project_id != project_id for ref in refs):
        raise ValueError("Expected revisions in the same project")


@dataclass(frozen=True, slots=True)
class RailCant:
    """Pin a planar railhead cant model at one canonical section.

    The pivot query is the source of the elevation at `pivot_u_m`; its
    plan coordinates describe the centreline. The model evidence must
    explicitly authorise use of that pivot level. All offsets are
    horizontal metres and positive left in canonical order.
    `left_minus_right_m` is a signed vertical difference, in metres.
    `horizontal_span_m` is the horizontal distance from right to left.
    """

    evidence: RevisionRef
    pivot: SampleQuery
    left_rail: RevisionRef
    right_rail: RevisionRef
    pivot_u_m: float
    right_u_m: float
    horizontal_span_m: float
    left_minus_right_m: float

    def __post_init__(self) -> None:
        """Require distinct physical rails and an explicit rail pivot and span."""
        if type(self.pivot) is not SampleQuery or self.pivot.kind not in (
            ReferenceKind.RAILHEAD,
            ReferenceKind.TRACK_FORMATION,
        ):
            raise ValueError("Expected an explicit rail pivot reference")
        _project(self.pivot.location.alignment.project_id, self.evidence, self.left_rail, self.right_rail)
        if self.left_rail.entity_id == self.right_rail.entity_id:
            raise ValueError("Left and right rail identities must be distinct")
        right = finite_number(self.right_u_m, "Right rail offset")
        span = finite_number(self.horizontal_span_m, "Horizontal rail span")
        finite_number(self.left_minus_right_m, "Signed cant")
        finite_number(self.pivot_u_m, "Pivot offset")
        if span <= 0 or finite_number(right + span, "Left rail offset") <= right:
            raise ValueError("A positive representable horizontal rail span is required")


@dataclass(frozen=True, slots=True)
class RailHead:
    """One physical railhead position in the pivot frame and datum."""

    rail: RevisionRef
    east_m: float
    north_m: float
    elevation_m: float
    canonical_u_m: float
    traversal_u_m: float


@dataclass(frozen=True, slots=True)
class RailSection:
    """Resolved head positions and slope for a disclosed traversal direction."""

    model: RailCant
    traversal: Traversal
    rails: tuple[RailHead, RailHead]
    crossfall_dz_du: float
    roll_rad: float


@dataclass(frozen=True, slots=True)
class RailCantResult:
    """Status of the requested geometric level conversion."""

    status: RuleStatus
    section: RailSection | None = None


def resolve_rail_cant(
    project: ProjectSnapshot, model: RailCant, pivot: AlignmentSample | None, *, traversal: Traversal
) -> RailCantResult:
    """Resolve the two physical railheads using a pinned planar pivot.

    Canonical left/right and Cartesian coordinates survive reversal. The
    signed offsets, section slope and roll follow the requested direction.
    Missing pivot evidence returns unverified. The result describes
    geometry only. Engineering cant or operational limits require criteria.
    """
    if type(traversal) is not Traversal or type(model) is not RailCant:
        raise TypeError("Expected a traversal direction and rail cant model")
    domain, frame = project.resolve(model.pivot.location)
    s = model.pivot.location.s_m
    if model.pivot.vertical_datum != frame.vertical_datum or (
        (s == 0 and model.pivot.approach is Approach.FROM_LOWER_S)
        or (s == domain.length_m and model.pivot.approach is Approach.FROM_HIGHER_S)
    ):
        raise ValueError("Rail pivot datum or endpoint approach differs from the project")
    if pivot is None:
        return RailCantResult(RuleStatus.UNVERIFIED)
    if type(pivot) is not AlignmentSample or pivot.query != model.pivot:
        raise ValueError("Sample must match the pinned rail pivot query")
    sign = 1 if traversal is Traversal.FORWARD else -1
    slope = finite_number(model.left_minus_right_m / model.horizontal_span_m, "Canonical rail slope")
    heading = remainder(pivot.heading_rad, tau)
    left_e, left_n = -sin(heading), cos(heading)

    def head(rail: RevisionRef, u: float) -> RailHead:
        return RailHead(
            rail,
            finite_number(pivot.east_m + left_e * u, "Railhead east"),
            finite_number(pivot.north_m + left_n * u, "Railhead north"),
            finite_number(pivot.elevation_m + slope * (u - model.pivot_u_m), "Railhead level"),
            u,
            sign * u,
        )

    right = head(model.right_rail, model.right_u_m)
    left = head(model.left_rail, model.right_u_m + model.horizontal_span_m)
    same_dominant_ordinate = (
        left.east_m == right.east_m if abs(left_e) >= abs(left_n) else left.north_m == right.north_m
    )
    if (
        same_dominant_ordinate
        or (model.left_minus_right_m > 0 and left.elevation_m <= right.elevation_m)
        or (model.left_minus_right_m < 0 and left.elevation_m >= right.elevation_m)
    ):
        return RailCantResult(RuleStatus.UNVERIFIED)
    return RailCantResult(
        RuleStatus.PASS, RailSection(model, traversal, (left, right), sign * slope, atan(sign * slope))
    )


class BeltLoad(StrEnum):
    """Distinct declared operating load states."""

    EMPTY = auto()
    LOADED = auto()


@dataclass(frozen=True, slots=True)
class ConveyorCase:
    """Pin a specialist operating case and its load state."""

    ref: RevisionRef
    load: BeltLoad

    def __post_init__(self) -> None:
        """Require an explicit load rather than a fallback operating case."""
        if type(self.ref) is not RevisionRef or type(self.load) is not BeltLoad:
            raise TypeError("Expected a case revision and belt load state")


@dataclass(frozen=True, slots=True)
class FlightTerminal:
    """Pin a named flight port at the end of a directed carry-belt incidence."""

    flight: RevisionRef
    port: RevisionRef
    query: SampleQuery
    traversal: Traversal

    def __post_init__(self) -> None:
        """Require carry geometry and pinned identities."""
        if type(self.query) is not SampleQuery or self.query.kind is not ReferenceKind.BELT_CARRY:
            raise ValueError("A transfer terminal requires a carry-belt reference")
        _project(self.query.location.alignment.project_id, self.flight, self.port)
        if type(self.traversal) is not Traversal:
            raise TypeError("Expected a terminal traversal direction")


@dataclass(frozen=True, slots=True)
class ConveyorTransfer:
    """Authorise one specific ingress-to-egress movement between two flights."""

    ref: RevisionRef
    ingress: FlightTerminal
    egress: FlightTerminal

    def __post_init__(self) -> None:
        """Keep flight, port and alignment identities separate."""
        if type(self.ref) is not RevisionRef or any(type(t) is not FlightTerminal for t in (self.ingress, self.egress)):
            raise TypeError("Expected a transfer revision and its two flight terminals")
        a, b = self.ingress, self.egress
        _project(self.ref.project_id, a.flight, b.flight)
        refs = (self.ref, a.flight, b.flight, a.port, b.port, a.query.location.alignment, b.query.location.alignment)
        if len({ref.entity_id for ref in refs}) != len(refs):
            raise ValueError("The transfer requires distinct movement, flight, port and alignment identities")
        if (
            a.query.location.spatial_context != b.query.location.spatial_context
            or a.query.vertical_datum != b.query.vertical_datum
        ):
            raise ValueError("A supported transfer requires a shared engineering frame and datum")


@dataclass(frozen=True, slots=True)
class TransferActivation:
    """Stage-specific availability of the exact authored movement and incidences.

    Booleans refer to the ingress and egress directed links and their own
    ports, plus the movement. None means unresolved availability.
    """

    transfer: RevisionRef
    stage: RevisionRef
    evidence: RevisionRef | None
    ingress_link_open: bool | None
    ingress_port_open: bool | None
    movement_open: bool | None
    egress_port_open: bool | None
    egress_link_open: bool | None

    def __post_init__(self) -> None:
        """Validate stage pins and typed availability flags."""
        if type(self.transfer) is not RevisionRef:
            raise TypeError("Expected a transfer revision")
        _project(self.transfer.project_id, self.stage)
        if self.evidence is not None:
            _project(self.transfer.project_id, self.evidence)
        if any(flag is not None and type(flag) is not bool for flag in self._flags()):
            raise TypeError("Availability flags must be boolean or missing")

    def _flags(self) -> tuple[bool | None, ...]:
        return (
            self.ingress_link_open,
            self.ingress_port_open,
            self.movement_open,
            self.egress_port_open,
            self.egress_link_open,
        )

    @property
    def status(self) -> RuleStatus:
        """Report closure independently of unresolved or passing requirements."""
        if self.evidence is None:
            return RuleStatus.UNVERIFIED
        flags = self._flags()
        if False in flags:
            return RuleStatus.FAIL
        return RuleStatus.UNVERIFIED if None in flags else RuleStatus.PASS


@dataclass(frozen=True, slots=True)
class MechanicalCheck:
    """Specialist evidence for one flight or transfer in an exact operating case."""

    subject: RevisionRef
    transfer: RevisionRef
    stage: RevisionRef
    case: ConveyorCase
    source: RevisionRef
    status: RuleStatus

    def __post_init__(self) -> None:
        """Require a source and pinned check scope."""
        if type(self.case) is not ConveyorCase or type(self.status) is not RuleStatus:
            raise TypeError("Expected a conveyor case and rule status")
        _project(self.case.ref.project_id, self.subject, self.transfer, self.stage, self.source)


@dataclass(frozen=True, slots=True)
class ConveyorScreen:
    """Report scoped availability and each required specialist result."""

    transfer: ConveyorTransfer
    activation: TransferActivation
    case: ConveyorCase
    checks: tuple[tuple[RevisionRef, MechanicalCheck | None], ...]

    @property
    def status(self) -> RuleStatus:
        """Preserve known failures and require complete passing evidence."""
        statuses = (
            self.activation.status,
            *(check.status if check is not None else RuleStatus.UNVERIFIED for _, check in self.checks),
        )
        if RuleStatus.FAIL in statuses:
            return RuleStatus.FAIL
        return RuleStatus.PASS if all(status is RuleStatus.PASS for status in statuses) else RuleStatus.UNVERIFIED


def screen_transfer(
    project: ProjectSnapshot,
    transfer: ConveyorTransfer,
    activation: TransferActivation,
    case: ConveyorCase,
    evidence: tuple[MechanicalCheck, ...],
) -> ConveyorScreen:
    """Check directed terminal geometry, stage activation and operating evidence.

    Each declared flight covers a complete canonical alignment. Terminal
    approaches point into their own flight and are independent of physical
    transfer height difference. The three required specialist results bind
    to the exact transfer, its stage and the requested operating case.
    """
    _project(project.project_id, transfer.ref, activation.stage, case.ref)
    if activation.transfer != transfer.ref:
        raise ValueError("Stage activation refers to a different transfer")
    for terminal, ingress in ((transfer.ingress, True), (transfer.egress, False)):
        query = terminal.query
        domain, frame = project.resolve(query.location)
        upper = (terminal.traversal is Traversal.FORWARD) == ingress
        expected = (domain.length_m, Approach.FROM_LOWER_S) if upper else (0, Approach.FROM_HIGHER_S)
        if (query.location.s_m, query.approach) != expected or query.vertical_datum != frame.vertical_datum:
            raise ValueError("Terminal does not match its directed flight endpoint and datum")
    if type(evidence) is not tuple or any(type(row) is not MechanicalCheck for row in evidence):
        raise TypeError("Expected an immutable mechanical evidence inventory")
    subjects = transfer.ingress.flight, transfer.ref, transfer.egress.flight
    applicable: dict[RevisionRef, MechanicalCheck] = {}
    for row in evidence:
        if (row.transfer, row.stage, row.case) == (transfer.ref, activation.stage, case):
            if row.subject not in subjects or row.subject in applicable:
                raise ValueError("Foreign subject or duplicate mechanical evidence for the requested scope")
            applicable[row.subject] = row
    return ConveyorScreen(transfer, activation, case, tuple((subject, applicable.get(subject)) for subject in subjects))
