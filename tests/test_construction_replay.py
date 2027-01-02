"""Independent two-route, two-event, two-material construction replay."""

from dataclasses import replace
from decimal import Decimal

import pytest
from test_coupled_crossings import (
    _ALTERNATIVES,  # pyright: ignore[reportPrivateUsage]
    _BOOK,  # pyright: ignore[reportPrivateUsage]
    _DATE,  # pyright: ignore[reportPrivateUsage]
    _SCOPE,  # pyright: ignore[reportPrivateUsage]
    _evidence,  # pyright: ignore[reportPrivateUsage]
    _name,  # pyright: ignore[reportPrivateUsage]
    _ref,  # pyright: ignore[reportPrivateUsage]
)

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate
from alignment_checker.construction import ConstructionBasis, Deposit, construction_plan
from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor_capex import CapitalPackage, price_corridor
from alignment_checker.coupled_crossings import (
    CapitalEvidence,
    ConfigurationEvidence,
    CoupledConfiguration,
    select_coupled_crossings,
)
from alignment_checker.earthworks import QuantityKey, Volume
from alignment_checker.formation import HeightCondition
from alignment_checker.layer_balance import LayerOverlap, LayerOverlapApproval, reconcile_layers
from alignment_checker.materials import (
    Capacity,
    ConversionRule,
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
from alignment_checker.pricing import ChargeKey, FixedPlan, Ledger, MeasureUnit, Rate, ValueRange
from alignment_checker.shared_schedule import allocate_shared_schedule

FIRST, SECOND = _ref("cut stage"), _ref("fill stage")
WORKS = _ref("formation and delivery")
MASS = _ref("dry mass")
SOURCE = _ref("synthetic schedule evidence")
SCOPE = replace(
    _SCOPE,
    ref=_ref("integrated study"),
    cost_scope=_ref("integrated scope"),
    rate_book=_ref("integrated rates"),
    hard_rules=(*_SCOPE.hard_rules, MASS),
    capital_stages=(FIRST, SECOND, _SCOPE.stage),
)
ITEMS = (
    QuantityKey(_ref("soil"), _ref("compacted"), HeightCondition.FILL, False),
    QuantityKey(_ref("base"), _ref("placed"), HeightCondition.FILL, True),
)
PLACEMENT = tuple(
    ChargeKey(WORKS, SECOND, _ref("place"), "place", Ledger.CAPEX, MeasureUnit.M3, q.item, q.state.entity_id)
    for q in ITEMS
)
MOVES = tuple(
    ChargeKey(WORKS, s, _ref("haul " + s.entity_id), "haul", Ledger.CAPEX, MeasureUnit.DRY_T_KM, q.item, "loose")
    for s in (FIRST, SECOND)
    for q in ITEMS
)
BOOK = replace(
    _BOOK,
    revision=SCOPE.rate_book,
    rates=(
        *_BOOK.rates,
        *(
            Rate(
                k.ledger,
                k.stage,
                k.scope,
                k.unit,
                k.material,
                k.state,
                ValueRange.exact(Decimal(price)),
                (k.scope,),
                SOURCE,
            )
            for k, price in zip(PLACEMENT + MOVES, (6, 10, 1, 1, 1, 1), strict=True)
        ),
    ),
)


def _works(route: str) -> FixedPlan:
    # This envelope explicitly includes the entire installed base.
    scale = 10 if route == "west" else 1
    takeoff = _ref(route + " takeoff")
    fill, layer = ITEMS
    gross = (Volume(fill, 5 * scale), Volume(layer, 2 * scale))
    rows = (LayerOverlap(layer, fill, 2 * scale),)
    approval = LayerOverlapApproval(SOURCE, takeoff, SECOND, SCOPE.scenario, fill.state, gross, rows)
    net = reconcile_layers(
        gross, takeoff=takeoff, stage=SECOND, scenario=SCOPE.scenario, approval=approval, overlaps=rows, tolerance_m3=0
    )
    assert tuple(v.volume_m3 for v in net.volumes) == (3 * scale, 2 * scale)
    nodes = (
        HaulNode("cut", NodeKind.EXCAVATION),
        HaulNode("store", NodeKind.STOCKPILE),
        HaulNode("road", NodeKind.FILL),
    )
    cap = Capacity(100, SOURCE)
    arcs = (
        HaulArc(FIRST, "out", "cut", "store", 1000, "ground", SOURCE, RuleStatus.PASS, cap),
        HaulArc(SECOND, "in", "store", "road", 2000, "ground", SOURCE, RuleStatus.PASS, cap),
    )
    ops = tuple(NodeOperation(stage, node.node_id, RuleStatus.PASS, cap) for stage in (FIRST, SECOND) for node in nodes)
    graph = HaulGraphRevision(_ref(route + " network"), _ref("grid"), nodes, arcs, ops)
    accounts: list[MaterialAccount] = []
    deposits: list[Deposit] = []
    for row, key in zip(net.volumes, PLACEMENT, strict=True):
        mat = MaterialRef(row.key.item, row.key.item.entity_id)
        density = ConversionRule(_ref(mat.class_id + " density"), mat, MaterialState.COMPACTED, 2, SOURCE)
        loose = MaterialState.LOOSE
        deposits.append(Deposit(row.key, density, "road", loose, key))
        mass = row.volume_m3 * 2
        accounts.extend(
            (
                MaterialAccount(FIRST, "cut", mat, loose, SOURCE, production_t=mass),
                MaterialAccount(FIRST, "store", mat, loose, SOURCE),
                MaterialAccount(SECOND, "store", mat, loose, SOURCE),
                MaterialAccount(SECOND, "road", mat, loose, SOURCE, consumption_t=mass),
            )
        )
    template = HaulPlan(
        _ref(route + " schedule"),
        SCOPE.scenario,
        graph.revision,
        SOURCE,
        tuple(HaulStage(s, order_evidence=SOURCE) for s in (FIRST, SECOND)),
        tuple(accounts),
    )
    rates = tuple(
        HaulAllocationRates(
            _ref(a.arc_id + " quote"),
            BOOK.financial,
            (HaulArcRate(a.arc_id, 1, SOURCE),),
            graph=graph.revision,
            stage=a.stage,
        )
        for a in arcs
    )
    solved = allocate_shared_schedule(graph, template, rates, tolerance_t=0, tolerance_cost=0)
    assert solved.status is AllocationStatus.AUDITED
    assert solved.plan is not None
    assert solved.cost == 30 * scale
    assert solved.audit is not None
    stocks = {s.stage: (s.opening_t, s.closing_t) for s in solved.audit.stockpiles}
    assert stocks == {FIRST: (0, 10 * scale), SECOND: (10 * scale, 0)}
    assert {
        (a.stage, a.material.revision): (a.opening_t, a.closing_t) for a in solved.plan.accounts if a.node_id == "store"
    } == {
        (FIRST, fill.item): (0, 6 * scale),
        (FIRST, layer.item): (0, 4 * scale),
        (SECOND, fill.item): (6 * scale, 0),
        (SECOND, layer.item): (4 * scale, 0),
    }
    basis = ConstructionBasis(
        _ref(route + " placement"),
        SCOPE.scenario,
        takeoff,
        net.volumes,
        solved.plan,
        graph,
        SOURCE,
        MASS,
        tuple(deposits),
        MOVES,
    )
    plan = construction_plan(basis, takeoff, net.volumes, graph, solved.plan, tolerance_t=0)
    assert {c.key: c.quantity for c in plan.charges} == {
        key: ValueRange.exact(Decimal(quantity * scale))
        for key, quantity in zip(PLACEMENT + MOVES, (3, 2, 6, 4, 12, 8), strict=True)
    }
    return plan


@pytest.mark.parametrize("reverse", [False, True])
def test_integrated_selection(reverse: bool) -> None:
    """Compare all eight priced configurations against independent arithmetic."""
    packages = {route: _works(route) for route in ("west", "east")}

    def assess(config: CoupledConfiguration) -> ConfigurationEvidence:
        ev = _evidence(config)
        assert ev.capital is not None
        works = packages[_name(config)[0]]
        sites = replace(ev.capital.plan, required_rules=_SCOPE.hard_rules)
        inventory = (
            CapitalPackage(sites.revision, SCOPE.cost_scope, ev.capital.charges, _SCOPE.hard_rules),
            CapitalPackage(works.revision, SOURCE, PLACEMENT + MOVES, (MASS,)),
        )
        if reverse:
            inventory = inventory[::-1]
        revision = _ref(ev.ref.entity_id + " combined")
        combined = price_corridor(revision, SCOPE.scenario, SCOPE.cost_scope, inventory, (sites, works), BOOK).combined
        by_package = {c.rule: c for c in combined.plan.hard_checks}
        checks = (
            replace(by_package[sites.revision], rule=_SCOPE.hard_rules[0]),
            replace(by_package[works.revision], rule=MASS),
        )
        plan = replace(combined.plan, required_rules=SCOPE.hard_rules, hard_checks=checks)
        capital = CapitalEvidence(
            config, _ref(revision.entity_id + " inventory"), ev.capital.charges + PLACEMENT + MOVES, plan
        )
        return replace(ev, ref=revision, checks=checks, capital=capital)

    result = select_coupled_crossings(SCOPE, _ALTERNATIVES, assess, BOOK, _DATE, budget=8)
    assert len(result.trials) == 8
    assert result.selected is not None
    assert _name(result.selected) == ("east", "small", "relief")
    for trial in result.trials:
        route, upper, lower = _name(trial.configuration)
        total = (
            (680 if route == "west" else 68 + 200)
            + (1000 if upper == "small" else 1400)
            + (500 if lower == "floodway" else 800)
        )
        failed = lower == "floodway" and (upper == "small" or route == "west")
        assert trial.status is (RuleStatus.FAIL if failed else RuleStatus.PASS)
        assert trial.capex == ValueRange.exact(Decimal(total))
        assert trial.evidence is not None
        footprint_failed = (route, upper, lower) == ("west", "large", "floodway")
        assert {c.rule: c.status for c in trial.evidence.checks} == {
            MASS: RuleStatus.PASS,
            _SCOPE.hard_rules[0]: RuleStatus.FAIL if footprint_failed else RuleStatus.PASS,
        }
        assert tuple(e.status for e in trial.events) == (
            RuleStatus.PASS,
            RuleStatus.FAIL if (upper, lower) == ("small", "floodway") else RuleStatus.PASS,
        )
