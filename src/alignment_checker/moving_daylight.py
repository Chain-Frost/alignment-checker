"""Discover first daylight on affirmative moving affine side supports."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.daylight import DaylightIssue
from alignment_checker.events import WitnessScope
from alignment_checker.formation import AssetKind, ComponentOperator, Side, TransitionKind
from alignment_checker.sections import SideTreatment

type _Ordinates = tuple[Fraction, Fraction]


def _affine(values: _Ordinates, t: Fraction) -> Fraction:
    return values[0] + t * (values[1] - values[0])


def _exact_pair(values: tuple[float | Fraction, float | Fraction], name: str) -> _Ordinates:
    if type(values) is not tuple or len(values) != 2:
        raise TypeError(f"{name} requires two ordinates in a tuple")
    a, b = values
    return (
        a if isinstance(a, Fraction) else Fraction(finite_number(a, name)),
        b if isinstance(b, Fraction) else Fraction(finite_number(b, name)),
    )


@dataclass(frozen=True, slots=True, init=False)
class MovingKnot:
    """Affine outward offsets and terrain-minus-design heights in metres.

    Each pair gives the inward limits at the witness's start and end.
    Adjacent knots in a covered run support transverse linear interpolation
    at each station in that witness.
    """

    offsets_m: _Ordinates
    signed_heights_m: _Ordinates

    def __init__(
        self,
        offsets_m: tuple[float | Fraction, float | Fraction],
        signed_heights_m: tuple[float | Fraction, float | Fraction],
    ) -> None:
        """Store exact ordinates and require nonnegative outward offsets."""
        offsets = _exact_pair(offsets_m, "outward offsets")
        if min(offsets) < 0:
            raise ValueError("Moving knot offsets must be nonnegative")
        object.__setattr__(self, "offsets_m", offsets)
        object.__setattr__(self, "signed_heights_m", _exact_pair(signed_heights_m, "signed heights"))


@dataclass(frozen=True, slots=True)
class MovingSide:
    """Affirmative per-side supports for a treatment or transition source.

    Supply knots in outward order. Each run covers every panel between its
    knots. Distinct runs leave a gap.
    """

    side: Side
    treatment: RevisionRef
    runs: tuple[tuple[MovingKnot, ...], ...]

    def __post_init__(self) -> None:
        """Validate immutable run structure and order at both inward limits."""
        if type(self.side) is not Side or type(self.treatment) is not RevisionRef:
            raise TypeError("Expected a side and treatment revision")
        if type(self.runs) is not tuple or any(
            type(run) is not tuple or len(run) < 2 or any(type(knot) is not MovingKnot for knot in run)
            for run in self.runs
        ):
            raise ValueError("Each covered run requires at least two immutable knots")
        knots = tuple(knot for run in self.runs for knot in run)
        for a, b in pairwise(knots):
            x, y = a.offsets_m, b.offsets_m
            if x == y or any(inner > outer for inner, outer in zip(x, y, strict=True)):
                raise ValueError("Moving knots must be strictly ordered throughout the open span")
            if any(x[i] == y[i] and a.signed_heights_m[i] != b.signed_heights_m[i] for i in (0, 1)):
                raise ValueError("Coincident inward knots must have equal signed heights")


@dataclass(frozen=True, slots=True)
class MovingDaylightWitness:
    """A revisioned assertion of affine moving support over canonical metres."""

    ref: RevisionRef
    scope: WitnessScope
    start_m: float | Fraction
    end_m: float | Fraction
    sides: tuple[MovingSide, ...]

    def __post_init__(self) -> None:
        """Validate the witness domain and compatible centreline limits."""
        if type(self.ref) is not RevisionRef or type(self.scope) is not WitnessScope:
            raise TypeError("Expected a witness revision and resolved inputs")
        if type(self.sides) is not tuple or any(type(side) is not MovingSide for side in self.sides):
            raise TypeError("Expected immutable side declarations")
        if len({side.side for side in self.sides}) != len(self.sides):
            raise ValueError("Moving daylight witness repeats a side")
        start = self.start_m if isinstance(self.start_m, Fraction) else finite_number(self.start_m, "witness start")
        end = self.end_m if isinstance(self.end_m, Fraction) else finite_number(self.end_m, "witness end")
        if not 0 <= start < end:
            raise ValueError("Expected a positive canonical witness span")
        object.__setattr__(self, "start_m", start)
        object.__setattr__(self, "end_m", end)
        first = tuple(side.runs[0][0] for side in self.sides if side.runs)
        for i in (0, 1):
            if len({knot.signed_heights_m[i] for knot in first if knot.offsets_m[i] == 0}) > 1:
                raise ValueError("Moving sides disagree on inward centreline heights")


@dataclass(frozen=True, slots=True)
class MovingDaylightEvent:
    """A witness limit or a zero on a moving knot at its evaluated offset."""

    s_m: Fraction
    source: RevisionRef
    side: Side | None = None
    offset_m: Fraction | None = None


@dataclass(frozen=True, slots=True)
class MovingDaylightContact:
    """Owning leg and support for the first contact on one cell."""

    slot: str
    inner: MovingKnot
    outer: MovingKnot


@dataclass(frozen=True, slots=True)
class MovingDaylightCell:
    """A side's first contact on an open interval or a single inward limit."""

    start_m: Fraction
    end_m: Fraction
    side: Side
    witness: MovingDaylightWitness | None
    treatment: RevisionRef | None
    first: MovingDaylightContact | None
    issue: DaylightIssue | None

    def offset_at(self, station_m: float | Fraction) -> Fraction | None:
        """Locate first contact at a station in this cell in exact outward metres.

        Select the corresponding point cell for a boundary station. Select an
        inward witness explicitly where two witnesses meet.
        """
        station = station_m if isinstance(station_m, Fraction) else Fraction(finite_number(station_m, "station"))
        if not (self.start_m == self.end_m == station or self.start_m < station < self.end_m):
            raise ValueError("Station is outside this daylight cell")
        if self.witness is None or self.first is None:
            return None
        t = (station - Fraction(self.witness.start_m)) / (Fraction(self.witness.end_m) - Fraction(self.witness.start_m))
        inner, outer = self.first.inner, self.first.outer
        x = _affine(inner.offsets_m, t)
        if inner is outer:
            return x
        y = _affine(outer.offsets_m, t)
        a = _affine(inner.signed_heights_m, t)
        b = _affine(outer.signed_heights_m, t)
        return x + (y - x) * a / (a - b)


@dataclass(frozen=True, slots=True)
class MovingDaylightPartition:
    """Revision-bound moving daylight events and side-specific evidence."""

    scope: WitnessScope
    exact_stations_m: tuple[Fraction, ...]
    events: tuple[MovingDaylightEvent, ...]
    cells: tuple[MovingDaylightCell, ...]

    @property
    def status(self) -> RuleStatus:
        """Require complete evidence and exact binary64 station handoff."""
        if self.unrepresentable_stations_m or any(cell.issue is not None for cell in self.cells):
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS

    @property
    def unrepresentable_stations_m(self) -> tuple[Fraction, ...]:
        """Return exact splits that a binary64 station would change."""
        return tuple(station for station in self.exact_stations_m if float(station) != station)

    @property
    def split_stations_m(self) -> tuple[float, ...]:
        """Return exactly representable splits for formation event discovery."""
        if self.unrepresentable_stations_m:
            raise ValueError("The moving daylight partition has an unrepresentable station")
        return tuple(map(float, self.exact_stations_m))


def _bounds(treatment: SideTreatment) -> tuple[Fraction, ...]:
    offsets = [Fraction(0), Fraction(treatment.width_m)]
    for leg in treatment.legs:
        offsets.append(offsets[-1] + Fraction(leg.run_m))
    return tuple(offsets)


def _design(
    witness: MovingDaylightWitness, side: MovingSide
) -> tuple[tuple[_Ordinates, ...], tuple[str | None, ...]] | None:
    model = witness.scope.model
    treatments = {treatment.ref: treatment for treatment in model.treatments}
    if side.treatment not in treatments:
        raise ValueError("Moving daylight treatment conflicts with the resolved formation model")
    source = treatments[side.treatment]
    bounds = _bounds(source)
    tracks = tuple((offset, offset) for offset in bounds)
    operators = {part.slot: part.component.operator for part in model.template.components}
    if any(operators[leg.slot] is ComponentOperator.WALL for leg in source.legs):
        return None
    start, end = witness.start_m, witness.end_m
    for binding in model.transitions:
        if binding.side is not side.side:
            continue
        transition = binding.transition
        lo, hi = transition.start_m, transition.end_m
        if lo == hi:
            if start < lo < end:
                return None
            if start == lo or end == lo:
                expected = transition.target if start == lo else transition.source
                if side.treatment != expected or transition.endpoint_policy != model.endpoint_policy:
                    return None
            continue
        if start >= hi or end <= lo:
            continue
        target = treatments[transition.target]
        if (
            transition.kind is not TransitionKind.CONTINUOUS
            or not lo <= start < end <= hi
            or side.treatment != transition.source
            or transition.method != model.linear_method
            or transition.endpoint_policy != model.endpoint_policy
            or source.platform_slot != target.platform_slot
            or tuple((leg.slot, leg.daylight) for leg in source.legs)
            != tuple((leg.slot, leg.daylight) for leg in target.legs)
        ):
            return None
        duration = Fraction(hi) - Fraction(lo)
        t0, t1 = (Fraction(start) - Fraction(lo)) / duration, (Fraction(end) - Fraction(lo)) / duration
        tracks = tuple((_affine((a, b), t0), _affine((a, b), t1)) for a, b in zip(bounds, _bounds(target), strict=True))
    return tracks, (None, *(leg.slot if leg.daylight else None for leg in source.legs))


@dataclass(frozen=True, slots=True)
class _Panel:
    offsets: tuple[_Ordinates, _Ordinates]
    slot: str | None
    inner: MovingKnot | None
    outer: MovingKnot | None


def _panels(side: MovingSide, bounds: tuple[_Ordinates, ...], slots: tuple[str | None, ...]) -> tuple[_Panel, ...]:
    knots = {knot.offsets_m: knot for run in side.runs for knot in run}
    offsets = sorted({*knots, *bounds})
    if offsets[-1] != bounds[-1]:
        raise ValueError("Moving knots must stay inside the treatment search extent")
    if any(a[1] > b[1] for a, b in pairwise(offsets)):
        raise ValueError("Moving knot and design tracks cross within the open witness span")
    covered = {(a.offsets_m, b.offsets_m) for run in side.runs for a, b in pairwise(run)}
    if not covered <= set(pairwise(offsets)):
        raise ValueError("Moving terrain supports must split at covered treatment breakpoints")
    index = 0
    panels: list[_Panel] = []
    for a, b in pairwise(offsets):
        if a == bounds[index + 1]:
            index += 1
        panels.append(_Panel((a, b), slots[index], knots.get(a), knots.get(b) if (a, b) in covered else None))
    return tuple(panels)


def _first_contact(
    panels: tuple[_Panel, ...], t: Fraction
) -> tuple[MovingDaylightContact | None, DaylightIssue | None]:
    if t in (0, 1):
        # A terrain gap can close at an inward limit. Equal knot offsets
        # there imply equal signed heights by the witness validation.
        i = int(t)
        panels = tuple(panel for panel in panels if panel.offsets[0][i] < panel.offsets[1][i])
    tail = DaylightIssue.TERRAIN_GAP if any(panel.outer is None for panel in panels) else None
    for panel in panels:
        inner, outer, slot = panel.inner, panel.outer, panel.slot
        if inner is not None and slot is not None:
            a = _affine(inner.signed_heights_m, t)
            if a == 0:
                return MovingDaylightContact(slot, inner, inner), tail
            if outer is not None:
                b = _affine(outer.signed_heights_m, t)
                if b == 0:
                    return MovingDaylightContact(slot, outer, outer), tail
                if a * b < 0:
                    return MovingDaylightContact(slot, inner, outer), tail
        if inner is None or outer is None:
            return None, DaylightIssue.TERRAIN_GAP
    return None, DaylightIssue.NO_DAYLIGHT


def _cells(
    witness: MovingDaylightWitness, direction: Side, events: set[MovingDaylightEvent]
) -> list[MovingDaylightCell]:
    start, end = Fraction(witness.start_m), Fraction(witness.end_m)
    side = next((side for side in witness.sides if side.side is direction), None)
    if side is None:
        return [MovingDaylightCell(start, end, direction, witness, None, None, DaylightIssue.MISSING_WITNESS)]
    design = _design(witness, side)
    if design is None:
        return [
            MovingDaylightCell(
                start, end, direction, witness, side.treatment, None, DaylightIssue.UNSUPPORTED_TREATMENT
            )
        ]
    panels = _panels(side, *design)
    splits = {start, end}
    for run in side.runs:
        for knot in run:
            a, b = knot.signed_heights_m
            if a != b:
                t = -a / (b - a)
                if 0 <= t <= 1:
                    station = start + (end - start) * t
                    splits.add(station)
                    offset = _affine(knot.offsets_m, t)
                    events.add(MovingDaylightEvent(station, witness.ref, direction, offset))
    ordered = sorted(splits)
    cells: list[MovingDaylightCell] = []
    for lo, hi in sorted([*((s, s) for s in ordered), *pairwise(ordered)]):
        first, issue = _first_contact(panels, ((lo + hi) / 2 - start) / (end - start))
        cells.append(MovingDaylightCell(lo, hi, direction, witness, side.treatment, first, issue))
    return cells


def _missing(start: Fraction, end: Fraction) -> tuple[MovingDaylightCell, ...]:
    return tuple(MovingDaylightCell(start, end, side, None, None, None, DaylightIssue.MISSING_WITNESS) for side in Side)


def discover_moving_daylight(
    scope: WitnessScope, witnesses: tuple[MovingDaylightWitness, ...]
) -> MovingDaylightPartition:
    """Locate first daylight continuously within supported affine witness spans.

    Parameters
    ----------
    scope
        Pinned section geometry, model, asset, terrain and zone catalogue.
    witnesses
        Ordered, nonoverlapping spans affirming coverage, continued treatment
        applicability, and transversely linear signed heights at every station.

    Returns
    -------
    MovingDaylightPartition
        Exact witness limits and knot roots with per-side contact evidence.
        First offsets inside open intervals follow the two contact tracks.
        Unsupported treatments and missing evidence leave affected cells
        unverified.

    Raises
    ------
    ValueError
        Stale bindings or malformed support, including crossing tracks.
    """
    if (
        type(scope) is not WitnessScope
        or type(witnesses) is not tuple
        or any(type(witness) is not MovingDaylightWitness for witness in witnesses)
    ):
        raise TypeError("Expected a resolved scope and immutable moving daylight witnesses")
    length = Fraction(scope.geometry.plan.domain.length_m)
    project = scope.geometry.project.ref.project_id
    if (
        type(scope.asset) is not AssetKind
        or scope.asset not in scope.model.template.assets
        or any(
            type(ref) is not RevisionRef or ref.project_id != project
            for ref in (scope.model.template.ref, scope.terrain, scope.zone_catalogue)
        )
    ):
        raise ValueError("Moving daylight inputs must use one project and a supported template asset")
    if len({witness.ref for witness in witnesses}) != len(witnesses):
        raise ValueError("Moving daylight witness revisions must be unique")
    events: set[MovingDaylightEvent] = set()
    cells: list[MovingDaylightCell] = []
    previous = Fraction(0)
    for witness in witnesses:
        if witness.scope != scope or witness.ref.project_id != project:
            raise ValueError("Moving daylight witness scope conflicts with the resolved formation inputs")
        start, end = Fraction(witness.start_m), Fraction(witness.end_m)
        if start < previous or end > length:
            raise ValueError("Witnesses must be ordered, nonoverlapping and inside the alignment domain")
        if start > previous:
            cells.extend(_missing(previous, start))
        events.update(MovingDaylightEvent(station, witness.ref) for station in (start, end))
        for direction in (Side.LEFT, Side.RIGHT):
            cells.extend(_cells(witness, direction, events))
        previous = end
    if previous < length:
        cells.extend(_missing(previous, length))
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
    return MovingDaylightPartition(
        scope, tuple(sorted({Fraction(0), length, *(event.s_m for event in ordered)})), ordered, tuple(cells)
    )
