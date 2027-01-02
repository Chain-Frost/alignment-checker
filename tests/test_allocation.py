"""Analytic dry-haul allocation, evidence and termination controls."""

from dataclasses import replace
from datetime import date
from math import inf, nan

import pytest

import alignment_checker.allocation as allocation
from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate, allocate_haul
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

TOLERANCE_T = 1e-9
TOLERANCE_AUD = 1e-9


def _ref(entity_id: str, revision: str = "1") -> RevisionRef:
    return RevisionRef("synthetic", entity_id, revision)


STAGE = _ref("stage")
EVIDENCE = _ref("approved fixture basis")
MATERIAL = MaterialRef(_ref("class"), "suitable")
FREE = Capacity(None, EVIDENCE)
FINANCIAL = FinancialBasis("AUD", date(2027, 1, 1), "real", "fixture", RoundingPolicy(2, Rounding.HALF_EVEN))


def _fixture(
    a_rate: float = 1,
    b_rate: float = 3,
    *,
    fill_t: float = 8,
) -> tuple[HaulGraphRevision, HaulPlan, HaulAllocationRates]:
    nodes = (
        HaulNode("a", NodeKind.BORROW, Capacity(5, EVIDENCE)),
        HaulNode("b", NodeKind.BORROW, Capacity(6, EVIDENCE)),
        HaulNode("j", NodeKind.JUNCTION),
        HaulNode("fill", NodeKind.FILL),
    )
    arcs = tuple(
        HaulArc(STAGE, label, origin, dest, length_m, "surveyed", EVIDENCE, RuleStatus.PASS, FREE)
        for label, origin, dest, length_m in (
            ("a-j", "a", "j", 2000),
            ("b-j", "b", "j", 1000),
            ("j-f", "j", "fill", 500),
        )
    )
    operations = tuple(NodeOperation(STAGE, node.node_id, RuleStatus.PASS, FREE) for node in nodes)
    graph = HaulGraphRevision(_ref("graph"), _ref("frame"), nodes, arcs, operations)
    accounts = tuple(
        MaterialAccount(
            STAGE, node, MATERIAL, MaterialState.LOOSE, EVIDENCE, consumption_t=fill_t if node == "fill" else 0
        )
        for node in ("a", "b", "fill")
    )
    plan = HaulPlan(_ref("plan"), _ref("scenario"), graph.revision, EVIDENCE, (HaulStage(STAGE),), accounts)
    rates = HaulAllocationRates(
        _ref("haul rates"),
        FINANCIAL,
        tuple(HaulArcRate(arc_id, rate, EVIDENCE) for arc_id, rate in (("a-j", a_rate), ("b-j", b_rate), ("j-f", 2))),
        graph=graph.revision,
        stage=STAGE,
    )
    return graph, plan, rates


def _solve(graph: HaulGraphRevision, plan: HaulPlan, rates: HaulAllocationRates) -> allocation.HaulAllocationResult:
    return allocate_haul(graph, plan, rates, tolerance_t=TOLERANCE_T, tolerance_cost=TOLERANCE_AUD)


@pytest.mark.parametrize(("a_rate", "b_rate", "expected"), [(1.0, 3.0, (5, 3)), (2.0, 1.0, (2, 6))])
def test_rates_switch_preferred_source_against_independent_oracle(
    a_rate: float, b_rate: float, expected: tuple[int, int]
) -> None:
    """Check exact network quantities against the endpoints of a 1-D feasible interval."""
    graph, template, rates = _fixture(a_rate, b_rate)

    def oracle_cost(a_mass_t: int) -> float:
        return 2 * a_mass_t * a_rate + (8 - a_mass_t) * b_rate + 8

    best_a = min((8 - 6, 5), key=oracle_cost)
    result = _solve(graph, template, rates)
    assert result.status is AllocationStatus.AUDITED
    assert result.solver_status == 0
    assert result.plan is not None
    assert result.audit is not None
    assert result.audit.status is RuleStatus.PASS
    assert result.cost == pytest.approx(oracle_cost(best_a), abs=TOLERANCE_AUD, rel=0)
    assert tuple(flow.path for flow in result.plan.flows) == (("a-j", "j-f"), ("b-j", "j-f"))
    assert tuple(flow.dry_mass_t for flow in result.plan.flows) == pytest.approx(expected, abs=TOLERANCE_T, rel=0)
    assert [leg.distance_m for leg in result.audit.legs] == [2500, 1500]

    shuffled = replace(graph, nodes=graph.nodes[::-1], arcs=graph.arcs[::-1], operations=graph.operations[::-1])
    replay = _solve(shuffled, template, rates)
    assert replay.status is AllocationStatus.AUDITED
    assert replay.plan == result.plan
    assert replay.cost == result.cost


def test_fixed_route_recost_retains_dry_supply() -> None:
    """Reprice the same physical ledger, then independently reallocate."""
    graph, template, base = _fixture()
    original = _solve(graph, template, base)
    assert original.plan is not None
    assert original.audit is not None
    _, _, alternative = _fixture(2, 1)
    revised = replace(alternative, revision=_ref("haul rates", "2"))
    length_km = {arc.arc_id: arc.length_m / 1000 for arc in graph.arcs if arc.length_m is not None}
    rates = {rate.arc_id: rate.money_per_dry_t_km for rate in revised.arcs}
    replay = audit_haul_plan(graph, original.plan, tolerance_t=TOLERANCE_T)
    fixed_cost = sum(
        leg.flow.dry_mass_t * length_km[arc_id] * rates[arc_id]
        for leg in replay.legs
        for arc_id in (leg.flow.path or ())
    )
    assert replay == original.audit
    assert fixed_cost == pytest.approx(31, abs=TOLERANCE_AUD, rel=0)
    assert [entry.used_t for entry in replay.capacity_balances] == pytest.approx((5, 3), abs=TOLERANCE_T, rel=0)

    fresh = _solve(graph, replace(template, revision=_ref("plan", "2")), revised)
    assert fresh.status is AllocationStatus.AUDITED
    assert fresh.audit is not None
    assert fresh.cost == pytest.approx(22, abs=TOLERANCE_AUD, rel=0)
    assert [entry.used_t for entry in fresh.audit.capacity_balances] == pytest.approx((2, 6), abs=TOLERANCE_T, rel=0)


def test_arc_and_node_caps_and_closed_access() -> None:
    """Apply aggregate throughput across routes and preserve known closure semantics."""
    graph, plan, rates = _fixture(fill_t=5)
    a, b, shared = graph.arcs
    graph = replace(
        graph,
        operations=(replace(graph.operations[0], capacity=Capacity(3, EVIDENCE)), *graph.operations[1:]),
        arcs=(a, b, replace(shared, capacity=Capacity(5, EVIDENCE))),
    )
    result = _solve(graph, plan, rates)
    assert result.status is AllocationStatus.AUDITED
    assert result.plan is not None
    assert tuple(flow.dry_mass_t for flow in result.plan.flows) == pytest.approx((3, 2), abs=TOLERANCE_T, rel=0)

    closed = replace(graph, arcs=(replace(a, access=RuleStatus.FAIL), b, shared))
    closed_result = _solve(closed, plan, replace(rates, arcs=rates.arcs[1:]))
    assert closed_result.status is AllocationStatus.AUDITED
    assert closed_result.plan is not None
    assert [(flow.origin, flow.path) for flow in closed_result.plan.flows] == [("b", ("b-j", "j-f"))]

    # The two ingress capacities satisfy the local source/sink checks,
    # but the junction's shared throughput makes the complete model infeasible.
    limited = replace(
        graph,
        operations=(
            *graph.operations[:2],
            replace(graph.operations[2], capacity=Capacity(4, EVIDENCE)),
            graph.operations[3],
        ),
    )
    infeasible = _solve(limited, plan, rates)
    assert infeasible.status is AllocationStatus.SOLVER_INFEASIBLE
    assert infeasible.solver_status == 2
    assert infeasible.plan is None


@pytest.mark.parametrize("missing", ["rate", "scope", "access", "capacity", "length", "account"])
def test_missing_evidence_prevents_optimisation(missing: str) -> None:
    """Unknown economic or physical evidence cannot certify an optimum."""
    graph, plan, rates = _fixture()
    if missing == "rate":
        rates = replace(rates, arcs=rates.arcs[1:])
    elif missing == "scope":
        plan = replace(plan, coverage=None)
    elif missing == "access":
        graph = replace(graph, operations=graph.operations[1:])
    elif missing == "capacity":
        graph = replace(graph, nodes=(replace(graph.nodes[0], cumulative_capacity=None), *graph.nodes[1:]))
    elif missing == "length":
        graph = replace(graph, arcs=(replace(graph.arcs[0], length_m=None), *graph.arcs[1:]))
    else:
        plan = replace(plan, accounts=(*plan.accounts[:-1], replace(plan.accounts[-1], consumption_t=None)))
    outcome = _solve(graph, plan, rates)
    assert outcome.status is AllocationStatus.MISSING_EVIDENCE
    assert outcome.solver_status is None
    assert outcome.plan is None


def test_exact_shortfall_and_empty_plan() -> None:
    """Separate an exact local contradiction from feasible zero movement."""
    graph, plan, rates = _fixture(fill_t=12)
    result = _solve(graph, plan, rates)
    assert result.status is AllocationStatus.INFEASIBLE
    assert result.solver_status is None
    empty = replace(plan, accounts=(*plan.accounts[:-1], replace(plan.accounts[-1], consumption_t=0)))
    result = _solve(replace(graph, arcs=()), empty, replace(rates, arcs=()))
    assert result.status is AllocationStatus.AUDITED
    assert result.solver_status is None
    assert result.cost == 0
    assert result.plan is not None
    assert not result.plan.flows


@pytest.mark.parametrize(
    ("solver_code", "status"), [(1, AllocationStatus.SOLVER_LIMIT), (4, AllocationStatus.SOLVER_FAILURE)]
)
def test_unsuccessful_backend_is_separate(
    monkeypatch: pytest.MonkeyPatch, solver_code: int, status: AllocationStatus
) -> None:
    """Preserve backend codes without claiming a successful audited proposal."""
    graph, plan, rates = _fixture()

    def stopped(*args: object) -> tuple[int, str, None, None]:
        return solver_code, "synthetic termination", None, None

    monkeypatch.setattr(allocation, "_run_highs", stopped)
    result = _solve(graph, plan, rates)
    assert result.status is status
    assert result.solver_status == solver_code
    assert result.solver_message == "synthetic termination"
    assert result.plan is None


def test_solver_success_cannot_bypass_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject a purported solution that violates the physical borrow capacity."""
    graph, plan, rates = _fixture()

    def bad_flow(*args: object) -> tuple[int, str, list[float], float]:
        return 0, "synthetic success", [8.0, 0.0, 8.0], 24.0

    monkeypatch.setattr(allocation, "_run_highs", bad_flow)
    result = _solve(graph, plan, rates)
    assert result.status is AllocationStatus.AUDIT_REJECTED
    assert result.solver_status == 0
    assert result.audit is not None
    assert result.audit.status is RuleStatus.FAIL
    assert "cumulative_capacity" in {finding.code for finding in result.audit.findings}
    assert result.cost is None


@pytest.mark.parametrize("value", [nan, inf, -1.0])
def test_invalid_rate(value: float) -> None:
    """Reject malformed numeric inputs at their boundaries."""
    with pytest.raises(ValueError, match="money_per_dry_t_km"):
        HaulArcRate("a-j", value, EVIDENCE)


def test_invalid_scope_inputs() -> None:
    """Reject crossed revisions, unsupported state and ambiguous arc evidence."""
    graph, plan, rates = _fixture()
    with pytest.raises(ValueError, match="declared project and graph"):
        _solve(replace(graph, revision=_ref("other graph")), plan, rates)
    with pytest.raises(ValueError, match="different stage"):
        _solve(graph, plan, replace(rates, stage=_ref("other stage")))
    with pytest.raises(ValueError, match="one material"):
        _solve(
            graph,
            replace(plan, accounts=(replace(plan.accounts[0], state=MaterialState.COMPACTED), *plan.accounts[1:])),
            rates,
        )
    with pytest.raises(ValueError, match="absent arc"):
        _solve(graph, plan, replace(rates, arcs=(*rates.arcs, HaulArcRate("unknown", 1, EVIDENCE))))
    with pytest.raises(ValueError, match="common path basis"):
        _solve(replace(graph, arcs=(replace(graph.arcs[0], path_basis="alternative"), *graph.arcs[1:])), plan, rates)
    with pytest.raises(ValueError, match="Duplicate"):
        replace(rates, arcs=(*rates.arcs, rates.arcs[0]))


def test_objective_replay_uses_primal_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep solver summation round-off separate from primal path replay."""
    graph, plan, rates = _fixture()

    def optimal_flow(*args: object) -> tuple[int, str, list[float], float]:
        return 0, "synthetic success", [5.0, 3.0, 8.0], 27.0 - 3e-9

    monkeypatch.setattr(allocation, "_run_highs", optimal_flow)
    result = _solve(graph, plan, rates)
    assert result.status is AllocationStatus.AUDITED
    assert result.cost == 27
    assert result.solver_objective == 27.0 - 3e-9


def test_tiny_coefficient_units_do_not_hide_cost_preference() -> None:
    """Scale per-tonne costs before HiGHS applies its absolute dual tolerance."""
    graph, template, rates = _fixture(1e-11, 3e-11, fill_t=8e10)
    graph = replace(
        graph,
        nodes=(
            replace(graph.nodes[0], cumulative_capacity=Capacity(5e10, EVIDENCE)),
            replace(graph.nodes[1], cumulative_capacity=Capacity(6e10, EVIDENCE)),
            *graph.nodes[2:],
        ),
    )
    rates = replace(rates, arcs=(*rates.arcs[:2], replace(rates.arcs[2], money_per_dry_t_km=0)))
    result = _solve(graph, template, rates)
    assert result.status is AllocationStatus.AUDITED
    assert result.cost == pytest.approx(1.9, abs=TOLERANCE_AUD, rel=0)
    assert result.plan is not None
    assert [flow.dry_mass_t for flow in result.plan.flows] == [5e10, 3e10]

    # An expensive optional direct arc must not hide the distinction between
    # the two cheaper paths, even though it would carry zero flow at the optimum.
    expensive = replace(graph.arcs[0], arc_id="expensive", destination="fill")
    graph = replace(graph, arcs=(*graph.arcs, expensive))
    rates = replace(rates, arcs=(*rates.arcs, HaulArcRate("expensive", 1e12, EVIDENCE)))
    unsupported = _solve(graph, template, rates)
    assert unsupported.status is AllocationStatus.SOLVER_FAILURE
    assert unsupported.solver_status is None
    assert "dual-feasibility scale" in unsupported.message
