"""Screen reviewed peak clearance over bounded circular-arc stream contacts."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache
from itertools import pairwise
from math import inf, isfinite, nextafter

from shapely import Point, Polygon

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity
from alignment_checker.formation import AssetKind, Coverage
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.hydraulic_screen import Clearance, PeakLevel
from alignment_checker.project import DistanceBasis
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import VerticalProfile
from alignment_checker.waterways import XY, ContactType, CrossingKey, DrainageNetwork

type _Range = tuple[Fraction, Fraction]
type _Point = tuple[_Range, _Range]
type _ArcSample = tuple[_Point, _Point]


@dataclass(frozen=True, slots=True)
class ArcContact:
    """An enclosed occurrence or an ambiguous contact interval."""

    key: CrossingKey
    contact: ContactType
    start: EngineeringLocation
    end: EngineeringLocation


@dataclass(frozen=True, slots=True)
class CurvedPeakScope:
    """Pin the trace, profile, drainage catalogue and search budget used for review."""

    geometry: AlignmentGeometry = field(repr=False)
    network: DrainageNetwork = field(repr=False)
    subdivision_depth: int


@dataclass(frozen=True, slots=True)
class ArcPeakLevel:
    """A reviewed peak interval supported over a specific curved contact bracket."""

    peak: PeakLevel
    contact: ArcContact
    scope: CurvedPeakScope


@dataclass(frozen=True, slots=True)
class CurvedPeakScreen:
    """Retain reviewed clearance evidence and bounded arc contact stations."""

    scope: CurvedPeakScope
    coverage: Coverage
    contacts: tuple[ArcContact, ...]
    profile: RevisionRef
    formation: RevisionRef
    criterion: Criterion
    events: tuple[RevisionRef, ...]
    checks: tuple[Clearance, ...]

    @property
    def status(self) -> RuleStatus:
        """Preserve demonstrated failures alongside outstanding evidence."""
        if any(row.status is RuleStatus.FAIL for row in self.checks):
            return RuleStatus.FAIL
        if self.coverage is not Coverage.COMPLETE or self.criterion.source.approval is None:
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS if all(row.status is RuleStatus.PASS for row in self.checks) else RuleStatus.UNVERIFIED


def _series(angle: Fraction, first: Fraction, power: int) -> _Range:
    """Enclose an alternating trigonometric series by consecutive partial sums."""
    term = total = first
    for n in range(power, power + 40, 2):
        term *= -(angle * angle) / ((n + 1) * (n + 2))
        total += term
    term *= -(angle * angle) / ((power + 41) * (power + 42))
    other = total + term
    # Exact outward dyadic rounding keeps denominators small in later projections.
    scale = 1 << 100
    return Fraction((min(total, other) * scale).__floor__(), scale), Fraction(
        (max(total, other) * scale).__ceil__(), scale
    )


def _product(a: _Range, b: _Range) -> _Range:
    values = tuple(x * y for x in a for y in b)
    return min(values), max(values)


def _add(a: _Range, b: _Range) -> _Range:
    return a[0] + b[0], a[1] + b[1]


def _subtract(a: _Range, b: _Range) -> _Range:
    return a[0] - b[1], a[1] - b[0]


def _scale(a: _Range, factor: Fraction) -> _Range:
    return (a[0] * factor, a[1] * factor) if factor >= 0 else (a[1] * factor, a[0] * factor)


def _arc_sampler(arc: HorizontalElement) -> Callable[[Fraction], _ArcSample]:
    heading = Fraction(arc.heading_rad)
    curvature = Fraction(arc.start_curvature_per_m)
    east, north = Fraction(arc.east_m), Fraction(arc.north_m)
    c0, s0 = _series(heading, Fraction(1), 0), _series(heading, heading, 1)

    def rotate(x: _Range, y: _Range) -> _Point:
        return (
            _subtract(_product(c0, x), _product(s0, y)),
            _add(_product(s0, x), _product(c0, y)),
        )

    @lru_cache(maxsize=1024)
    def sample(station: Fraction) -> _ArcSample:
        angle = curvature * station
        sinc = _series(angle, Fraction(1), 1)
        cosc = _series(angle, angle / 2, 2)
        x, y = rotate(sinc, cosc)
        position = _add((east, east), _scale(x, station)), _add((north, north), _scale(y, station))
        tangent = rotate(_series(angle, Fraction(1), 0), _series(angle, angle, 1))
        return position, tangent

    return sample


def _project(point: _Point, x: Fraction, y: Fraction) -> _Range:
    return _add(_scale(point[0], x), _scale(point[1], y))


def _sign(interval: _Range) -> int:
    lo, hi = interval
    return int(lo > 0) - int(hi < 0)


def _outward(value: Fraction, direction: float) -> float:
    try:
        rounded = float(value)
    except OverflowError:
        rounded = -inf if value < 0 else inf
    if (direction < 0 and rounded > value) or (direction > 0 and rounded < value):
        return nextafter(rounded, direction)
    return rounded


def _contacts(
    sample: Callable[[Fraction], _ArcSample],
    length: Fraction,
    curvature: Fraction,
    a: XY,
    b: XY,
    depth: int,
    *,
    exact_roots: bool = False,
) -> Iterator[tuple[Fraction, Fraction, ContactType]]:
    x, y = map(Fraction, a)
    dx, dy = Fraction(b[0]) - x, Fraction(b[1]) - y
    norm = dx * dx + dy * dy
    speed = abs(dx) + abs(dy)
    offset = dy * x - dx * y
    along_origin = dx * x + dy * y
    remaining_boxes = 128

    def side(s: Fraction) -> _Range:
        lo, hi = _project(sample(s)[0], dy, -dx)
        return lo - offset, hi - offset

    def search(lo: Fraction, hi: Fraction, remaining: int) -> Iterator[tuple[Fraction, Fraction, ContactType]]:
        nonlocal remaining_boxes
        if remaining_boxes == 0:
            yield lo, hi, ContactType.AMBIGUOUS
            return
        remaining_boxes -= 1
        mid, half = (lo + hi) / 2, (hi - lo) / 2
        position, tangent = sample(mid)
        reach = speed * half
        cross_lo, cross_hi = _project(position, dy, -dx)
        if cross_lo - reach > offset or cross_hi + reach < offset:
            return
        along_lo, along_hi = _project(position, dx, dy)
        if along_lo - reach > along_origin + norm or along_hi + reach < along_origin:
            return
        derivative_lo, derivative_hi = _project(tangent, dy, -dx)
        spread = curvature * reach
        if _sign((derivative_lo - spread, derivative_hi + spread)):
            left_side, right_side = side(lo), side(hi)
            if exact_roots:
                for endpoint, signed_side in ((lo, left_side), (hi, right_side)):
                    if signed_side == (0, 0):
                        along = _project(sample(endpoint)[0], dx, dy)
                        if along_origin <= along[1] and along[0] <= along_origin + norm:
                            proven = 0 < endpoint < length and along_origin < along[0] <= along[1] < along_origin + norm
                            yield endpoint, endpoint, ContactType.TRANSVERSE if proven else ContactType.AMBIGUOUS
                        return
            left, right = _sign(left_side), _sign(right_side)
            if left == right and left != 0:
                return
            if left * right == -1:
                # Refine a certified unique root without ever discarding an uncertain midpoint.
                for _ in range(remaining):
                    center = (lo + hi) / 2
                    center_side = side(center)
                    if exact_roots and center_side == (0, 0):
                        lo = hi = center
                        break
                    sign = _sign(center_side)
                    if sign == left:
                        lo = center
                    elif sign == right:
                        hi = center
                    elif exact_roots:
                        # An uncertain midpoint does not prove a root there.
                        # Probe either side and keep certified endpoint signs.
                        previous = lo, hi
                        probes = ((lo + center) / 2, (center + hi) / 2)
                        for probe in probes:
                            probe_side = side(probe)
                            if probe_side == (0, 0):
                                lo = hi = probe
                                break
                            if _sign(probe_side) == left:
                                lo = probe
                            elif _sign(probe_side) == right:
                                hi = probe
                        if lo == hi or (lo, hi) == previous:
                            break
                    else:
                        break
                center, half = (lo + hi) / 2, (hi - lo) / 2
                along_lo, along_hi = _project(sample(center)[0], dx, dy)
                reach = speed * half
                if along_lo - reach > along_origin + norm or along_hi + reach < along_origin:
                    return
                proven = 0 < lo and hi < length and along_origin < along_lo - reach
                proven = proven and along_hi + reach < along_origin + norm
                yield lo, hi, ContactType.TRANSVERSE if proven else ContactType.AMBIGUOUS
                return
        if remaining:
            yield from search(lo, mid, remaining - 1)
            yield from search(mid, hi, remaining - 1)
        else:
            yield lo, hi, ContactType.AMBIGUOUS

    yield from search(Fraction(0), length, depth)


def _profile_bounds(profile: VerticalProfile, lo: Fraction, hi: Fraction) -> _Range:
    values: list[Fraction] = []
    for element in profile.elements:
        start, end = Fraction(element.s_start_m), Fraction(element.s_end_m)
        lower, upper = max(lo, start) - start, min(hi, end) - start
        if lower > upper:
            continue
        grade = Fraction(element.grade_start_dz_ds)
        quadratic = (Fraction(element.grade_end_dz_ds) - grade) / (2 * (end - start))
        points = [lower, upper]
        if quadratic:
            extremum = -grade / (2 * quadratic)
            if lower < extremum < upper:
                points.append(extremum)
        values.extend(Fraction(element.z_start_m) + u * (grade + u * quadratic) for u in points)
    return min(values), max(values)


def screen_curved_peak_levels(
    geometry: AlignmentGeometry,
    network: DrainageNetwork,
    *,
    asset: AssetKind,
    formation: RevisionRef,
    criterion: Criterion,
    events: tuple[RevisionRef, ...],
    evidence: tuple[ArcPeakLevel, ...],
    subdivision_depth: int,
) -> CurvedPeakScreen:
    """Screen one circular arc for clearance in all required event revisions.

    Parameters
    ----------
    geometry, network
        Resolved single-arc candidate and registered stream catalogue. The
        arc's absolute turn must not exceed one radian.
    asset, formation, criterion
        Asset, selected treatment revision and approved hard clearance
        minimum in metres for the profile's declared reference component.
    events, evidence
        Required event revisions and reviewed intervals. To obtain curved
        contact support, first call with empty evidence. Attach the issued
        contact and scope to each reviewed peak covering that entire bracket.
    subdivision_depth
        Maximum binary subdivisions per stream segment, from 0 through 24.
        Exhaustion retains possible contacts as ambiguous. This controls
        numerical effort and sets no positional or engineering tolerance.
        At most 128 interval boxes are visited per stream segment.
    """
    plan = geometry.plan
    if len(plan.elements) != 1 or plan.elements[0].kind is not HorizontalKind.ARC:
        raise ValueError("Curved peak screening requires one circular arc")
    arc = plan.elements[0]
    length, curvature = Fraction(arc.length_m), abs(Fraction(arc.start_curvature_per_m))
    if length * curvature > 1:
        raise ValueError("Curved peak screening supports an absolute turn of at most one radian")
    scope = _scope(geometry, network, asset, formation, criterion, events, subdivision_depth)
    mask = network.basis.stream_coverage
    sample = _arc_sampler(arc)
    centered, _ = sample(length / 2)
    east, north = centered
    rectangle_bounds = (
        _outward(east[0] - length / 2, -inf),
        _outward(north[0] - length / 2, -inf),
        _outward(east[1] + length / 2, inf),
        _outward(north[1] + length / 2, inf),
    )
    coverage = Coverage.UNKNOWN
    if mask.geometry.covers(Point(arc.east_m, arc.north_m)):
        coverage = Coverage.PARTIAL
    if all(map(isfinite, rectangle_bounds)):
        west, south, east_bound, north_bound = rectangle_bounds
        envelope = Polygon([(west, south), (east_bound, south), (east_bound, north_bound), (west, north_bound)])
        if mask.geometry.covers(envelope):
            coverage = Coverage.COMPLETE

    hits = (
        sorted(
            hit
            for a, b in pairwise(reach.vertices)
            for hit in _contacts(sample, length, curvature, a, b, subdivision_depth)
        )
        for reach in network.reaches
    )
    return _evaluate_inventory(scope, coverage, hits, formation, criterion, events, evidence)


def _scope(
    geometry: AlignmentGeometry,
    network: DrainageNetwork,
    asset: AssetKind,
    formation: RevisionRef,
    criterion: Criterion,
    events: tuple[RevisionRef, ...],
    subdivision_depth: int,
) -> CurvedPeakScope:
    plan, profile = geometry.plan, geometry.profile
    domain = plan.domain
    if type(subdivision_depth) is not int or not 0 <= subdivision_depth <= 24:
        raise ValueError("Subdivision depth must be an integer from 0 through 24")
    if (
        type(criterion) is not Criterion
        or type(asset) is not AssetKind
        or (criterion.asset, criterion.metric, criterion.unit, criterion.direction, criterion.severity)
        != (
            asset.value,
            f"{profile.kind.value}.{profile.component_id}.peak_clearance",
            "m",
            Bound.MINIMUM,
            Severity.HARD,
        )
    ):
        raise ValueError("Expected the applicable minimum profile clearance criterion")
    if (
        type(events) is not tuple
        or not events
        or any(
            type(ref) is not RevisionRef or ref.project_id != geometry.project.project_id
            for ref in (*events, formation, criterion.ref)
        )
        or len({event.entity_id for event in events}) != len(events)
    ):
        raise ValueError("Invalid event or assessment revisions")

    start = EngineeringLocation(domain.ref, domain.spatial_context, 0)
    frame = geometry.project.resolve(start)[1]
    mask = network.basis.stream_coverage
    if frame != mask.frame or frame.distance_basis is not DistanceBasis.GROUND:
        raise ValueError("Expected a common ground-distance frame")
    return CurvedPeakScope(geometry, network, subdivision_depth)


def _evaluate_inventory(
    scope: CurvedPeakScope,
    coverage: Coverage,
    hits: Iterable[list[tuple[Fraction, Fraction, ContactType]]],
    formation: RevisionRef,
    criterion: Criterion,
    events: tuple[RevisionRef, ...],
    evidence: tuple[ArcPeakLevel, ...],
) -> CurvedPeakScreen:
    network, geometry = scope.network, scope.geometry
    domain, profile = geometry.plan.domain, geometry.profile
    frame = network.basis.stream_coverage.frame
    contacts: list[ArcContact] = []
    stations: dict[CrossingKey, _Range] = {}
    for reach, reach_hits in zip(network.reaches, hits, strict=True):
        merged: list[tuple[Fraction, Fraction, ContactType]] = []
        for lo, hi, contact in reach_hits:
            if merged and lo <= merged[-1][1]:
                previous, end, _ = merged[-1]
                merged[-1] = previous, max(end, hi), ContactType.AMBIGUOUS
            else:
                merged.append((lo, hi, contact))
        # An unresolved occurrence can change the ordinals of other events on
        # the same reach, so only a determinate reach can bind reviewed levels.
        determinate = all(contact is ContactType.TRANSVERSE for _, _, contact in merged)
        for ordinal, (lo, hi, contact) in enumerate(merged):
            key = CrossingKey(network.basis.ref, domain.ref, reach.ref, ordinal)
            lower = EngineeringLocation(domain.ref, frame.ref, _outward(lo, -inf))
            upper = EngineeringLocation(domain.ref, frame.ref, _outward(hi, inf))
            contacts.append(ArcContact(key, contact, lower, upper))
            if determinate:
                stations[key] = lo, hi

    contacts.sort(key=lambda row: (row.start.s_m, row.end.s_m, row.key.reach.entity_id, row.key.ordinal))
    contacts_by_key = {row.key: row for row in contacts}
    index: dict[tuple[CrossingKey, RevisionRef], PeakLevel] = {}
    if type(evidence) is not tuple:
        raise TypeError("Expected immutable peak results")
    for entry in evidence:
        if type(entry) is not ArcPeakLevel or type(entry.peak) is not PeakLevel:
            raise TypeError("Expected reviewed peak intervals with curved contact support")
        row = entry.peak
        if (
            entry.scope != scope
            or entry.contact != contacts_by_key.get(row.crossing)
            or row.event not in events
            or row.profile != profile.level_model
            or row.formation != formation
            or row.datum != frame.vertical_datum
        ):
            raise ValueError("Peak evidence does not match this candidate and event inventory")
        key = row.crossing, row.event
        if key in index:
            raise ValueError("Duplicate peak evidence")
        index[key] = row

    checks: list[Clearance] = []
    for contact in contacts:
        span = stations.get(contact.key)
        bounds = None if span is None else _profile_bounds(profile, *span)
        levels = None if bounds is None else (_outward(bounds[0], -inf), _outward(bounds[1], inf))
        for event in events:
            peak = index.get((contact.key, event))
            status = RuleStatus.UNVERIFIED
            if (
                bounds is not None
                and peak is not None
                and peak.review is not None
                and criterion.source.approval is not None
            ):
                required = Fraction(criterion.limit)
                if bounds[0] - required >= Fraction(peak.high_m):
                    status = RuleStatus.PASS
                elif bounds[1] - required < Fraction(peak.low_m):
                    status = RuleStatus.FAIL
            checks.append(Clearance(contact.key, event, peak, levels, status))
    return CurvedPeakScreen(
        scope,
        coverage,
        tuple(contacts),
        profile.level_model,
        formation,
        criterion,
        events,
        tuple(checks),
    )
