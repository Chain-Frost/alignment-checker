"""Discover candidate formation events from independently established affine supports."""

from dataclasses import dataclass
from enum import StrEnum, auto
from fractions import Fraction
from itertools import pairwise

from shapely import MultiPolygon, Polygon

from alignment_checker._validation import finite_number
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.formation import AssetKind, HeightCondition, TreatmentRule, ZoneScope
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import SectionModel, ZoneBinding
from alignment_checker.spatial import AreaGeometry

type _Point = tuple[Fraction, Fraction]
type _Ring = tuple[_Point, ...]


def _ordinates(values: tuple[float, float], name: str) -> tuple[float, float]:
    if type(values) is not tuple or len(values) != 2:
        raise TypeError(f"{name} requires two ordinates in a tuple")
    return finite_number(values[0], name), finite_number(values[1], name)


@dataclass(frozen=True, slots=True)
class PointTrack:
    """Affine east/north coordinates in metres at a witness's two limits."""

    start_xy_m: tuple[float, float]
    end_xy_m: tuple[float, float]

    def __post_init__(self) -> None:
        """Validate finite metre coordinates."""
        object.__setattr__(self, "start_xy_m", _ordinates(self.start_xy_m, "track start"))
        object.__setattr__(self, "end_xy_m", _ordinates(self.end_xy_m, "track end"))


@dataclass(frozen=True, slots=True)
class ProbeTrack:
    """Independently supported slope and coverage at one model height probe.

    If supplied, signed heights are terrain minus the declared design plane
    in metres at the panel's inward limits. Point support, if supplied, is
    the projected location of the same probe.
    """

    probe: RevisionRef
    signed_heights_m: tuple[float, float] | None
    point: PointTrack | None = None

    def __post_init__(self) -> None:
        """Validate the support shape and finite signed heights."""
        if type(self.probe) is not RevisionRef or (self.point is not None and type(self.point) is not PointTrack):
            raise TypeError("Expected a probe revision and optional point track")
        if self.signed_heights_m is not None:
            object.__setattr__(self, "signed_heights_m", _ordinates(self.signed_heights_m, "signed heights"))


@dataclass(frozen=True, slots=True)
class WitnessScope:
    """Resolved inputs from which the supplier established affine witnesses.

    Keep the original geometry and model bindings as well as terrain and zone
    revisions. Candidate bindings can differ even inside the same project
    snapshot and reference level model.
    """

    geometry: AlignmentGeometry
    model: SectionModel
    asset: AssetKind
    terrain: RevisionRef
    zone_catalogue: RevisionRef


@dataclass(frozen=True, slots=True)
class AffineWitness:
    """Approved affine supports and coverage throughout one open canonical span.

    The endpoints supply inward limits in canonical ground metres and the
    frame/datum of the event discovery request. Adjacent witnesses may
    have discontinuous limits. The revision identifies the evidence for
    the entire span, including the basis for its affine assumptions.
    """

    ref: RevisionRef
    scope: WitnessScope
    start_m: float
    end_m: float
    probes: tuple[ProbeTrack, ...]
    centreline: PointTrack | None = None

    def __post_init__(self) -> None:
        """Require positive span, finite station and unique probe support."""
        if type(self.ref) is not RevisionRef or (
            self.centreline is not None and type(self.centreline) is not PointTrack
        ):
            raise TypeError("Expected a witness revision and optional centreline track")
        if type(self.probes) is not tuple or any(type(probe) is not ProbeTrack for probe in self.probes):
            raise TypeError("Expected an immutable probe track inventory")
        refs = {track.probe for track in self.probes}
        if len(refs) != len(self.probes) or any(ref.project_id != self.ref.project_id for ref in refs):
            raise ValueError("Witness probes must be unique and belong to the same project")
        start = finite_number(self.start_m, "witness start")
        end = finite_number(self.end_m, "witness end")
        if not 0 <= start < end:
            raise ValueError("Expected a positive canonical witness span")
        object.__setattr__(self, "start_m", start)
        object.__setattr__(self, "end_m", end)


class EventKind(StrEnum):
    """Provenance for a canonical split station."""

    GEOMETRY = auto()
    DECLARED = auto()
    RULE_STATION = auto()
    TRANSITION = auto()
    WITNESS_LIMIT = auto()
    HEIGHT_THRESHOLD = auto()
    ZONE_BOUNDARY = auto()
    SURVEY_BOUNDARY = auto()


@dataclass(frozen=True, slots=True)
class FormationEvent:
    """Exact canonical station and optional revision of the boundary source."""

    s_m: Fraction
    kind: EventKind
    source: RevisionRef | None = None


class EventIssue(StrEnum):
    """Explain limits on formation event discovery or on binary64 handoff."""

    MISSING_HEIGHT = auto()
    UNSUPPORTED_ZONE_SCOPE = auto()
    MISSING_POINT_TRACK = auto()
    MISSING_ZONE = auto()
    INCOMPLETE_ZONE_COVERAGE = auto()
    UNREPRESENTABLE_STATION = auto()


@dataclass(frozen=True, slots=True)
class UnresolvedEvents:
    """Affected exact span, possibly zero-length, and related rule revision."""

    start_m: Fraction
    end_m: Fraction
    issue: EventIssue
    rule: RevisionRef | None = None


@dataclass(frozen=True, slots=True)
class FormationPartition:
    """Candidate boundaries and gaps in the stated event detection evidence."""

    asset: AssetKind
    events: tuple[FormationEvent, ...]
    unresolved: tuple[UnresolvedEvents, ...]
    sources: tuple[RevisionRef, ...]

    @property
    def status(self) -> RuleStatus:
        """Report discovery coverage for the declared predicates."""
        return RuleStatus.UNVERIFIED if self.unresolved else RuleStatus.PASS

    @property
    def exact_stations_m(self) -> tuple[Fraction, ...]:
        """Return distinct exact endpoints and split stations in canonical order."""
        return tuple(dict.fromkeys(event.s_m for event in self.events))

    @property
    def split_stations_m(self) -> tuple[float, ...]:
        """Return exact binary64 splits or raise if any station would be rounded."""
        stations = self.exact_stations_m
        values = tuple(float(station) for station in stations)
        if any(value != station for value, station in zip(values, stations, strict=True)):
            raise ValueError("The formation partition has an unrepresentable station")
        return values


def _thresholds(rule: TreatmentRule) -> set[Fraction]:
    thresholds = {Fraction(0)}
    band = rule.height_band
    if band is not None:
        sign = -1 if rule.condition is HeightCondition.FILL else 1
        thresholds.add(sign * Fraction(band.lower_m))
        if band.upper_m is not None:
            thresholds.add(sign * Fraction(band.upper_m))
    return thresholds


def _subtract(a: _Point, b: _Point) -> _Point:
    return a[0] - b[0], a[1] - b[1]


def _cross(a: _Point, b: _Point) -> Fraction:
    return a[0] * b[1] - a[1] * b[0]


def _boundary_parameters(origin: _Point, delta: _Point, rings: tuple[_Ring, ...]) -> set[Fraction]:
    if delta == (0, 0):
        return set()
    axis = 0 if delta[0] else 1
    hits: set[Fraction] = set()
    for ring in rings:
        for a, b in pairwise(ring):
            edge, shift = _subtract(b, a), _subtract(a, origin)
            denominator = _cross(delta, edge)
            if denominator:
                along = _cross(shift, edge) / denominator
                across = _cross(shift, delta) / denominator
                if 0 <= along <= 1 and 0 <= across <= 1:
                    hits.add(along)
            elif _cross(shift, delta) == 0:
                lo, hi = sorted(((a[axis] - origin[axis]) / delta[axis], (b[axis] - origin[axis]) / delta[axis]))
                lo, hi = max(Fraction(0), lo), min(Fraction(1), hi)
                if lo <= hi:
                    hits.update((lo, hi))
    return hits


def _ring_location(point: _Point, ring: _Ring) -> int:
    """Return 0 outside, 1 inside or 2 on the boundary by exact ray crossing."""
    x, y = point
    inside = False
    for a, b in pairwise(ring):
        if (
            min(a[0], b[0]) <= x <= max(a[0], b[0])
            and min(a[1], b[1]) <= y <= max(a[1], b[1])
            and _cross(_subtract(point, a), _subtract(b, a)) == 0
        ):
            return 2
        if (a[1] > y) != (b[1] > y):
            crossing_x = a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1])
            if crossing_x > x:
                inside = not inside
    return int(inside)


def _covered(point: _Point, areas: tuple[tuple[_Ring, ...], ...]) -> bool:
    return any(
        _ring_location(point, outer) != 0 and all(_ring_location(point, hole) != 1 for hole in holes)
        for outer, *holes in areas
    )


def _exact_polygons(area: AreaGeometry) -> tuple[tuple[_Ring, ...], ...]:
    polygons: tuple[Polygon, ...] = tuple(area.geoms) if isinstance(area, MultiPolygon) else (area,)
    return tuple(
        tuple(tuple((Fraction(x), Fraction(y)) for x, y in ring.coords) for ring in (poly.exterior, *poly.interiors))
        for poly in polygons
    )


@dataclass(frozen=True, slots=True)
class _Zone:
    boundary: tuple[_Ring, ...]
    survey: tuple[tuple[_Ring, ...], ...]

    @classmethod
    def from_binding(cls, binding: ZoneBinding) -> _Zone:
        return cls(
            tuple(ring for polygon in _exact_polygons(binding.zone.geometry) for ring in polygon),
            _exact_polygons(binding.coverage.geometry),
        )


def _geographic_events(
    rule: TreatmentRule,
    track: PointTrack,
    zone: _Zone,
    start: Fraction,
    end: Fraction,
    lo: Fraction,
    hi: Fraction,
    events: set[FormationEvent],
    unresolved: set[UnresolvedEvents],
) -> None:
    origin = Fraction(track.start_xy_m[0]), Fraction(track.start_xy_m[1])
    target = Fraction(track.end_xy_m[0]), Fraction(track.end_xy_m[1])
    delta = _subtract(target, origin)
    length = end - start
    survey_boundary = tuple(ring for polygon in zone.survey for ring in polygon)
    coverage_splits = {(lo - start) / length, (hi - start) / length}
    for rings, kind in ((zone.boundary, EventKind.ZONE_BOUNDARY), (survey_boundary, EventKind.SURVEY_BOUNDARY)):
        for hit in _boundary_parameters(origin, delta, rings):
            station = start + hit * length
            if lo <= station <= hi:
                events.add(FormationEvent(station, kind, rule.ref))
                if kind is EventKind.SURVEY_BOUNDARY:
                    coverage_splits.add(hit)
    for left, right in pairwise(sorted(coverage_splits)):
        middle = (left + right) / 2
        point = origin[0] + middle * delta[0], origin[1] + middle * delta[1]
        if not _covered(point, zone.survey):
            unresolved.add(
                UnresolvedEvents(
                    start + left * length, start + right * length, EventIssue.INCOMPLETE_ZONE_COVERAGE, rule.ref
                )
            )


def _rule_events(
    rule: TreatmentRule,
    witness: AffineWitness | None,
    zone_index: dict[RevisionRef, _Zone],
    start: Fraction,
    end: Fraction,
    events: set[FormationEvent],
    unresolved: set[UnresolvedEvents],
) -> None:
    lo, hi = max(start, Fraction(rule.stations.start_m)), min(end, Fraction(rule.stations.end_m))
    if lo >= hi:
        return

    probe = next((p for p in witness.probes if p.probe == rule.height_probe), None) if witness is not None else None
    if probe is None or probe.signed_heights_m is None:
        unresolved.add(UnresolvedEvents(lo, hi, EventIssue.MISSING_HEIGHT, rule.ref))
    else:
        low, high = map(Fraction, probe.signed_heights_m)
        if low != high:
            for threshold in _thresholds(rule):
                station = start + (end - start) * (threshold - low) / (high - low)
                if lo <= station <= hi:
                    events.add(FormationEvent(station, EventKind.HEIGHT_THRESHOLD, rule.ref))

    condition = rule.zone
    if condition is None:
        return
    if condition.scope not in (ZoneScope.CENTRELINE, ZoneScope.SIDE_PROBE):
        unresolved.add(UnresolvedEvents(lo, hi, EventIssue.UNSUPPORTED_ZONE_SCOPE, rule.ref))
        return
    zone = zone_index.get(condition.zone)
    if zone is None:
        unresolved.add(UnresolvedEvents(lo, hi, EventIssue.MISSING_ZONE, rule.ref))
        return
    if condition.scope is ZoneScope.CENTRELINE:
        track = witness.centreline if witness is not None else None
    else:
        track = probe.point if probe is not None else None
    if track is None:
        unresolved.add(UnresolvedEvents(lo, hi, EventIssue.MISSING_POINT_TRACK, rule.ref))
        return
    _geographic_events(rule, track, zone, start, end, lo, hi, events, unresolved)


def _revision_key(ref: RevisionRef | None) -> tuple[str, str]:
    return (ref.entity_id, ref.revision_id) if ref is not None else ("", "")


def discover_formation_events(
    geometry: AlignmentGeometry,
    model: SectionModel,
    asset: AssetKind,
    *,
    terrain: RevisionRef,
    zone_catalogue: RevisionRef,
    witnesses: tuple[AffineWitness, ...],
    zones: tuple[ZoneBinding, ...] = (),
    declared_stations_m: tuple[float, ...] = (),
) -> FormationPartition:
    """Partition a formation alignment at supported candidate events.

    Parameters
    ----------
    geometry, model, asset
        Pinned ground-distance plan, profile, project snapshot and resolved
        stage/asset formation model.
    terrain, zone_catalogue
        Revisions underlying the accepted witnesses and supplied zones.
    witnesses
        Ordered, disjoint spans of independently established affine values
        covering each applicable probe or centreline track as needed.
        Each witness must retain the exact request scope used to derive it.
    zones
        Pinned point-predicate polygons and their affirmative survey areas.
    declared_stations_m
        Optional caller-known topology or ownership boundaries in ground metres.

    Returns
    -------
    FormationPartition
        Exact, ordered split stations and their causes, including coincident
        events. Missing or unsupported evidence leaves affected spans
        unverified. The partition is for individual candidate predicates.
        Evaluate treatment precedence, boundary semantics, transitions,
        quantities and footprint separately.

    Raises
    ------
    ValueError
        Inconsistent revisions, frame, model, station inventory or witness spans.
    """
    domain = geometry.plan.domain
    _, frame = geometry.project.resolve(EngineeringLocation(domain.ref, domain.spatial_context, 0))
    project = geometry.project.ref.project_id
    length = domain.length_m
    if type(asset) is not AssetKind or asset not in model.template.assets:
        raise ValueError("Asset must be supported by the formation template")
    if any(
        type(ref) is not RevisionRef or ref.project_id != project
        for ref in (terrain, zone_catalogue, model.template.ref)
    ):
        raise ValueError("Formation event evidence must use the same project")
    if type(zones) is not tuple or any(type(binding) is not ZoneBinding for binding in zones):
        raise TypeError("Expected an immutable zone binding inventory")
    if type(witnesses) is not tuple or any(type(witness) is not AffineWitness for witness in witnesses):
        raise TypeError("Expected an immutable affine witness inventory")
    if type(declared_stations_m) is not tuple:
        raise TypeError("Declared stations must be supplied as a tuple")
    bindings = {binding.zone.ref: binding for binding in zones}
    if len(bindings) != len(zones) or any(
        binding.catalogue != zone_catalogue or binding.zone.frame != frame for binding in zones
    ):
        raise ValueError("Zones must have unique revisions in the requested catalogue and spatial frame")
    rules = tuple(rule for rule in model.rules if rule.asset is asset)
    if any(
        rule.stations.end_m > length or (rule.zone is not None and rule.zone.spatial_context != frame.ref)
        for rule in rules
    ):
        raise ValueError("Rule station bounds and zone context must match the alignment domain")
    scope = WitnessScope(geometry, model, asset, terrain, zone_catalogue)
    if any(witness.scope != scope for witness in witnesses):
        raise ValueError("Affine witness scope conflicts with the resolved formation inputs")
    probes = {probe.ref for probe in model.probes}
    if len({witness.ref for witness in witnesses}) != len(witnesses) or any(
        witness.ref.project_id != project or not {track.probe for track in witness.probes} <= probes
        for witness in witnesses
    ):
        raise ValueError("Witnesses must use unique revisions in this project and known probes")

    events = {
        FormationEvent(Fraction(s), EventKind.GEOMETRY)
        for s in (
            0,
            length,
            *(part.start_s_m for part in geometry.plan.elements),
            *(part.s_start_m for part in geometry.profile.elements),
        )
    }
    for value in declared_stations_m:
        station = finite_number(value, "declared station")
        if not 0 <= station <= length:
            raise ValueError("Declared station lies outside the alignment domain")
        events.add(FormationEvent(Fraction(station), EventKind.DECLARED))
    for rule in rules:
        for station in (rule.stations.start_m, rule.stations.end_m):
            events.add(FormationEvent(Fraction(station), EventKind.RULE_STATION, rule.ref))
    for binding in model.transitions:
        transition = binding.transition
        if transition.end_m > length:
            raise ValueError("Transition lies outside the alignment domain")
        for station in (transition.start_m, transition.end_m):
            events.add(FormationEvent(Fraction(station), EventKind.TRANSITION, transition.ref))

    spans: list[tuple[Fraction, Fraction, AffineWitness | None]] = []
    previous = Fraction(0)
    for witness in witnesses:
        start, end = Fraction(witness.start_m), Fraction(witness.end_m)
        if start < previous or end > length:
            raise ValueError("Witnesses must be ordered, nonoverlapping and inside the alignment domain")
        if start > previous:
            spans.append((previous, start, None))
        spans.append((start, end, witness))
        previous = end
        events.update(FormationEvent(s, EventKind.WITNESS_LIMIT, witness.ref) for s in (start, end))
    if previous < length:
        spans.append((previous, Fraction(length), None))

    zone_index = {ref: _Zone.from_binding(binding) for ref, binding in bindings.items()}
    unresolved: set[UnresolvedEvents] = set()
    for start, end, witness in spans:
        for rule in rules:
            _rule_events(rule, witness, zone_index, start, end, events, unresolved)
    for event in events:
        if float(event.s_m) != event.s_m:
            unresolved.add(UnresolvedEvents(event.s_m, event.s_m, EventIssue.UNREPRESENTABLE_STATION, event.source))

    sources = {
        geometry.project.ref,
        domain.ref,
        frame.ref,
        geometry.profile.level_model,
        model.template.ref,
        model.rule_set,
        model.stage,
        model.operating_case,
        model.assessment_policy,
        terrain,
        zone_catalogue,
        *(witness.ref for witness in witnesses),
        *(binding.zone.ref for binding in zones),
        *(binding.coverage.ref for binding in zones),
    }
    return FormationPartition(
        asset,
        tuple(sorted(events, key=lambda item: (item.s_m, item.kind, _revision_key(item.source)))),
        tuple(sorted(unresolved, key=lambda item: (item.start_m, item.end_m, item.issue, _revision_key(item.rule)))),
        tuple(sorted(sources, key=_revision_key)),
    )


@dataclass(frozen=True, slots=True)
class PolygonTrack:
    """Exact boundary parameters and point predicates on an affine XY track."""

    origin: _Point
    delta: _Point
    areas: tuple[tuple[_Ring, ...], ...]

    @classmethod
    def bind(cls, track: PointTrack, area: AreaGeometry) -> PolygonTrack:
        """Bind the complete polygon, including holes, to the declared track."""
        origin = (Fraction(track.start_xy_m[0]), Fraction(track.start_xy_m[1]))
        end = (Fraction(track.end_xy_m[0]), Fraction(track.end_xy_m[1]))
        return cls(origin, _subtract(end, origin), _exact_polygons(area))

    def parameters(self) -> set[Fraction]:
        """Return rational segment fractions for crossings and collinear limits."""
        return set[Fraction]().union(*(_boundary_parameters(self.origin, self.delta, rings) for rings in self.areas))

    def contains(self, parameter: Fraction, *, boundary: bool) -> bool:
        """Test a point without rounding the parameter or its projected coordinates."""
        if not 0 <= parameter <= 1:
            raise ValueError("Outside the affine track")
        point = (self.origin[0] + parameter * self.delta[0], self.origin[1] + parameter * self.delta[1])
        if boundary:
            return _covered(point, self.areas)
        return any(
            _ring_location(point, outer) == 1 and all(_ring_location(point, hole) == 0 for hole in holes)
            for outer, *holes in self.areas
        )
