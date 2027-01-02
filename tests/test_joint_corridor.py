"""Six-kilometre parallel corridor search with an independent finite Pareto oracle."""

from dataclasses import replace

from corridor_control import ASSET, FRAME, model_for, ref, round_trip, section_at
from shapely import Polygon
from test_hydraulic_screen import BASIS, EVENTS, PEAK, RULE

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor import assess_reach
from alignment_checker.formation import StationSpan
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.hydraulic_screen import screen_peak_levels
from alignment_checker.interchange import EditableAlignment
from alignment_checker.joint import CorridorControls, search_corridors
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.routes import Route, Waypoint
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.sweep import SweepSection, assess_sweep_exclusions, bound_sweep
from alignment_checker.vertical import GradeLine
from alignment_checker.waterways import DrainageNetwork, DrainageNode, DrainageReach

L = 6000
BASE = round_trip().geometry
PLAN, PROFILE, LAND, HAUL = map(ref, ("plan", "profile", "avoid", "supply"))
COST = Objective("haul", "AUD")
VOLUME = Objective("fill", "m3")
SCOPE = Scope(ref("joint6"), (PLAN, PROFILE, LAND, HAUL, RULE.ref), (COST, VOLUME))
SURVEY = FramedPolygon(ref("survey6"), FRAME, Polygon([(-1, -22), (6001, -22), (6001, 22), (-1, 22)]))
INDEX = ExclusionIndex(SURVEY, (FramedPolygon(LAND, FRAME, Polygon([(3001, -1), (3002, -1), (3002, 1), (3001, 1)])),))
NETWORK = DrainageNetwork(
    replace(BASIS, ref=ref("graph6"), stream_coverage=SURVEY),
    (DrainageNode("u", (2000, 20), (), ()), DrainageNode("d", (2000, -20), (), ())),
    (DrainageReach(ref("river6"), ((2000, 20), (2000, -20)), ((0, "u"), (1, "d"))),),
)
OFFSETS = tuple(range(-12, 13, 3))
HEIGHTS = tuple(i / 8 for i in range(4, 16))


def _route(y: int) -> Route:
    domain = replace(BASE.plan.domain, length_m=L, ref=ref(f"road-{y}"))
    plan = replace(BASE.plan, domain=domain, elements=(replace(BASE.plan.elements[0], length_m=L, north_m=y),))
    return Route(str(y), plan, (abs(y), abs(y)))


def _controls(plan: HorizontalAlignment) -> CorridorControls:
    d = plan.domain
    p = replace(BASE.project, ref=ref(f"project-{d.ref.entity_id}"), alignments=(d,))
    v = replace(
        BASE.profile,
        alignment=d.ref,
        level_model=ref(f"base-{d.ref.entity_id}"),
        plan_length_m=L,
        elements=(GradeLine("flat", 0, L, 10.5, 0),),
    )
    locks = (Waypoint(0, Approach.FROM_HIGHER_S, 0, 0, 0, 12, 0), Waypoint(L, Approach.FROM_LOWER_S, L, 0, 0, 12, 0))
    return CorridorControls(
        AlignmentGeometry(p, plan, v),
        locks,
        ProfileLimits(PROFILE, 10.5, 11.875, 0, 0, ()),
        (0, 1.375),
        seeds=tuple((h - 0.5, 0.0) for h in HEIGHTS[1:]),
    )


def _check(g: AlignmentGeometry) -> Evidence:
    key = g.profile.level_model
    y = g.plan.elements[0].north_m
    d = g.plan.domain
    road = EditableAlignment(g, StationMap(d.ref, FRAME.ref, (StationBranch("road", 0, L, 0),)))
    model = model_for(key)
    model = replace(model, rules=tuple(replace(r, stations=StationSpan(0, L, True)) for r in model.rules))
    samples = tuple(
        replace(section_at(road, s, side), trace_ref=replace(key, entity_id=f"trace-{s}-{key.entity_id}"))
        for s, side in ((0, Approach.FROM_HIGHER_S), (2000, Approach.FROM_HIGHER_S), (L, Approach.FROM_LOWER_S))
    )
    result = assess_reach(
        g,
        model,
        samples,
        zones=(),
        owner=ref("owner"),
        envelope=replace(key, entity_id=f"strip-{key.entity_id}"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )
    q = result.quantities
    assert q is not None
    edges: list[SweepSection] = []
    for e in result.evaluations:
        assert e.trace is not None
        edges.append(SweepSection(e.sample.query.location.s_m, e.trace.min_u_m, e.trace.max_u_m))
    bounds = bound_sweep(
        g.project, g.plan, q.sampled_envelope.ref, edges[0], edges[-1], area_gap_limit_m2=0, max_panels=1
    )
    land = assess_sweep_exclusions(bounds, INDEX, ExclusionContact.ANY_CONTACT).status
    crossing = replace(PEAK.crossing, graph=NETWORK.basis.ref, reach=NETWORK.reaches[0].ref, alignment=d.ref)
    peaks = tuple(
        replace(
            PEAK,
            crossing=crossing,
            event=event,
            profile=key,
            source=replace(key, entity_id=f"model-{i}-{key.entity_id}"),
            low_m=z,
            high_m=z,
        )
        for i, (event, z) in enumerate(zip(EVENTS, (9.25, 10.25 - y / 32), strict=True))
    )
    water = screen_peak_levels(
        g, NETWORK, asset=ASSET, formation=model.template.ref, criterion=RULE, events=EVENTS, evidence=peaks
    )
    mass = 2 * q.fill_m3
    supply = RuleStatus.PASS if mass <= 120000 else RuleStatus.FAIL
    cost = mass * (1 + (y / 6) ** 2)
    return Evidence(
        key,
        SCOPE.basis,
        ((LAND, land), (HAUL, supply), (RULE.ref, water.status)),
        (Interval(COST, cost, cost), Interval(VOLUME, q.fill_m3, q.fill_m3)),
    )


def test_joint_catalogue() -> None:
    """Recheck the complete product, including cheaper infeasible trials."""
    run = search_corridors(
        tuple(_route(y) for y in OFFSETS),
        SCOPE,
        _controls,
        lambda g: g.profile.elements[0].z_start_m,
        _check,
        frame=FRAME.ref,
        plan_rule=PLAN,
        profile_rule=PROFILE,
        footprint_rule=LAND,
        haul_rule=HAUL,
        max_abs_curvature_per_m=0,
        route_budget=9,
        evaluations_per_route=12,
        assessments_per_route=12,
    )
    assert run.stop is Stop.COMPLETE
    seen: dict[tuple[int, float], RevisionRef] = {}
    for attempt in run.attempts:
        y = next(y for y in OFFSETS if attempt.plan == ref(f"road-{y}"))
        vertical = attempt.vertical
        assert vertical is not None
        assert vertical.scan is not None
        assert vertical.scan.stop is Stop.COMPLETE
        for row in vertical.scan.evaluated:
            h = next(
                c.profile.elements[0].z_start_m - 10
                for c in vertical.candidates
                if c.profile.level_model == row.candidate
            )
            assert (y, h) not in seen
            assert all(item.low == item.high for item in row.values)
            seen[y, h] = row.candidate
            v = L * h * (4 + 2 * h)
            assert [item.low for item in row.values] == [v * (2 + y * y / 18), v]
            expected = (abs(y) > 3 + 2 * h, v <= 60000, 32 * h + y >= 40)
            for rule, ok in zip((LAND, HAUL, RULE.ref), expected, strict=True):
                assert dict(row.checks)[rule] is (RuleStatus.PASS if ok else RuleStatus.FAIL)
            assert row.status(SCOPE) is (RuleStatus.PASS if all(expected) else RuleStatus.FAIL)
    assert len(set(seen.values())) == 108
    assert set(seen) == {(y, h) for y in OFFSETS for h in HEIGHTS}
    assert set(run.frontier) == {seen[6, 1.125], seen[9, 1.0], seen[12, 0.875]}
