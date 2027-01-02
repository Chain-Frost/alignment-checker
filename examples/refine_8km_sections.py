"""Sweep sampled first-daylight sections on the synthetic 8 km alternatives."""

from dataclasses import dataclass
from hashlib import sha256
from math import hypot, isfinite, pi, remainder, tau

import numpy as np
from shapely import LineString, Polygon, shortest_line

from alignment_checker._validation import finite_number
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.project import SpatialContext
from alignment_checker.spatial import ExclusionContact, FramedPolygon
from examples.benchmark_decisions import BUFFER_M
from examples.benchmark_earthworks import HALF_PLATFORM_M, SEARCH_M, Array, _independent_strips
from examples.benchmark_geometry import _FRAME, HEADING_TOL_RAD, POSITION_TOL_M, Route, ground
from examples.benchmark_spatial import _ACCESS_M, _HERITAGE, _catalogues

_BATCH_SECTIONS = 256


@dataclass(frozen=True, slots=True)
class Sweep:
    """Quantities and clearance of the sampled two-sided batter footprint.

    Station and daylight half-width arrays are in metres, with both sides
    measured positively outwards. Cut and fill panel volumes in cubic metres
    are nonnegative and span adjacent stations. Both reserves subtract the
    5 m access allowance from Euclidean distance to the heritage polygon.
    The physical reserve starts at the batter footprint. The centreline
    reserve is a geometric diagnostic. The plan and level revisions bind
    panel quantities to the assessed alignment.
    """

    plan_ref: RevisionRef
    level_model: RevisionRef
    s_m: Array
    left_m: Array
    right_m: Array
    panel_cut_m3: Array
    panel_fill_m3: Array
    cut_m3: float
    fill_m3: float
    footprint: Polygon
    reserve_m: float
    centreline_reserve_m: float
    heritage_status: RuleStatus
    eligible: bool


def _bind_trace(route: Route) -> tuple[SpatialContext, Array, Array]:
    """Resolve the authoritative samples and the curvature from lower station."""
    plan, profile = route.geometry.plan, route.geometry.profile
    domain = plan.domain
    _, frame = route.geometry.project.resolve(EngineeringLocation(domain.ref, domain.spatial_context, 0.0))
    if frame != _FRAME:
        raise ValueError("Trace does not use the pinned synthetic terrain and heritage frame")
    if profile.kind is not ReferenceKind.SUBGRADE or profile.component_id != "axis":
        raise ValueError("Trace must use the subgrade axis level")

    step = finite_number(route.step_m, "Maximum station step")
    s = route.s
    if s.ndim != 1 or len(s) < 2 or step <= 0:
        raise ValueError("Trace requires a one-dimensional mesh and positive station step")
    for values in (s, route.x, route.y, route.heading, route.z):
        if values.shape != s.shape or values.dtype.kind != "f" or not np.isfinite(values).all():
            raise ValueError("Trace requires one finite set of ordinates per station")
    panel_length = np.diff(s)
    if s[0] != 0 or s[-1] != domain.length_m or np.any(panel_length <= 0):
        raise ValueError("Trace stations must increase strictly over the full canonical domain")
    if np.any(panel_length > step + POSITION_TOL_M):
        raise ValueError("Trace exceeds its declared maximum station step")

    seams = np.asarray([element.start_s_m for element in plan.elements[1:]], dtype=np.float64)
    indices = np.searchsorted(s, seams)
    if not np.array_equal(s[indices], seams):
        raise ValueError("Trace must include every horizontal element join")
    locations = tuple(EngineeringLocation(domain.ref, domain.spatial_context, float(si)) for si in s)
    points = plan.evaluate_many(locations)
    x, y, headings, k_out = np.asarray(
        [(point.east_m, point.north_m, point.heading_rad, point.curvature_per_m) for point in points], dtype=np.float64
    ).T
    z = np.fromiter(
        (profile.evaluate(point.location.s_m, point.approach).elevation_m for point in points), dtype=np.float64
    )
    for submitted, actual, tolerance in (
        (route.x, x, POSITION_TOL_M),
        (route.y, y, POSITION_TOL_M),
        (route.heading, headings, HEADING_TOL_RAD),
        (route.z, z, POSITION_TOL_M),
    ):
        if not np.allclose(submitted, actual, atol=tolerance, rtol=0):
            raise ValueError("Trace ordinates differ from the resolved geometry")

    k_in = k_out.copy()
    for index in indices:
        before = plan.evaluate(locations[index], approach=Approach.FROM_LOWER_S)
        after = points[index]
        if (
            hypot(before.east_m - after.east_m, before.north_m - after.north_m) > POSITION_TOL_M
            or abs(remainder(before.heading_rad - after.heading_rad, tau)) > HEADING_TOL_RAD
        ):
            raise ValueError("Trace requires a continuous plan at every element join")
        k_in[index] = before.curvature_per_m
    if any(
        abs(a.z_end_m - b.z_start_m) > POSITION_TOL_M
        for a, b in zip(profile.elements[:-1], profile.elements[1:], strict=True)
    ):
        raise ValueError("Trace requires continuous subgrade elevation")
    return frame, np.stack((x, y, headings, z, k_out)), k_in


def _side(xy: Array, normal: Array, z: Array, offsets: Array, edge: int) -> tuple[Array, Array, Array]:
    """Return daylight, gross section area and outward first moment for one side."""
    widths = np.empty(len(z))
    areas = np.empty((len(z), 2))
    moments = np.empty_like(areas)
    for i in range(0, len(z), _BATCH_SECTIONS):
        rows = slice(i, i + _BATCH_SECTIONS)
        east = xy[rows, 0, None] + normal[rows, 0, None] * offsets
        north = xy[rows, 1, None] + normal[rows, 1, None] * offsets
        levels = ground(east, north)
        if levels.shape != east.shape or not np.isfinite(levels).all():
            raise ValueError("Terrain requires finite ordinates across the full transverse support")
        widths[rows], _, areas[rows], moments[rows] = _independent_strips(offsets, levels, z[rows], edge)
    return widths, areas, moments


def evaluate(route: Route, spacing_m: float) -> Sweep:
    """Integrate clipped terrain strips and screen the full batter footprint.

    Parameters
    ----------
    route
        Synthetic benchmark geometry and its sampled canonical station mesh.
    spacing_m
        Transverse terrain spacing in metres, exactly dividing the formation
        half-width and the daylight search distance.

    Returns
    -------
    Sweep
        Sampled footprint, separate gross cut and fill and full-footprint
        heritage assessment. Eligibility requires at least 50 m of physical
        reserve after access and clearance of the pinned heritage exclusion.

    Notes
    -----
    Terrain is sampled in the signed plan-normal frame and interpolated
    linearly across the section. Each side uses its own cut or fill batter
    and first daylight. Station integration uses the inward endpoint
    Jacobian on each panel. The two footprint edges connect the corresponding
    daylight points by chords. This study establishes sampled evidence.
    """
    spacing = finite_number(spacing_m, "Transverse spacing")
    if not 0 < spacing <= HALF_PLATFORM_M or not isfinite(SEARCH_M / spacing):
        raise ValueError("Transverse spacing must be positive and within the platform half-width")
    edge, intervals = round(HALF_PLATFORM_M / spacing), round(SEARCH_M / spacing)
    if edge * spacing != HALF_PLATFORM_M or intervals * spacing != SEARCH_M:
        raise ValueError("Transverse spacing must divide both the platform half-width and search extent")
    frame, samples, k_in = _bind_trace(route)
    x, y, heading, z, k_out = samples
    xy = np.column_stack((x, y))
    normal = np.column_stack((-np.sin(heading), np.cos(heading)))
    offsets = np.arange(intervals + 1, dtype=np.float64) * spacing
    left, left_area, left_moment = _side(xy, normal, z, offsets, edge)
    right, right_area, right_moment = _side(xy, -normal, z, offsets, edge)

    ds = np.diff(route.s)
    start, end = k_out[:-1], k_in[1:]
    if np.any(np.maximum(np.abs(start), np.abs(end)) * ds >= pi / 2):
        raise ValueError("Refine the trace below a quarter turn per panel")
    if np.any(np.maximum(start, end) * np.maximum(left[:-1], left[1:]) >= 1) or np.any(
        np.minimum(start, end) * np.maximum(right[:-1], right[1:]) <= -1
    ):
        raise ValueError("Curvature and daylight widths require a positive offset Jacobian on each panel")
    area = left_area + right_area
    moment = left_moment - right_moment
    area_start = area[:-1] - start[:, None] * moment[:-1]
    area_end = area[1:] - end[:, None] * moment[1:]
    panels = ds[:, None] * (area_start + area_end) / 2
    totals = panels.sum(axis=0)
    if not np.isfinite(totals).all() or np.any(panels < 0):
        raise ValueError("Panel quantities must be finite and nonnegative")

    centreline = LineString(xy)
    if not centreline.is_simple:
        raise ValueError("Sampled centreline must be simple")
    left_xy, right_xy = xy + normal * left[:, None], xy - normal * right[:, None]
    footprint = Polygon(np.concatenate((right_xy, left_xy[::-1])))
    plan_ref = route.geometry.plan.domain.ref
    profile_ref = route.geometry.profile.level_model
    mesh = sha256(route.s.astype("<f8", copy=False).tobytes()).hexdigest()
    ref = RevisionRef(
        plan_ref.project_id,
        f"{plan_ref.entity_id} sampled batters",
        f"{plan_ref.revision_id}/{profile_ref.entity_id}/{profile_ref.revision_id}/{mesh}/{spacing.hex()}",
    )
    framed = FramedPolygon(ref, frame, footprint)
    _, _, exclusions = _catalogues(frame)
    heritage = exclusions.assess(framed, ExclusionContact.ANY_CONTACT)
    if not heritage.covered:
        raise ValueError("Incomplete spatial catalogue coverage of the sampled batter footprint")
    # Measure between the closest points. This preserves an exact 55 m
    # gap to a rectangle edge when the distance kernel rounds its projection.
    reserve = shortest_line(footprint, _HERITAGE).length - _ACCESS_M
    centreline_reserve = shortest_line(centreline, _HERITAGE).length - _ACCESS_M
    return Sweep(
        plan_ref=plan_ref,
        level_model=profile_ref,
        s_m=route.s.copy(),
        left_m=left,
        right_m=right,
        panel_cut_m3=panels[:, 0],
        panel_fill_m3=panels[:, 1],
        cut_m3=float(totals[0]),
        fill_m3=float(totals[1]),
        footprint=footprint,
        reserve_m=reserve,
        centreline_reserve_m=centreline_reserve,
        heritage_status=heritage.status,
        eligible=heritage.status is RuleStatus.PASS and reserve >= BUFFER_M,
    )
