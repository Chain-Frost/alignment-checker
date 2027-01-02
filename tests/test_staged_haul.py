"""Independent enumeration and staged stockpile replay controls."""

from dataclasses import replace
from datetime import date
from itertools import pairwise, product

import pytest

import alignment_checker.staged_haul as staged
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

TOLERANCE_T = 1e-8
TOLERANCE_COST = 1e-6


def _ref(name: str) -> RevisionRef:
    return RevisionRef("synthetic-staged", name, "1")


EVIDENCE = _ref("control evidence")
MATERIAL = MaterialRef(_ref("material"), "suitable stone")
FREE = Capacity(None, EVIDENCE)
FINANCIAL = FinancialBasis("AUD", date(2027, 1, 1), "real", "fixture", RoundingPolicy(2, Rounding.HALF_EVEN))
PRODUCTION = (7, 4, 0)
DEMAND = (3, 5, 6)
CAPACITY = (7, 6, 7)
ARCS = (("e", "j"), ("e", "p"), ("b", "j"), ("b", "p"), ("p", "j"), ("j", "f"))
BASE_RATES = ((4, 1, 8, 7, 2, 1), (8, 1, 6, 2, 1, 2), (7, 6, 3, 8, 1, 3))
REVISED_RATES = ((1, 5, 3, 1, 1, 2), (2, 4, 1, 6, 7, 2), (7, 6, 5, 8, 2, 3))


def _arc(stage: RevisionRef, key: str, origin: str, destination: str, capacity: Capacity = FREE) -> HaulArc:
    return HaulArc(stage, key, origin, destination, 1000, "ground", EVIDENCE, RuleStatus.PASS, capacity)


def _account(
    stage: RevisionRef,
    node: str,
    *,
    production: float = 0,
    consumption: float = 0,
    opening: float = 0,
    closing: float = 0,
) -> MaterialAccount:
    return MaterialAccount(
        stage,
        node,
        MATERIAL,
        MaterialState.LOOSE,
        EVIDENCE,
        production_t=production,
        consumption_t=consumption,
        opening_t=opening,
        closing_t=closing,
    )


def _fixture(
    price_table: tuple[tuple[int, ...], ...] = BASE_RATES,
) -> tuple[HaulGraphRevision, HaulPlan, tuple[HaulAllocationRates, ...]]:
    stages = tuple(_ref(f"stage {index}") for index in range(3))
    nodes = (
        HaulNode("e", NodeKind.EXCAVATION),
        HaulNode("b", NodeKind.BORROW, Capacity(2, EVIDENCE)),
        HaulNode("p", NodeKind.STOCKPILE),
        HaulNode("j", NodeKind.JUNCTION),
        HaulNode("f", NodeKind.FILL),
    )
    arcs: list[HaulArc] = []
    ops: list[NodeOperation] = []
    accounts: list[MaterialAccount] = []
    rates: list[HaulAllocationRates] = []
    for i, stage in enumerate(stages):
        arcs.extend(_arc(stage, f"{a}-{b}", a, b, Capacity(DEMAND[i], EVIDENCE) if a == "j" else FREE) for a, b in ARCS)
        limits = {"p": CAPACITY[i], "j": DEMAND[i], "b": 2}
        ops.extend(
            NodeOperation(stage, n.node_id, RuleStatus.PASS, Capacity(limits.get(n.node_id), EVIDENCE)) for n in nodes
        )
        accounts.extend(
            (
                _account(stage, "e", production=PRODUCTION[i]),
                _account(stage, "b"),
                _account(stage, "f", consumption=DEMAND[i]),
                _account(stage, "p", opening=2 if i == 0 else 0, closing=1 if i == 2 else 0),
            )
        )
        rates.append(
            HaulAllocationRates(
                _ref(f"rates {i}"),
                FINANCIAL,
                tuple(
                    HaulArcRate(f"{a}-{b}", price, EVIDENCE) for (a, b), price in zip(ARCS, price_table[i], strict=True)
                ),
                graph=_ref("graph"),
                stage=stage,
            )
        )
    graph = HaulGraphRevision(_ref("graph"), _ref("frame"), nodes, tuple(arcs), tuple(ops))
    template = HaulPlan(
        _ref("plan"),
        _ref("scenario"),
        graph.revision,
        EVIDENCE,
        tuple(HaulStage(stage, order_evidence=EVIDENCE) for stage in stages),
        tuple(accounts),
    )
    return graph, template, tuple(rates)


def _integer_oracle(price_table: tuple[tuple[int, ...], ...]) -> tuple[int, set[tuple[tuple[int, ...], ...]]]:
    choices: dict[tuple[int, int], tuple[int, set[tuple[tuple[int, ...], ...]]]] = {(2, 0): (0, {()})}
    for production, demand, capacity, prices in zip(PRODUCTION, DEMAND, CAPACITY, price_table, strict=True):
        next_choices: dict[tuple[int, int], tuple[int, set[tuple[tuple[int, ...], ...]]]] = {}
        for (stock, spent), (current_cost, sequences) in choices.items():
            if stock > capacity:
                continue
            for excavation_to_stock, borrow, dispatch in product(
                range(production + 1), range(3 - spent), range(stock + 1)
            ):
                for borrow_to_stock in range(borrow + 1):
                    excavation_to_fill = production - excavation_to_stock
                    borrow_to_fill = borrow - borrow_to_stock
                    closing = stock - dispatch + excavation_to_stock + borrow_to_stock
                    if closing > capacity or excavation_to_fill + borrow_to_fill + dispatch != demand:
                        continue
                    key = closing, spent + borrow
                    quantities = (
                        excavation_to_fill,
                        excavation_to_stock,
                        borrow_to_fill,
                        borrow_to_stock,
                        dispatch,
                        demand,
                    )
                    cost = current_cost + sum(q * p for q, p in zip(quantities, prices, strict=True))
                    best_cost, equally_good = next_choices.get(key, (cost, set()))
                    if cost <= best_cost:
                        paths = {(*sequence, quantities) for sequence in sequences}
                        next_choices[key] = (cost, paths | equally_good if cost == best_cost else paths)
        choices = next_choices
    return choices[1, 2]


def _allocate(
    graph: HaulGraphRevision, plan: HaulPlan, rates: tuple[HaulAllocationRates, ...]
) -> staged.StagedHaulResult:
    return staged.allocate_staged_haul(graph, plan, rates, tolerance_t=TOLERANCE_T, tolerance_cost=TOLERANCE_COST)


@pytest.mark.parametrize("price_table", [BASE_RATES, REVISED_RATES])
def test_matches_exhaustive_integer_control(price_table: tuple[tuple[int, ...], ...]) -> None:
    """Compare against all feasible integer draws, dispatches and receipts."""
    graph, template, rates = _fixture(price_table)
    oracle, tied = _integer_oracle(price_table)
    result = _allocate(graph, template, rates)
    assert result.status is AllocationStatus.AUDITED, result
    assert result.plan is not None
    assert result.audit is not None
    assert result.cost == pytest.approx(oracle, abs=TOLERANCE_COST, rel=0)
    assert result.audit == audit_haul_plan(graph, result.plan, tolerance_t=TOLERANCE_T)
    assert all(balance.residual_t == pytest.approx(0, abs=TOLERANCE_T, rel=0) for balance in result.audit.balances)
    assert result.audit.capacity_balances[0].used_t == pytest.approx(2, abs=TOLERANCE_T, rel=0)
    quantities = tuple(
        tuple(
            sum(f.dry_mass_t for f in result.plan.flows if f.stage == stage.revision and f"{a}-{b}" in (f.path or ()))
            for a, b in ARCS
        )
        for stage in template.stages
    )
    assert any(
        all(
            actual == pytest.approx(expected, abs=TOLERANCE_T, rel=0)
            for actual, expected in zip(
                quantities,
                candidate,
                strict=True,
            )
        )
        for candidate in tied
    )
    assert result.audit.stockpiles[-1].closing_t == pytest.approx(1, abs=TOLERANCE_T, rel=0)
    for stage in result.plan.stages:
        assert stage.inventory_order is not None
        records = {flow.event: flow for flow in result.plan.flows if flow.stage == stage.revision}
        directions = [records[event].origin == "p" for event in stage.inventory_order]
        assert directions == sorted(directions, reverse=True)
    permuted = replace(graph, arcs=graph.arcs[::-1], nodes=graph.nodes[::-1], operations=graph.operations[::-1])
    assert _allocate(permuted, template, rates).plan == result.plan


def test_recovery_commits_to_a_feasible_dispatch_before_receipt_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """An identical boundary balance with reversed events fails capacity replay."""
    graph, template, rates = _fixture()
    result = _allocate(graph, template, rates)
    assert result.status is AllocationStatus.AUDITED, result
    assert result.plan is not None
    assert result.audit is not None

    def reverse_middle(*args: object) -> HaulPlan:
        del args
        # Return a structurally valid ledger with the same costs and boundary inventory.
        plan = result.plan
        assert plan is not None
        stage = plan.stages[1]
        return replace(
            plan,
            stages=(
                plan.stages[0],
                replace(stage, inventory_order=tuple(reversed(stage.inventory_order or ()))),
                plan.stages[2],
            ),
        )

    monkeypatch.setattr(staged, "_materialise", reverse_middle)
    rejected = _allocate(graph, template, rates)
    assert rejected.status is AllocationStatus.AUDIT_REJECTED, rejected
    assert rejected.audit is not None
    assert "stockpile_capacity" in {finding.code for finding in rejected.audit.findings}
    assert rejected.cost is None


@pytest.mark.parametrize("issue", ["rate", "order", "capacity", "carry", "access", "right", "stage rate"])
def test_missing_inputs_terminate_before_solving(issue: str) -> None:
    """Preserve evidence gaps in potential routes and chronological inventory."""
    graph, template, rates = _fixture()
    if issue == "rate":
        rates = (*rates[:-1], replace(rates[-1], arcs=rates[-1].arcs[:-1]))
    elif issue == "order":
        template = replace(template, stages=(replace(template.stages[0], order_evidence=None), *template.stages[1:]))
    elif issue == "capacity":
        graph = replace(
            graph,
            operations=tuple(
                replace(op, capacity=Capacity(7, None)) if op.node_id == "p" else op for op in graph.operations
            ),
        )
    elif issue == "carry":
        template = replace(
            template,
            accounts=tuple(a for a in template.accounts if (a.stage, a.node_id) != (template.stages[1].revision, "p")),
        )
    elif issue == "access":
        graph = replace(graph, arcs=(*graph.arcs[:-1], replace(graph.arcs[-1], access=RuleStatus.UNVERIFIED)))
    elif issue == "right":
        graph = replace(
            graph, nodes=(graph.nodes[0], replace(graph.nodes[1], cumulative_capacity=None), *graph.nodes[2:])
        )
    else:
        rates = rates[:-1]
    result = _allocate(graph, template, rates)
    assert result.status is AllocationStatus.MISSING_EVIDENCE
    assert result.solver_status is None
    assert result.plan is None


@pytest.mark.parametrize("issue", ["closure", "junction", "arc", "rights", "opening", "fixed closure"])
def test_prohibits_closure_and_shared_limit_violations(issue: str) -> None:
    """Respect stage throughput and cumulative rights when both phases contribute."""
    graph, template, rates = _fixture()
    expected = AllocationStatus.SOLVER_INFEASIBLE
    if issue == "closure":
        graph = replace(graph, arcs=(*graph.arcs[:-1], replace(graph.arcs[-1], access=RuleStatus.FAIL)))
        rates = (*rates[:-1], replace(rates[-1], arcs=rates[-1].arcs[:-1]))
    elif issue == "junction":
        graph = replace(
            graph,
            operations=tuple(
                replace(op, capacity=Capacity(DEMAND[2] - 1, EVIDENCE))
                if op.node_id == "j" and op.stage == template.stages[2].revision
                else op
                for op in graph.operations
            ),
        )
    elif issue == "arc":
        graph = replace(
            graph,
            arcs=tuple(
                replace(arc, capacity=Capacity(DEMAND[2] - 1, EVIDENCE))
                if arc.arc_id == "j-f" and arc.stage == template.stages[2].revision
                else arc
                for arc in graph.arcs
            ),
        )
    elif issue == "rights":
        graph = replace(
            graph,
            nodes=(
                graph.nodes[0],
                replace(graph.nodes[1], cumulative_capacity=Capacity(1, EVIDENCE)),
                *graph.nodes[2:],
            ),
        )
    elif issue == "opening":
        template = replace(
            template,
            accounts=tuple(
                replace(a, opening_t=8) if a.node_id == "p" and a.stage == template.stages[0].revision else a
                for a in template.accounts
            ),
        )
        expected = AllocationStatus.INFEASIBLE
    else:
        graph = replace(graph, operations=(replace(graph.operations[0], access=RuleStatus.FAIL), *graph.operations[1:]))
        expected = AllocationStatus.INFEASIBLE
    result = _allocate(graph, template, rates)
    assert result.status is expected
    assert result.solver_status == (2 if expected is AllocationStatus.SOLVER_INFEASIBLE else None)
    assert result.plan is None


def test_closed_stockpile_holds_inventory_without_haul() -> None:
    """A closed operation bars movement and retains stored mass under an evidenced capacity."""
    graph, template, rates = _fixture(REVISED_RATES)
    middle = template.stages[1].revision
    graph = replace(
        graph,
        operations=tuple(
            replace(op, access=RuleStatus.FAIL) if (op.stage, op.node_id) == (middle, "p") else op
            for op in graph.operations
        ),
    )
    result = _allocate(graph, template, rates)
    assert result.status is AllocationStatus.AUDITED, result
    assert result.audit is not None
    stock = result.audit.stockpiles[1]
    assert (stock.opening_t, stock.closing_t, stock.minimum_t, stock.maximum_t) == (6, 6, 6, 6)


def test_disposal_rights_accumulate_across_phases_and_stages() -> None:
    """Count each physical disposal receipt against its one horizon capacity."""
    graph, template, rates = _fixture()
    disposal = HaulNode("f", NodeKind.DISPOSAL, Capacity(sum(DEMAND), EVIDENCE))
    modified = replace(graph, nodes=(*graph.nodes[:-1], disposal))
    accepted = _allocate(modified, template, rates)
    assert accepted.status is AllocationStatus.AUDITED, accepted
    assert accepted.audit is not None
    assert accepted.audit.capacity_balances[-1].remaining_t == pytest.approx(0, abs=TOLERANCE_T, rel=0)
    disposal = replace(disposal, cumulative_capacity=Capacity(sum(DEMAND) - 1, EVIDENCE))
    rejected = _allocate(replace(graph, nodes=(*graph.nodes[:-1], disposal)), template, rates)
    assert rejected.status is AllocationStatus.SOLVER_INFEASIBLE


def test_cost_replay_rejects_a_different_feasible_allocation(monkeypatch: pytest.MonkeyPatch) -> None:
    """A physically accepted ledger must also reproduce the primal arc objective."""
    graph, template, rates = _fixture()
    alternative = _allocate(*_fixture(REVISED_RATES)).plan
    assert alternative is not None

    def substitute(*args: object) -> HaulPlan:
        del args
        return alternative

    monkeypatch.setattr(staged, "_materialise", substitute)
    result = _allocate(graph, template, rates)
    assert result.status is AllocationStatus.AUDIT_REJECTED
    assert result.audit is not None
    assert result.audit.status is RuleStatus.PASS
    assert result.cost is None


def test_time_limit_does_not_return_a_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """A backend limit preserves the stop separately from physical evidence."""

    def limited(*args: object) -> tuple[int, str, None, None]:
        del args
        return 1, "synthetic time limit", None, None

    monkeypatch.setattr(staged, "_run_highs", limited)
    result = _allocate(*_fixture())
    assert result.status is AllocationStatus.SOLVER_LIMIT
    assert (result.solver_status, result.solver_message) == (1, "synthetic time limit")
    assert result.audit is result.plan is result.cost is None


def _chain(arcs_per_stage: int) -> tuple[HaulGraphRevision, HaulPlan, tuple[HaulAllocationRates, ...]]:
    stages = tuple(_ref(f"chain stage {index}") for index in range(4))
    junctions = tuple(f"j{i}" for i in range(1, arcs_per_stage))
    nodes = (
        HaulNode("e", NodeKind.EXCAVATION),
        HaulNode("p", NodeKind.STOCKPILE),
        HaulNode("f", NodeKind.FILL),
        *(HaulNode(node, NodeKind.JUNCTION) for node in junctions),
    )
    arcs: list[HaulArc] = []
    operations: list[NodeOperation] = []
    accounts: list[MaterialAccount] = []
    rates: list[HaulAllocationRates] = []
    for i, stage in enumerate(stages):
        receipt = i % 2 == 0
        terminal_ids = ("e", "p") if receipt else ("p", "f")
        route = (terminal_ids[0], *junctions, terminal_ids[1])
        segments = tuple(
            replace(_arc(stage, str(index), a, b), length_m=2) for index, (a, b) in enumerate(pairwise(route))
        )
        arcs.extend(segments)
        operations.extend(NodeOperation(stage, node, RuleStatus.PASS, Capacity(20, EVIDENCE)) for node in route)
        accounts.extend(
            (_account(stage, "e", production=20), _account(stage, "p"))
            if receipt
            else (_account(stage, "p"), _account(stage, "f", consumption=20))
        )
        rates.append(
            HaulAllocationRates(
                _ref(f"chain rates {i}"),
                FINANCIAL,
                tuple(HaulArcRate(arc.arc_id, 2, EVIDENCE) for arc in segments),
                graph=_ref("chain graph"),
                stage=stage,
            )
        )
    graph = HaulGraphRevision(_ref("chain graph"), _ref("frame"), nodes, tuple(arcs), tuple(operations))
    plan = HaulPlan(
        _ref("chain plan"),
        _ref("scenario"),
        graph.revision,
        EVIDENCE,
        tuple(HaulStage(stage, order_evidence=EVIDENCE) for stage in stages),
        tuple(accounts),
    )
    return graph, plan, tuple(rates)


def _check_chain(result: staged.StagedHaulResult, arcs_per_stage: int) -> None:
    assert result.status is AllocationStatus.AUDITED, result
    assert result.audit is not None
    assert result.plan is not None
    assert result.cost == pytest.approx(4 * 20 * arcs_per_stage * 2 / 1000 * 2, abs=TOLERANCE_COST, rel=0)
    assert [leg.distance_m for leg in result.audit.legs] == [2 * arcs_per_stage] * 4
    assert [row.closing_t for row in result.audit.stockpiles] == pytest.approx([20, 0, 20, 0], abs=TOLERANCE_T, rel=0)
    assert all(row.residual_t == pytest.approx(0, abs=TOLERANCE_T, rel=0) for row in result.audit.balances)


def test_sparse_chain_scales_by_staged_arc_count() -> None:
    """Verify the four stages and reuse of arc IDs at modest CI scale."""
    _check_chain(_allocate(*_chain(250)), 250)


def test_fixed_mass_diagnostic(monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve an exact signed residual even when rounded totals agree."""
    graph, plan, rates = _fixture()
    ordinary = _allocate(graph, plan, rates)
    assert ordinary.fixed_mass == staged.FixedMassBalance(13, 15, -2, TOLERANCE_T)
    assert ordinary.status is AllocationStatus.AUDITED

    def infeasible(*args: object) -> tuple[int, str, None, None]:
        del args
        return 2, "synthetic termination", None, None

    monkeypatch.setattr(staged, "_run_highs", infeasible)
    graph, plan, rates = _chain(2)
    tiny = 2.0**-41
    # Two dispatches and two receipts. The second, large pair cancels
    # exactly but hides the difference when totals are rounded separately.
    accounts = tuple(
        replace(a, production_t=20 if a.stage == plan.stages[0].revision else 65536)
        if a.node_id == "e"
        else replace(a, consumption_t=20 + tiny if a.stage == plan.stages[1].revision else 65536)
        if a.node_id == "f"
        else a
        for a in plan.accounts
    )
    graph = replace(graph, operations=tuple(replace(op, capacity=FREE) for op in graph.operations))
    result = _allocate(graph, replace(plan, accounts=accounts), rates)
    assert result.fixed_mass == staged.FixedMassBalance(65556, 65556, -tiny, TOLERANCE_T)
    assert result.status is AllocationStatus.SOLVER_INFEASIBLE
    assert result.plan is result.audit is result.cost is None
    missing = replace(accounts[0], production_t=None)
    assert _allocate(graph, replace(plan, accounts=(missing, *accounts[1:])), rates).fixed_mass is None


def test_unrepresentable_total_preserves_known_failure() -> None:
    """Two finite sources can overflow a total without changing either closure."""
    graph, plan, rates = _chain(2)
    oversized = replace(
        plan, accounts=tuple(replace(a, production_t=1e308) if a.node_id == "e" else a for a in plan.accounts)
    )
    closed = replace(
        graph,
        operations=tuple(replace(op, access=RuleStatus.FAIL) if op.node_id == "e" else op for op in graph.operations),
    )
    outcome = _allocate(closed, oversized, rates)
    assert outcome.fixed_mass is None
    assert outcome.status is AllocationStatus.INFEASIBLE
    assert outcome.solver_status is None


def compare_integer_cost(price_table: tuple[tuple[int, ...], ...]) -> float:
    """Return the absolute AUD discrepancy under the independently enumerated staging constraints."""
    expected, _ = _integer_oracle(price_table)
    result = _allocate(*_fixture(price_table))
    assert result.status is AllocationStatus.AUDITED
    assert result.cost is not None
    assert result.audit is not None
    assert result.audit.status is RuleStatus.PASS
    error = abs(result.cost - expected)
    assert error <= TOLERANCE_COST
    return error


def check_chain_closure() -> dict[str, object]:
    """Exercise the four-stage 100,000-arc control and its third-stage blockage."""
    graph, plan, rates = _chain(25000)
    assert len(graph.arcs) == 100000
    assert len(graph.nodes) == 25002
    opened = _allocate(graph, plan, rates)
    _check_chain(opened, 25000)
    assert opened.audit is not None
    index = 62500
    closure = replace(graph.arcs[index], access=RuleStatus.FAIL)
    assert closure.stage == plan.stages[2].revision
    blocked = replace(graph, arcs=(*graph.arcs[:index], closure, *graph.arcs[index + 1 :]))
    closed = _allocate(blocked, plan, rates)
    assert closed.status is AllocationStatus.SOLVER_INFEASIBLE
    assert closed.cost is closed.audit is closed.plan is None
    return {
        "arcs": len(graph.arcs),
        "nodes": len(graph.nodes),
        "cost_aud": opened.cost,
        "stocks_dry_t": [r.closing_t for r in opened.audit.stockpiles],
        "blocked": closed.status.value,
    }
