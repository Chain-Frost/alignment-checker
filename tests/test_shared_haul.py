"""Check joint dry-mass allocation, shared capacities and independent replay."""

from dataclasses import replace
from datetime import date

import pytest
from corridor_control import ref

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate
from alignment_checker.contracts import RuleStatus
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
    audit_haul_plan,
)
from alignment_checker.pricing import FinancialBasis, Rounding, RoundingPolicy
from alignment_checker.shared_haul import SharedHaulClass, SharedHaulResult, allocate_shared_haul

_STAGE = ref("stage")
_EVIDENCE = ref("approval")
_FREE = Capacity(None, _EVIDENCE)
_STATE = MaterialState.LOOSE
_ROCK = MaterialRef(ref("rock"), "rock")
_SOIL = MaterialRef(ref("soil"), "soil")
_TOL = 1e-9
_FINANCIAL = FinancialBasis("AUD", date(2027, 1, 1), "real", "fixture", RoundingPolicy(2, Rounding.HALF_EVEN))
_NODES = (
    HaulNode("rock-cut", NodeKind.EXCAVATION),
    HaulNode("soil-cut", NodeKind.EXCAVATION),
    HaulNode("entry", NodeKind.JUNCTION),
    HaulNode("exit", NodeKind.JUNCTION),
    HaulNode("rock-fill", NodeKind.FILL),
    HaulNode("soil-fill", NodeKind.FILL),
)
_ARCS = tuple(
    HaulArc(_STAGE, arc, origin, destination, length, "surveyed", _EVIDENCE, RuleStatus.PASS, capacity)
    for arc, origin, destination, length, capacity in (
        ("rock-entry", "rock-cut", "entry", 1000, _FREE),
        ("soil-entry", "soil-cut", "entry", 1000, _FREE),
        ("shared", "entry", "exit", 1000, Capacity(8, _EVIDENCE)),
        ("rock-exit", "exit", "rock-fill", 1000, _FREE),
        ("soil-exit", "exit", "soil-fill", 1000, _FREE),
        ("rock-detour", "rock-cut", "rock-fill", 4000, _FREE),
        ("soil-detour", "soil-cut", "soil-fill", 8000, _FREE),
    )
)
_GRAPH = HaulGraphRevision(
    ref("graph"),
    ref("frame"),
    _NODES,
    _ARCS,
    tuple(NodeOperation(_STAGE, node.node_id, RuleStatus.PASS, _FREE) for node in _NODES),
)
_PLAN = HaulPlan(
    ref("plan"),
    ref("scenario"),
    _GRAPH.revision,
    _EVIDENCE,
    (HaulStage(_STAGE),),
    (
        MaterialAccount(_STAGE, "rock-cut", _ROCK, _STATE, _EVIDENCE, production_t=6),
        MaterialAccount(_STAGE, "rock-fill", _ROCK, _STATE, _EVIDENCE, consumption_t=6),
        MaterialAccount(_STAGE, "soil-cut", _SOIL, _STATE, _EVIDENCE, production_t=6),
        MaterialAccount(_STAGE, "soil-fill", _SOIL, _STATE, _EVIDENCE, consumption_t=6),
    ),
)


def _inventory(material: MaterialRef, arc_ids: tuple[str, ...]) -> SharedHaulClass:
    return SharedHaulClass(
        material, _STATE, arc_ids, _EVIDENCE, graph=_GRAPH.revision, stage=_STAGE, scenario=_PLAN.scenario
    )


_CLASSES = (
    _inventory(_ROCK, ("rock-entry", "shared", "rock-exit", "rock-detour")),
    _inventory(_SOIL, ("soil-entry", "shared", "soil-exit", "soil-detour")),
)


def _rates(graph: HaulGraphRevision) -> HaulAllocationRates:
    return HaulAllocationRates(
        ref("rates"),
        _FINANCIAL,
        tuple(HaulArcRate(arc.arc_id, 1, _EVIDENCE) for arc in graph.arcs),
        graph=graph.revision,
        stage=_STAGE,
    )


def _solve(
    graph: HaulGraphRevision = _GRAPH,
    template: HaulPlan = _PLAN,
    classes: tuple[SharedHaulClass, ...] = _CLASSES,
    rates: HaulAllocationRates | None = None,
) -> SharedHaulResult:
    return allocate_shared_haul(graph, template, rates or _rates(graph), classes, tolerance_t=_TOL, tolerance_cost=_TOL)


@pytest.mark.parametrize("limited_junction", [False, True])
def test_joint_optimum_at_shared_bottleneck(*, limited_junction: bool) -> None:
    """Use the 8 t bottleneck first for soil, which has the dearer detour."""
    graph = _GRAPH
    if limited_junction:
        graph = replace(
            graph,
            arcs=tuple(replace(arc, capacity=_FREE) if arc.arc_id == "shared" else arc for arc in graph.arcs),
            operations=tuple(
                replace(op, capacity=Capacity(8, _EVIDENCE)) if op.node_id == "entry" else op for op in graph.operations
            ),
        )
    result = _solve(graph)
    assert result.status is AllocationStatus.AUDITED, result.message
    assert result.classes == _CLASSES
    assert result.cost == pytest.approx(40, abs=_TOL, rel=0)
    assert result.solver_objective == pytest.approx(40, abs=_TOL, rel=0)
    plan = result.plan
    assert plan is not None
    assert len({flow.event for flow in plan.flows}) == len(plan.flows) == 3
    assert {(flow.material.class_id, flow.path): flow.dry_mass_t for flow in plan.flows} == pytest.approx(
        {
            ("rock", ("rock-entry", "shared", "rock-exit")): 2,
            ("soil", ("soil-entry", "shared", "soil-exit")): 6,
            ("rock", ("rock-detour",)): 4,
        },
        abs=_TOL,
        rel=0,
    )
    audit = audit_haul_plan(graph, plan, tolerance_t=_TOL)
    assert audit == result.audit
    assert audit.status is RuleStatus.PASS
    assert sum(leg.dry_t_km or 0 for leg in audit.legs) == pytest.approx(40, abs=_TOL, rel=0)
    assert all(item.residual_t == pytest.approx(0, abs=_TOL, rel=0) for item in audit.balances)


def test_routes_cannot_be_substituted_between_materials() -> None:
    """Withhold a usable rock path even though the physical arcs are present."""
    classes = (replace(_CLASSES[0], arc_ids=("rock-entry", "rock-exit")), _CLASSES[1])
    result = _solve(classes=classes)
    assert result.status is AllocationStatus.SOLVER_INFEASIBLE
    assert result.plan is None
    assert result.cost is None


def test_closed_detours_make_shared_arc_capacity_infeasible() -> None:
    """Keep solver infeasibility distinct from an independent contradiction."""
    graph = replace(
        _GRAPH,
        arcs=tuple(replace(arc, access=RuleStatus.FAIL) if arc.arc_id.endswith("-detour") else arc for arc in _ARCS),
    )
    result = _solve(graph)
    assert result.status is AllocationStatus.SOLVER_INFEASIBLE
    assert result.solver_status == 2
    assert result.plan is None
    assert result.cost is None


def test_conservation_refuses_netting_surplus_against_another_material() -> None:
    """Find a class-specific contradiction despite balanced total cut and fill."""
    accounts = tuple(
        replace(a, consumption_t=5 if a.material == _ROCK else 7) if a.consumption_t else a for a in _PLAN.accounts
    )
    result = _solve(template=replace(_PLAN, accounts=accounts))
    assert result.status is AllocationStatus.INFEASIBLE
    assert result.solver_status is None
    assert result.plan is None


@pytest.mark.parametrize(
    ("borrow", "spoil", "expected"),
    [
        (10, 10, AllocationStatus.AUDITED),
        (9, 10, AllocationStatus.SOLVER_INFEASIBLE),
        (10, 9, AllocationStatus.INFEASIBLE),
    ],
)
def test_cumulative_rights_are_shared(borrow: float, spoil: float, expected: AllocationStatus) -> None:
    """Enforce one cumulative draw and receipt right across both commodities."""
    nodes = (
        HaulNode("borrow", NodeKind.BORROW, Capacity(borrow, _EVIDENCE)),
        HaulNode("spoil", NodeKind.DISPOSAL, Capacity(spoil, _EVIDENCE)),
    )
    graph = replace(
        _GRAPH,
        nodes=nodes,
        arcs=(HaulArc(_STAGE, "road", "borrow", "spoil", 2000, "surveyed", _EVIDENCE, RuleStatus.PASS, _FREE),),
        operations=tuple(NodeOperation(_STAGE, node.node_id, RuleStatus.PASS, _FREE) for node in nodes),
    )
    accounts = tuple(
        account
        for material, demand in ((_ROCK, 4), (_SOIL, 6))
        for account in (
            MaterialAccount(_STAGE, "borrow", material, _STATE, _EVIDENCE),
            MaterialAccount(_STAGE, "spoil", material, _STATE, _EVIDENCE, consumption_t=demand),
        )
    )
    classes = tuple(_inventory(material, ("road",)) for material in (_ROCK, _SOIL))
    result = _solve(graph, replace(_PLAN, accounts=accounts), classes)
    assert result.status is expected, result.message
    if expected is AllocationStatus.AUDITED:
        assert result.cost == pytest.approx(20, abs=_TOL, rel=0)
        assert result.audit is not None
        assert {item.node_id: item.remaining_t for item in result.audit.capacity_balances} == pytest.approx(
            {"borrow": 0, "spoil": 0}, abs=_TOL, rel=0
        )
    else:
        assert result.plan is None
        assert result.cost is None


def test_class_permissions_cannot_be_reused_in_a_new_scenario() -> None:
    """Reject changed scope even when the stage, arcs and accounts are identical."""
    with pytest.raises(ValueError, match="pinned to a different graph, stage or scenario"):
        _solve(template=replace(_PLAN, scenario=ref("other scenario")))


@pytest.mark.parametrize("gap", ["inventory", "arc capacity", "rate", "coverage", "account"])
def test_unresolved_evidence_withholds_a_plan(gap: str) -> None:
    """Keep incomplete route permissions or inputs separate from infeasibility."""
    graph, template, classes, rates = _GRAPH, _PLAN, _CLASSES, _rates(_GRAPH)
    if gap == "inventory":
        classes = (replace(classes[0], evidence=None), classes[1])
    elif gap == "arc capacity":
        graph = replace(
            graph,
            arcs=tuple(replace(arc, capacity=Capacity(8, None)) if arc.arc_id == "shared" else arc for arc in _ARCS),
        )
    elif gap == "rate":
        rates = replace(rates, arcs=tuple(rate for rate in rates.arcs if rate.arc_id != "shared"))
    elif gap == "coverage":
        template = replace(template, coverage=None)
    elif gap == "account":
        template = replace(
            template, accounts=(replace(template.accounts[0], production_t=None), *template.accounts[1:])
        )
    result = _solve(graph, template, classes, rates)
    assert result.status is AllocationStatus.MISSING_EVIDENCE
    assert result.plan is None
    assert result.cost is None
