"""Rebuild a six-kilometre local design after survey and station changes."""

from dataclasses import replace
from fractions import Fraction as F
from itertools import pairwise, product
from math import pi

import numpy as np
import pytest
from shapely import MultiPolygon, Polygon
from test_local_plan import PT, RUN, _bend  # pyright: ignore[reportPrivateUsage]
from test_terrain import FRAME, SOURCE

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.basins import RoutingRaster
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.drainage_update import DrainageInputs, rescreen_drainage
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.local_plan import LocalPlanOption, LocalPlanProblem, scan_local_plan
from alignment_checker.local_vertical import LocalInterval, LocalSearch, search_local_profiles
from alignment_checker.profile_search import LevelLock, ProfileLimits
from alignment_checker.project import ProjectSnapshot
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain import Cell, RasterGrid, RasterSurface, RasterTile
from alignment_checker.terrain_hierarchy import SurveyLayer, assign_terrain
from alignment_checker.vertical import GradeLine, VerticalProfile
from alignment_checker.waterways import AlignmentTrace, DrainageBasis, DrainageNode, DrainageReach


def ref(name: str) -> RevisionRef:
    """Use a synthetic ground-metre frame and local vertical datum."""
    return RevisionRef("P", name, "1")


def rectangle(a: int, b: int, x: int, y: int) -> Polygon:
    """Build a rectangular support with independent limits."""
    return Polygon(((a, b), (x, b), (x, y), (a, y)))


WEST = rectangle(512, -2, 1536, 2)
NORTH = rectangle(3098, 588, 3102, 1612)
WORK = FramedPolygon(ref("work"), FRAME, MultiPolygon((WEST, NORTH)))
CATCH = FramedPolygon(ref("inventory"), FRAME, rectangle(-100, -600, 4500, 3500))
PLAN = _bend()
OFFSETS = ((0, 0.5, 1), (0, 1, 1.5))
VOLUME = Objective("window fill", "m3")


def drainage(plan: HorizontalAlignment, exit_m: float) -> DrainageInputs:
    """Use exact straight portions and a chord inside a certified stream-free bend."""
    end = plan.domain.length_m
    trace = AlignmentTrace(
        plan.domain.ref, FRAME, ((0, 0), (2800, 0), (3100, 300), (3100, 3100 - 50 * pi)), (0, 2800, exit_m, end)
    )
    basis = DrainageBasis(
        ref("graph"),
        ref("stage"),
        ref("scenario"),
        ref("basin terrain"),
        ref("conditioning"),
        ref("d8"),
        ref("area"),
        CATCH,
    )
    xy = (((1024, 550), (1024, 0), (1024, -550)), ((2062, 1100), (3100, 1100), (4138, 1100)))
    cells = (((1, 0), (2, 0), (3, 0)), ((0, 1), (0, 2), (0, 3)))
    nodes = tuple(DrainageNode(f"{i}-{j}", p, (), ()) for i, reach in enumerate(xy) for j, p in enumerate(reach))
    streams = tuple(
        DrainageReach(ref(f"stream-{i}"), reach, tuple((j, f"{i}-{j}") for j in range(3))) for i, reach in enumerate(xy)
    )
    controls = tuple((f"{i}-{j}", p) for i, reach in enumerate(cells) for j, p in enumerate(reach))
    directions: dict[Cell, Cell | None] = {
        p: reach[j + 1] if j < 2 else None for reach in cells for j, p in enumerate(reach)
    }
    closed = frozenset(
        (s, (r, c))
        for r, c in directions
        for i, j in product((-1, 0, 1), repeat=2)
        if (s := (r + i, c + j)) not in directions
    )
    raster = RoutingRaster(
        ref("direction"),
        ref("inflow review"),
        basis,
        RasterGrid(4, 4, (1024, 1100), (1038, 0), (0, -550)),
        directions,
        closed,
    )
    return DrainageInputs(trace, raster, nodes, streams, controls)


def layer(name: str, mask: FramedPolygon, grid: RasterGrid, z: float) -> SurveyLayer:
    """Declare one constant ground surface."""
    shape = grid.rows, grid.columns
    tile = RasterTile(ref(name + " tile"), 0, 0, np.full(shape, z, dtype=np.float64), np.ones(shape, dtype=bool))
    return SurveyLayer(RasterSurface(replace(SOURCE, ref=ref(name)), FRAME, grid, (tile,)), mask)


def study(plan: HorizontalAlignment, exit_m: float, detailed: bool) -> LocalSearch:
    """Evaluate nine profile pairs on this plan with one fixed middle element."""
    update = rescreen_drainage(drainage(PLAN, 3200 + 50 * pi), drainage(plan, exit_m))
    assert update.areas_complete
    assert len(update.reassess) == 2
    first, second = update.current.occurrences
    for site in (first, second):
        assert site.contributing_area is not None
        assert site.contributing_area.total_area_m2 == 1141800
    x, y = first.start.s_m, second.start.s_m
    assert x == 1024
    assert y == pytest.approx(exit_m + 800, abs=PT, rel=0)
    domain = plan.domain
    name = domain.ref.entity_id + domain.ref.revision_id
    project = ProjectSnapshot(ref("snapshot" + name), (FRAME,), (domain,))
    bounds = (0.0, x - 512, x + 512, y - 512, y + 512, domain.length_m)
    profile = VerticalProfile(
        domain.ref,
        FRAME.ref,
        domain.length_m,
        FRAME.vertical_datum,
        ref("profile" + name),
        ReferenceKind.SUBGRADE,
        "axis",
        tuple(GradeLine(f"segment-{i}", a, b, 11, 0) for i, (a, b) in enumerate(pairwise(bounds))),
    )
    geometry = AlignmentGeometry(project, plan, profile)
    intervals = tuple(LocalInterval(s - 512, s + 512, values) for s, values in zip((x, y), OFFSETS, strict=True))
    lock = LevelLock(2500, Approach.FROM_HIGHER_S, 11, 0)
    limits = ProfileLimits(ref("geometry"), 10, 13, 0.01, 0.001, (lock,))
    coarse = layer("regional", WORK, RasterGrid(4, 5, (0, -256), (1024, 0), (0, 1024)), 10)
    survey = layer(
        "survey", FramedPolygon(ref("west"), FRAME, WEST), RasterGrid(3, 513, (512, -2), (2, 0), (0, 2)), 10.5
    )
    terrain = assign_terrain(
        ref(f"terrain-{detailed}"),
        WORK,
        (survey, coarse) if detailed else (coarse,),
        scenario="baseline",
        stage="existing",
    )
    assert terrain.covered
    ground = tuple(terrain.samples(point)[0].elevation_m for point in ((1024, 0), (3100, 1100)))
    rule = ref("minimum levels")
    scope = Scope(ref(f"study-{name}-{detailed}"), (limits.rule, rule), (VOLUME,))

    def assess(candidate: AlignmentGeometry) -> Evidence:
        z = candidate.profile
        assert z.elements[0] == profile.elements[0]
        assert profile.elements[2] in z.elements
        assert z.elements[-1] == profile.elements[-1]
        valid = all(z.evaluate(s, Approach.FROM_HIGHER_S).elevation_m >= level for s, level in ((x, 11.5), (y, 12.5)))
        volume = F(0)
        for window, rl in zip(intervals, ground, strict=True):
            assert rl is not None
            for e in z.elements:
                a, b = e.s_start_m, e.s_end_m
                if window.start_m <= a and b <= window.end_m:
                    mid = z.evaluate((a + b) / 2, Approach.FROM_HIGHER_S).elevation_m
                    volume += 4 * (F(b) - F(a)) * (F(e.z_start_m) + 4 * F(mid) + F(e.z_end_m) - 6 * F(rl)) / 6
        return Evidence(
            z.level_model,
            scope.basis,
            ((rule, RuleStatus.PASS if valid else RuleStatus.FAIL),),
            (Interval(VOLUME, float(volume), float(volume)),),
        )

    return search_local_profiles(geometry, intervals, limits, scope, assess, budget=9)


def test_refinement() -> None:
    """Compare analytic lifts and changed survey quantities across all six studies."""
    plans = scan_local_plan(
        LocalPlanProblem(PLAN, RUN, 2800, 3200 + 50 * pi, 0.02, 10),
        tuple(LocalPlanOption(str(r), (r,)) for r in (80, 100, 120)),
        budget=3,
    )
    assert len(plans.verified) == 3
    for row, radius in zip(plans.verified, (80, 100, 120), strict=True):
        assert row.plan is not None
        assert row.revised_end_s_m is not None
        assert row.downstream_shift_m == pytest.approx((radius - 100) * (pi / 2 - 2), abs=PT, rel=0)
        for detailed in (False, True):
            result = study(row.plan, row.revised_end_s_m, detailed)
            assert result.scan.stop is Stop.COMPLETE
            for (a, b), trial, e in zip(product(*OFFSETS), result.trials, result.scan.evaluated, strict=True):
                expected = 8192 - 2048 * detailed + 2048 * (a + b)
                assert e.values[0].low == e.values[0].high == expected
                assert e.status(result.scan.scope) is (RuleStatus.PASS if a >= 0.5 and b >= 1.5 else RuleStatus.FAIL)
                assert (trial.revision in result.scan.frontier) == ((a, b) == (0.5, 1.5))


def test_shared_strip() -> None:
    """Use a second triangulated excavation control to audit the trench ledger."""
    from corridor_control import FRAME as local_frame
    from corridor_control import ref as local_ref
    from test_stripping import ROCK, SOIL
    from test_trench_balance import GROSS, run, strip

    from alignment_checker.geology import GeologicalLayer, GeologicalSurface, classify_geology
    from alignment_checker.stripping import GroundClass
    from alignment_checker.survey_volumes import GrossMeasures

    def plane(name: RevisionRef, start: float, end: float) -> GeologicalSurface:
        a, b, c, d = (0, 0, start), (8, 0, end), (8, 4, end), (0, 4, start)
        return GeologicalSurface(name, local_frame, ((a, b, c), (a, c, d)))

    w = strip()
    assert w.trench is not None
    assert w.cover is not None
    ground = plane(w.trench.source, 13, 11)
    road = plane(w.cover.source, 12, 12)
    floor = plane(local_ref("floor"), 9.625, 9.5)
    layers = (GeologicalLayer(plane(local_ref("competent base"), 8, 7), SOIL, GroundClass.COMPETENT),)

    def measure(surface: GeologicalSurface, expected: GrossMeasures) -> F:
        balance = classify_geology(
            ground,
            surface,
            layers,
            gross=expected,
            approval=local_ref("approved " + surface.ref.entity_id),
            fill=ROCK,
            replacement=ROCK,
        )
        assert balance.replacement_m3 == 0
        return sum((r.bank_m3 for r in balance.removals), F(0))

    common = measure(road, GROSS)
    total = measure(floor, GrossMeasures(F(32), F(78), F(0)))
    ledger = run(w)
    assert total - common == ledger.additional_cut_m3 == 70
    assert total + GROSS.fill_m3 - common - ledger.displaced_m3 == ledger.compacted_m3 == 43
