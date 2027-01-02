"""Reconcile classified geological volumes, directed haul and fixed-plan prices."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest
from corridor_control import ref
from test_geology import CLAY, DESIGN, FRAME, GROSS, GROUND, LAYERS, ROCK, SOIL

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate
from alignment_checker.contracts import RuleStatus
from alignment_checker.geological_haul import (
    GeologicalChargeKind,
    GeologicalChargeScope,
    GeologicalHaulClass,
    GeologicalHaulResult,
    allocate_geological_haul,
    geological_haul_price_plan,
)
from alignment_checker.geology import classify_geology
from alignment_checker.materials import (
    Capacity,
    ConversionRule,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    MaterialState,
    NodeKind,
    NodeOperation,
)
from alignment_checker.pricing import (
    CarbonBasis,
    FinancialBasis,
    Ledger,
    Rate,
    RateBook,
    Rounding,
    RoundingPolicy,
    ValueRange,
    fixed_plan_delta,
    price_plan,
)

_EVIDENCE, _STAGE = ref("haul scope"), ref("stage")
_ROUNDING = RoundingPolicy(2, Rounding.HALF_EVEN)
_FINANCIAL = FinancialBasis("AUD", date(2027, 1, 1), "real", "fixture", _ROUNDING)
_TOLERANCE = 1e-9
_BALANCE = classify_geology(GROUND, DESIGN, LAYERS, gross=GROSS, approval=ref("geology"), fill=ROCK, replacement=ROCK)
_FREE = Capacity(None, _EVIDENCE)
_NODES = (
    HaulNode("soil-cut", NodeKind.EXCAVATION),
    HaulNode("soil-spoil", NodeKind.DISPOSAL, Capacity(8, _EVIDENCE)),
    HaulNode("clay-cut", NodeKind.EXCAVATION),
    HaulNode("clay-spoil", NodeKind.DISPOSAL, Capacity(24, _EVIDENCE)),
    HaulNode("rock-cut", NodeKind.EXCAVATION),
    HaulNode("rock-borrow", NodeKind.BORROW, Capacity(11, _EVIDENCE)),
    HaulNode("rock-fill", NodeKind.FILL),
)
_ARCS = tuple(
    HaulArc(_STAGE, origin, origin, destination, length, "surveyed", _EVIDENCE, RuleStatus.PASS, _FREE)
    for origin, destination, length in (
        ("soil-cut", "soil-spoil", 1000),
        ("clay-cut", "clay-spoil", 1000),
        ("rock-cut", "rock-fill", 2000),
        ("rock-borrow", "rock-fill", 5000),
    )
)
_GRAPH = HaulGraphRevision(
    ref("graph"),
    FRAME.ref,
    _NODES,
    _ARCS,
    tuple(NodeOperation(_STAGE, node.node_id, RuleStatus.PASS, _FREE) for node in _NODES),
)
_RATES = HaulAllocationRates(
    ref("arc prices"),
    _FINANCIAL,
    tuple(HaulArcRate(arc.arc_id, 2, _EVIDENCE) for arc in _ARCS),
    graph=_GRAPH.revision,
    stage=_STAGE,
)
_CLASSES = (
    GeologicalHaulClass(SOIL, ("soil-cut",), _EVIDENCE, _EVIDENCE, excavation="soil-cut", spoil="soil-spoil"),
    GeologicalHaulClass(CLAY, ("clay-cut",), _EVIDENCE, _EVIDENCE, excavation="clay-cut", spoil="clay-spoil"),
    GeologicalHaulClass(
        ROCK,
        ("rock-cut", "rock-borrow"),
        _EVIDENCE,
        _EVIDENCE,
        _EVIDENCE,
        excavation="rock-cut",
        borrow="rock-borrow",
        fill="rock-fill",
    ),
)
_DENSITIES = tuple(
    ConversionRule(ref(f"density {material.revision.entity_id} {state}"), material, state, density, _EVIDENCE)
    for material, state, density in (
        (SOIL, MaterialState.BANK, 2),
        (CLAY, MaterialState.BANK, 2),
        (ROCK, MaterialState.BANK, 3),
        (ROCK, MaterialState.COMPACTED, 0.75),
    )
)


def _solve(
    graph: HaulGraphRevision = _GRAPH,
    rates: HaulAllocationRates = _RATES,
    classes: tuple[GeologicalHaulClass, ...] = _CLASSES,
    conversions: tuple[ConversionRule, ...] = _DENSITIES,
) -> GeologicalHaulResult:
    return allocate_geological_haul(
        _BALANCE,
        graph,
        rates,
        classes,
        conversions,
        plan_revision=ref("haul plan"),
        scenario=ref("scenario"),
        coverage=_EVIDENCE,
        tolerance_t=_TOLERANCE,
        tolerance_cost=_TOLERANCE,
    )


def test_classified_volumes_reach_audited_haul_and_explicit_costs() -> None:
    """Check independent physical calculations through exact currency rounding."""
    result = _solve()
    assert result.status is AllocationStatus.AUDITED, result
    assert result.balance.replacement_m3 == Fraction(38, 3)
    plan, audit = result.plan, result.audit
    assert plan is not None
    assert audit is not None
    assert audit.status is RuleStatus.PASS
    assert all(item.residual_t == pytest.approx(0, abs=_TOLERANCE) for item in audit.balances)
    assert {flow.origin: flow.dry_mass_t for flow in plan.flows} == pytest.approx(
        {"soil-cut": 8, "clay-cut": 24, "rock-cut": 2, "rock-borrow": 10.5}, abs=_TOLERANCE, rel=0
    )
    assert all(flow.state is MaterialState.LOOSE for flow in plan.flows)
    assert [(change.input.state, change.outputs[0].state) for change in plan.transformations] == [
        (MaterialState.BANK, MaterialState.LOOSE),
        (MaterialState.BANK, MaterialState.LOOSE),
        (MaterialState.BANK, MaterialState.LOOSE),
        (MaterialState.LOOSE, MaterialState.COMPACTED),
        (MaterialState.BANK, MaterialState.LOOSE),
    ]
    assert {item.node_id: item.remaining_t for item in audit.capacity_balances} == pytest.approx(
        {"soil-spoil": 0, "clay-spoil": 0, "rock-borrow": 0.5}, abs=_TOLERANCE, rel=0
    )
    costs = {
        GeologicalChargeKind.HAUL: 2,
        GeologicalChargeKind.PLACEMENT: 6,
        GeologicalChargeKind.BORROW: 3,
        GeologicalChargeKind.SPOIL: 1,
    }
    fixed = geological_haul_price_plan(
        result,
        owner=ref("earthworks"),
        scope_evidence=_EVIDENCE,
        haul_rule=ref("verified haul"),
        charges=tuple(GeologicalChargeScope(kind, kind.value, Ledger.CAPEX) for kind in costs),
    )
    rated = {
        Rate(
            key.ledger,
            key.stage,
            key.scope,
            key.unit,
            key.material,
            key.state,
            ValueRange(*((Decimal(costs[GeologicalChargeKind(key.scope)]),) * 3)),
            (key.scope,),
            _EVIDENCE,
        )
        for charge in fixed.charges
        if (key := charge.key)
    }
    book = RateBook(
        ref("rate book"),
        _FINANCIAL,
        CarbonBasis(ref("carbon"), "fixture", "construction", _ROUNDING),
        tuple(sorted(rated, key=lambda rate: (rate.scope, rate.material.entity_id if rate.material else ""))),
    )
    priced = price_plan(fixed, book)
    assert priced.eligible
    assert priced.ledgers[0].total == ValueRange(*(Decimal("340.50"),) * 3)

    missing = price_plan(fixed, replace(book, rates=book.rates[1:]))
    assert not missing.eligible
    assert missing.ledgers[0].total is None

    changed = replace(
        book,
        revision=ref("revised rate book"),
        rates=tuple(
            replace(rate, value=ValueRange(*(Decimal(3),) * 3)) if rate.scope == "haul" else rate for rate in book.rates
        ),
    )
    assert fixed_plan_delta(priced, price_plan(fixed, changed), Ledger.CAPEX) == Decimal("88.50")


@pytest.mark.parametrize("gap", ["density", "loading", "rate", "borrow_right"])
def test_missing_evidence_never_returns_pricable_plan(gap: str) -> None:
    """Carry unresolved physical and economic inputs through to the result."""
    graph, rates, classes, conversions = _GRAPH, _RATES, _CLASSES, _DENSITIES
    if gap == "density":
        conversions = conversions[:-1]
    elif gap == "loading":
        classes = (*classes[:-1], replace(classes[-1], loading_approval=None))
    elif gap == "rate":
        rates = replace(rates, arcs=rates.arcs[:-1])
    else:
        graph = replace(
            graph,
            nodes=tuple(
                replace(node, cumulative_capacity=None) if node.node_id == "rock-borrow" else node
                for node in graph.nodes
            ),
        )
    result = _solve(graph, rates, classes, conversions)
    assert result.status is AllocationStatus.MISSING_EVIDENCE
    assert result.plan is None
    with pytest.raises(ValueError, match="Pricing requires an audited"):
        geological_haul_price_plan(
            result, owner=ref("earthworks"), scope_evidence=_EVIDENCE, haul_rule=ref("haul"), charges=()
        )


def test_closed_borrow_access_leaves_infeasible_rock_demand() -> None:
    """Spare rights or tonnage in the other classes cannot replace rock."""
    graph = replace(_GRAPH, arcs=(*_ARCS[:-1], replace(_ARCS[-1], access=RuleStatus.FAIL)))
    result = _solve(graph)
    assert result.status in (AllocationStatus.INFEASIBLE, AllocationStatus.SOLVER_INFEASIBLE)
    assert result.plan is None
    assert result.allocations[-1].fixed_mass is not None
    assert result.allocations[-1].fixed_mass.net_t == pytest.approx(-10.5, abs=_TOLERANCE, rel=0)


def test_partitions_reject_shared_capacity() -> None:
    """Independent solves cannot make a shared facility capacity claim."""
    classes = (_CLASSES[0], replace(_CLASSES[1], arc_ids=("soil-cut", "clay-cut")), _CLASSES[2])
    with pytest.raises(ValueError, match="disjoint nodes"):
        _solve(classes=classes)


@pytest.mark.parametrize(
    "field",
    ["revision", "graph", "scenario", "accounts", "flows", "transformations"],
)
def test_stale_audit_cannot_price_changed_plan(field: str) -> None:
    """Reject changed identities and content under an otherwise passing audit."""
    result = _solve()
    plan = result.plan
    assert plan is not None
    mutations = {
        "revision": replace(plan, revision=ref("different plan")),
        "graph": replace(plan, graph=ref("different graph")),
        "scenario": replace(plan, scenario=ref("different scenario")),
        "accounts": replace(plan, accounts=()),
        "flows": replace(plan, flows=plan.flows[1:]),
        "transformations": replace(plan, transformations=plan.transformations[1:]),
    }
    with pytest.raises(ValueError, match="exact audited geological inputs and haul plan"):
        geological_haul_price_plan(
            replace(result, plan=mutations[field]),
            owner=ref("earthworks"),
            scope_evidence=_EVIDENCE,
            haul_rule=ref("haul"),
            charges=(GeologicalChargeScope(GeologicalChargeKind.HAUL, "haul", Ledger.CAPEX),),
        )


@pytest.mark.parametrize("change", ["design revision", "reconciled volume"])
def test_stale_audit_cannot_price_changed_geology(change: str) -> None:
    """Pin both measurement identity and volume, even when totals reconcile."""
    result = _solve()
    balance = result.balance
    if change == "design revision":
        revised = replace(balance, design=ref("different formation"))
    else:
        index = len(balance.removals)
        fill = balance.measures[index]
        assert fill.volume_m3 is not None
        revised = replace(
            balance,
            gross=replace(balance.gross, fill_m3=balance.gross.fill_m3 + 100),
            measures=(
                *balance.measures[:index],
                replace(fill, volume_m3=fill.volume_m3 + 100),
                *balance.measures[index + 1 :],
            ),
        )
    with pytest.raises(ValueError, match="exact audited geological inputs and haul plan"):
        geological_haul_price_plan(
            replace(result, balance=revised),
            owner=ref("earthworks"),
            scope_evidence=_EVIDENCE,
            haul_rule=ref("haul"),
            charges=(GeologicalChargeScope(GeologicalChargeKind.PLACEMENT, "placement", Ledger.CAPEX),),
        )


def test_changed_audit_haul_distance_cannot_price() -> None:
    """Replay measurements independently before accepting an audited leg."""
    result = _solve()
    audit = result.audit
    assert audit is not None
    altered = replace(audit, legs=(replace(audit.legs[0], dry_t_km=0), *audit.legs[1:]))
    with pytest.raises(ValueError, match="audit evidence matching the physical replay"):
        geological_haul_price_plan(
            replace(result, audit=altered),
            owner=ref("earthworks"),
            scope_evidence=_EVIDENCE,
            haul_rule=ref("haul"),
            charges=(GeologicalChargeScope(GeologicalChargeKind.HAUL, "haul", Ledger.CAPEX),),
        )
