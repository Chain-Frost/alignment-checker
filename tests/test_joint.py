"""Analytic joint controls with a deliberately misleading route proxy."""

from dataclasses import replace
from datetime import date
from math import atan

import pytest
from shapely import Polygon

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate, allocate_haul
from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop, reassess
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.joint import CorridorControls, JointResult, search_corridors, verify_catalogue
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
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.route_opt import OffsetFamily, RouteProblem, RouteShape, generate_routes
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.sweep import SweepSection, SweepStop, assess_sweep_exclusions, bound_sweep
from alignment_checker.vertical import GradeLine, VerticalProfile


def _ref(name: str) -> RevisionRef:
    return RevisionRef("synthetic", name, "1")


FRAME = SpatialContext(_ref("frame"), "east north", "local Z", "m", "m", DistanceBasis.GROUND)
PLAN, PROFILE, LAND, HAUL, STAGE = map(_ref, ("plan", "profile", "land", "haul", "stage"))
AUD = Objective("haul", "AUD")
SCOPE = Scope(_ref("assessment"), (PLAN, PROFILE, LAND, HAUL), (AUD,))
OK = RuleStatus.PASS
PROBLEM = RouteProblem(
    _ref("search"),
    FRAME.ref,
    (0, 0),
    (100, 0),
    tuple(OffsetFamily(str(d), d, d, RouteShape.ARC) for d in (0, -6, 8)),
    0,
    1,
    1e-9,
    1e-12,
)


def _controls(plan: HorizontalAlignment) -> CorridorControls:
    key = plan.domain.ref.entity_id
    project = ProjectSnapshot(_ref(f"snapshot-{key}"), (FRAME,), (plan.domain,))
    length = plan.domain.length_m
    profile = VerticalProfile(
        plan.domain.ref,
        FRAME.ref,
        length,
        FRAME.vertical_datum,
        _ref(f"level-{key}"),
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("level", 0, length, 11, 0),),
    )
    return CorridorControls(
        AlignmentGeometry(project, plan, profile),
        PROBLEM.endpoint_waypoints(plan),
        ProfileLimits(PROFILE, 11, 11.25, 0, 0, ()),
        (0, 0.25),
        seeds=((0.25, 0),),
    )


def _footprint(g: AlignmentGeometry, area_gap_limit_m2: float, max_panels: int) -> RuleStatus:
    survey = FramedPolygon(_ref("survey"), FRAME, Polygon([(-10, -15), (110, -15), (110, 15), (-10, 15)]))
    exclusion = FramedPolygon(_ref("avoid"), FRAME, Polygon([(49, -0.1), (51, -0.1), (51, 0.1), (49, 0.1)]))
    index = ExclusionIndex(survey, (exclusion,))
    for e in g.plan.elements:
        bounds = bound_sweep(
            g.project,
            g.plan,
            _ref(f"strip-{g.plan.domain.ref.entity_id}-{e.element_id}"),
            SweepSection(e.start_s_m, -1, 1),
            SweepSection(e.end_s_m, -1, 1),
            area_gap_limit_m2=area_gap_limit_m2,
            max_panels=max_panels,
        )
        status = assess_sweep_exclusions(bounds, index, ExclusionContact.ANY_CONTACT).status
        if status is not OK:
            return status
    return OK


def _assess(g: AlignmentGeometry, *, area_gap_limit_m2: float = 2, max_panels: int = 16) -> Evidence:
    model = g.profile.level_model
    length = g.plan.domain.length_m
    # Constant rectangular fill between vertical sides. The signed transverse
    # first moment vanishes even on the bends. Density is 2 dry t/m³.
    demand = 4 * length * (g.profile.elements[0].z_start_m - 10)
    source = _ref("data")
    cap = Capacity(None, source)
    nodes = (
        HaulNode("near", NodeKind.BORROW, Capacity(300, source)),
        HaulNode("far", NodeKind.BORROW, cap),
        HaulNode("work", NodeKind.FILL),
    )
    graph = HaulGraphRevision(
        _ref("graph"),
        FRAME.ref,
        nodes,
        tuple(HaulArc(STAGE, n, n, "work", d, "direct", source, OK, cap) for n, d in (("near", 1000), ("far", 2000))),
        tuple(NodeOperation(STAGE, n.node_id, OK, cap) for n in nodes),
    )
    material = MaterialRef(_ref("earth"), "selected")
    accounts = tuple(
        MaterialAccount(
            STAGE, n.node_id, material, MaterialState.LOOSE, source, consumption_t=demand if n.node_id == "work" else 0
        )
        for n in nodes
    )
    template = HaulPlan(
        RevisionRef(model.project_id, "haul-" + model.entity_id, model.revision_id),
        _ref("scenario"),
        graph.revision,
        source,
        (HaulStage(STAGE),),
        accounts,
    )
    financial = FinancialBasis("AUD", date(2027, 1, 1), "synthetic", "base", RoundingPolicy(2, Rounding.HALF_EVEN))
    rates = HaulAllocationRates(
        _ref("rates"),
        financial,
        tuple(HaulArcRate(n, 1, source) for n in ("near", "far")),
        graph=graph.revision,
        stage=STAGE,
    )
    result = allocate_haul(graph, template, rates, tolerance_t=1e-8, tolerance_cost=1e-6)
    assert result.status is AllocationStatus.AUDITED
    assert result.audit is not None
    assert result.cost is not None
    assert result.cost == pytest.approx(300 + 2 * (demand - 300), abs=1e-6, rel=0)
    return Evidence(
        model,
        SCOPE.basis,
        ((LAND, _footprint(g, area_gap_limit_m2, max_panels)), (HAUL, result.audit.status)),
        (Interval(AUD, result.cost, result.cost),),
    )


def _length(p: HorizontalAlignment) -> float:
    return p.domain.length_m


def test_joint() -> None:
    """Reject the short tangent. The smaller absolute detour then wins."""
    generated = generate_routes(PROBLEM, _length, _length, budget=3)
    assert len(generated.routes) == 3
    result = search_corridors(
        generated.routes,
        SCOPE,
        _controls,
        lambda g: g.profile.elements[0].z_start_m,
        _assess,
        frame=FRAME.ref,
        plan_rule=PLAN,
        profile_rule=PROFILE,
        footprint_rule=LAND,
        haul_rule=HAUL,
        max_abs_curvature_per_m=0.03,
        route_budget=3,
        evaluations_per_route=6,
        assessments_per_route=1,
    )
    assert result.stop is Stop.COMPLETE
    assert len(result.attempts) == 3
    rows: list[Evidence] = []
    for attempt in result.attempts:
        assert attempt.vertical is not None
        assert attempt.vertical.scan is not None
        rows.extend(attempt.vertical.scan.evaluated)
    assert [r.status(SCOPE) for r in rows] == [RuleStatus.FAIL, OK, OK]
    assert result.frontier == (rows[1].candidate,)
    assert rows[0].values[0].low == 500
    assert rows[0].values[0].low < rows[1].values[0].low < rows[2].values[0].low


def test_catalogue() -> None:
    """A missing rival invalidates a complete claim without revoking the winner."""
    inventory = tuple(_ref(str(i)) for i in range(6))

    def replay(ref: RevisionRef) -> Evidence:
        i = int(ref.entity_id)
        return Evidence(
            ref,
            SCOPE.basis,
            tuple((rule, OK if i >= 4 else RuleStatus.FAIL) for rule in SCOPE.required),
            (Interval(AUD, i, i),),
        )

    scan = reassess(SCOPE, inventory, replay, budget=6, seed=31)
    assert verify_catalogue(SCOPE, inventory, scan, replay)
    assert not verify_catalogue(SCOPE, inventory, replace(scan, seed=32), replay)
    foreign = (RevisionRef("elsewhere", "a", "1"),)
    assert not verify_catalogue(
        SCOPE,
        foreign,
        replace(scan, order=foreign, evaluated=(replace(scan.evaluated[0], candidate=foreign[0]),)),
        replay,
    )
    partial = reassess(SCOPE, inventory[:-1], replay, budget=6)
    assert partial.frontier == scan.frontier
    assert not verify_catalogue(SCOPE, inventory, partial, replay)
    assert not verify_catalogue(SCOPE, inventory, replace(scan, frontier=()), replay)
    uncertain = reassess(SCOPE, inventory, lambda r: replace(replay(r), checks=()), budget=6)
    assert not verify_catalogue(SCOPE, inventory, uncertain, lambda r: replace(replay(r), checks=()))


def test_rounded_join_guard() -> None:
    """Reject an ambiguous taper and partial range at a rounded element endpoint."""
    lead = HorizontalElement("lead", HorizontalKind.TANGENT, 0, 1, 0, 0, 0)
    element = HorizontalElement("end", HorizontalKind.TANGENT, 1, 0.1, 1, 0, 0)
    assert element.end_s_m - element.start_s_m != element.length_m
    plan = HorizontalAlignment(AlignmentDomain(_ref("small"), FRAME.ref, element.end_s_m), (lead, element), 0, 0)
    project = _controls(plan).baseline.project
    for start, end in ((element.start_s_m, 2), (element.start_s_m + 0.05, 1)):
        result = bound_sweep(
            project,
            plan,
            _ref("strip"),
            SweepSection(start, -1, 1),
            SweepSection(element.end_s_m, -1, end),
            area_gap_limit_m2=2,
            max_panels=16,
        )
        assert result.stop is SweepStop.NUMERICAL_LIMIT


def test_route_budget_and_missing_haul() -> None:
    """Keep incomplete calls and limit results separate from infeasibility."""
    generated = generate_routes(PROBLEM, _length, _length, budget=3)

    def incomplete(g: AlignmentGeometry) -> Evidence:
        return Evidence(g.profile.level_model, SCOPE.basis, ((LAND, OK),), (Interval(AUD, 0, 0),))

    def run(cap: int, *, cancel: bool = False, curvature: float = 0.03) -> JointResult:
        return search_corridors(
            generated.routes,
            SCOPE,
            _controls,
            lambda _: 0,
            incomplete,
            frame=FRAME.ref,
            plan_rule=PLAN,
            profile_rule=PROFILE,
            footprint_rule=LAND,
            haul_rule=HAUL,
            max_abs_curvature_per_m=curvature,
            route_budget=cap,
            evaluations_per_route=2,
            assessments_per_route=1,
            cancelled=lambda: cancel,
        )

    capped = run(1)
    assert capped.stop is Stop.CAPPED
    assert not capped.frontier
    assert len(capped.attempts) == 1
    assert run(3, cancel=True).stop is Stop.CANCELLED
    result = run(3, curvature=0)
    assert [r.geometry for r in result.attempts] == [OK, RuleStatus.FAIL, RuleStatus.FAIL]
    assert result.attempts[-1].vertical is None
    with pytest.raises(ValueError, match="Budgets"):
        run(0)
    with pytest.raises(ValueError, match="curvature"):
        run(1, cancel=True, curvature=-1)


def test_frame_collision() -> None:
    """The same revision key cannot denote two distinct coordinate systems."""
    generated = generate_routes(PROBLEM, _length, _length, budget=3)

    def controls(plan: HorizontalAlignment) -> CorridorControls:
        item = _controls(plan)
        if len(plan.elements) == 1:
            return item
        other = replace(FRAME, horizontal_crs="unrelated grid")
        project = replace(item.baseline.project, spatial_contexts=(other,))
        return replace(item, baseline=replace(item.baseline, project=project))

    def missing(g: AlignmentGeometry) -> Evidence:
        return Evidence(g.profile.level_model, SCOPE.basis, (), ())

    with pytest.raises(ValueError, match="Conflicting definitions"):
        search_corridors(
            generated.routes,
            SCOPE,
            controls,
            lambda _: 0,
            missing,
            frame=FRAME.ref,
            plan_rule=PLAN,
            profile_rule=PROFILE,
            footprint_rule=LAND,
            haul_rule=HAUL,
            max_abs_curvature_per_m=0.03,
            route_budget=3,
            evaluations_per_route=1,
            assessments_per_route=1,
        )


type Scan = dict[tuple[float, float], tuple[RuleStatus, float]]


def replay_offset_budget(offsets: tuple[float, ...], budget: int, *, refine: bool = False) -> Scan:
    """Check two independently costed levels for every plan in a bounded arc search."""
    families = tuple(OffsetFamily(f"{i:02}", d, d, RouteShape.ARC) for i, d in enumerate(offsets))
    proposals = generate_routes(replace(PROBLEM, families=families), _length, _length, budget=len(offsets))
    assert tuple(t.offset_m for t in proposals.trials) == offsets
    by_plan = {t.plan.domain.ref: t.offset_m for t in proposals.trials if t.plan is not None}
    assert len(by_plan) == len(offsets)
    levels: dict[RevisionRef, float] = {}

    def assess(g: AlignmentGeometry) -> Evidence:
        row = _assess(g, area_gap_limit_m2=0.02 if refine else 2, max_panels=128 if refine else 16)
        levels[row.candidate] = g.profile.elements[0].z_start_m
        return row

    search = search_corridors(
        proposals.routes,
        SCOPE,
        _controls,
        lambda g: g.profile.elements[0].z_start_m,
        assess,
        frame=FRAME.ref,
        plan_rule=PLAN,
        profile_rule=PROFILE,
        footprint_rule=LAND,
        haul_rule=HAUL,
        max_abs_curvature_per_m=0.03,
        route_budget=budget,
        evaluations_per_route=6,
        assessments_per_route=2,
    )
    rows: Scan = {}
    winners: set[tuple[float, float]] = set()
    for attempt in search.attempts:
        assert attempt.vertical is not None
        assert attempt.vertical.scan is not None
        offset = by_plan[attempt.plan]
        d = abs(offset)
        length = 100 if not d else 8 * ((2500 + d * d) / (4 * d)) * atan(d / 50)
        for evidence in attempt.vertical.scan.evaluated:
            value = evidence.values[0]
            assert value.low == value.high
            level = levels[evidence.candidate]
            assert value.low == pytest.approx(8 * length * (level - 10) - 300, rel=0, abs=1e-9)
            key = (offset, level)
            assert key not in rows
            rows[key] = (evidence.status(SCOPE), value.low)
            if evidence.candidate in search.frontier:
                winners.add(key)
    assert len(rows) == 2 * budget
    ranked = {key: cost for key, (status, cost) in rows.items() if status is RuleStatus.PASS}
    assert winners == ({min(ranked, key=ranked.__getitem__)} if ranked else set())
    return rows
