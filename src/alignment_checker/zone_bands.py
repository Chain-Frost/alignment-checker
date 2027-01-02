"""Resolve centreline zone predicates separately on points and open station bands."""

from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import pairwise
from math import cos, sin

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.events import PointTrack, PolygonTrack
from alignment_checker.formation import StationSpan, ZonePredicate, ZoneScope
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import SectionModel, ZoneBinding


@dataclass(frozen=True, slots=True)
class ZoneCell:
    """One exact station point or open interval with its spatially eligible rules."""

    start_m: Fraction
    end_m: Fraction
    active: tuple[RevisionRef, ...]
    unknown: tuple[RevisionRef, ...]


@dataclass(frozen=True, slots=True)
class ZonePartition:
    """Pinned centreline predicates. Height and treatment precedence remain independent."""

    geometry: AlignmentGeometry
    source: SectionModel
    catalogue: RevisionRef
    zones: tuple[ZoneBinding, ...]
    cells: tuple[ZoneCell, ...]

    @property
    def status(self) -> RuleStatus:
        """Indicate complete spatial evidence and representable break stations."""
        return (
            RuleStatus.UNVERIFIED
            if any(c.unknown or float(c.start_m) != c.start_m for c in self.cells)
            else RuleStatus.PASS
        )

    def limits(self) -> tuple[tuple[float, float], ...]:
        """Return exact work bands only for a complete spatial partition."""
        if self.status is not RuleStatus.PASS:
            raise ValueError("Unresolved zone partition")
        return tuple((float(c.start_m), float(c.end_m)) for c in self.cells if c.start_m < c.end_m)

    def band_model(self, index: int, *, rule_set: RevisionRef, policy: RevisionRef) -> SectionModel:
        """Resolve a band under an explicit inward-limit policy and fresh rule set.

        Keep the source and point cells for separate boundary assessment.
        The returned model is restricted to this band. Bind new section
        requests to these revisions before evaluation.
        """
        if type(index) is not int or index < 0:
            raise ValueError("Invalid work band index")
        start, end = self.limits()[index]
        cell = next(c for c in self.cells if c.start_m == start and c.end_m == end)
        if rule_set == self.source.rule_set or policy == self.source.assessment_policy:
            raise ValueError("Require distinct derived rule set and inward assessment policy")
        rules = tuple(
            replace(r, zone=None, stations=StationSpan(start, end, True))
            for r in self.source.rules
            if r.ref in cell.active
        )
        return replace(self.source, rule_set=rule_set, assessment_policy=policy, rules=rules)


def partition_zones(
    geometry: AlignmentGeometry, model: SectionModel, *, catalogue: RevisionRef, zones: tuple[ZoneBinding, ...]
) -> ZonePartition:
    """Split a tangent at every zone, survey, authored and profile boundary.

    Parameters
    ----------
    geometry, model
        A single exactly represented tangent and resolved centreline rules.
    catalogue, zones
        Pinned polygon inventory and affirmative survey coverage.

    Returns
    -------
    ZonePartition
        Distinct open spans and exact closed points. Unknown coverage blocks
        issuance of inward limits. Supply other terrain and daylight events
        separately before integrating quantities.
    """
    domain = geometry.plan.domain
    length = Fraction(domain.length_m)
    frame = geometry.project.resolve(EngineeringLocation(domain.ref, domain.spatial_context, 0))[1]
    if len(geometry.plan.elements) != 1 or geometry.plan.elements[0].kind is not HorizontalKind.TANGENT:
        raise ValueError("Expected a single tangent")
    if catalogue.project_id != domain.ref.project_id or model.template.ref.project_id != catalogue.project_id:
        raise ValueError("Wrong zone project")
    if (
        type(zones) is not tuple
        or any(type(z) is not ZoneBinding or z.zone.frame != frame or z.catalogue != catalogue for z in zones)
        or len({z.zone.ref for z in zones}) != len(zones)
    ):
        raise ValueError("Invalid spatial catalogue")
    arc = geometry.plan.elements[0]
    end = geometry.plan.evaluate(EngineeringLocation(domain.ref, frame.ref, domain.length_m))
    track = PointTrack((arc.east_m, arc.north_m), (end.east_m, end.north_m))
    if any(
        Fraction(b) - Fraction(a) != length * Fraction(d)
        for a, b, d in zip(track.start_xy_m, track.end_xy_m, (cos(arc.heading_rad), sin(arc.heading_rad)), strict=True)
    ):
        raise ValueError("Rounded tangent displacement")
    cuts = {
        Fraction(0),
        length,
        *(Fraction(x) for x in model.station_boundaries()),
        *(Fraction(p.s_start_m) for p in geometry.profile.elements),
    }
    if min(cuts) < 0 or max(cuts) > length:
        raise ValueError("Rule outside plan")
    by_ref = {
        z.zone.ref: (PolygonTrack.bind(track, z.zone.geometry), PolygonTrack.bind(track, z.coverage.geometry))
        for z in zones
    }
    for pair in by_ref.values():
        for polygon in pair:
            cuts.update(t * length for t in polygon.parameters())
    ordered = sorted(cuts)
    cells: list[ZoneCell] = []
    for a, b in sorted([*((s, s) for s in ordered), *pairwise(ordered)]):
        station = (a + b) / 2
        parameter = station / length
        active: list[RevisionRef] = []
        unknown: list[RevisionRef] = []
        for rule in model.rules:
            bounds = rule.stations
            if not (bounds.start_m <= station < bounds.end_m or (station == bounds.end_m and bounds.includes_end)):
                continue
            condition = rule.zone
            if condition is None:
                active.append(rule.ref)
                continue
            if (
                condition.scope is not ZoneScope.CENTRELINE
                or condition.spatial_context != frame.ref
                or condition.zone not in by_ref
            ):
                unknown.append(rule.ref)
                continue
            area, coverage = by_ref[condition.zone]
            include = condition.predicate in (ZonePredicate.COVERED_BY, ZonePredicate.INTERSECTS_INCLUDING_BOUNDARY)
            if not coverage.contains(parameter, boundary=True):
                unknown.append(rule.ref)
            elif area.contains(parameter, boundary=include):
                active.append(rule.ref)
        cells.append(ZoneCell(a, b, tuple(active), tuple(unknown)))
    return ZonePartition(geometry, model, catalogue, zones, tuple(cells))
