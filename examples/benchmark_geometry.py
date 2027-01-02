"""Reconstruct the archived synthetic 8 km route family with production geometry.

The historical listing specifies the model and sampling. Only its immutable
result records serve as comparison data. Each vertical profile is solved from
the synthetic terrain and its prescribed constraints.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import pairwise
from math import ceil, copysign, hypot, isfinite, tan
from typing import cast

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, eye, hstack, vstack

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.pvi import VerticalIntersection, rebuild_profile
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile

type _Array = NDArray[np.float64]

OFFSETS = (-900, -750, -600, -450, -350, -300, -250, 0, 250, 300, 350, 450, 600, 750, 900)
RADIUS_M = 1000.0
CURVE_LENGTH_M = 240.0
MAX_GRADE = 0.035
MIN_K_M_PER_PCT = 40.0
FLOOR_M = 2.5

# Synthetic binary64 controls from the scale of the operations and the
# repository's analytic geometry controls. Historical comparison tolerances
# use half the printed unit plus 10 nm (or 1e-8 percentage points).
POSITION_TOL_M = 1e-8
HEADING_TOL_RAD = 1e-10
GRADE_TOL = 1e-10
GRADE_RATE_TOL_PER_M = 1e-12
FLOOR_TOL_M = 1e-7
OBJECTIVE_TOL_M = 1e-6  # Allow accumulation over roughly 425 residuals.
ROUNDING_ALLOWANCE = 1e-8

_PROJECT_ID = "synthetic 8 km benchmark"
_FRAME = SpatialContext(
    RevisionRef(_PROJECT_ID, "local EN", "1"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND
)
_REFERENCE = ReferenceKind.SUBGRADE


@dataclass(frozen=True, slots=True)
class Route:
    """Editable route with full-precision VIPs and the element-wise sampled mesh.

    Coordinates, stations, elevations and widths are in metres, headings are
    in radians and peak grade is in percentage points. Floor margins are the
    clearance above the required rise under the LP's ground convention and
    under direct evaluation of the analytic terrain, respectively.
    """

    offset: int
    geometry: AlignmentGeometry
    s: _Array
    x: _Array
    y: _Array
    heading: _Array
    z: _Array
    vip: _Array
    peak_pct: float
    step_m: float
    crossing_x: _Array
    crossing_s: _Array
    crossing_areas_km2: tuple[float, ...]
    wet_half_width_m: float
    min_floor_margin_m: float
    min_actual_margin_m: float
    min_k_m_per_pct: float
    objective_m: float


def ground(x: _Array, y: _Array) -> _Array:
    """Evaluate the prescribed analytic terrain at local EN coordinates in metres."""
    x_delta = x - 5050.0
    branch_delta = np.abs(x_delta) - 0.48 * np.maximum(y, 0.0)
    valley = 4.0 * np.exp(-np.square(x_delta / 870.0)) + 3.0 * np.exp(-np.square(branch_delta / 85.0))
    ridge = (4.5 + 0.007 * y) * np.exp(-np.square((x - 3550.0) / 360.0))
    rolling_hills = 4.0 * np.sin(x / 900.0) + 2.0 * np.sin(x / 275.0) * np.exp(-np.square((x - 2000.0) / 1700.0))
    return 100.0 + 0.001 * x + 0.002 * y + rolling_hills + ridge - valley


def _plan(offset: int) -> HorizontalAlignment:
    vertices = ((0, 0), (8000, 0))
    if offset:
        vertices = ((0, 0), (1200, 0), (3000, offset), (6000, offset), (6900, 0), (8000, 0))
    points = np.asarray(vertices, dtype=np.float64)
    legs = np.diff(points, axis=0)
    lengths = np.linalg.norm(legs, axis=1)
    directions = legs / lengths[:, None]
    headings = np.arctan2(legs[:, 1], legs[:, 0])
    turns = np.diff(headings)
    trim = (0.0, *(RADIUS_M * tan(abs(float(turn)) / 2.0) for turn in turns), 0.0)

    elements: list[HorizontalElement] = []
    station = 0.0
    for i, (length, heading) in enumerate(zip(lengths, headings, strict=True)):
        x, y = points[i] + trim[i] * directions[i]
        tangent = HorizontalElement(
            f"T{i}",
            HorizontalKind.TANGENT,
            station,
            float(length) - trim[i + 1] - trim[i],
            float(x),
            float(y),
            float(heading),
        )
        elements.append(tangent)
        station = tangent.end_s_m
        if i < turns.size:
            x, y = points[i + 1] - trim[i + 1] * directions[i]
            turn = float(turns[i])
            curvature = copysign(1.0 / RADIUS_M, turn)
            arc = HorizontalElement(
                f"A{i}",
                HorizontalKind.ARC,
                station,
                RADIUS_M * abs(turn),
                float(x),
                float(y),
                float(heading),
                curvature,
                curvature,
            )
            elements.append(arc)
            station = arc.end_s_m
    domain = AlignmentDomain(RevisionRef(_PROJECT_ID, f"offset {offset}", "1"), _FRAME.ref, station)
    return HorizontalAlignment(domain, tuple(elements), POSITION_TOL_M, HEADING_TOL_RAD)


def _mesh(plan: HorizontalAlignment, step_m: float) -> _Array:
    # Equal subdivisions within each element, with joins included once.
    spans = [
        element.start_s_m + np.linspace(0.0, element.length_m, ceil(element.length_m / step_m) + 1)[1:]
        for element in plan.elements
    ]
    return np.concatenate((np.zeros(1), *spans))


def _basis(s: _Array, stations: _Array) -> _Array:
    """Coefficients on the adjacent tangent levels, with a local parabola correction."""
    line_index = np.searchsorted(stations, s, side="right").clip(1, stations.size - 1) - 1
    fraction = (s - stations[line_index]) / (stations[line_index + 1] - stations[line_index])
    unit = np.eye(stations.size)
    line = (1.0 - fraction[:, None]) * unit[line_index] + fraction[:, None] * unit[line_index + 1]
    half = CURVE_LENGTH_M / 2.0
    overlap = np.maximum(half - np.abs(s[:, None] - stations[1:-1]), 0.0)
    grades = np.diff(unit, axis=0) / np.diff(stations)[:, None]
    return line + (np.square(overlap) / (2.0 * CURVE_LENGTH_M)) @ np.diff(grades, axis=0)


def _solve(
    stations: _Array, s: _Array, terrain: _Array, crossing_s: _Array, floor: _Array
) -> tuple[_Array, _Array, _Array, float]:
    if float(np.min(np.diff(stations))) <= CURVE_LENGTH_M:
        raise ValueError("Vertical curves overlap")
    target_s = np.unique(np.concatenate((np.arange(0.0, s[-1], 20.0), crossing_s, s[-1:])))
    target_z = np.interp(target_s, s, terrain)
    design = csr_matrix(_basis(target_s, stations))
    grades = np.diff(np.eye(stations.size), axis=0) / np.diff(stations)[:, None]
    changes = np.diff(grades, axis=0)
    grade_rows = np.vstack((grades, -grades))
    change_rows = np.vstack((changes, -changes))
    limits = np.concatenate(
        (
            np.full(len(grade_rows), MAX_GRADE),
            np.full(len(change_rows), CURVE_LENGTH_M / (100.0 * MIN_K_M_PER_PCT)),
            -floor,
        )
    )
    hard = csr_matrix(np.vstack((grade_rows, change_rows, -_basis(crossing_s, stations))))
    residual_count = target_s.size
    residual_cols = -eye(residual_count, format="csr")
    matrix = vstack(
        (
            hstack((design, residual_cols)),
            hstack((-design, residual_cols)),
            hstack((hard, csr_matrix((hard.shape[0], residual_count)))),
        ),
        format="csr",
    )
    initial, final = float(terrain[0]), float(terrain[-1])
    bounds = [(initial, initial), *([(None, None)] * (stations.size - 2)), (final, final)]
    result = linprog(
        np.concatenate((np.zeros(stations.size), np.ones(residual_count))),
        A_ub=matrix,
        b_ub=np.concatenate((target_z, -target_z, limits)),
        bounds=[*bounds, *([(0.0, None)] * residual_count)],
        method="highs",
    )
    if not result.success or result.x is None or result.fun is None:
        raise ValueError(f"Vertical benchmark LP failed: {result.message}")
    vip: _Array = np.asarray(result.x, dtype=np.float64)[: stations.size]
    return vip, target_s, target_z, float(result.fun)


def _profile(domain: AlignmentDomain, stations: _Array, vip: _Array, revision: RevisionRef) -> VerticalProfile:
    length = domain.length_m
    seed = VerticalProfile(
        domain.ref,
        domain.spatial_context,
        length,
        _FRAME.vertical_datum,
        RevisionRef(_PROJECT_ID, domain.ref.entity_id, "seed"),
        _REFERENCE,
        "axis",
        (GradeLine("Seed", 0.0, length, float(vip[0]), float((vip[-1] - vip[0]) / length)),),
    )
    intersections = tuple(
        VerticalIntersection(float(s), float(z), CURVE_LENGTH_M) for s, z in zip(stations[1:-1], vip[1:-1], strict=True)
    )
    return rebuild_profile(
        seed,
        revision,
        intersections,
        station_residual_m=POSITION_TOL_M,
        level_residual_m=POSITION_TOL_M,
    )


def _check_plan(
    plan: HorizontalAlignment,
    offset: int,
    step_m: float,
    s: _Array,
    x: _Array,
    y: _Array,
    heading: _Array,
    crossing_x: _Array,
    half_width_m: float,
) -> None:
    delta_s = np.diff(s)
    if (
        float(np.min(np.diff(x))) <= 0.0
        or float(np.min(delta_s)) <= 0.0
        or float(np.max(delta_s)) > step_m + POSITION_TOL_M
    ):
        raise ValueError("Plan mesh is unordered or exceeds the specified step")
    if max(abs(float(x[0])), abs(float(x[-1]) - 8000.0), abs(float(y[0])), abs(float(y[-1]))) > POSITION_TOL_M:
        raise ValueError("Plan missed its endpoint ties")
    if max(abs(float(heading[0])), abs(float(heading[-1]))) > HEADING_TOL_RAD:
        raise ValueError("Plan missed its endpoint headings")
    if float(np.max(np.abs(np.diff(heading)) / delta_s)) > 1.0 / RADIUS_M + GRADE_RATE_TOL_PER_M:
        raise ValueError("Plan curvature exceeds the radius limit")

    # Gate and crossings occupy aligned tangents. Inspect the elements at the
    # exact query chainages and check heading and position as well as span.
    gate_and_edges_x = np.concatenate(([600.0], crossing_x - half_width_m, crossing_x, crossing_x + half_width_m))
    for i, expected_x in enumerate(gate_and_edges_x):
        station = float(np.interp(expected_x, x, s))
        point = plan.evaluate(EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, station))
        expected_y = 0.0 if i == 0 else offset
        if (
            hypot(point.east_m - float(expected_x), point.north_m - expected_y) > POSITION_TOL_M
            or abs(point.heading_rad) > HEADING_TOL_RAD
            or point.curvature_per_m != 0.0
        ):
            raise ValueError("Plan missed the gate or crossing tangent")
    for left, right in pairwise(plan.elements):
        location = EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, right.start_s_m)
        entry = plan.evaluate(location, approach=Approach.FROM_LOWER_S)
        exit_ = plan.evaluate(location, approach=Approach.FROM_HIGHER_S)
        if (
            entry.element_id != left.element_id
            or exit_.element_id != right.element_id
            or hypot(entry.east_m - exit_.east_m, entry.north_m - exit_.north_m) > POSITION_TOL_M
            or abs(entry.heading_rad - exit_.heading_rad) > HEADING_TOL_RAD
        ):
            raise ValueError("Plan join is discontinuous")


def _elevation(profile: VerticalProfile, station: float) -> float:
    side = Approach.FROM_LOWER_S if station == profile.plan_length_m else Approach.FROM_HIGHER_S
    return profile.evaluate(station, side).elevation_m


def _check_profile(
    profile: VerticalProfile,
    stations: _Array,
    vip: _Array,
    crossing_s: _Array,
    floor: _Array,
    target_s: _Array,
    target_z: _Array,
    lp_objective: float,
) -> tuple[float, float, float, float]:
    # The evaluator and element grades provide the post-solve controls. No LP
    # constraint row or residual variable is reused here.
    if (
        max(abs(_elevation(profile, 0.0) - target_z[0]), abs(_elevation(profile, profile.plan_length_m) - target_z[-1]))
        > POSITION_TOL_M
    ):
        raise ValueError("Profile missed its end ties")
    peak_grade = max(map(abs, profile.grade_bounds()))
    if peak_grade > MAX_GRADE + GRADE_TOL:
        raise ValueError("Profile exceeds the grade limit")
    for part in profile.elements[1:]:
        lower = profile.evaluate(part.s_start_m, Approach.FROM_LOWER_S)
        higher = profile.evaluate(part.s_start_m, Approach.FROM_HIGHER_S)
        if (
            abs(lower.elevation_m - higher.elevation_m) > POSITION_TOL_M
            or abs(lower.grade_dz_ds - higher.grade_dz_ds) > GRADE_TOL
        ):
            raise ValueError("Profile join is discontinuous")
    rate_limit = 1.0 / (100.0 * MIN_K_M_PER_PCT)
    peak_rate = 0.0
    curves = tuple(element for element in profile.elements if isinstance(element, ParabolicCurve))
    if len(curves) != stations.size - 2:
        raise ValueError("Profile is missing an interior vertical curve")
    for curve, station, level in zip(curves, stations[1:-1], vip[1:-1], strict=True):
        rate = abs(curve.grade_rate_per_m)
        peak_rate = max(peak_rate, rate)
        if rate > rate_limit + GRADE_RATE_TOL_PER_M:
            raise ValueError("Profile violates minimum K")
        if (
            abs(curve.length_m - CURVE_LENGTH_M) > POSITION_TOL_M
            or abs(curve.s_start_m + curve.length_m / 2.0 - station) > POSITION_TOL_M
            or abs(curve.z_start_m + (station - curve.s_start_m) * curve.grade_start_dz_ds - level) > POSITION_TOL_M
            or abs(curve.z_end_m + (station - curve.s_end_m) * curve.grade_end_dz_ds - level) > POSITION_TOL_M
        ):
            raise ValueError("Profile missed an interior vertical intersection")
    min_k = 1.0 / (100.0 * peak_rate)
    crossing_levels = np.fromiter((_elevation(profile, float(s)) for s in crossing_s), dtype=np.float64)
    floor_margin = float(np.min(crossing_levels - floor))
    if floor_margin < -FLOOR_TOL_M:
        raise ValueError("Profile missed a crossing floor")
    targets = np.fromiter((_elevation(profile, float(s)) for s in target_s), dtype=np.float64)
    objective = float(np.sum(np.abs(targets - target_z)))
    if abs(objective - lp_objective) > OBJECTIVE_TOL_M:
        raise ValueError("Materialised profile does not preserve the LP objective")
    return peak_grade * 100.0, min_k, floor_margin, objective


def build_route(offset: int, step_m: float = 10.0, *, exact_floors: bool = False) -> Route:
    """Solve and materialise a synthetic offset route on an element-wise mesh.

    Parameters
    ----------
    offset : int
        Zero for the direct plan, otherwise a signed lateral offset between
        250 and 900 metres inclusive.
    step_m : float, default=10.0
        Maximum station step, in metres. The archive uses 10 m and its
        refinement uses 5 m. Each element is subdivided independently.
    exact_floors : bool, default=False
        Evaluate the crossing floor on the analytic terrain. The historical
        convention interpolates terrain sampled at the plan mesh stations.
        This switch leaves the LP residual objective's sampling unchanged.

    Returns
    -------
    Route
        Plan, profile, benchmark samples and checked constraint diagnostics.
    """
    if type(offset) is not int or (offset and not 250 <= abs(offset) <= 900):
        raise ValueError("Offset must be zero or an integer with magnitude from 250 to 900 m")
    if not isfinite(step_m) or step_m <= 0.0:
        raise ValueError("Station step must be finite and positive")
    plan = _plan(offset)
    domain = plan.domain
    project = ProjectSnapshot(RevisionRef(_PROJECT_ID, f"snapshot offset {offset}", "1"), (_FRAME,), (domain,))
    s = _mesh(plan, step_m)
    locations = tuple(EngineeringLocation(domain.ref, domain.spatial_context, float(si)) for si in s)
    samples = plan.evaluate_many(locations)
    x, y, heading = np.asarray(
        [(point.east_m, point.north_m, point.heading_rad) for point in samples], dtype=np.float64
    ).T
    terrain = ground(x, y)
    crossing_x = np.asarray(
        [5050.0 - 0.48 * offset, 5050.0 + 0.48 * offset] if offset > 0 else [5050.0], dtype=np.float64
    )
    crossing_areas = (8.0, 12.0) if offset > 0 else (20.0,)
    half_width = 55.0 if offset > 0 else 110.0 - 0.42 * offset
    _check_plan(plan, offset, step_m, s, x, y, heading, crossing_x, half_width)
    crossing_s = np.interp(crossing_x, x, s)
    actual_floor = ground(crossing_x, np.full_like(crossing_x, offset)) + FLOOR_M
    floor = actual_floor if exact_floors else np.interp(crossing_s, s, terrain) + FLOOR_M
    stations = np.linspace(0.0, domain.length_m, 15)
    vip, target_s, target_z, lp_objective = _solve(stations, s, terrain, crossing_s, floor)
    mode = "exact floor" if exact_floors else "interpolated floor"
    revision = RevisionRef(_PROJECT_ID, f"profile offset {offset}", f"{float(step_m).hex()} {mode}")
    profile = _profile(domain, stations, vip, revision)
    peak, min_k, floor_margin, objective = _check_profile(
        profile, stations, vip, crossing_s, floor, target_s, target_z, lp_objective
    )
    actual_margin = min(
        _elevation(profile, float(si)) - float(fi) for si, fi in zip(crossing_s, actual_floor, strict=True)
    )
    geometry = AlignmentGeometry(project, plan, profile)
    z = np.fromiter(
        (
            geometry.sample(
                SampleQuery(
                    location,
                    profile.level_model,
                    profile.kind,
                    profile.component_id,
                    profile.vertical_datum,
                    Approach.FROM_LOWER_S if location.s_m == domain.length_m else Approach.FROM_HIGHER_S,
                )
            ).elevation_m
            for location in locations
        ),
        dtype=np.float64,
    )
    return Route(
        offset,
        geometry,
        s,
        x,
        y,
        heading,
        z,
        vip,
        peak,
        step_m,
        crossing_x,
        crossing_s,
        crossing_areas,
        half_width,
        floor_margin,
        actual_margin,
        min_k,
        objective,
    )


def _compare(key: str, observed: _Array, expected: object, decimals: int, offset: int) -> float:
    try:
        reference = np.asarray(cast(ArrayLike, expected), dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid archive geometry at offset {offset}: {key}") from exc
    if reference.shape != observed.shape or not np.all(np.isfinite(reference)) or not np.all(np.isfinite(observed)):
        raise ValueError(f"Invalid shape or nonfinite archive geometry at offset {offset}: {key}")
    error = float(np.max(np.abs(observed - reference)))
    if error > 0.5 * 10.0 ** (-decimals) + ROUNDING_ALLOWANCE:
        raise ValueError(f"Archive geometry mismatch at offset {offset}: {key} error {error:.12g}")
    return error


def check_geometry(route: Route, record: Mapping[str, object]) -> dict[str, float]:
    """Check unrounded route ordinates against an immutable rounded archive row.

    Parameters
    ----------
    route : Route
        Reconstruction on the archive's default 10 m mesh.
    record : Mapping[str, object]
        Historical result row for the same route offset.

    Returns
    -------
    dict[str, float]
        Maximum absolute error for each checked field, in the field's units.

    Raises
    ------
    ValueError
        If the route, row identity, array coverage or rounding agreement fails.
    """
    if route.offset != record.get("offset") or route.step_m != 10.0:
        raise ValueError("Geometry reconciliation requires the corresponding 10 m archive row")
    selected = np.concatenate((np.arange(0, route.s.size - 1, 4), [route.s.size - 1]))
    arrays = {"s": route.s, "x": route.x, "y": route.y, "terrain": ground(route.x, route.y), "design": route.z}
    errors = {key: _compare(key, value[selected], record.get(key), 2, route.offset) for key, value in arrays.items()}
    for key, value, decimals in (
        ("vip", route.vip, 4),
        ("length", np.asarray(route.s[-1]), 2),
        ("peak", np.asarray(route.peak_pct), 3),
    ):
        errors[key] = _compare(key, value, record.get(key), decimals, route.offset)
    return errors
