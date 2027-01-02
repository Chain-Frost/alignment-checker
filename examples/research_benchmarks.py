"""Run reconstructed portable controls from the engineering benchmark register."""

import argparse
import json
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, localcontext
from hashlib import sha256
from importlib.metadata import version
from itertools import batched, chain, combinations_with_replacement, islice, product
from math import copysign, cos, isfinite, pi, sin, sqrt
from pathlib import Path
from random import Random
from time import perf_counter

import numpy as np
from scipy.special import fresnel
from shapely import Polygon, geos_version_string

import alignment_checker
from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate, allocate_haul
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.corridor import SectionInput, assess_reach
from alignment_checker.criteria import Bound, Criterion, DesignBasis, Observation, Scope, Severity, Source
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
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.materials import (
    Capacity,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialRef,
    MaterialState,
    NodeKind,
    NodeOperation,
)
from alignment_checker.pricing import FinancialBasis, Rounding, RoundingPolicy
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import HeightProbe, QuantityScope, SectionModel, SideLeg, SideTreatment, TerrainProfile
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.sweep import SweepCoverage, SweepSection, SweepStop, assess_sweep_exclusions, bound_sweep
from alignment_checker.terrain import RasterGrid, RasterQuery, RasterSource, RasterSurface, RasterTile, SurfaceStatus
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile


def _box(x0: float, y0: float, x1: float, y1: float) -> Polygon:
    return Polygon(((x0, y0), (x1, y0), (x1, y1), (x0, y1)))


def _ref(entity_id: str) -> RevisionRef:
    return RevisionRef("research synthetic", entity_id, "1")


_ROAD = _ref("road")
_FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
_LEVEL = _ref("level")
_DEM = _ref("terrain")
_STAGE = _ref("build")
_DATE = date(2027, 1, 1)
_LENGTH_TOL_M = 1e-9


@dataclass(slots=True)
class _Comparison:
    unit: str
    absolute_tolerance: float
    comparisons: int = 0
    failures: int = 0
    max_absolute_delta: float | None = None
    worst_case: int | None = None
    observed: float | None = None
    expected: float | None = None

    def observe(self, case: int, observed: float | None, expected: float) -> None:
        """Keep the maximum discrepancy and reject missing and nonfinite values."""
        self.comparisons += 1
        if observed is None or not isfinite(observed) or not isfinite(expected):
            self.failures += 1
            raise _InvalidEvidence(f"Case {case}: invalid values (observed={observed}, expected={expected})")
        delta = abs(observed - expected)
        if not isfinite(delta):
            self.failures += 1
            raise _InvalidEvidence(f"Case {case}: unrepresentable delta")
        if delta > self.absolute_tolerance:
            self.failures += 1
        if self.max_absolute_delta is None or delta > self.max_absolute_delta:
            self.max_absolute_delta = delta
            self.worst_case = case
            self.observed = observed
            self.expected = expected


class _InvalidEvidence(ValueError):
    """Indicate a missing or unexpected result."""


@dataclass(slots=True)
class _Evidence:
    comparisons: dict[str, _Comparison]
    environment: dict[str, object] = field(default_factory=dict[str, object])
    error: str | None = None

    @property
    def status(self) -> str:
        """Require complete observations and all applicable comparisons to pass."""
        if self.error is not None:
            return "invalid"
        if any(metric.failures for metric in self.comparisons.values()):
            return "fail"
        return "pass"


def _tangent(length_m: float) -> tuple[ProjectSnapshot, HorizontalAlignment]:
    domain = AlignmentDomain(_ROAD, _FRAME.ref, length_m)
    element = HorizontalElement("east", HorizontalKind.TANGENT, 0, length_m, 0, 0, 0)
    return ProjectSnapshot(_ref("project"), (_FRAME,), (domain,)), HorizontalAlignment(domain, (element,), 0, 0)


def _peak_rss() -> dict[str, str | int]:
    if sys.platform != "linux":
        return {"status": "unsupported", "reason": "Linux process peak RSS is unavailable on this platform"}
    import resource

    return {"status": "measured", "kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def _station_control(count: int, evidence: _Evidence) -> None:
    snapshot, plan = _tangent(float(count - 1))
    locations = tuple(EngineeringLocation(_ROAD, _FRAME.ref, float(i)) for i in range(count))
    started = perf_counter()
    cold = plan.evaluate_many(locations)
    cold_s = perf_counter() - started
    started = perf_counter()
    repeat = plan.evaluate_many(locations)
    repeat_s = perf_counter() - started
    started = perf_counter()
    scalar = tuple(map(plan.evaluate, locations))
    scalar_s = perf_counter() - started
    started = perf_counter()
    tiled = tuple(chain.from_iterable(plan.evaluate_many(tile) for tile in batched(locations, 1_000, strict=False)))
    tiled_s = perf_counter() - started
    evidence.environment["tangent"] = {
        "elapsed_s": {"cold": cold_s, "repeat": repeat_s, "scalar": scalar_s, "tiled": tiled_s},
        "process_peak_rss": _peak_rss(),
    }
    exact = evidence.comparisons["station_mismatches"]
    for i, (location, first, again, single, tile) in enumerate(
        zip(locations, cold, repeat, scalar, tiled, strict=True)
    ):
        expected_approach = Approach.FROM_LOWER_S if i == count - 1 else Approach.FROM_HIGHER_S
        matches = (
            first == again == single == tile
            and (first.location, first.element_id, first.approach) == (location, "east", expected_approach)
            and (first.east_m, first.north_m, first.heading_rad, first.curvature_per_m) == (float(i), 0, 0, 0)
        )
        exact.observe(i, int(not matches), 0)

    length = plan.domain.length_m
    bounds = bound_sweep(
        snapshot,
        plan,
        _ref("strip"),
        SweepSection(0, -2, 2),
        SweepSection(length, -2, 2),
        area_gap_limit_m2=1e-6,
        max_panels=16,
    )
    strip = evidence.comparisons["strip_mismatches"]
    strip.observe(0, int(bounds.stop is not SweepStop.TARGET_MET), 0)
    strip.observe(1, len(bounds.panels), 1)
    evidence.comparisons["strip_gap"].observe(0, bounds.area_gap_m2, 0)
    strip_geometry_matches = False
    if len(bounds.panels) == 1:
        (panel,) = bounds.panels
        expected_strip = _box(0, -2, length, 2)
        strip_geometry_matches = (
            (panel.start_s_m, panel.end_s_m) == (0, length)
            and panel.inner is not None
            and panel.inner.geometry.equals(expected_strip)
            and panel.outer.geometry.equals(expected_strip)
        )
    strip.observe(2, int(not strip_geometry_matches), 0)
    centre = (count // 2) - 0.5
    thin = FramedPolygon(_ref("thin feature"), _FRAME, _box(centre - 0.01, 1, centre + 0.01, 1.25))
    mask = FramedPolygon(_ref("coverage"), _FRAME, _box(0, -2, length, 2))
    index = ExclusionIndex(mask, (thin,))
    for i, contact in enumerate(ExclusionContact, start=3):
        result = assess_sweep_exclusions(bounds, index, contact)
        matches = (
            result.status is RuleStatus.FAIL
            and result.coverage is SweepCoverage.COVERED
            and result.definite_hits == (thin.ref,)
        )
        strip.observe(i, int(not matches), 0)


def _vertical_control(count: int, evidence: _Evidence) -> None:
    rng = Random(702)  # noqa: S311 - reproducible synthetic cases
    z_metric, grade_metric = evidence.comparisons["elevation"], evidence.comparisons["grade"]
    with localcontext() as ctx:
        ctx.prec = 60
        for i in range(count):
            length = rng.randint(1, 800)
            s = rng.uniform(0, length)
            start, end = rng.uniform(-0.12, 0.12), rng.uniform(-0.12, 0.12)
            z0 = rng.uniform(-80, 500)
            curve = ParabolicCurve("parabola", 0, length, z0, start, end)
            z, grade = curve.ordinates_at(s)
            u, z_origin, g0, g1 = map(Decimal.from_float, (s, z0, start, end))
            rate = (g1 - g0) / Decimal(length)
            z_metric.observe(i, z, float(z_origin + g0 * u + rate * u**2 / 2))
            grade_metric.observe(i, grade, float(g0 + rate * u))


def _formation_model() -> SectionModel:
    placements = tuple(
        ComponentPlacement(op.value, ComponentSpec(_ref(op.value), _ref("schema"), op, (), (), ()), ())
        for op in (ComponentOperator.PLATFORM, ComponentOperator.BATTER)
    )
    template = TemplateRevision(_ref("template"), _ref("criteria"), (AssetKind.ROAD,), placements)
    probe = HeightProbe(_ref("probe"), _LEVEL, 0, 0)
    treatment = SideTreatment(_ref("embankment"), "platform", 2, (SideLeg("batter", 4, -2, True),))
    rules = tuple(
        TreatmentRule(
            _ref(side.value),
            template.criteria,
            "batter",
            side,
            AssetKind.ROAD,
            _STAGE,
            StationSpan(0, 100, True),
            probe.ref,
            _LEVEL,
            HeightCondition.FILL,
            HeightBand(0, None),
            None,
            1,
            treatment.ref,
        )
        for side in Side
    )
    return SectionModel(
        template,
        _ref("rules"),
        _STAGE,
        _ref("case"),
        _ref("policy"),
        _ref("method"),
        _ref("tolerance"),
        (treatment,),
        (probe,),
        rules,
        (),
        QuantityScope(_ref("cut"), _ref("bank")),
        QuantityScope(_ref("fill"), _ref("compacted")),
        (),
        None,
        None,
    )


def _prism_section(
    geometry: AlignmentGeometry, model: SectionModel, s: float, approach: Approach, h: float
) -> SectionInput:
    location = EngineeringLocation(_ROAD, _FRAME.ref, s)
    query = SampleQuery(location, _LEVEL, ReferenceKind.SUBGRADE, "axis", _FRAME.vertical_datum, approach)
    sample = geometry.sample(query)
    terrain = TerrainProfile(_DEM, sample, _FRAME, ((SectionPoint(-8, 11 - h), SectionPoint(8, 11 - h)),))
    request = SectionRequest(
        location,
        AssetKind.ROAD,
        _LEVEL,
        SectionPoint(0, 11),
        0,
        _DEM,
        _ref("zones"),
        model.template.ref,
        model.rule_set,
        _STAGE,
        model.operating_case,
        model.assessment_policy,
    )
    return SectionInput(request, terrain, _ref(f"trace-{s}"))


def _prism_control(count: int, evidence: _Evidence) -> None:
    snapshot, plan = _tangent(100)
    profile = VerticalProfile(
        _ROAD,
        _FRAME.ref,
        100,
        _FRAME.vertical_datum,
        _LEVEL,
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("level", 0, 100, 11, 0),),
    )
    geometry, model = AlignmentGeometry(snapshot, plan, profile), _formation_model()
    rng = Random(83)  # noqa: S311 - reproducible synthetic cases
    for i in range(count):
        h = rng.uniform(0.01, 1.99)
        assessment = assess_reach(
            geometry,
            model,
            (
                _prism_section(geometry, model, 45, Approach.FROM_HIGHER_S, h),
                _prism_section(geometry, model, 55, Approach.FROM_LOWER_S, h),
            ),
            zones=(),
            owner=_ref("owner"),
            envelope=_ref("envelope"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )
        reach = assessment.quantities
        if reach is None:
            raise _InvalidEvidence(f"Case {i}: no prism quantities")
        evidence.comparisons["gross_fill"].observe(i, reach.fill_m3, 10 * h * (4 + 2 * h))
        evidence.comparisons["gross_cut"].observe(i, reach.cut_m3, 0)
        evidence.comparisons["sampled_footprint"].observe(i, reach.sampled_envelope.geometry.area, 10 * (4 + 4 * h))


def _allocation_control(count: int, evidence: _Evidence) -> None:
    basis = _ref("synthetic basis")
    material = MaterialRef(_ref("material class"), "suitable")
    free = Capacity(None, basis)
    nodes = (
        HaulNode("a", NodeKind.BORROW, Capacity(5, basis)),
        HaulNode("b", NodeKind.BORROW, Capacity(6, basis)),
        HaulNode("j", NodeKind.JUNCTION),
        HaulNode("fill", NodeKind.FILL),
    )
    graph = HaulGraphRevision(
        _ref("haul graph"),
        _FRAME.ref,
        nodes,
        tuple(
            HaulArc(_STAGE, arc, origin, dest, length, "synthetic", basis, RuleStatus.PASS, free)
            for arc, origin, dest, length in (
                ("a-j", "a", "j", 2000),
                ("b-j", "b", "j", 1000),
                ("j-f", "j", "fill", 500),
            )
        ),
        tuple(NodeOperation(_STAGE, node.node_id, RuleStatus.PASS, free) for node in nodes),
    )
    financial = FinancialBasis("AUD", _DATE, "real", "fixture", RoundingPolicy(2, Rounding.HALF_EVEN))
    rng = Random(15)  # noqa: S311 - reproducible synthetic cases
    for i in range(count):
        a, b, q = rng.randint(0, 20) / 4, rng.randint(0, 20) / 4, rng.randint(1, 44) / 4
        plan = HaulPlan(
            _ref("haul plan"),
            _ref("scenario"),
            graph.revision,
            basis,
            (HaulStage(_STAGE),),
            tuple(
                MaterialAccount(
                    _STAGE, node, material, MaterialState.LOOSE, basis, consumption_t=q if node == "fill" else 0
                )
                for node in ("a", "b", "fill")
            ),
        )
        rates = HaulAllocationRates(
            _ref("rates"),
            financial,
            tuple(HaulArcRate(arc, rate, basis) for arc, rate in (("a-j", a), ("b-j", b), ("j-f", 2))),
            graph=graph.revision,
            stage=_STAGE,
        )
        result = allocate_haul(graph, plan, rates, tolerance_t=1e-9, tolerance_cost=1e-9)
        if (
            result.status is not AllocationStatus.AUDITED
            or result.audit is None
            or result.audit.status is not RuleStatus.PASS
        ):
            raise _InvalidEvidence(f"Case {i}: allocation or audit did not pass ({result.status})")
        # The entire feasible set follows from q=x+y, 0<=x<=5 and 0<=y<=6.
        # A linear objective reaches its minimum at one of the two endpoints.
        expected = min(2 * x * a + (q - x) * b + q for x in (max(0, q - 6), min(5, q)))
        evidence.comparisons["objective"].observe(i, result.cost, expected)


def _criteria_control(count: int, evidence: _Evidence) -> None:
    scope = Scope(_ROAD, _ref("scenario"), "build", "synthetic", "road")
    source = Source("synthetic", "fixture", "1", "control", "integer comparison", "synthetic")
    thresholds = range(79, 101, 3)
    bases = tuple(
        (
            lower,
            upper,
            DesignBasis(
                _ref("design basis"),
                (
                    Criterion(_ref("lower"), source, "road", "level", "m", Bound.MINIMUM, lower, Severity.HARD),
                    Criterion(_ref("upper"), source, "road", "level", "m", Bound.MAXIMUM, upper, Severity.HARD),
                ),
            ),
        )
        for lower, upper in product(thresholds, repeat=2)
    )
    cases = product(combinations_with_replacement(range(78, 104), 2), bases)
    for i, ((low, high), (lower, upper, basis)) in enumerate(islice(cases, count)):
        measured = range(low, high + 1)
        obs = Observation(_ref("measurement"), scope, "level", "m", low, high)
        report = basis.assess(scope, _DATE, (obs,))
        expected: list[RuleStatus] = []
        for outcomes in ({v >= lower for v in measured}, {v <= upper for v in measured}):
            expected.append(
                RuleStatus.UNVERIFIED
                if len(outcomes) == 2
                else RuleStatus.PASS
                if True in outcomes
                else RuleStatus.FAIL
            )
        matched = (
            [assessment.effective.status for assessment in report.results] == expected
            and bool(report.conflicts) == (lower > upper)
            and report.eligible == (lower <= upper and expected == [RuleStatus.PASS, RuleStatus.PASS])
        )
        evidence.comparisons["interval_mismatches"].observe(i, int(not matched), 0)


def _arc_control(count: int, evidence: _Evidence, *, translated: bool) -> None:
    rng = Random(601 if translated else 51)  # noqa: S311 - reproducible synthetic cases
    for i in range(count):
        start = rng.uniform(10_000, 100_000) if translated else 0.0
        length = rng.uniform(10, 200)
        k = rng.choice((-1, 1)) * rng.uniform(0.05, 1.3) / length
        s = start + length * rng.uniform(0.05, 0.95)
        offset = rng.uniform(-0.05, 0.05) / abs(k)
        turn = k * (s - start)
        east = start + (1 / k - offset) * sin(turn)
        north = 1 / k - (1 / k - offset) * cos(turn)
        arc = HorizontalElement("arc", HorizontalKind.ARC, start, length, start, 0, 0, k, k)
        elements = (HorizontalElement("lead", HorizontalKind.TANGENT, 0, start, 0, 0, 0), arc) if translated else (arc,)
        domain = AlignmentDomain(_ROAD, _FRAME.ref, arc.end_s_m)
        alignment = HorizontalAlignment(domain, elements, _LENGTH_TOL_M, 0)
        projections = alignment.inverse(
            east,
            north,
            spatial_context=_FRAME.ref,
            station_tolerance_m=_LENGTH_TOL_M,
            distance_tolerance_m=_LENGTH_TOL_M,
        )
        if len(projections) != 1 or projections[0].sample.element_id != "arc":
            raise _InvalidEvidence(f"Case {i}: expected one projection onto the arc, obtained {projections}")
        (foot,) = projections
        evidence.comparisons["projection_station"].observe(i, foot.sample.location.s_m, s)
        evidence.comparisons["signed_left_offset"].observe(i, foot.left_offset_m, offset)


def _circle_control(count: int, evidence: _Evidence) -> None:
    _arc_control(count, evidence, translated=False)


def _translated_arc_control(count: int, evidence: _Evidence) -> None:
    _arc_control(count, evidence, translated=True)


def _transition_control(count: int, evidence: _Evidence) -> None:
    rng = Random(51)  # noqa: S311 - reproducible synthetic cases
    for i in range(count):
        length = rng.uniform(10, 200)
        k_end = rng.choice((-1, 1)) * rng.uniform(0.05, 1.3) / length
        s = rng.uniform(0, length)
        arc = HorizontalElement("transition", HorizontalKind.CLOTHOID, 0, length, 0, 0, 0, 0, k_end)
        plan = HorizontalAlignment(AlignmentDomain(_ROAD, _FRAME.ref, length), (arc,), 0, 0)
        sample = plan.evaluate(EngineeringLocation(_ROAD, _FRAME.ref, s))
        scale = sqrt(pi * length / abs(k_end))
        sine_integral, cosine_integral = fresnel(s / scale)
        expected_east = scale * float(cosine_integral)
        expected_north = copysign(scale * float(sine_integral), k_end)
        evidence.comparisons["east"].observe(i, sample.east_m, expected_east)
        evidence.comparisons["north"].observe(i, sample.north_m, expected_north)


def _raster_control(count: int, evidence: _Evidence) -> None:
    grid = RasterGrid(32, 42, (100, 200), (2, 1), (1, -2))
    source = RasterSource(_DEM, "terrain", "baseline", "existing", "analytic plane", "synthetic")

    def plane(column: float, row: float) -> tuple[float, float, float]:
        x, y = 100 + 2 * column + row, 200 + column - 2 * row
        return x, y, 2 * x + 3 * y + 10

    tiles: list[RasterTile] = []
    for start, stop in ((0, 21), (21, 42)):
        data = np.array(
            [[plane(col, row)[2] for col in range(start, stop)] for row in range(grid.rows)], dtype=np.float64
        )
        tiles.append(RasterTile(_ref(f"tile-{start}"), 0, start, data, np.ones(data.shape, dtype=np.bool_)))
    surface = RasterSurface(source, _FRAME, grid, tuple(tiles))
    rng = Random(73)  # noqa: S311 - reproducible synthetic cases
    for i in range(count):
        x, y, expected = plane(rng.uniform(0, 41), rng.uniform(0, 31))
        sample = surface.sample(RasterQuery(source.ref, _FRAME, (x, y), "baseline", "existing"))
        if sample.status is not SurfaceStatus.VALUE:
            raise _InvalidEvidence(f"Case {i}: no raster value ({sample.reason})")
        evidence.comparisons["plane_elevation"].observe(i, sample.elevation_m, expected)


def _polygon_control(count: int, evidence: _Evidence) -> None:
    cells = tuple((x, y, _ref(f"cell-{x}-{y}")) for x, y in product(range(20), repeat=2))
    mask = FramedPolygon(_ref("coverage"), _FRAME, _box(-5, -5, 25, 25))
    index = ExclusionIndex(mask, tuple(FramedPolygon(ref, _FRAME, _box(x, y, x + 1, y + 1)) for x, y, ref in cells))
    rng = Random(73)  # noqa: S311 - reproducible synthetic cases
    for i in range(count):
        x0, y0 = rng.randint(-12, 80) / 4, rng.randint(-12, 80) / 4
        x1, y1 = x0 + rng.randint(1, 20) / 4, y0 + rng.randint(1, 20) / 4
        footprint = FramedPolygon(_ref("footprint"), _FRAME, _box(x0, y0, x1, y1))
        touch: dict[RevisionRef, float] = {}
        for x, y, ref in cells:
            dx = min(x1, x + 1) - max(x0, x)
            dy = min(y1, y + 1) - max(y0, y)
            if dx >= 0 and dy >= 0:
                touch[ref] = dx * dy
        positive = {ref: area for ref, area in touch.items() if area > 0}
        for policy, expected in ((ExclusionContact.ANY_CONTACT, touch), (ExclusionContact.POSITIVE_AREA, positive)):
            result = index.assess(footprint, policy)
            matches = (
                {hit.exclusion: hit.area_m2 for hit in result.hits} == expected
                and len(result.hits) == len(expected)
                and result.covered
                and result.status is (RuleStatus.FAIL if expected else RuleStatus.PASS)
            )
            evidence.comparisons["contact_mismatches"].observe(i, int(not matches), 0)


@dataclass(frozen=True, slots=True)
class _Control:
    cases: int
    seed: int | None
    run: Callable[[int, _Evidence], None]
    metrics: tuple[tuple[str, str, float], ...]
    comparisons_per_case: int = 1
    fixed_comparisons: tuple[tuple[str, int], ...] = ()


_CONTROLS = {
    "tangent": _Control(
        100_000,
        None,
        _station_control,
        (("station_mismatches", "count", 0), ("strip_mismatches", "count", 0), ("strip_gap", "m²", 0)),
        fixed_comparisons=(("strip_mismatches", 5), ("strip_gap", 1)),
    ),
    "vertical": _Control(
        10_000,
        702,
        _vertical_control,
        (("elevation", "m", 1e-12), ("grade", "m/m", 1e-15)),
    ),
    "prism": _Control(
        1_500,
        83,
        _prism_control,
        (("gross_fill", "m³", 1e-9), ("gross_cut", "m³", 0), ("sampled_footprint", "m²", 1e-9)),
    ),
    "allocation": _Control(200, 15, _allocation_control, (("objective", "AUD", 1e-9),)),
    "criteria": _Control(22_464, None, _criteria_control, (("interval_mismatches", "count", 0),)),
    "circle": _Control(
        6_000,
        51,
        _circle_control,
        (("projection_station", "m", _LENGTH_TOL_M), ("signed_left_offset", "m", _LENGTH_TOL_M)),
    ),
    "translated-arc": _Control(
        10_000,
        601,
        _translated_arc_control,
        (("projection_station", "m", _LENGTH_TOL_M), ("signed_left_offset", "m", _LENGTH_TOL_M)),
    ),
    "transition": _Control(
        200,
        51,
        _transition_control,
        (("east", "m", _LENGTH_TOL_M), ("north", "m", _LENGTH_TOL_M)),
    ),
    "raster": _Control(10_000, 73, _raster_control, (("plane_elevation", "m", _LENGTH_TOL_M),)),
    "polygon": _Control(500, 73, _polygon_control, (("contact_mismatches", "count", 0),), comparisons_per_case=2),
}


def _source_metadata(source: Path) -> dict[str, object]:
    # A repository root from the loaded package's path identifies the actual code checkout.
    git = shutil.which("git")
    if git is None:
        return {"status": "unavailable", "reason": "Git executable not found"}
    try:
        git_prefix = [git, "-C", str(source.parent)]
        subprocess.run(  # noqa: S603
            [*git_prefix, "ls-files", "--error-unmatch", "--", source.name],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        head = subprocess.run(  # noqa: S603
            [*git_prefix, "rev-parse", "HEAD"], check=True, capture_output=True, text=True, timeout=10
        )
        state = subprocess.run(  # noqa: S603
            [*git_prefix, "status", "--porcelain"], check=True, capture_output=True, text=True, timeout=10
        )
        return {"status": "recorded", "commit": head.stdout.strip(), "dirty": bool(state.stdout)}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "unavailable", "reason": f"Cannot read checkout revision ({type(exc).__name__})"}


def _metadata() -> dict[str, object]:
    module_path = alignment_checker.__file__
    return {
        "python": {"implementation": platform.python_implementation(), "version": platform.python_version()},
        "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine()},
        "dependencies": {
            **{pkg: version(pkg) for pkg in ("alignment-checker", "numpy", "scipy", "shapely")},
            "geos": geos_version_string,
        },
        "source": _source_metadata(Path(module_path)) if module_path else {"status": "unavailable"},
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }


def _run_control(name: str, count: int) -> tuple[dict[str, object], dict[str, object]]:
    control = _CONTROLS[name]
    evidence = _Evidence({metric: _Comparison(unit, tolerance) for metric, unit, tolerance in control.metrics})
    try:
        control.run(count, evidence)
    except (ArithmeticError, RuntimeError, TypeError, ValueError) as exc:
        evidence.error = f"{type(exc).__name__}: {exc}"
    if evidence.error is None:
        fixed_counts = dict(control.fixed_comparisons)
        incomplete: list[str] = []
        for metric, comparison in evidence.comparisons.items():
            expected_count = fixed_counts.get(metric, count * control.comparisons_per_case)
            if comparison.comparisons != expected_count:
                incomplete.append(f"{metric}: expected {expected_count} comparisons, recorded {comparison.comparisons}")
        if incomplete:
            evidence.error = ", ".join(incomplete)
    record: dict[str, object] = {
        "cases_requested": count,
        "full_case_count": control.cases,
        "seed": control.seed,
        "status": evidence.status,
        "comparisons": {key: asdict(comparison) for key, comparison in evidence.comparisons.items()},
        "error": evidence.error,
    }
    return record, evidence.environment


def main(argv: Sequence[str] | None = None) -> int:
    """Run the selected controls and write one UTF-8-ready JSON report to stdout.

    Parameters
    ----------
    argv : sequence of str or None
        Arguments excluding the executable. Use the process arguments when
        omitted. Select one control with --control to override its case count.

    Returns
    -------
    int
        Zero when every selected comparison passes, one for invalid or failing
        evidence. The command-line parser exits with two for invalid arguments.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", choices=tuple(_CONTROLS), help="execute only the named control")
    parser.add_argument(
        "--cases", type=int, help="use a deterministic prefix, or a shorter fixture for the tangent control"
    )
    args = parser.parse_args(argv)
    selected = (str(args.control),) if args.control is not None else tuple(_CONTROLS)
    count_override: int | None = args.cases
    if count_override is not None:
        if len(selected) != 1:
            parser.error("--cases requires --control")
        name = selected[0]
        minimum = 2 if name == "tangent" else 1
        if not minimum <= count_override <= _CONTROLS[name].cases:
            parser.error(f"--cases must be between {minimum} and {_CONTROLS[name].cases} for {name}")

    numerical: dict[str, dict[str, object]] = {}
    performance: dict[str, object] = {}
    for name in selected:
        numerical[name], environment = _run_control(name, count_override or _CONTROLS[name].cases)
        performance.update(environment)
    passed = all(record["status"] == "pass" for record in numerical.values())
    report = {
        "schema_version": 1,
        "provenance": "RECONSTRUCTED",
        "status": "pass" if passed else "fail",
        "metadata": _metadata(),
        "numerical": numerical,
        "performance": performance,
    }
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
