"""Sample the 8 km study with production section and quantity kernels.

The historical mesh and flat 12 m formation are retained for comparison.
The production section evaluator selects each batter from its own edge
height and clips material to first daylight. This research adapter uses the
per-section measurement kernel from `earthworks.integrate_reach` and applies
the archived trapezoidal rule to the evaluated sections. The public reach API
requires event-free rule and geometry intervals, whereas the archived mesh
can straddle profile seams and cut/fill switches. No continuous terrain or
footprint coverage is inferred from those samples.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from math import isfinite
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import NDArray
from shapely import Polygon

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.earthworks import SectionSlice, _measure
from alignment_checker.formation import (
    AssetKind,
    ComponentOperator,
    ComponentPlacement,
    ComponentSpec,
    HeightBand,
    HeightCondition,
    SectionPoint,
    SectionRequest,
    Side,
    StationSpan,
    TemplateRevision,
    TreatmentRule,
)
from alignment_checker.geometry import Approach, SampleQuery
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import (
    HeightProbe,
    QuantityScope,
    SectionModel,
    SideLeg,
    SideTreatment,
    TerrainProfile,
    evaluate_section,
    gross_area,
)

if TYPE_CHECKING:
    from examples.benchmark_geometry import Route

type Array = NDArray[np.float64]
type Surface = Callable[[Array, Array], Array]

HALF_PLATFORM_M = 6.0
SEARCH_M = 65.0
BATTER_H_PER_V = 2.5

# Numerical agreement on identical binary64 samples. These absolute
# tolerances allow arithmetic differences from evaluating heights near 100 m,
# summing areas over 8 km, and projecting a trace into the local EN frame.
POLYGON_AREA_ATOL_M2 = 1e-9
VOLUME_ATOL_M3 = 1e-7
DAYLIGHT_ATOL_M = 1e-9
FOOTPRINT_ATOL_M2 = 1e-7


@dataclass(frozen=True, slots=True)
class Quantities:
    """Gross volumes, first daylight distance and sampled footprint measures.

    The compatibility volumes use the historical unit sweep Jacobian.
    Curvature-weighted volumes apply the production offset Jacobian.
    Both sets integrate the same material polygons over the same mesh.
    Maximum daylight and sampled widths are half-widths from the centreline.
    The mean width is the total left-to-right width averaged over chainage.
    """

    cut_m3: float
    fill_m3: float
    sampled_width_m: float
    daylight_m: float
    left_daylight_m: float
    right_daylight_m: float
    mean_width_m: float
    footprint_area_m2: float
    curvature_cut_m3: float
    curvature_fill_m3: float
    max_daylight_error_m: float
    max_volume_error_m3: float
    footprint_area_error_m2: float


def _model(geometry: AlignmentGeometry) -> SectionModel:
    profile = geometry.profile
    project = profile.alignment.project_id

    def ref(name: str) -> RevisionRef:
        return RevisionRef(project, f"benchmark-{name}", "1")

    components = tuple(
        ComponentPlacement(op.value, ComponentSpec(ref(op.value), ref("schema"), op, (), (), ()), ())
        for op in (ComponentOperator.PLATFORM, ComponentOperator.BATTER)
    )
    template = TemplateRevision(ref("template"), ref("criteria"), (AssetKind.ROAD,), components)
    run = SEARCH_M - HALF_PLATFORM_M
    cut = SideTreatment(
        ref("cut-treatment"), "platform", HALF_PLATFORM_M, (SideLeg("batter", run, run / BATTER_H_PER_V, True),)
    )
    fill = SideTreatment(
        ref("fill-treatment"), "platform", HALF_PLATFORM_M, (SideLeg("batter", run, -run / BATTER_H_PER_V, True),)
    )
    probes = tuple(
        HeightProbe(ref(f"{side}-edge"), profile.level_model, offset, 0)
        for side, offset in ((Side.LEFT, HALF_PLATFORM_M), (Side.RIGHT, -HALF_PLATFORM_M))
    )
    span = StationSpan(0, geometry.plan.domain.length_m, True)
    stage = ref("stage")
    rules = tuple(
        TreatmentRule(
            ref(f"{side}-{condition}-rule"),
            template.criteria,
            "batter",
            side,
            AssetKind.ROAD,
            stage,
            span,
            probe.ref,
            profile.level_model,
            condition,
            None if condition is HeightCondition.LEVEL else HeightBand(0, None),
            None,
            1,
            treatment.ref,
        )
        for side, probe in zip((Side.LEFT, Side.RIGHT), probes, strict=True)
        for condition, treatment in (
            (HeightCondition.CUT, cut),
            (HeightCondition.FILL, fill),
            (HeightCondition.LEVEL, fill),
        )
    )
    return SectionModel(
        template,
        ref("rules"),
        stage,
        ref("case"),
        ref("policy"),
        ref("evaluator"),
        ref("tolerance"),
        (cut, fill),
        probes,
        rules,
        (),
        QuantityScope(ref("cut"), ref("in-place")),
        QuantityScope(ref("fill"), ref("placed")),
        (),
        None,
        None,
    )


def _independent_strips(
    offsets: Array, levels: Array, formation: Array, edge_index: int
) -> tuple[Array, Array, Array, Array]:
    """Independently clip linear strips at sign changes and first daylight.

    Returns first daylight, the first crossing sample, gross area, and the
    first moment of that area about the centreline, each for cut and fill
    where applicable. Offsets increase outwards on both sides.
    """
    residual = formation[:, None] - levels
    edge_sign = np.where(residual[:, edge_index] < 0, -1, 1)
    residual -= edge_sign[:, None] * np.maximum(offsets - HALF_PLATFORM_M, 0) / BATTER_H_PER_V
    crossing = residual[:, edge_index:] * edge_sign[:, None] <= 0
    if not np.all(np.any(crossing, axis=1)):
        missing = int(np.flatnonzero(~np.any(crossing, axis=1))[0])
        raise ValueError(f"No first daylight at section index {missing} within ±{SEARCH_M:g} m")
    last = edge_index + np.argmax(crossing, axis=1)
    rows = np.arange(len(formation))
    before = np.abs(residual[rows, last - 1])
    after = np.abs(residual[rows, last])
    fraction = np.divide(before, before + after, out=np.ones_like(before), where=before + after != 0)
    hit = offsets[last - 1] + fraction * (offsets[last] - offsets[last - 1])

    interval = np.arange(len(offsets) - 1)
    start, end = offsets[:-1], offsets[1:]
    start_depth = residual[:, :-1]
    end_depth = residual[:, 1:]
    active = interval < last[:, None]
    at_contact = interval == (last - 1)[:, None]
    end_depth = np.where(at_contact, 0, end_depth)
    stop = np.where(at_contact, hit[:, None], end)
    first = np.abs(start_depth)
    second = np.abs(end_depth)
    ratio = np.divide(first, first + second, out=np.zeros_like(first), where=first + second != 0)
    split = start + ratio * (stop - start)
    areas: list[Array] = []
    moments: list[Array] = []
    for sign in (-1, 1):
        height_a = np.maximum(sign * start_depth, 0)
        height_b = np.maximum(sign * end_depth, 0)
        lower = np.where(sign * start_depth < 0, split, start)
        upper = np.where(sign * end_depth < 0, split, stop)
        length = np.where(active, upper - lower, 0)
        area = length * (height_a + height_b) / 2
        moment = lower * area + length**2 * (height_a + 2 * height_b) / 6
        areas.append(area.sum(axis=1))
        moments.append(moment.sum(axis=1))
    return hit, offsets[last], np.column_stack(areas), np.column_stack(moments)


def _check_error(label: str, maximum: float, tolerance: float, offset: int) -> None:
    if maximum > tolerance:
        raise ValueError(f"Offset {offset}: {label} discrepancy {maximum:.12g} exceeds {tolerance:.12g}")


def measure(route: Route, spacing_m: float = 0.5, *, surface: Surface | None = None) -> Quantities:
    """Evaluate the 8 km section benchmark and reconcile identical-mesh totals.

    Parameters
    ----------
    route
        Production geometry and its element-wise longitudinal mesh.
    spacing_m
        Transverse terrain interval in metres, dividing the platform half-width
        and search extent exactly. The archived meshes use 0.5 and 0.25 m.
    surface
        Absolute elevation function in the local frame. Defaults to the
        archived terrain. Analytic controls supply manufactured surfaces.

    Returns
    -------
    Quantities
        Separate gross cut and fill, first daylight widths, and sampled
        footprint area. A second calculation on the same linear terrain
        support checks contact, gross areas and first moments independently.
    """
    if not isfinite(spacing_m) or not 0 < spacing_m <= HALF_PLATFORM_M:
        raise ValueError("Transverse spacing must be finite and within the platform half-width")
    edge = round(HALF_PLATFORM_M / spacing_m)
    intervals = round(SEARCH_M / spacing_m)
    if edge * spacing_m != HALF_PLATFORM_M or intervals * spacing_m != SEARCH_M:
        raise ValueError("Transverse spacing must divide both the platform half-width and search extent")

    if surface is None:
        from examples.benchmark_geometry import ground

        surface = ground

    geometry = route.geometry
    profile = geometry.profile
    model = _model(geometry)
    project = geometry.project
    if (
        route.s.ndim != 1
        or len(route.s) < 2
        or route.s[0] != 0
        or route.s[-1] != geometry.plan.domain.length_m
        or not np.all(np.diff(route.s) > 0)
    ):
        raise ValueError("Benchmark stations must increase strictly over the full geometry domain")
    locations = tuple(EngineeringLocation(profile.alignment, profile.spatial_context, float(s)) for s in route.s)
    _, frame = project.resolve(locations[0])
    samples = tuple(
        geometry.sample(
            SampleQuery(
                loc,
                profile.level_model,
                profile.kind,
                profile.component_id,
                profile.vertical_datum,
                Approach.FROM_LOWER_S if i == len(locations) - 1 else Approach.FROM_HIGHER_S,
            )
        )
        for i, loc in enumerate(locations)
    )
    x = np.asarray([sample.east_m for sample in samples], dtype=np.float64)
    y = np.asarray([sample.north_m for sample in samples], dtype=np.float64)
    heading = np.asarray([sample.heading_rad for sample in samples], dtype=np.float64)
    level = np.asarray([sample.elevation_m for sample in samples], dtype=np.float64)
    for expected, actual, tolerance in (
        (route.x, x, DAYLIGHT_ATOL_M),
        (route.y, y, DAYLIGHT_ATOL_M),
        (route.heading, heading, DAYLIGHT_ATOL_M / SEARCH_M),
        (route.z, level, DAYLIGHT_ATOL_M),
    ):
        if expected.shape != actual.shape or not np.allclose(expected, actual, atol=tolerance, rtol=0):
            raise ValueError("Benchmark samples differ from the resolved geometry")

    distance = np.arange(intervals + 1, dtype=np.float64) * spacing_m
    offsets = np.concatenate((-distance[:0:-1], distance))
    terrain_x = x[:, None] - np.sin(heading[:, None]) * offsets
    terrain_y = y[:, None] + np.cos(heading[:, None]) * offsets
    levels = np.broadcast_to(np.asarray(surface(terrain_x, terrain_y), dtype=np.float64), terrain_x.shape)
    if not np.all(np.isfinite(levels)):
        raise ValueError("Terrain ordinates must be finite")

    ground_ref = RevisionRef(project.project_id, "benchmark-terrain", "1")
    zone_ref = RevisionRef(project.project_id, "benchmark-zones", "1")
    seam_stations = {e.start_s_m for e in geometry.plan.elements[1:]}
    if not seam_stations.issubset(set(loc.s_m for loc in locations)):
        raise ValueError("Benchmark mesh must include every plan element seam")
    gross = np.empty((len(samples), 2))
    inward = np.empty_like(gross)
    outward = np.empty_like(gross)
    daylights = np.empty_like(gross)
    curvature_in = np.empty(len(samples))
    curvature_out = np.empty(len(samples))
    right_trace: list[tuple[float, float]] = []
    left_trace: list[tuple[float, float]] = []
    for i, (sample, row) in enumerate(zip(samples, levels, strict=True)):
        terrain = TerrainProfile(
            ground_ref,
            sample,
            frame,
            (tuple(SectionPoint(float(u), float(z)) for u, z in zip(offsets, row, strict=True)),),
        )
        location = sample.query.location
        request = SectionRequest(
            location,
            AssetKind.ROAD,
            profile.level_model,
            SectionPoint(0, sample.elevation_m),
            0,
            ground_ref,
            zone_ref,
            model.template.ref,
            model.rule_set,
            model.stage,
            model.operating_case,
            model.assessment_policy,
        )
        section = evaluate_section(
            project,
            request,
            terrain,
            model,
            trace_ref=RevisionRef(project.project_id, f"benchmark-section-{i}", "1"),
            zones=(),
            max_candidates=1,
        )
        if section.result.status is not RuleStatus.PASS or section.trace is None:
            issues = ", ".join(str(item.issue) for item in section.diagnostics)
            raise ValueError(f"Offset {route.offset} at station {location.s_m:g} m: {section.result.status} ({issues})")

        section_slice = SectionSlice(section.result, sample)
        values, right_xy, left_xy = _measure(section_slice, sample, POLYGON_AREA_ATOL_M2)
        conditions = (HeightCondition.CUT, HeightCondition.FILL)
        gross[i] = [gross_area(section.result, condition) for condition in conditions]
        outward[i] = [sum(value for key, value in values.items() if key.condition is c) for c in conditions]
        k_out = sample.curvature_per_m
        k_in = k_out
        inward[i] = outward[i]
        if location.s_m in seam_stations:
            before = geometry.sample(replace(sample.query, approach=Approach.FROM_LOWER_S))
            k_in = before.curvature_per_m
            if k_in != k_out:
                # The study plan is tangent-continuous. Apply the incoming
                # Jacobian at the same section, without moving its material.
                same_section = replace(sample, curvature_per_m=k_in)
                before_values, _, _ = _measure(section_slice, same_section, POLYGON_AREA_ATOL_M2)
                inward[i] = [
                    sum(value for key, value in before_values.items() if key.condition is c) for c in conditions
                ]
        curvature_in[i], curvature_out[i] = k_in, k_out
        daylights[i] = (-section.trace.min_u_m, section.trace.max_u_m)
        right_trace.append(right_xy)
        left_trace.append(left_xy)

    right, left = (
        _independent_strips(distance, ordinates, level, edge)
        for ordinates in (levels[:, : intervals + 1][:, ::-1], levels[:, intervals:])
    )
    reference_hits = np.column_stack((right[0], left[0]))
    daylight_error = float(np.max(np.abs(daylights - reference_hits)))
    _check_error("first daylight", daylight_error, DAYLIGHT_ATOL_M, route.offset)
    coarse = np.trapezoid(gross, route.s, axis=0)
    reference_area = right[2] + left[2]
    reference_gross = np.trapezoid(reference_area, route.s, axis=0)
    mesh = np.diff(route.s)[:, None]
    weighted = np.sum(mesh * (outward[:-1] + inward[1:]) / 2, axis=0)
    moment = left[3] - right[3]
    reference_out = reference_area - curvature_out[:, None] * moment
    reference_in = reference_area - curvature_in[:, None] * moment
    area_error = max(
        float(np.max(np.abs(actual - expected)))
        for actual, expected in ((gross, reference_area), (outward, reference_out), (inward, reference_in))
    )
    _check_error("section area", area_error, POLYGON_AREA_ATOL_M2, route.offset)
    reference_weighted = np.sum(mesh * (reference_out[:-1] + reference_in[1:]) / 2, axis=0)
    volume_error = float(np.max(np.abs(np.concatenate((coarse - reference_gross, weighted - reference_weighted)))))
    _check_error("gross volume", volume_error, VOLUME_ATOL_M3, route.offset)

    footprint = Polygon([*right_trace, *reversed(left_trace)])
    if not footprint.is_valid or footprint.area <= 0:
        raise ValueError(f"Offset {route.offset}: invalid sampled batter envelope")
    signed_hits = reference_hits * np.array([-1, 1])
    ref_x = x[:, None] - np.sin(heading[:, None]) * signed_hits
    ref_y = y[:, None] + np.cos(heading[:, None]) * signed_hits
    _check_error(
        "sampled footprint edges",
        float(np.max(np.abs(np.stack((right_trace, left_trace), axis=1) - np.stack((ref_x, ref_y), axis=2)))),
        DAYLIGHT_ATOL_M,
        route.offset,
    )
    # Sum shoelace areas of the strips in local frames to avoid cancellation
    # between large absolute eastings and northings around the whole ring.
    points = np.stack((ref_x, ref_y), axis=2)
    origin = points[:-1, 0]
    a = points[1:, 0] - origin
    b = points[1:, 1] - origin
    c = points[:-1, 1] - origin
    panel_area_twice = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0] + b[:, 0] * c[:, 1] - b[:, 1] * c[:, 0]
    reference_footprint = abs(float(np.sum(panel_area_twice))) / 2
    footprint_error = abs(footprint.area - reference_footprint)
    _check_error("sampled footprint area", footprint_error, FOOTPRINT_ATOL_M2, route.offset)
    return Quantities(
        cut_m3=float(coarse[0]),
        fill_m3=float(coarse[1]),
        sampled_width_m=float(max(right[1].max(), left[1].max())),
        daylight_m=float(daylights.max()),
        left_daylight_m=float(daylights[:, 1].max()),
        right_daylight_m=float(daylights[:, 0].max()),
        mean_width_m=float(np.trapezoid(daylights.sum(axis=1), route.s) / (route.s[-1] - route.s[0])),
        footprint_area_m2=float(footprint.area),
        curvature_cut_m3=float(weighted[0]),
        curvature_fill_m3=float(weighted[1]),
        max_daylight_error_m=daylight_error,
        max_volume_error_m3=volume_error,
        footprint_area_error_m2=footprint_error,
    )
