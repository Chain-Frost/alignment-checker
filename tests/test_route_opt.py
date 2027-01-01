"""Check generated horizontal geometry and independently assessed trial limits."""

from dataclasses import replace
from math import atan, hypot, sin

import pytest
from corridor_control import FRAME, model_for, ref, round_trip, section_at
from shapely import Polygon

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import EngineeringLocation, RuleStatus
from alignment_checker.formation import StationSpan, ZoneCondition, ZonePredicate, ZoneScope
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalKind
from alignment_checker.route_opt import OffsetFamily, RouteProblem, RouteShape, generate_routes
from alignment_checker.routes import Waypoint, screen_routes
from alignment_checker.sections import ZoneBinding, evaluate_section
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.sweep import SweepSection, assess_sweep_exclusions, bound_sweep
from alignment_checker.vertical import GradeLine


def _box(west: float, south: float, east: float, north: float) -> Polygon:
    return Polygon([(west, south), (east, south), (east, north), (west, north)])


def _problem(*families: OffsetFamily, levels: int = 0, beam: int = 4) -> RouteProblem:
    return RouteProblem(ref("run"), FRAME.ref, (0, 0), (100, 0), families, levels, beam, 1e-9, 1e-12)


def _midpoint_y(plan: HorizontalAlignment) -> float:
    loc = EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, plan.domain.length_m * 0.5)
    return plan.evaluate(loc).north_m


def _score(plan: HorizontalAlignment) -> float:
    return (_midpoint_y(plan) - 2) ** 2


@pytest.mark.parametrize("shape", list(RouteShape))
def test_fixed_tie_ins_and_editable_mirror(shape: RouteShape) -> None:
    """Construct left/right bends with known endpoint, midpoint and turn."""
    problem = _problem(
        OffsetFamily("negative", -10, -10, shape),
        OffsetFamily("tangent", 0, 0),
        OffsetFamily("positive", 10, 10, shape),
    )
    result = generate_routes(problem, _score, _score, budget=3)
    assert result.stop is Stop.COMPLETE
    assert len(result.routes) == 3
    lengths: list[float] = []
    for alternative, offset in zip(result.routes, (-10, 10, 0), strict=True):
        plan = alternative.plan
        assert all(control.matches(plan) for control in problem.endpoint_waypoints(plan))
        assert _midpoint_y(plan) == pytest.approx(offset, rel=0, abs=1e-9)
        if offset == 0:
            assert plan.domain.length_m == 100
            assert plan.elements[0].kind is HorizontalKind.TANGENT
            continue
        lengths.append(plan.domain.length_m)
        mid_element = plan.elements[len(plan.elements) // 2]
        assert mid_element.east_m == pytest.approx(50, rel=0, abs=1e-9)
        assert mid_element.heading_rad == pytest.approx(0, rel=0, abs=1e-12)
        if shape is RouteShape.ARC:
            assert tuple(e.kind for e in plan.elements) == (HorizontalKind.ARC,) * 4
            turn = 2 * atan(10 / 50)
            radius = hypot(50, 10) / (4 * sin(turn / 2))
            assert plan.domain.length_m == pytest.approx(4 * radius * turn, rel=0, abs=1e-9)
            assert abs(plan.elements[0].start_curvature_per_m) == pytest.approx(1 / radius, rel=0, abs=1e-12)
        else:
            assert tuple(e.kind for e in plan.elements) == (HorizontalKind.CLOTHOID,) * 8
            assert plan.elements[0].start_curvature_per_m == plan.elements[-1].end_curvature_per_m == 0
            assert all(
                a.end_curvature_per_m == b.start_curvature_per_m
                for a, b in zip(plan.elements[:-1], plan.elements[1:], strict=True)
            )
    assert lengths[0] == pytest.approx(lengths[1], rel=0, abs=1e-9)


def test_matches_finite_grid_optimum() -> None:
    """Compare with exhaustive integer enumeration, then cap/refocus the beam."""
    problem = _problem(OffsetFamily("main", -8, 8), levels=3)
    oracle = {float(offset): float((offset - 2) ** 2) for offset in range(-8, 9, 2)}
    result = generate_routes(problem, _score, _score, budget=len(oracle))
    assert result.stop is Stop.COMPLETE
    assert {trial.offset_m for trial in result.trials} == set(oracle)
    for trial in result.trials:
        assert trial.refined == pytest.approx(oracle[trial.offset_m], rel=0, abs=1e-12)
    assert min(result.trials, key=lambda t: t.refined if t.refined is not None else float("inf")).offset_m == 2
    narrow = generate_routes(replace(problem, beam_width=1), _score, _score, budget=9)
    assert [trial.offset_m for trial in narrow.trials] == [-8, 8, 0, 4, 2]
    assert narrow.stop is Stop.COMPLETE
    capped = generate_routes(problem, _score, _score, budget=3)
    assert capped.stop is Stop.CAPPED
    assert capped.trials == result.trials[:3]


def test_family_order_cancellation_and_unresolved() -> None:
    """Retain missing scores and schedule families across available trials."""
    problem = _problem(OffsetFamily("right", -6, -2), OffsetFamily("left", 2, 6), levels=2)
    result = generate_routes(problem, lambda _: 0, lambda _: None, budget=2)
    assert result.stop is Stop.CAPPED
    assert [(trial.family, trial.offset_m) for trial in result.trials] == [("left", 2), ("right", -6)]
    assert not result.routes
    assert all(trial.plan is not None and trial.error is None for trial in result.trials)
    retry = generate_routes(
        replace(problem, families=tuple(reversed(problem.families))), lambda _: 0, lambda _: None, budget=2
    )
    assert result == retry
    poll = iter((False, True))
    cancelled = generate_routes(problem, _score, _score, budget=10, cancelled=lambda: next(poll))
    assert cancelled.stop is Stop.CANCELLED
    assert len(cancelled.routes) == 1
    with pytest.raises(ValueError, match="positive trial budget"):
        generate_routes(problem, _score, _score, budget=0)
    with pytest.raises(ValueError, match="disjoint"):
        _problem(OffsetFamily("a", -2, 1), OffsetFamily("b", 1, 2))
    with pytest.raises(ValueError, match="finite"):
        generate_routes(problem, _score, lambda _: float("nan"), budget=10)


def test_actual_zoned_footprint_changes_preference() -> None:
    """A wide left treatment hits a thin exclusion along the leading proxy."""
    problem = _problem(OffsetFamily("direct", 0, 0), OffsetFamily("south", -6, -6, RouteShape.ARC))
    base = round_trip()
    survey = FramedPolygon(ref("survey"), FRAME, _box(-10, -20, 110, 20))
    zone = FramedPolygon(ref("zone"), FRAME, _box(49, -1, 51, 1))
    thin = FramedPolygon(ref("thin"), FRAME, _box(50.1, 5, 50.2, 5.1))
    index = ExclusionIndex(survey, (thin,))
    geom, foot = ref("geometry"), ref("footprint")
    cost = Objective("widened left strip", "m")
    scope = Scope(ref("scope"), (geom, foot), (cost,))
    search_calls: list[HorizontalAlignment] = []
    final_calls: list[HorizontalAlignment] = []

    def treatment_and_footprint(plan: HorizontalAlignment) -> tuple[float, RuleStatus]:
        key, length = plan.domain.ref, plan.domain.length_m
        project = replace(base.geometry.project, ref=ref(f"snapshot:{key.entity_id}"), alignments=(plan.domain,))
        profile = replace(
            base.geometry.profile, alignment=key, plan_length_m=length, elements=(GradeLine("level", 0, length, 11, 0),)
        )
        geometry = replace(base.geometry, plan=plan, project=project, profile=profile)
        record = replace(
            base, geometry=geometry, stations=StationMap(key, FRAME.ref, (StationBranch("one", 0, length, 0),))
        )
        default = model_for()
        wide = replace(default.treatments[0], ref=ref("wide"), width_m=4)
        left, right = (replace(rule, stations=StationSpan(0, length, True)) for rule in default.rules)
        condition = ZoneCondition(zone.ref, FRAME.ref, ZoneScope.CENTRELINE, ZonePredicate.COVERED_BY)
        model = replace(
            default,
            treatments=(*default.treatments, wide),
            rules=(left, right, replace(left, ref=ref("widen"), priority=2, zone=condition, treatment=wide.ref)),
        )
        # The tangent traverses the known x=49 and x=51 zone events. The
        # south arcs advance monotonically and lie south of y=-1 throughout
        # this x-slab. All partitions have constant selected offset widths
        # because ground and profile are flat in this synthetic model.
        reaches = (
            ((0, 49), (49, 51), (51, 100))
            if len(plan.elements) == 1
            else tuple((element.start_s_m, element.end_s_m) for element in plan.elements)
        )
        widths: list[float] = []
        statuses: list[RuleStatus] = []
        for start, end in reaches:
            item = section_at(record, start + (end - start) * 0.5, Approach.FROM_HIGHER_S)
            section = evaluate_section(
                project,
                item.request,
                item.terrain,
                model,
                trace_ref=item.trace_ref,
                zones=(ZoneBinding(ref("zones"), zone, survey),),
                max_candidates=4,
            )
            assert section.trace is not None
            lo, hi = section.trace.min_u_m, section.trace.max_u_m
            widths.append(hi)
            bounds = bound_sweep(
                project,
                plan,
                ref(f"sweep:{key.entity_id}:{start}"),
                SweepSection(start, lo, hi),
                SweepSection(end, lo, hi),
                area_gap_limit_m2=0.04,
                max_panels=256,
            )
            statuses.append(assess_sweep_exclusions(bounds, index, ExclusionContact.ANY_CONTACT).status)
        assert RuleStatus.UNVERIFIED not in statuses
        return max(widths), RuleStatus.FAIL if RuleStatus.FAIL in statuses else RuleStatus.PASS

    def refine(plan: HorizontalAlignment) -> float:
        search_calls.append(plan)
        return treatment_and_footprint(plan)[0]

    generated = generate_routes(problem, lambda plan: plan.domain.length_m, refine, budget=2)
    assert len(search_calls) == 2
    assert [route.estimates[1] for route in generated.routes] == [6, 4]

    def assess(plan: HorizontalAlignment) -> Evidence:
        final_calls.append(plan)
        assert all(control.matches(plan) for control in problem.endpoint_waypoints(plan))
        measured, status = treatment_and_footprint(plan)
        return Evidence(plan.domain.ref, scope.basis, ((foot, status),), (Interval(cost, measured, measured),))

    def run(waypoint: Waypoint, max_curvature: float, *, missing: bool = False) -> tuple[RuleStatus, ...]:
        def recompute(plan: HorizontalAlignment) -> Evidence:
            evidence = assess(plan)
            return replace(evidence, checks=()) if missing else evidence

        scan = screen_routes(
            generated.routes,
            scope,
            recompute,
            geometry_rule=geom,
            footprint_rule=foot,
            frame=FRAME.ref,
            waypoints=(waypoint,),
            max_abs_curvature_per_m=max_curvature,
            budget=2,
        )
        return tuple(row.status(scope) for row in scan.evaluated)

    start = problem.endpoint_waypoints(generated.routes[0].plan)[0]
    assert run(start, 0.1) == (RuleStatus.FAIL, RuleStatus.PASS)
    assert final_calls == search_calls
    assert run(start, 0) == (RuleStatus.FAIL, RuleStatus.FAIL)
    assert run(replace(start, north_m=1), 0.1) == (RuleStatus.FAIL, RuleStatus.FAIL)
    assert run(start, 0.1, missing=True) == (RuleStatus.UNVERIFIED, RuleStatus.UNVERIFIED)
