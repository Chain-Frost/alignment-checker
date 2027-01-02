"""Screen the synthetic 8 km study in one pinned spatial frame."""

from dataclasses import dataclass
from functools import lru_cache
from math import isfinite

import numpy as np
from shapely import MultiPolygon, Polygon, box, union_all

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.formation import Coverage
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.project import SpatialContext
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.waterways import (
    XY,
    AlignmentTrace,
    AreaSupport,
    ContactType,
    DrainageBasis,
    DrainageNetwork,
    DrainageNode,
    DrainageReach,
    FloodplainIndex,
)
from examples.benchmark_geometry import Route

_STREAM_X_M = 5050.0
_TRIBUTARY_SLOPE = 0.48
_TRIBUTARY_HALF_WIDTH_M = 55.0
_MAIN_HALF_WIDTH_M = 110.0
_MAIN_WIDTH_SLOPE = 0.42
_NORTH_LIMIT_M = 1000
_SOUTH_LIMIT_M = -1000
_MIN_OFFSET_M = 250
_MAX_OFFSET_M = 900
_ACCESS_M = 5.0
# Bound for floating-point closure when the defined eastbound tangent is sampled.
_PLAN_ROUNDOFF_M = 1e-8
_HERITAGE = box(3600.0, -240.0, 4400.0, 240.0)


@dataclass(frozen=True, slots=True)
class Spatial:
    """Archive metrics and separate diagnostics on the buffered trace proxy.

    The historic scenario charges wet centreline metres and supplied area per
    crossing occurrence. The geometric reserve omits the archive's half-step
    deduction. The difference is geometric minus sampled reserve. Floodplain
    and heritage areas use the uniform buffered trace proxy, in square metres.
    """

    wet_m: float
    reserve_m: float
    areas_km2: tuple[float, ...]
    crossing_stations_m: tuple[float, ...]
    crossing_xy_m: tuple[XY, ...]
    crossing_contacts: tuple[ContactType, ...]
    geometric_reserve_m: float
    reserve_difference_m: float
    heritage_status: RuleStatus
    heritage_overlap_m2: float
    floodplain_area_m2: float


def _ref(frame: SpatialContext, entity_id: str) -> RevisionRef:
    return RevisionRef(frame.ref.project_id, f"8km-spatial-{entity_id}", "1")


def _network(frame: SpatialContext, coverage: FramedPolygon) -> DrainageNetwork:
    # Register all study and local-refinement ordinates before assessing a route.
    # The graph has no incremental mapped area along these synthetic reaches.
    basis = DrainageBasis(
        _ref(frame, "graph"),
        _ref(frame, "stage"),
        _ref(frame, "scenario"),
        _ref(frame, "terrain"),
        _ref(frame, "conditioning"),
        _ref(frame, "synthetic-routing"),
        _ref(frame, "supplied-square-metres"),
        coverage,
    )
    north = (_NORTH_LIMIT_M, *range(_MAX_OFFSET_M, _MIN_OFFSET_M - 1, -1))
    south = (0, *range(-_MIN_OFFSET_M, -_MAX_OFFSET_M - 1, -1), _SOUTH_LIMIT_M)
    nodes: list[DrainageNode] = []
    reaches: list[DrainageReach] = []
    for reach_id, slope, ordinates, head_area_m2 in (
        ("west", -_TRIBUTARY_SLOPE, north, 8_000_000.0),
        ("east", _TRIBUTARY_SLOPE, north, 12_000_000.0),
        ("main", 0.0, south, 0.0),
    ):
        vertices = tuple((_STREAM_X_M + slope * y, float(y)) for y in ordinates)
        controls = tuple((index, "junction" if y == 0 else f"{reach_id}-{y}") for index, y in enumerate(ordinates))
        for index, node_id in controls:
            support = (AreaSupport(f"{reach_id}-area", head_area_m2),) if index == 0 and head_area_m2 else ()
            nodes.append(DrainageNode(node_id, vertices[index], support, ()))
        if head_area_m2:
            controls += ((len(vertices), "junction"),)
            vertices += ((_STREAM_X_M, 0.0),)
        reaches.append(DrainageReach(_ref(frame, f"stream-{reach_id}"), vertices, controls))
    return DrainageNetwork(basis, tuple(nodes), tuple(reaches))


@lru_cache(maxsize=4)
def _catalogues(frame: SpatialContext) -> tuple[DrainageNetwork, FloodplainIndex, ExclusionIndex]:
    # Clip the synthetic mapping to a declared domain extending beyond any
    # supported envelope. South of the junction the archive's width grows.
    coverage = FramedPolygon(_ref(frame, "coverage"), frame, box(-1000.0, -1000.0, 9000.0, 1000.0))
    bottom_half = _MAIN_HALF_WIDTH_M - _MAIN_WIDTH_SLOPE * _SOUTH_LIMIT_M
    main = Polygon(
        (
            (_STREAM_X_M - _MAIN_HALF_WIDTH_M, 0.0),
            (_STREAM_X_M + _MAIN_HALF_WIDTH_M, 0.0),
            (_STREAM_X_M + bottom_half, _SOUTH_LIMIT_M),
            (_STREAM_X_M - bottom_half, _SOUTH_LIMIT_M),
        )
    )
    tributaries: list[Polygon] = []
    for direction in (-1, 1):
        top_centre = _STREAM_X_M + direction * _TRIBUTARY_SLOPE * _NORTH_LIMIT_M
        tributaries.append(
            Polygon(
                (
                    (_STREAM_X_M - _TRIBUTARY_HALF_WIDTH_M, 0.0),
                    (_STREAM_X_M + _TRIBUTARY_HALF_WIDTH_M, 0.0),
                    (top_centre + _TRIBUTARY_HALF_WIDTH_M, _NORTH_LIMIT_M),
                    (top_centre - _TRIBUTARY_HALF_WIDTH_M, _NORTH_LIMIT_M),
                )
            )
        )
    # One net extent avoids double charging where mapped bands meet or overlap.
    extent = union_all([main, *tributaries])
    if not isinstance(extent, (Polygon, MultiPolygon)):
        raise ValueError("The synthetic flood bands must form a polygonal extent")
    wet = FramedPolygon(_ref(frame, "flood-extent"), frame, extent)
    floodplain = FloodplainIndex(_ref(frame, "floodplain"), coverage, (wet,))
    reserve = FramedPolygon(_ref(frame, "heritage"), frame, _HERITAGE)
    return _network(frame, coverage), floodplain, ExclusionIndex(coverage, (reserve,))


def _trace(route: Route, step_m: float) -> tuple[AlignmentTrace, float, float]:
    plan = route.geometry.plan
    location = EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, 0)
    _, frame = route.geometry.project.resolve(location)
    # The generated study has one offset tangent (or one tangent for Direct).
    # Reconcile only verified floating-point closure on that defined tangent
    # to its nominal ordinate before exact routing-control matching.
    tangent = plan.elements[0] if route.offset == 0 else plan.elements[4]
    along_tangent = (tangent.start_s_m <= route.s) & (route.s <= tangent.end_s_m)
    if route.s.size < 2 or route.s[0] != 0.0 or route.s[-1] != plan.domain.length_m:
        raise ValueError("Study trace requires samples over its complete canonical station domain")
    if (
        tangent.kind is not HorizontalKind.TANGENT
        or abs(tangent.heading_rad) > _PLAN_ROUNDOFF_M
        or not np.any(along_tangent)
        or np.any(np.abs(route.y[along_tangent] - route.offset) > _PLAN_ROUNDOFF_M)
    ):
        raise ValueError("Study trace requires its declared eastbound offset tangent")
    if not np.all(np.diff(route.s) <= step_m + _PLAN_ROUNDOFF_M) or not np.all(np.diff(route.x) > 0):
        raise ValueError("Study trace requires increasing eastings and its declared maximum station step")
    if step_m != route.step_m:
        raise ValueError("Trace and declared maximum station step differ")
    stations = tuple(map(float, route.s))
    samples = plan.evaluate_many(
        tuple(EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, s) for s in stations)
    )
    if any(
        abs(point.east_m - x) > _PLAN_ROUNDOFF_M or abs(point.north_m - y) > _PLAN_ROUNDOFF_M
        for point, x, y in zip(samples, route.x, route.y, strict=True)
    ):
        raise ValueError("Trace coordinates differ from the production plan")
    vertices = tuple(zip(map(float, route.x), map(float, np.where(along_tangent, route.offset, route.y)), strict=True))
    revision = RevisionRef(
        location.alignment.project_id,
        location.alignment.entity_id,
        f"{location.alignment.revision_id}-spatial-trace-{step_m.hex()}",
    )
    trace = AlignmentTrace(revision, frame, vertices, stations)
    return trace, tangent.east_m, tangent.east_m + tangent.length_m


def screen(route: Route, sampled_width_m: float, step_m: float) -> Spatial:
    """Screen one fixed-offset alternative from its sampled plan and batter width.

    Parameters
    ----------
    route : Route
        Benchmark geometry on the element-wise station mesh. The study supports
        Direct and integer absolute offsets from 250 to 900 m.
    sampled_width_m : float
        Maximum single-side daylight distance from the archived sampling method.
    step_m : float
        Upper bound on longitudinal sample spacing in canonical metres.

    Returns
    -------
    Spatial
        Complete indexed crossing evidence and the archived pricing inputs,
        with geometric observations on the uniform buffered trace proxy. The
        footprint diagnostic uses the maximum sampled width plus 5 m for access.
    """
    if type(route.offset) is not int or (route.offset and not _MIN_OFFSET_M <= abs(route.offset) <= _MAX_OFFSET_M):
        raise ValueError("Offset must be Direct or an integer absolute offset from 250 to 900 m")
    if not isfinite(sampled_width_m) or sampled_width_m <= 0 or not isfinite(step_m) or step_m <= 0:
        raise ValueError("Sampled half-width and step must be finite and positive")
    trace, tangent_start_x, tangent_end_x = _trace(route, float(step_m))
    network, floodplain, exclusions = _catalogues(trace.frame)
    inventory = network.screen(trace)
    if inventory.coverage is not Coverage.COMPLETE:
        raise ValueError("Incomplete stream inventory")
    areas: list[float] = []
    for hit in inventory.occurrences:
        area = hit.contributing_area
        total = None if area is None else area.total_area_m2
        is_direct_junction = (
            route.offset == 0 and hit.contact is ContactType.AMBIGUOUS and hit.start_xy_m == (_STREAM_X_M, 0.0)
        )
        if total is None or (hit.contact is not ContactType.TRANSVERSE and not is_direct_junction):
            raise ValueError("Missing resolved area or unsupported synthetic stream contact")
        areas.append(total / 1_000_000.0)
    if not areas:
        raise ValueError("Expected a synthetic stream contact")

    wet = trace.geometry.intersection(floodplain.extents[0].geometry)
    if wet.is_empty:
        raise ValueError("Expected synthetic floodplain exposure")
    west, _, east, _ = wet.bounds
    if west < tangent_start_x - _PLAN_ROUNDOFF_M or east > tangent_end_x + _PLAN_ROUNDOFF_M:
        raise ValueError("Study floodplain length requires exposure on the eastbound tangent")

    radius = sampled_width_m + _ACCESS_M
    footprint = FramedPolygon(
        _ref(trace.frame, f"{trace.ref.entity_id}-{trace.ref.revision_id}-{float(radius).hex()}-envelope"),
        trace.frame,
        trace.geometry.buffer(radius, quad_segs=16),
    )
    exposure = floodplain.screen(footprint)
    heritage = exclusions.assess(footprint, ExclusionContact.ANY_CONTACT)
    if exposure.coverage is not Coverage.COMPLETE or not heritage.covered:
        raise ValueError("Incomplete spatial catalogue coverage of the buffered trace")
    distance = np.hypot(np.maximum(np.abs(route.x - 4000.0) - 400.0, 0.0), np.maximum(np.abs(route.y) - 240.0, 0.0))
    reserve = float(distance.min()) - step_m / 2 - radius
    geometric_reserve = trace.geometry.distance(_HERITAGE) - radius
    return Spatial(
        float(wet.length),
        reserve,
        tuple(areas),
        tuple(hit.start.s_m for hit in inventory.occurrences),
        tuple(hit.start_xy_m for hit in inventory.occurrences),
        tuple(hit.contact for hit in inventory.occurrences),
        geometric_reserve,
        geometric_reserve - reserve,
        heritage.status,
        sum((hit.area_m2 for hit in heritage.hits), 0.0),
        sum((hit.area_m2 for hit in exposure.hits), 0.0),
    )
