"""Discover daylight topology on explicitly supported affine terrain spans."""

from dataclasses import dataclass
from enum import StrEnum, auto
from fractions import Fraction
from itertools import pairwise

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.events import WitnessScope
from alignment_checker.formation import ComponentOperator, Side


@dataclass(frozen=True, slots=True)
class DaylightKnot:
    """Signed terrain-minus-design heights at a fixed outwards offset.

    Offset and endpoint heights use metres. The heights are the inward
    limits of an affine longitudinal function at this transverse knot.
    """

    offset_m: float
    start_height_m: float
    end_height_m: float

    def __post_init__(self) -> None:
        """Require finite ordinates and a nonnegative outwards distance."""
        offset = finite_number(self.offset_m, "outwards offset")
        if offset < 0:
            raise ValueError("Daylight knot offset must be nonnegative")
        object.__setattr__(self, "offset_m", offset)
        object.__setattr__(self, "start_height_m", finite_number(self.start_height_m, "start height"))
        object.__setattr__(self, "end_height_m", finite_number(self.end_height_m, "end height"))


@dataclass(frozen=True, slots=True)
class DaylightSide:
    """Fixed side treatment and affine supports for one witness.

    Within a covered run, adjacent knots bound a transversely linear
    signed-height panel over the whole station span. Keep every terrain
    kink and every covered design breakpoint. Separate runs declare gaps.
    The offset is outwards on both sides, measured from the centreline.
    """

    side: Side
    treatment: RevisionRef
    runs: tuple[tuple[DaylightKnot, ...], ...]

    def __post_init__(self) -> None:
        """Require ordered covered runs separated by strictly positive gaps."""
        if type(self.side) is not Side or type(self.treatment) is not RevisionRef:
            raise TypeError("Expected a side and a treatment revision")
        if type(self.runs) is not tuple or any(
            type(run) is not tuple or len(run) < 2 or any(type(knot) is not DaylightKnot for knot in run)
            for run in self.runs
        ):
            raise ValueError("Each covered run requires at least two immutable knots")
        offsets = tuple(knot.offset_m for run in self.runs for knot in run)
        if any(a >= b for a, b in pairwise(offsets)):
            raise ValueError("Daylight knots and runs must have strictly increasing offsets")


@dataclass(frozen=True, slots=True)
class DaylightWitness:
    """Revisioned evidence of fixed-offset, affine panels on a canonical span."""

    ref: RevisionRef
    scope: WitnessScope
    start_m: float
    end_m: float
    sides: tuple[DaylightSide, ...]

    def __post_init__(self) -> None:
        """Require a positive span and compatible declarations at the centreline."""
        if type(self.ref) is not RevisionRef or type(self.scope) is not WitnessScope:
            raise TypeError("Expected a witness revision and its resolved input scope")
        if type(self.sides) is not tuple or any(type(side) is not DaylightSide for side in self.sides):
            raise TypeError("Expected immutable side declarations")
        if len({side.side for side in self.sides}) != len(self.sides):
            raise ValueError("Daylight witness repeats a side")
        starts = (side.runs[0][0] for side in self.sides if side.runs)
        centreline_heights = {(knot.start_height_m, knot.end_height_m) for knot in starts if knot.offset_m == 0}
        if len(centreline_heights) > 1:
            raise ValueError("Daylight sides disagree on the centreline heights")
        start = finite_number(self.start_m, "witness start")
        end = finite_number(self.end_m, "witness end")
        if not 0 <= start < end:
            raise ValueError("Expected a positive canonical witness span")
        object.__setattr__(self, "start_m", start)
        object.__setattr__(self, "end_m", end)


class DaylightIssue(StrEnum):
    """Explain unavailable daylight or event handoff evidence."""

    MISSING_WITNESS = auto()
    TERRAIN_GAP = auto()
    NO_DAYLIGHT = auto()
    UNSUPPORTED_TREATMENT = auto()


@dataclass(frozen=True, slots=True)
class DaylightEvent:
    """A witness limit or an isolated zero at a transverse knot."""

    s_m: Fraction
    source: RevisionRef
    side: Side | None = None
    offset_m: float | None = None


@dataclass(frozen=True, slots=True)
class DaylightContact:
    """First authorised contact and the offset support that contains it.

    Equal bounds denote an exact knot contact. Distinct bounds enclose
    an interior crossing. Both offsets increase outwards in metres.
    """

    slot: str
    inner_m: float
    outer_m: float


@dataclass(frozen=True, slots=True)
class DaylightCell:
    """Daylight evidence on an open interval or a witness's inward limit.

    Equal start and end denote point evidence. At a shared witness seam
    each witness supplies its own limit. Missing longitudinal evidence
    leaves the associated seam or side unverified.
    """

    start_m: Fraction
    end_m: Fraction
    side: Side
    source: RevisionRef | None
    treatment: RevisionRef | None
    first: DaylightContact | None
    issue: DaylightIssue | None


@dataclass(frozen=True, slots=True)
class DaylightPartition:
    """Exact station partition and per-side evidence on the stated supports."""

    scope: WitnessScope
    exact_stations_m: tuple[Fraction, ...]
    events: tuple[DaylightEvent, ...]
    cells: tuple[DaylightCell, ...]

    @property
    def status(self) -> RuleStatus:
        """Report whether every required side cell and split is supported."""
        if self.unrepresentable_stations_m or any(cell.issue is not None for cell in self.cells):
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS

    @property
    def unrepresentable_stations_m(self) -> tuple[Fraction, ...]:
        """Return exact splits which would be rounded by a binary64 consumer."""
        return tuple(station for station in self.exact_stations_m if float(station) != station)

    @property
    def split_stations_m(self) -> tuple[float, ...]:
        """Return exact binary64 splits for the formation event declaration."""
        if self.unrepresentable_stations_m:
            raise ValueError("The daylight partition has an unrepresentable station")
        return tuple(map(float, self.exact_stations_m))


@dataclass(frozen=True, slots=True)
class _Panel:
    inner_m: float
    outer_m: float
    slot: str | None
    inner: DaylightKnot | None
    outer: DaylightKnot | None


def _panels(scope: WitnessScope, side: DaylightSide) -> tuple[_Panel, ...] | None:
    treatment = next((item for item in scope.model.treatments if item.ref == side.treatment), None)
    if treatment is None:
        raise ValueError("Daylight witness treatment conflicts with the resolved formation model")
    operators = {part.slot: part.component.operator for part in scope.model.template.components}
    if any(operators[leg.slot] is ComponentOperator.WALL for leg in treatment.legs):
        return None
    bounds = [0.0, treatment.width_m]
    slots = [None, *(leg.slot if leg.daylight else None for leg in treatment.legs)]
    for leg in treatment.legs:
        bounds.append(finite_number(bounds[-1] + leg.run_m, "design leg endpoint"))
    if any(a >= b for a, b in pairwise(bounds)):
        raise ValueError("Daylight treatment offsets collapse at the working precision")
    covered = {(a.offset_m, b.offset_m) for run in side.runs for a, b in pairwise(run)}
    knots = {knot.offset_m: knot for run in side.runs for knot in run}
    if any(offset > bounds[-1] for offset in knots):
        raise ValueError("Daylight knots must lie within the declared treatment search extent")
    offsets = sorted({*bounds, *knots})
    if not covered <= set(pairwise(offsets)):
        raise ValueError("Terrain supports must split at each covered treatment breakpoint")

    panels: list[_Panel] = []
    leg = 0
    for a, b in pairwise(offsets):
        if a == bounds[leg + 1]:
            leg += 1
        panels.append(_Panel(a, b, slots[leg], knots.get(a), knots.get(b) if (a, b) in covered else None))
    return tuple(panels)


def _signed_height(knot: DaylightKnot, fraction: Fraction) -> Fraction:
    start, end = Fraction(knot.start_height_m), Fraction(knot.end_height_m)
    return start + fraction * (end - start)


def _first_contact(
    panels: tuple[_Panel, ...], fraction: Fraction
) -> tuple[DaylightContact | None, DaylightIssue | None]:
    has_gap = any(panel.outer is None for panel in panels)
    issue = DaylightIssue.TERRAIN_GAP if has_gap else None
    for panel in panels:
        inner, outer, slot = panel.inner, panel.outer, panel.slot
        if inner is not None and slot is not None and _signed_height(inner, fraction) == 0:
            return DaylightContact(slot, panel.inner_m, panel.inner_m), issue
        if inner is None or outer is None:
            return None, DaylightIssue.TERRAIN_GAP
        if slot is not None:
            b = _signed_height(outer, fraction)
            if b == 0:
                return DaylightContact(slot, panel.outer_m, panel.outer_m), issue
            if _signed_height(inner, fraction) * b < 0:
                return DaylightContact(slot, panel.inner_m, panel.outer_m), issue
    return None, DaylightIssue.NO_DAYLIGHT


def _side_cells(
    scope: WitnessScope,
    witness: DaylightWitness,
    direction: Side,
    events: set[DaylightEvent],
) -> list[DaylightCell]:
    start, end = Fraction(witness.start_m), Fraction(witness.end_m)
    side = next((side for side in witness.sides if side.side is direction), None)
    if side is None:
        return [DaylightCell(start, end, direction, witness.ref, None, None, DaylightIssue.MISSING_WITNESS)]
    panels = _panels(scope, side)
    if panels is None:
        return [
            DaylightCell(start, end, direction, witness.ref, side.treatment, None, DaylightIssue.UNSUPPORTED_TREATMENT)
        ]
    splits = {start, end}
    for run in side.runs:
        for knot in run:
            a, b = Fraction(knot.start_height_m), Fraction(knot.end_height_m)
            if a != b:
                root = -a / (b - a)
                if 0 <= root <= 1:
                    station = start + (end - start) * root
                    splits.add(station)
                    events.add(DaylightEvent(station, witness.ref, direction, knot.offset_m))
    ordered = sorted(splits)
    cells: list[DaylightCell] = []
    for lo, hi in sorted([*((s, s) for s in ordered), *pairwise(ordered)]):
        first, issue = _first_contact(panels, ((lo + hi) / 2 - start) / (end - start))
        cells.append(DaylightCell(lo, hi, direction, witness.ref, side.treatment, first, issue))
    return cells


def discover_daylight_events(scope: WitnessScope, witnesses: tuple[DaylightWitness, ...]) -> DaylightPartition:
    """Discover exact candidate station breaks for the supplied side treatments.

    Parameters
    ----------
    scope
        Pinned geometry, section model, asset, terrain and zone catalogue.
    witnesses
        Ordered, nonoverlapping canonical spans of affirmative affine support.
        The source must establish the fixed treatment bindings and the stated
        interpolation across the entire span. Ordinary endpoint observations
        alone do not establish that support.

    Returns
    -------
    DaylightPartition
        Witness limits and exact zeros of the signed height tracks.
        Per-side evidence preserves the first authorised contact on open
        cells and at event stations. Inspect coverage and daylight issues
        before handing the split stations to formation event discovery.

    Raises
    ------
    ValueError
        Stale bindings, incompatible projects or malformed support coordinates.
    """
    if (
        type(scope) is not WitnessScope
        or type(witnesses) is not tuple
        or any(type(witness) is not DaylightWitness for witness in witnesses)
    ):
        raise TypeError("Expected a resolved scope and immutable daylight witnesses")
    domain = scope.geometry.plan.domain
    length = Fraction(domain.length_m)
    project = scope.geometry.project.ref.project_id
    if scope.asset not in scope.model.template.assets or any(
        type(ref) is not RevisionRef or ref.project_id != project
        for ref in (scope.model.template.ref, scope.terrain, scope.zone_catalogue)
    ):
        raise ValueError("Daylight inputs must use one project and a supported template asset")
    if len({witness.ref for witness in witnesses}) != len(witnesses):
        raise ValueError("Daylight witness revisions must be unique")
    events: set[DaylightEvent] = set()
    cells: list[DaylightCell] = []
    previous = Fraction(0)
    for witness in witnesses:
        if witness.scope != scope or witness.ref.project_id != project:
            raise ValueError("Daylight witness scope conflicts with the resolved formation inputs")
        start, end = Fraction(witness.start_m), Fraction(witness.end_m)
        if start < previous or end > length:
            raise ValueError("Witnesses must be ordered, nonoverlapping and inside the alignment domain")
        if start > previous:
            cells.extend(_missing_cells(previous, start))
        events.update(DaylightEvent(station, witness.ref) for station in (start, end))
        for direction in (Side.LEFT, Side.RIGHT):
            cells.extend(_side_cells(scope, witness, direction, events))
        previous = end
    if previous < length:
        cells.extend(_missing_cells(previous, length))
    ordered = tuple(
        sorted(
            events,
            key=lambda event: (
                event.s_m,
                event.source.entity_id,
                event.source.revision_id,
                event.side or "",
                -1 if event.offset_m is None else event.offset_m,
            ),
        )
    )
    return DaylightPartition(
        scope, tuple(sorted({Fraction(0), length, *(event.s_m for event in ordered)})), ordered, tuple(cells)
    )


def _missing_cells(start: Fraction, end: Fraction) -> tuple[DaylightCell, DaylightCell]:
    return (
        DaylightCell(start, end, Side.LEFT, None, None, None, DaylightIssue.MISSING_WITNESS),
        DaylightCell(start, end, Side.RIGHT, None, None, None, DaylightIssue.MISSING_WITNESS),
    )
