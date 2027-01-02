"""Hand-calculable controls for shared physical limits across haul stages."""

from dataclasses import replace
from datetime import date
from math import fsum

import pytest

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate
from alignment_checker.contracts import RevisionRef, RuleStatus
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
from alignment_checker.shared_schedule import allocate_shared_schedule
from alignment_checker.staged_haul import StagedHaulResult, allocate_staged_haul

_MASS_TOLERANCE = 1e-8
_COST_TOLERANCE = 1e-6


def _ref(name: str) -> RevisionRef:
    return RevisionRef("synthetic-shared-schedule", name, "1")


_EVIDENCE = _ref("control evidence")
_STONE = MaterialRef(_ref("stone"), "stone")
_CLAY = MaterialRef(_ref("clay"), "clay")
_UNLIMITED = Capacity(None, _EVIDENCE)
_FINANCIAL = FinancialBasis("AUD", date(2027, 1, 1), "real", "fixture", RoundingPolicy(2, Rounding.HALF_EVEN))
type _Fixture = tuple[HaulGraphRevision, HaulPlan, tuple[HaulAllocationRates, ...]]


def _arc(stage: RevisionRef, arc_id: str, origin: str, destination: str, km: int, limit: int | None = None) -> HaulArc:
    return HaulArc(stage, arc_id, origin, destination, 1000 * km, "ground", _EVIDENCE, RuleStatus.PASS, _cap(limit))


def _cap(limit: int | None) -> Capacity:
    return Capacity(limit, _EVIDENCE)


def _account(
    stage: RevisionRef, node: str, material: MaterialRef, *, production: int = 0, consumption: int = 0
) -> MaterialAccount:
    return MaterialAccount(stage, node, material, MaterialState.LOOSE, _EVIDENCE, production, consumption)


def _fixture(
    *,
    stock_limit: int = 10,
    arc_limit: int = 10,
    junction_limit: int = 10,
    detour: bool = False,
) -> _Fixture:
    first, second = _ref("stage 1"), _ref("stage 2")
    nodes = (
        HaulNode("cut", NodeKind.EXCAVATION),
        HaulNode("stock", NodeKind.STOCKPILE),
        HaulNode("junction", NodeKind.JUNCTION),
        HaulNode("fill-a", NodeKind.FILL),
        HaulNode("fill-b", NodeKind.FILL),
    )
    arcs = (
        _arc(first, "to-stock", "cut", "stock", 1),
        _arc(second, "bottleneck", "stock", "junction", 1, arc_limit),
        _arc(second, "to-a", "junction", "fill-a", 1),
        _arc(second, "to-b", "junction", "fill-b", 1),
    )
    if detour:
        arcs += (_arc(second, "long-a", "stock", "fill-a", 5), _arc(second, "long-b", "stock", "fill-b", 4))
    limits = {"stock": stock_limit, "junction": junction_limit}
    operations = tuple(
        NodeOperation(stage, node.node_id, RuleStatus.PASS, _cap(limits.get(node.node_id)))
        for stage in (first, second)
        for node in nodes
    )
    graph = HaulGraphRevision(_ref("network"), _ref("frame"), nodes, arcs, operations)
    accounts = tuple(
        account
        for material, mass, fill in ((_STONE, 6, "fill-a"), (_CLAY, 4, "fill-b"))
        for account in (
            _account(first, "cut", material, production=mass),
            _account(first, "stock", material),
            _account(second, "stock", material),
            _account(second, fill, material, consumption=mass),
        )
    )
    return graph, _template(graph, first, second, accounts), _rates(graph, first, second)


def _template(
    graph: HaulGraphRevision, first: RevisionRef, second: RevisionRef, accounts: tuple[MaterialAccount, ...]
) -> HaulPlan:
    return HaulPlan(
        _ref("allocation"),
        _ref("scenario"),
        graph.revision,
        _EVIDENCE,
        tuple(HaulStage(stage, order_evidence=_EVIDENCE) for stage in (first, second)),
        accounts,
    )


def _rates(graph: HaulGraphRevision, first: RevisionRef, second: RevisionRef) -> tuple[HaulAllocationRates, ...]:
    return tuple(
        HaulAllocationRates(
            _ref(f"rates {stage.entity_id}"),
            _FINANCIAL,
            tuple(HaulArcRate(arc.arc_id, 1, _EVIDENCE) for arc in graph.arcs if arc.stage == stage),
            graph=graph.revision,
            stage=stage,
        )
        for stage in (first, second)
    )


def _allocate(fixture: _Fixture) -> StagedHaulResult:
    return allocate_shared_schedule(*fixture, tolerance_t=_MASS_TOLERANCE, tolerance_cost=_COST_TOLERANCE)


@pytest.mark.parametrize(("limit", "detour", "expected_cost"), [(10, False, 30), (8, True, 34)])
def test_joint_optimum_and_material_specific_stock(limit: int, detour: bool, expected_cost: int) -> None:
    """Reconcile haul and inventory against the cheapest admissible mass split."""
    graph, template, rates = _fixture(arc_limit=limit, detour=detour)
    result = _allocate((graph, template, rates))
    assert result.status is AllocationStatus.AUDITED, result
    assert result.plan is not None
    assert result.audit is not None
    assert result.audit == audit_haul_plan(graph, result.plan, tolerance_t=_MASS_TOLERANCE)
    assert result.cost == result.solver_objective == pytest.approx(expected_cost, abs=_COST_TOLERANCE, rel=0)
    assert fsum(leg.dry_t_km or 0 for leg in result.audit.legs) == pytest.approx(
        expected_cost, abs=_COST_TOLERANCE, rel=0
    )
    mass_on_detour = fsum(
        flow.dry_mass_t for flow in result.plan.flows if flow.material == _CLAY and flow.path == ("long-b",)
    )
    assert mass_on_detour == pytest.approx(10 - limit, abs=_MASS_TOLERANCE, rel=0)
    stocks = {item.stage: item for item in result.audit.stockpiles}
    first, second = (stage.revision for stage in result.plan.stages)
    assert stocks[first].closing_t == stocks[second].opening_t == pytest.approx(10, abs=_MASS_TOLERANCE, rel=0)
    for account in result.plan.accounts:
        if account.node_id == "stock":
            mass = 6 if account.material == _STONE else 4
            quantity = account.closing_t if account.stage == first else account.opening_t
            assert quantity == pytest.approx(mass, abs=_MASS_TOLERANCE, rel=0)
    with pytest.raises(ValueError, match="one material revision and state"):
        allocate_staged_haul(graph, template, rates, tolerance_t=_MASS_TOLERANCE, tolerance_cost=_COST_TOLERANCE)


@pytest.mark.parametrize("capacity", ["stock_limit", "arc_limit", "junction_limit"])
def test_individually_feasible_materials_exhaust_shared_capacity(capacity: str) -> None:
    """A 9 t shared limit admits each material in isolation and excludes their sum."""
    stock = 9 if capacity == "stock_limit" else 10
    arc = 9 if capacity == "arc_limit" else 10
    junction = 9 if capacity == "junction_limit" else 10
    graph, template, rates = _fixture(stock_limit=stock, arc_limit=arc, junction_limit=junction)
    for material in (_STONE, _CLAY):
        separate = replace(
            template,
            accounts=tuple(
                replace(account, consumption_t=0) if account.material != material else account
                for account in template.accounts
                if account.material == material or account.node_id.startswith("fill")
            ),
        )
        assert _allocate((graph, separate, rates)).status is AllocationStatus.AUDITED
    combined = _allocate((graph, template, rates))
    assert combined.status is AllocationStatus.SOLVER_INFEASIBLE
    assert combined.plan is None
    assert combined.cost is None


@pytest.mark.parametrize("restrict", [NodeKind.BORROW, NodeKind.DISPOSAL])
def test_terminal_rights_are_shared_across_materials_and_stages(restrict: NodeKind) -> None:
    """A 9 t horizon right excludes 2 + 3 + 2 + 3 t of otherwise admissible moves."""
    first, second = _ref("stage 1"), _ref("stage 2")
    stages = (first, second)
    nodes = (
        HaulNode("borrow", NodeKind.BORROW, _cap(9) if restrict is NodeKind.BORROW else _UNLIMITED),
        HaulNode("disposal", NodeKind.DISPOSAL, _cap(9) if restrict is NodeKind.DISPOSAL else _UNLIMITED),
    )
    arcs = tuple(_arc(stage, "haul", "borrow", "disposal", 1, 5) for stage in stages)
    operations = tuple(
        NodeOperation(stage, node.node_id, RuleStatus.PASS, _cap(5)) for stage in stages for node in nodes
    )
    graph = HaulGraphRevision(_ref("network"), _ref("frame"), nodes, arcs, operations)
    accounts = tuple(
        account
        for stage in stages
        for material, demand in ((_STONE, 2), (_CLAY, 3))
        for account in (_account(stage, "borrow", material), _account(stage, "disposal", material, consumption=demand))
    )
    template, rates = _template(graph, first, second, accounts), _rates(graph, first, second)
    assert _allocate((graph, template, rates)).status is AllocationStatus.SOLVER_INFEASIBLE
    graph = replace(graph, nodes=tuple(replace(node, cumulative_capacity=_cap(10)) for node in nodes))
    result = _allocate((graph, template, rates))
    assert result.status is AllocationStatus.AUDITED
    assert result.cost == pytest.approx(10, abs=_COST_TOLERANCE, rel=0)
    assert result.audit is not None
    assert tuple(balance.remaining_t for balance in result.audit.capacity_balances) == pytest.approx(
        (0, 0), abs=_MASS_TOLERANCE, rel=0
    )


def test_equal_total_cannot_replace_another_material_or_state() -> None:
    """Matching horizon totals cannot make clay or a different state satisfy a fill account."""
    graph, template, rates = _fixture()
    wrong_state = tuple(
        replace(account, state=MaterialState.COMPACTED) if account.node_id == "fill-b" else account
        for account in template.accounts
    )
    wrong_material = tuple(
        replace(account, material=_STONE) if account.node_id == "fill-b" else account for account in template.accounts
    )
    for accounts in (wrong_state, wrong_material):
        result = _allocate((graph, replace(template, accounts=accounts), rates))
        assert result.status is AllocationStatus.SOLVER_INFEASIBLE
        assert result.cost is None


def test_late_production_cannot_supply_earlier_demand() -> None:
    """Stage order controls availability even when each material's horizon mass balances."""
    graph, template, rates = _fixture()
    reversed_order = replace(template, stages=template.stages[::-1])
    result = _allocate((graph, reversed_order, rates))
    assert result.status is AllocationStatus.SOLVER_INFEASIBLE
    assert result.cost is None


def test_missing_stock_account_and_order_evidence() -> None:
    """An unresolved material inventory or stockpile chronology blocks replay."""
    graph, template, rates = _fixture()
    missing = replace(template, accounts=template.accounts[:-3] + template.accounts[-2:])
    no_order = replace(template, stages=(replace(template.stages[0], order_evidence=None), template.stages[1]))
    assert _allocate((graph, missing, rates)).status is AllocationStatus.MISSING_EVIDENCE
    assert _allocate((graph, no_order, rates)).status is AllocationStatus.MISSING_EVIDENCE


def test_dispatch_precedes_all_receipts_and_phases_share_junction_capacity() -> None:
    """Six tonnes free the pile before four arrive, while both flows use the same junction."""
    graph, plan, _ = _fixture(stock_limit=6)
    first, second = (stage.revision for stage in plan.stages)
    arcs = (
        _arc(first, "dispatch", "stock", "junction", 1),
        _arc(first, "incoming", "cut", "junction", 1),
        _arc(first, "receive", "junction", "stock", 1),
        _arc(first, "place-stone", "junction", "fill-a", 1),
        _arc(second, "place-clay", "stock", "fill-b", 1),
    )
    accounts = (
        replace(_account(first, "stock", _STONE), opening_t=6),
        _account(second, "stock", _STONE),
        _account(first, "fill-a", _STONE, consumption=6),
        _account(first, "cut", _CLAY, production=4),
        _account(first, "stock", _CLAY),
        _account(second, "stock", _CLAY),
        _account(second, "fill-b", _CLAY, consumption=4),
    )
    graph = replace(graph, arcs=arcs)
    plan = replace(plan, accounts=accounts)
    rates = _rates(graph, first, second)
    result = _allocate((graph, plan, rates))
    assert result.status is AllocationStatus.AUDITED
    assert result.cost == pytest.approx(24, abs=_COST_TOLERANCE, rel=0)
    assert result.plan is not None
    first_flows = tuple(flow for flow in result.plan.flows if flow.stage == first)
    assert tuple((flow.origin, flow.destination) for flow in first_flows) == (("stock", "fill-a"), ("cut", "stock"))
    assert result.plan.stages[0].inventory_order == tuple(flow.event for flow in first_flows)
    limited = replace(
        graph,
        operations=tuple(
            replace(op, capacity=_cap(9)) if op.stage == first and op.node_id == "junction" else op
            for op in graph.operations
        ),
    )
    assert _allocate((limited, plan, rates)).status is AllocationStatus.SOLVER_INFEASIBLE
