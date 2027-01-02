"""Screen registered drainage networks and floodplain extents in a pinned frame."""

from bisect import bisect_right
from collections import deque
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum, auto
from fractions import Fraction
from functools import cmp_to_key
from itertools import pairwise
from math import atan2, hypot, isfinite
from types import MappingProxyType

from shapely import Geometry, LineString, Point, STRtree

from ._validation import finite_number, validate_identifier
from .contracts import EngineeringLocation, RevisionRef
from .formation import Coverage
from .project import DistanceBasis, SpatialContext
from .spatial import FramedPolygon, validate_metre_frame

type XY = tuple[float, float]
type _Vector = tuple[Fraction, Fraction]
type _Directions = tuple[_Vector, _Vector]


def _check_xy(xy: XY) -> None:
    if type(xy) is not tuple or len(xy) != 2:
        raise TypeError("Expected an immutable XY coordinate pair")
    for value in xy:
        finite_number(value, "Coordinate")


def _check_refs(frame: SpatialContext, *refs: RevisionRef) -> None:
    for ref in refs:
        if type(ref) is not RevisionRef:
            raise TypeError("Expected revision references")
        if ref.project_id != frame.ref.project_id:
            raise ValueError("Waterway data must belong to the spatial frame's project")


def _check_frame(expected: SpatialContext, actual: SpatialContext) -> None:
    if actual != expected:
        raise ValueError("Waterway data must share the same pinned spatial frame")


def _distance(a: XY, b: XY) -> float:
    return hypot(b[0] - a[0], b[1] - a[1])


def _polyline(points: tuple[XY, ...]) -> LineString:
    if type(points) is not tuple or len(points) < 2:
        raise ValueError("A polyline requires an immutable sequence of at least two coordinates")
    for xy in points:
        _check_xy(xy)
    for a, b in pairwise(points):
        distance = _distance(a, b)
        if not isfinite(distance) or distance <= 0:
            raise ValueError("Polyline requires distinct consecutive vertices and representable length")
    return LineString(points)


def _coverage(mask: FramedPolygon, query: Geometry) -> Coverage:
    if mask.geometry.covers(query):
        return Coverage.COMPLETE
    if mask.geometry.intersects(query):
        return Coverage.PARTIAL
    return Coverage.UNKNOWN


@dataclass(frozen=True, slots=True)
class AlignmentTrace:
    """Pinned piecewise linear plan with canonical ground stations in metres.

    Stations are strictly increasing and assigned by the source. Between
    vertices, station is interpolated linearly along the XY segment. Use an
    appropriately resolved derived revision for a curved source alignment.
    """

    ref: RevisionRef
    frame: SpatialContext
    vertices: tuple[XY, ...]
    stations_m: tuple[float, ...]
    geometry: LineString = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate canonical stations and build the XY support geometry."""
        validate_metre_frame(self.frame)
        _check_refs(self.frame, self.ref)
        if self.frame.distance_basis is not DistanceBasis.GROUND:
            raise ValueError("Alignment traces require a ground-distance frame")
        line = _polyline(self.vertices)
        if type(self.stations_m) is not tuple or len(self.stations_m) != len(self.vertices):
            raise ValueError("Supply one canonical station per vertex in an immutable tuple")
        previous = -1.0
        for station in self.stations_m:
            value = finite_number(station, "Station")
            if value < 0 or value <= previous:
                raise ValueError("Stations must be nonnegative and strictly increasing")
            previous = value
        object.__setattr__(self, "geometry", line)


@dataclass(frozen=True, slots=True)
class AreaSupport:
    """One disjoint source support in square metres, with a stable source ID."""

    support_id: str
    area_m2: float

    def __post_init__(self) -> None:
        """Validate mapped area and its unique ownership key."""
        validate_identifier(self.support_id)
        if finite_number(self.area_m2, "Mapped support area") < 0:
            raise ValueError("Mapped support area must be nonnegative")


@dataclass(frozen=True, slots=True)
class DrainageNode:
    """Routing control with local mapped supports and unresolved upstream frontier IDs.

    Supply empty frontier IDs only when the local drainage inputs are closed
    under the declared source and routing method. XY coordinates use frame metres.
    """

    node_id: str
    xy_m: XY
    supports: tuple[AreaSupport, ...]
    frontier_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate immutable local support and frontier inputs."""
        validate_identifier(self.node_id)
        _check_xy(self.xy_m)
        if type(self.supports) is not tuple or any(type(support) is not AreaSupport for support in self.supports):
            raise TypeError("Expected a tuple of AreaSupport records")
        if type(self.frontier_ids) is not tuple:
            raise TypeError("Expected a tuple of unresolved frontier IDs")
        for frontier in self.frontier_ids:
            validate_identifier(frontier)


@dataclass(frozen=True, slots=True)
class DrainageReach:
    """A simple stream line oriented downstream, with routing controls at vertices.

    Include controls at both ends. Each (vertex index, node ID) pair identifies
    a routing node at the exact XY of that vertex. Other vertices shape the line.
    """

    ref: RevisionRef
    vertices: tuple[XY, ...]
    controls: tuple[tuple[int, str], ...]

    def __post_init__(self) -> None:
        """Validate the reach and its ordered control positions."""
        if type(self.ref) is not RevisionRef:
            raise TypeError("Expected a reach revision")
        line = _polyline(self.vertices)
        if line.is_closed or not line.is_simple:
            raise ValueError("A reach must be simple and open")
        if type(self.controls) is not tuple or len(self.controls) < 2:
            raise ValueError("Supply an immutable sequence of at least two routing controls")
        previous = -1
        for control in self.controls:
            if type(control) is not tuple or len(control) != 2:
                raise TypeError("A routing control is a pair of vertex index and node ID")
            index, node = control
            if type(index) is not int or not previous < index < len(self.vertices):
                raise ValueError("Routing control indices must be valid and strictly increasing")
            validate_identifier(node)
            previous = index
        if self.controls[0][0] != 0 or previous != len(self.vertices) - 1:
            raise ValueError("Both reach endpoints require routing controls")


@dataclass(frozen=True, slots=True)
class DrainageBasis:
    """Versioned inputs for one candidate-independent routing and area computation.

    The method identifies the routing producer and configuration. The area basis
    identifies the approved square-metre conversion and distortion assumptions.
    Stream coverage identifies where the supplied network inventory is complete.
    """

    ref: RevisionRef
    stage: RevisionRef
    scenario: RevisionRef
    terrain: RevisionRef
    conditioning: RevisionRef
    method: RevisionRef
    area_basis: RevisionRef
    stream_coverage: FramedPolygon

    def __post_init__(self) -> None:
        """Validate project identity across pinned graph sources."""
        if type(self.stream_coverage) is not FramedPolygon:
            raise TypeError("Expected the framed stream coverage polygon")
        _check_refs(
            self.stream_coverage.frame,
            self.ref,
            self.stage,
            self.scenario,
            self.terrain,
            self.conditioning,
            self.method,
            self.area_basis,
        )


@dataclass(frozen=True, slots=True)
class ContributingArea:
    """Cached mapped area to a routed control, with explicit evidence coverage.

    `position_resolved` is false for observations between controls. The area
    reported there is to the preceding control. `total_area_m2` is available
    for complete evidence only. Known mapped area carries no implied bound.
    """

    basis: DrainageBasis
    upstream_control: str
    known_area_m2: float | None
    coverage: Coverage
    frontier_ids: tuple[str, ...]
    position_resolved: bool

    @property
    def total_area_m2(self) -> float | None:
        """Return the mapped total when coverage is complete."""
        return self.known_area_m2 if self.coverage is Coverage.COMPLETE else None


class ContactType(StrEnum):
    """Plan-view interaction between a trace and a mapped reach."""

    TRANSVERSE = auto()
    TOUCH = auto()
    OVERLAP = auto()
    AMBIGUOUS = auto()


@dataclass(frozen=True, slots=True)
class CrossingKey:
    """Occurrence identity under pinned graph, trace and reach revisions."""

    graph: RevisionRef
    alignment: RevisionRef
    reach: RevisionRef
    ordinal: int


@dataclass(frozen=True, slots=True)
class CrossingOccurrence:
    """A point or interval of contact in increasing canonical station order.

    XY endpoints are in frame metres. The angle is the acute or right angle
    between tangent lines where uniquely defined. Skew is measured from the
    perpendicular. Contributing area describes the point interaction only.
    """

    key: CrossingKey
    contact: ContactType
    start: EngineeringLocation
    end: EngineeringLocation
    start_xy_m: XY
    end_xy_m: XY
    angle_rad: float | None
    skew_rad: float | None
    contributing_area: ContributingArea | None
    exact_stream_point: bool = False


@dataclass(frozen=True, slots=True)
class CrossingInventory:
    """Known contacts and catalogue completeness over the supplied trace."""

    basis: DrainageBasis
    alignment: RevisionRef
    coverage: Coverage
    occurrences: tuple[CrossingOccurrence, ...]


@dataclass(frozen=True, slots=True)
class _Accumulation:
    area: Fraction
    has_support: bool
    frontiers: frozenset[str]


def _cache_areas(
    basis: DrainageBasis,
    nodes: Mapping[str, DrainageNode],
    downstream: Mapping[str, tuple[str, RevisionRef]],
) -> Mapping[str, ContributingArea]:
    # Each local support belongs to exactly one node and each node has at most
    # one downstream arc. Therefore incoming subtrees are disjoint.
    incoming: dict[str, list[str]] = {node: [] for node in nodes}
    for upstream, (target, _) in downstream.items():
        incoming[target].append(upstream)
    remaining = {node: len(sources) for node, sources in incoming.items()}
    queue = deque(node for node, count in remaining.items() if count == 0)
    accumulations: dict[str, _Accumulation] = {}
    results: dict[str, ContributingArea] = {}
    while queue:
        node = queue.popleft()
        local = nodes[node]
        parents = tuple(accumulations.pop(upstream) for upstream in incoming[node])
        # Exact binary64 input summation avoids repeated rounding along long paths.
        area = sum((Fraction(support.area_m2) for support in local.supports), Fraction())
        area += sum((parent.area for parent in parents), Fraction())
        frontiers = frozenset(local.frontier_ids).union(*(parent.frontiers for parent in parents))
        has_support = bool(local.supports) or any(parent.has_support for parent in parents)
        coverage = Coverage.COMPLETE
        if frontiers:
            coverage = Coverage.PARTIAL if has_support else Coverage.UNKNOWN
        try:
            known_area = float(area) if coverage is not Coverage.UNKNOWN else None
        except OverflowError as exc:
            raise ValueError("Contributing area exceeds the finite floating-point range") from exc
        results[node] = ContributingArea(basis, node, known_area, coverage, tuple(sorted(frontiers)), True)
        if node in downstream:
            accumulations[node] = _Accumulation(area, has_support, frontiers)
            target, _ = downstream[node]
            remaining[target] -= 1
            if remaining[target] == 0:
                queue.append(target)
    if len(results) != len(nodes):
        raise ValueError("Cyclic drainage topology is unsupported")
    return MappingProxyType(results)


@dataclass(frozen=True, slots=True)
class _Hit:
    start_m: float
    end_m: float
    start_xy: XY
    end_xy: XY
    segment: int
    stream_segment: int


def _xy(point: Point) -> XY:
    return point.x, point.y


def _segment_station(trace: AlignmentTrace, segment: int, xy: XY) -> float:
    a, b = trace.vertices[segment : segment + 2]
    start, end = trace.stations_m[segment : segment + 2]
    if xy == a:
        return start
    if xy == b:
        return end
    axis = 0 if abs(b[0] - a[0]) >= abs(b[1] - a[1]) else 1
    # One final rounding preserves exactly representable canonical stations,
    # including identity and display-branch lookups at a mapped crossing.
    origin = Fraction(a[axis])
    fraction = (Fraction(xy[axis]) - origin) / (Fraction(b[axis]) - origin)
    station = float(Fraction(start) + (Fraction(end) - Fraction(start)) * fraction)
    if not start < station < end:
        raise ValueError("Interior intersection station is unrepresentable")
    return station


def _intersection_hit(trace: AlignmentTrace, segment: int, stream_segment: int, intersection: Geometry) -> _Hit | None:
    if isinstance(intersection, Point):
        if intersection.is_empty:
            return None
        xy = _xy(intersection)
        station = _segment_station(trace, segment, xy)
        return _Hit(station, station, xy, xy, segment, stream_segment)
    if not isinstance(intersection, LineString):
        raise ValueError("Unexpected straight segment intersection geometry")
    if intersection.is_empty:
        return None
    a, b = intersection.coords[0], intersection.coords[-1]
    start_xy, end_xy = (a[0], a[1]), (b[0], b[1])
    start = _segment_station(trace, segment, start_xy)
    end = _segment_station(trace, segment, end_xy)
    if start == end:
        raise ValueError("Overlap interval is unrepresentable")
    if start > end:
        start, end, start_xy, end_xy = end, start, end_xy, start_xy
    return _Hit(start, end, start_xy, end_xy, segment, stream_segment)


def _merge_hits(hits: list[_Hit]) -> Iterator[_Hit]:
    ordered = sorted(hits, key=lambda hit: (hit.start_m, hit.end_m))
    if not ordered:
        return
    previous = ordered[0]
    for hit in ordered[1:]:
        if hit.start_m > previous.end_m:
            yield previous
            previous = hit
        elif hit.start_m == previous.end_m and hit.start_xy != previous.end_xy:
            raise ValueError("Distinct intersections collapse to a single station")
        elif hit.end_m > previous.end_m:
            previous = _Hit(
                previous.start_m, hit.end_m, previous.start_xy, hit.end_xy, previous.segment, previous.stream_segment
            )
    yield previous


def _vector(origin: XY, target: XY) -> _Vector:
    return Fraction(target[0]) - Fraction(origin[0]), Fraction(target[1]) - Fraction(origin[1])


def _determinant(a: _Vector, b: _Vector) -> Fraction:
    return a[0] * b[1] - a[1] * b[0]


def _dot(a: _Vector, b: _Vector) -> Fraction:
    return a[0] * b[0] + a[1] * b[1]


def _first_half(ray: _Vector) -> bool:
    x, y = ray
    return y > 0 or (y == 0 and x >= 0)


def _angular_order(a: _Vector, b: _Vector) -> int:
    """Order nonzero rays counterclockwise without rounded bearings."""
    half_a, half_b = _first_half(a), _first_half(b)
    if half_a != half_b:
        return -1 if half_a else 1
    determinant = _determinant(a, b)
    return (determinant < 0) - (determinant > 0)


def _straight(rays: _Directions) -> bool:
    a, b = rays
    return _determinant(a, b) == 0 and _dot(a, b) < 0


def _matched_vertex(vertices: tuple[XY, ...], segment: int, xy: XY) -> int | None:
    if xy == vertices[segment]:
        return segment
    if xy == vertices[segment + 1]:
        return segment + 1
    return None


def _directions(vertices: tuple[XY, ...], segment: int, vertex: int | None) -> _Directions | None:
    if vertex is None:
        direction = _vector(vertices[segment], vertices[segment + 1])
        return (-direction[0], -direction[1]), direction
    if vertex == 0 or vertex == len(vertices) - 1:
        return None
    return _vector(vertices[vertex], vertices[vertex - 1]), _vector(vertices[vertex], vertices[vertex + 1])


def _point_contact(
    alignment: _Directions | None,
    stream: _Directions | None,
) -> tuple[ContactType, float | None, float | None]:
    if alignment is None or stream is None:
        return ContactType.TOUCH, None, None
    angle_key = cmp_to_key(_angular_order)
    directions = sorted(
        ((ray, owner) for owner, rays in enumerate((alignment, stream)) for ray in rays),
        key=lambda item: angle_key(item[0]),
    )
    for index, (ray, owner) in enumerate(directions):
        next_ray, next_owner = directions[(index + 1) % 4]
        if owner == next_owner or _angular_order(ray, next_ray) == 0:
            return ContactType.TOUCH, None, None
    if not _straight(alignment) or not _straight(stream):
        return ContactType.TRANSVERSE, None, None
    a, b = alignment[1], stream[1]
    cross, dot = abs(_determinant(a, b)), abs(_dot(a, b))
    scale = max(cross, dot)
    sine, cosine = float(cross / scale), float(dot / scale)
    return ContactType.TRANSVERSE, atan2(sine, cosine), atan2(cosine, sine)


@dataclass(frozen=True, slots=True)
class _ReachRouting:
    controls_by_xy: Mapping[XY, str]
    control_indices: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _IndexedSegment:
    reach: int
    index: int
    line: LineString


@dataclass(frozen=True, slots=True)
class DrainageNetwork:
    """Cache upstream areas and index the entire pinned stream catalogue once.

    The supplied graph must contain each support once and use acyclic
    single-flow routing, including upstream sources beyond any road query.
    Streams may extend beyond the indicative stream inventory coverage mask.
    """

    basis: DrainageBasis
    nodes: tuple[DrainageNode, ...]
    reaches: tuple[DrainageReach, ...]
    _areas: Mapping[str, ContributingArea] = field(init=False, repr=False, compare=False)
    _routing: tuple[_ReachRouting, ...] = field(init=False, repr=False, compare=False)
    _owner: Mapping[str, RevisionRef] = field(init=False, repr=False, compare=False)
    _node_directions: Mapping[str, _Directions] = field(init=False, repr=False, compare=False)
    _confluences: frozenset[str] = field(init=False, repr=False, compare=False)
    _tree: STRtree = field(init=False, repr=False, compare=False)
    _segments: tuple[_IndexedSegment, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate graph references, routing, support ownership and cache inputs."""
        if type(self.basis) is not DrainageBasis or type(self.nodes) is not tuple or type(self.reaches) is not tuple:
            raise TypeError("Expected immutable graph basis, nodes and reaches")
        nodes: dict[str, DrainageNode] = {}
        supports: set[str] = set()
        for node in self.nodes:
            if type(node) is not DrainageNode:
                raise TypeError("Expected drainage nodes")
            if node.node_id in nodes:
                raise ValueError("Duplicate drainage node")
            nodes[node.node_id] = node
            for support in node.supports:
                if support.support_id in supports:
                    raise ValueError("Area support must have one routing owner")
                supports.add(support.support_id)

        reaches: set[str] = set()
        routing: list[_ReachRouting] = []
        incoming_refs: dict[str, list[RevisionRef]] = {}
        downstream: dict[str, tuple[str, RevisionRef]] = {}
        in_directions: dict[str, list[_Vector]] = {}
        out_directions: dict[str, _Vector] = {}
        for reach in self.reaches:
            if type(reach) is not DrainageReach:
                raise TypeError("Expected drainage reaches")
            _check_refs(self.basis.stream_coverage.frame, reach.ref)
            if reach.ref.entity_id in reaches:
                raise ValueError("Duplicate reach entity")
            reaches.add(reach.ref.entity_id)
            for vertex, node_id in reach.controls:
                node = nodes.get(node_id)
                if node is None or node.xy_m != reach.vertices[vertex]:
                    raise ValueError("Reach control must reference a node at the same XY")
            for (vertex, upstream), (target_vertex, target) in pairwise(reach.controls):
                if upstream in downstream:
                    raise ValueError("Multiple outgoing arcs are unsupported")
                downstream[upstream] = target, reach.ref
                incoming_refs.setdefault(target, []).append(reach.ref)
                out_directions[upstream] = _vector(reach.vertices[vertex], reach.vertices[vertex + 1])
                in_directions.setdefault(target, []).append(
                    _vector(reach.vertices[target_vertex], reach.vertices[target_vertex - 1])
                )
            routing.append(
                _ReachRouting(
                    MappingProxyType({reach.vertices[vertex]: node for vertex, node in reach.controls}),
                    tuple(vertex for vertex, _ in reach.controls),
                )
            )

        owners = {node: ref for node, (_, ref) in downstream.items()}
        for node_id, refs in incoming_refs.items():
            owners.setdefault(node_id, min(refs, key=lambda ref: ref.entity_id))
        directions = {
            node_id: (incoming[0], out_directions[node_id])
            for node_id, incoming in in_directions.items()
            if len(incoming) == 1 and node_id in out_directions
        }
        object.__setattr__(self, "_areas", _cache_areas(self.basis, nodes, downstream))
        object.__setattr__(self, "_routing", tuple(routing))
        object.__setattr__(self, "_owner", MappingProxyType(owners))
        object.__setattr__(self, "_node_directions", MappingProxyType(directions))
        object.__setattr__(
            self, "_confluences", frozenset(node for node, sources in incoming_refs.items() if len(sources) > 1)
        )
        segments = tuple(
            _IndexedSegment(reach_index, segment, LineString(points))
            for reach_index, reach in enumerate(self.reaches)
            for segment, points in enumerate(pairwise(reach.vertices))
        )
        object.__setattr__(self, "_segments", segments)
        object.__setattr__(self, "_tree", STRtree([segment.line for segment in segments]))

    def area_at_control(self, node_id: str) -> ContributingArea:
        """Return the immutable cached contributing-area result for a routing node."""
        return self._areas[node_id]

    def _point_occurrence(
        self,
        trace: AlignmentTrace,
        hit: _Hit,
        reach_index: int,
    ) -> tuple[ContactType, float | None, float | None, ContributingArea] | None:
        reach = self.reaches[reach_index]
        routing = self._routing[reach_index]
        xy = hit.start_xy
        vertex = _matched_vertex(reach.vertices, hit.stream_segment, xy)
        node = routing.controls_by_xy.get(xy)
        if node is not None:
            if self._owner[node] != reach.ref:
                return None
            stream_direction = self._node_directions.get(node)
            if stream_direction is None:
                stream_direction = _directions(reach.vertices, 0, vertex)
            area = self._areas[node]
            if stream_direction is None and node in self._confluences:
                return ContactType.AMBIGUOUS, None, None, area
        else:
            preceding = bisect_right(routing.control_indices, hit.stream_segment) - 1
            control = reach.controls[preceding][1]
            upstream = self._areas[control]
            area = ContributingArea(
                self.basis,
                control,
                upstream.known_area_m2,
                Coverage.UNKNOWN if upstream.known_area_m2 is None else Coverage.PARTIAL,
                upstream.frontier_ids,
                False,
            )
            stream_direction = _directions(reach.vertices, hit.stream_segment, vertex)

        alignment_vertex = _matched_vertex(trace.vertices, hit.segment, xy)
        contact, angle, skew = _point_contact(
            _directions(trace.vertices, hit.segment, alignment_vertex), stream_direction
        )
        return contact, angle, skew, area

    def screen(self, trace: AlignmentTrace) -> CrossingInventory:
        """Inventory point and interval contacts on the supplied canonical trace."""
        if type(trace) is not AlignmentTrace:
            raise TypeError("Expected a framed alignment trace")
        frame = self.basis.stream_coverage.frame
        _check_frame(frame, trace.frame)
        by_reach: dict[int, list[_Hit]] = {}
        for segment, (a, b) in enumerate(pairwise(trace.vertices)):
            line = LineString((a, b))
            candidates = self._tree.query(line)  # pyright: ignore[reportUnknownMemberType]
            for index in candidates:
                stream = self._segments[int(index)]
                intersection = line.intersection(stream.line)  # pyright: ignore[reportUnknownMemberType]
                hit = _intersection_hit(trace, segment, stream.index, intersection)
                if hit is not None:
                    by_reach.setdefault(stream.reach, []).append(hit)

        merged = {reach: tuple(_merge_hits(hits)) for reach, hits in by_reach.items()}
        overlap_controls: set[tuple[float, str]] = set()
        for reach_index, hits in merged.items():
            controls = self._routing[reach_index].controls_by_xy
            for hit in hits:
                if hit.start_m != hit.end_m:
                    for station, xy in ((hit.start_m, hit.start_xy), (hit.end_m, hit.end_xy)):
                        if xy in controls:
                            overlap_controls.add((station, controls[xy]))

        occurrences: list[CrossingOccurrence] = []
        for reach_index, hits in merged.items():
            reach = self.reaches[reach_index].ref
            ordinal = 0
            for hit in hits:
                contact, angle, skew, area = ContactType.OVERLAP, None, None, None
                if hit.start_m == hit.end_m:
                    node = self._routing[reach_index].controls_by_xy.get(hit.start_xy)
                    if node is not None and (hit.start_m, node) in overlap_controls:
                        continue
                    point = self._point_occurrence(trace, hit, reach_index)
                    if point is None:
                        continue
                    contact, angle, skew, area = point
                vertices = self.reaches[reach_index].vertices
                u, v = vertices[hit.stream_segment : hit.stream_segment + 2]
                offset = _vector(u, hit.start_xy)
                span = _vector(u, v)
                exact_stream_point = (
                    hit.start_m == hit.end_m
                    and _determinant(offset, span) == 0
                    and 0 <= _dot(offset, span) <= _dot(span, span)
                )
                occurrences.append(
                    CrossingOccurrence(
                        CrossingKey(self.basis.ref, trace.ref, reach, ordinal),
                        contact,
                        EngineeringLocation(trace.ref, frame.ref, hit.start_m),
                        EngineeringLocation(trace.ref, frame.ref, hit.end_m),
                        hit.start_xy,
                        hit.end_xy,
                        angle,
                        skew,
                        area,
                        exact_stream_point,
                    )
                )
                ordinal += 1
        occurrences.sort(
            key=lambda occurrence: (
                occurrence.start.s_m,
                occurrence.end.s_m,
                occurrence.key.reach.entity_id,
                occurrence.key.ordinal,
            )
        )
        return CrossingInventory(
            self.basis, trace.ref, _coverage(self.basis.stream_coverage, trace.geometry), tuple(occurrences)
        )


@dataclass(frozen=True, slots=True)
class FloodplainHit:
    """Intersection with one source extent, in square frame metres.

    A zero area records boundary-only contact.
    """

    extent: RevisionRef
    area_m2: float


@dataclass(frozen=True, slots=True)
class FloodplainExposure:
    """Observed full-footprint exposure and completeness of the source catalogue."""

    catalogue: RevisionRef
    footprint: RevisionRef
    coverage_mask: RevisionRef
    coverage: Coverage
    hits: tuple[FloodplainHit, ...]


@dataclass(frozen=True, slots=True)
class FloodplainIndex:
    """An indexed catalogue of source flood extents with documented stage/event.

    The catalogue revision binds the source stage, event or mapping scenario,
    and the area basis. All features and the supplied footprint must already
    use the same resolved frame. Areas are reported per extent.
    """

    ref: RevisionRef
    coverage: FramedPolygon
    extents: tuple[FramedPolygon, ...]
    _tree: STRtree = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate frame and input identities and cache the spatial index."""
        if type(self.coverage) is not FramedPolygon or type(self.extents) is not tuple:
            raise TypeError("Expected framed floodplain coverage and an immutable extent catalogue")
        _check_refs(self.coverage.frame, self.ref)
        refs = {self.coverage.ref.entity_id}
        for extent in self.extents:
            if type(extent) is not FramedPolygon:
                raise TypeError("Expected framed floodplain extents")
            _check_frame(self.coverage.frame, extent.frame)
            if extent.ref.entity_id in refs:
                raise ValueError("Duplicate entity in floodplain catalogue")
            refs.add(extent.ref.entity_id)
        object.__setattr__(self, "_tree", STRtree([extent.geometry for extent in self.extents]))

    def screen(self, footprint: FramedPolygon) -> FloodplainExposure:
        """Intersect the supplied treatment footprint with known floodplain polygons."""
        if type(footprint) is not FramedPolygon:
            raise TypeError("Expected the framed treatment footprint")
        _check_frame(self.coverage.frame, footprint.frame)
        candidates = self._tree.query(footprint.geometry)  # pyright: ignore[reportUnknownMemberType]
        hits: list[FloodplainHit] = []
        for index in candidates:
            extent = self.extents[int(index)]
            intersection = footprint.geometry.intersection(extent.geometry)  # pyright: ignore[reportUnknownMemberType]
            if not intersection.is_empty:
                if not isfinite(intersection.area):
                    raise ValueError("Floodplain intersection area is unrepresentable")
                hits.append(FloodplainHit(extent.ref, intersection.area))
        hits.sort(key=lambda hit: hit.extent.entity_id)
        return FloodplainExposure(
            self.ref, footprint.ref, self.coverage.ref, _coverage(self.coverage, footprint.geometry), tuple(hits)
        )
