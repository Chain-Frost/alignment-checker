"""Analytic controls for the ADR 0011 dry-solids and fixed-haul boundary."""

from dataclasses import replace
from math import inf, nan

import pytest

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.materials import (
    Capacity,
    ConversionRule,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialFlow,
    MaterialMeasure,
    MaterialPortion,
    MaterialRef,
    MaterialState,
    MaterialTransformation,
    NodeKind,
    NodeOperation,
    audit_haul_plan,
    measure_dry_mass,
    measure_volume,
)

_TOL = 1e-9
_BANK = MaterialState.BANK
_LOOSE = MaterialState.LOOSE
_COMPACTED = MaterialState.COMPACTED


def _ref(entity: str) -> RevisionRef:
    return RevisionRef("synthetic", entity, "1")


_A = MaterialRef(_ref("A"), "suitable")
_B = MaterialRef(_ref("B"), "unsuitable")
_S1 = _ref("S1")
_S2 = _ref("S2")
_EVIDENCE = _ref("approved synthetic control")
_UNBOUNDED = Capacity(None, _EVIDENCE)
_PASS = RuleStatus.PASS


def _arc(
    key: str,
    origin: str,
    destination: str,
    length: float,
    stage: RevisionRef = _S1,
    *,
    capacity: Capacity = _UNBOUNDED,
) -> HaulArc:
    return HaulArc(stage, key, origin, destination, length, "operational path", _ref(key), _PASS, capacity)


def _account(
    node: str, state: MaterialState, material: MaterialRef = _A, stage: RevisionRef = _S1, **values: float | None
) -> MaterialAccount:
    return MaterialAccount(stage, node, material, state, _EVIDENCE, **values)


def _flow(
    event: str,
    origin: str,
    destination: str,
    dry_t: float,
    path: tuple[str, ...],
    material: MaterialRef = _A,
    stage: RevisionRef = _S1,
) -> MaterialFlow:
    return MaterialFlow(stage, _ref(event), origin, destination, material, _LOOSE, dry_t, path)


def _transform(
    event: str, node: str, material: MaterialRef, source: MaterialState, target: MaterialState, dry_t: float
) -> MaterialTransformation:
    return MaterialTransformation(
        _S1,
        _ref(event),
        node,
        MaterialPortion(material, source, dry_t),
        (MaterialPortion(material, target, dry_t),),
        _EVIDENCE,
    )


def _graph(
    nodes: tuple[HaulNode, ...], arcs: tuple[HaulArc, ...], operations: tuple[NodeOperation, ...] = ()
) -> HaulGraphRevision:
    if not operations:
        operations = tuple(NodeOperation(_S1, node.node_id, _PASS, _UNBOUNDED) for node in nodes)
    return HaulGraphRevision(_ref("haul network"), _ref("local frame"), nodes, arcs, operations)


def _plan(
    graph: HaulGraphRevision,
    accounts: tuple[MaterialAccount, ...],
    flows: tuple[MaterialFlow, ...],
    *,
    stages: tuple[HaulStage, ...] = (HaulStage(_S1),),
    transformations: tuple[MaterialTransformation, ...] = (),
) -> HaulPlan:
    return HaulPlan(
        _ref("fixed plan"), _ref("scenario"), graph.revision, _EVIDENCE, stages, accounts, flows, transformations
    )


@pytest.fixture
def fixed_plan() -> tuple[HaulGraphRevision, HaulPlan]:
    """Independent arithmetic sets the ADR 0011 quantities and route distances."""
    nodes = (
        HaulNode("cut", NodeKind.EXCAVATION),
        HaulNode("pit", NodeKind.BORROW, Capacity(20, _EVIDENCE)),
        HaulNode("fill", NodeKind.FILL),
        HaulNode("tip", NodeKind.DISPOSAL, Capacity(40, _EVIDENCE)),
    )
    graph = _graph(
        nodes,
        (_arc("road", "cut", "fill", 2000), _arc("borrow", "pit", "fill", 5000), _arc("waste", "cut", "tip", 1000)),
    )
    accounts = (
        _account("cut", _BANK, production_t=200),
        _account("cut", _LOOSE),
        _account("cut", _BANK, _B, production_t=40),
        _account("cut", _LOOSE, _B),
        _account("pit", _BANK, production_t=20),
        _account("pit", _LOOSE),
        _account("fill", _COMPACTED, consumption_t=220),
        _account("fill", _LOOSE),
        _account("tip", _LOOSE, _B, consumption_t=40),
    )
    transformations = (
        _transform("excavate A", "cut", _A, _BANK, _LOOSE, 200),
        _transform("excavate B", "cut", _B, _BANK, _LOOSE, 40),
        _transform("excavate borrow", "pit", _A, _BANK, _LOOSE, 20),
        _transform("compact A", "fill", _A, _LOOSE, _COMPACTED, 220),
    )
    flows = (
        _flow("onsite haul", "cut", "fill", 200, ("road",)),
        _flow("borrow haul", "pit", "fill", 20, ("borrow",)),
        _flow("disposal haul", "cut", "tip", 40, ("waste",), _B),
    )
    return graph, _plan(graph, accounts, flows, transformations=transformations)


def test_measured_states_and_approval() -> None:
    """Distinguish dry tonnes, state-specific volume and missing approval."""
    bank_a = MaterialMeasure(_A, _BANK, _EVIDENCE, volume_m3=100)
    bank_b = MaterialMeasure(_B, _BANK, _EVIDENCE, volume_m3=20)
    compacted_a = MaterialMeasure(_A, _COMPACTED, _EVIDENCE, volume_m3=110)
    density_a = ConversionRule(_ref("bank A"), _A, _BANK, 2, _EVIDENCE)
    density_b = ConversionRule(_ref("bank B"), _B, _BANK, 2, _EVIDENCE)
    compacted = ConversionRule(_ref("compacted"), _A, _COMPACTED, 2, _EVIDENCE)
    loose = ConversionRule(_ref("loose"), _A, _LOOSE, 1.6, _EVIDENCE)
    assert measure_dry_mass(bank_a, density_a) == pytest.approx(200, abs=_TOL, rel=0)
    assert measure_dry_mass(bank_b, density_b) == pytest.approx(40, abs=_TOL, rel=0)
    assert measure_dry_mass(compacted_a, compacted) == pytest.approx(220, abs=_TOL, rel=0)
    assert measure_volume(MaterialMeasure(_A, _LOOSE, _EVIDENCE, dry_mass_t=200), loose) == pytest.approx(
        125, abs=_TOL, rel=0
    )
    assert measure_volume(MaterialMeasure(_A, _LOOSE, _EVIDENCE, dry_mass_t=20), loose) == pytest.approx(
        12.5, abs=_TOL, rel=0
    )
    assert measure_dry_mass(replace(bank_a, volume_m3=10), density_a) == pytest.approx(20, abs=_TOL, rel=0)
    assert measure_dry_mass(bank_a) is None
    assert measure_dry_mass(bank_a, replace(density_a, approval=None)) is None
    assert measure_dry_mass(replace(bank_a, evidence=None), density_a) is None
    with pytest.raises(ValueError, match="does not match"):
        measure_dry_mass(bank_a, compacted)
    with pytest.raises(ValueError, match="exactly one"):
        replace(bank_a, dry_mass_t=200)


@pytest.mark.parametrize("invalid", [nan, inf, -1])
def test_reject_invalid_mass_and_density(invalid: float) -> None:
    """Reject negative and nonfinite quantities or densities at input."""
    with pytest.raises(ValueError, match="volume_m3"):
        MaterialMeasure(_A, _BANK, _EVIDENCE, volume_m3=invalid)
    with pytest.raises(ValueError, match="dry_density"):
        ConversionRule(_ref("bank density"), _A, _BANK, invalid, _EVIDENCE)


def test_fixed_plan_conserves_each_state_and_charges_only_scoped_distance(
    fixed_plan: tuple[HaulGraphRevision, HaulPlan],
) -> None:
    """Keep disposed solids and haul separate from suitable fill movements."""
    graph, plan = fixed_plan
    audit = audit_haul_plan(graph, plan, tolerance_t=_TOL)
    assert audit.status is _PASS
    assert not audit.findings
    assert (audit.plan, audit.graph, audit.scenario) == (plan.revision, graph.revision, plan.scenario)
    assert [balance.residual_t for balance in audit.balances] == pytest.approx(
        [0] * len(plan.accounts), abs=_TOL, rel=0
    )
    assert [leg.flow.event for leg in audit.legs] == [flow.event for flow in plan.flows]
    assert [leg.distance_m for leg in audit.legs] == pytest.approx([2000, 5000, 1000], abs=_TOL, rel=0)
    assert [leg.dry_t_km for leg in audit.legs] == pytest.approx([400, 100, 40], abs=_TOL, rel=0)
    assert audit.balances[6].account.consumption_t == pytest.approx(220, abs=_TOL, rel=0)
    assert audit.balances[8].account.consumption_t == pytest.approx(40, abs=_TOL, rel=0)
    assert [(item.node_id, item.remaining_t) for item in audit.capacity_balances] == [("pit", 0), ("tip", 0)]


def test_fixed_plan_closed_borrow_and_exhausted_or_unknown_capacity(
    fixed_plan: tuple[HaulGraphRevision, HaulPlan],
) -> None:
    """Separate an unavailable route, exhausted rights and missing evidence."""
    graph, plan = fixed_plan
    closed = replace(graph, arcs=(graph.arcs[0], replace(graph.arcs[1], access=RuleStatus.FAIL), graph.arcs[2]))
    routed = audit_haul_plan(closed, plan, tolerance_t=_TOL)
    assert routed.status is RuleStatus.FAIL
    assert routed.legs[1].status is RuleStatus.FAIL
    assert routed.legs[1].dry_t_km == pytest.approx(100, abs=_TOL, rel=0)
    only_onsite = replace(
        plan,
        accounts=tuple(a for a in plan.accounts if a.node_id != "pit"),
        flows=(plan.flows[0], plan.flows[2]),
        transformations=(plan.transformations[0], plan.transformations[1], plan.transformations[3]),
    )
    deficit = audit_haul_plan(closed, only_onsite, tolerance_t=_TOL)
    assert [(f.material, f.state, f.residual_t) for f in deficit.findings if f.code == "dry_mass_imbalance"] == [
        (_A, _LOOSE, -20)
    ]
    for capacity, status, code in (
        (Capacity(19, _EVIDENCE), RuleStatus.FAIL, "cumulative_capacity"),
        (Capacity(None, None), RuleStatus.UNVERIFIED, "cumulative_capacity_unknown"),
    ):
        pit = replace(graph.nodes[1], cumulative_capacity=capacity)
        updated = replace(graph, nodes=(graph.nodes[0], pit, *graph.nodes[2:]))
        result = audit_haul_plan(updated, plan, tolerance_t=_TOL)
        assert result.status is status
        assert [finding.code for finding in result.findings] == [code]


def test_invalid_identity_missing_route_and_cross_project(
    fixed_plan: tuple[HaulGraphRevision, HaulPlan],
) -> None:
    """Keep missing support visible and reject duplicate or mismatched identities."""
    graph, plan = fixed_plan
    with pytest.raises(ValueError, match="Duplicate physical event"):
        replace(plan, flows=(*plan.flows, replace(plan.flows[0], event=replace(plan.flows[0].event, revision_id="2"))))
    with pytest.raises(ValueError, match="different graph"):
        audit_haul_plan(graph, replace(plan, graph=_ref("other graph")), tolerance_t=_TOL)
    with pytest.raises(ValueError, match="same project"):
        replace(plan.flows[0], event=RevisionRef("other", "haul", "1"))
    missing = replace(plan.flows[0], path=("absent",))
    audit = audit_haul_plan(graph, replace(plan, flows=(missing, *plan.flows[1:])), tolerance_t=_TOL)
    assert audit.status is RuleStatus.UNVERIFIED
    assert audit.legs[0].dry_t_km is None
    assert [finding.code for finding in audit.findings] == ["arc_unknown"]


def test_processing_residual_and_incompatible_material_are_distinct(
    fixed_plan: tuple[HaulGraphRevision, HaulPlan],
) -> None:
    """Require a product and explicit residuals to conserve a local conversion."""
    graph, plan = fixed_plan
    first = plan.transformations[0]
    residual = MaterialPortion(_B, _LOOSE, 10)
    changed = replace(first, outputs=(MaterialPortion(_A, _LOOSE, 190), residual))
    without_residual = replace(changed, outputs=changed.outputs[:1])
    failed = audit_haul_plan(
        graph, replace(plan, transformations=(without_residual, *plan.transformations[1:])), tolerance_t=_TOL
    )
    assert [
        (finding.code, finding.residual_t) for finding in failed.findings if finding.code == "processing_imbalance"
    ] == [("processing_imbalance", -10)]
    adjusted = audit_haul_plan(
        graph, replace(plan, transformations=(changed, *plan.transformations[1:])), tolerance_t=_TOL
    )
    assert {(finding.material, finding.residual_t) for finding in adjusted.findings} == {(_A, -10), (_B, 10)}
    wrong_material = replace(plan.flows[1], material=_B)
    wrong = audit_haul_plan(
        graph, replace(plan, flows=(plan.flows[0], wrong_material, plan.flows[2])), tolerance_t=_TOL
    )
    assert wrong.status is RuleStatus.FAIL
    assert any(finding.code == "account_missing" and finding.material == _B for finding in wrong.findings)
    assert any(finding.code == "dry_mass_imbalance" and finding.material == _A for finding in wrong.findings)


def _stock_case() -> tuple[HaulGraphRevision, HaulPlan]:
    nodes = (
        HaulNode("source", NodeKind.EXCAVATION),
        HaulNode("stock", NodeKind.STOCKPILE),
        HaulNode("sink", NodeKind.FILL),
    )
    operations = tuple(
        NodeOperation(_S1, node.node_id, _PASS, Capacity(20, _EVIDENCE) if node.node_id == "stock" else _UNBOUNDED)
        for node in nodes
    )
    graph = _graph(nodes, (_arc("in", "source", "stock", 500), _arc("out", "stock", "sink", 500)), operations)
    accounts = (
        _account("source", _LOOSE, production_t=10),
        _account("stock", _LOOSE, opening_t=15, closing_t=15),
        _account("sink", _LOOSE, consumption_t=10),
    )
    flows = (_flow("receipt", "source", "stock", 10, ("in",)), _flow("dispatch", "stock", "sink", 10, ("out",)))
    return graph, _plan(graph, accounts, flows)


@pytest.mark.parametrize(
    ("order", "expected", "minimum", "maximum"),
    [
        (("receipt", "dispatch"), RuleStatus.FAIL, 15, 25),
        (("dispatch", "receipt"), RuleStatus.PASS, 5, 15),
        (None, RuleStatus.UNVERIFIED, None, None),
    ],
)
def test_stockpile_sequence(
    order: tuple[str, ...] | None,
    expected: RuleStatus,
    minimum: float | None,
    maximum: float | None,
) -> None:
    """Opening and closing 15 t cannot prove intermediate capacity."""
    graph, plan = _stock_case()
    stage = HaulStage(_S1, tuple(map(_ref, order)) if order else None, _EVIDENCE)
    audit = audit_haul_plan(graph, replace(plan, stages=(stage,)), tolerance_t=_TOL)
    assert audit.status is expected
    (stock,) = audit.stockpiles
    assert (stock.opening_t, stock.closing_t, stock.minimum_t, stock.maximum_t) == (15, 15, minimum, maximum)
    assert audit.balances[1].residual_t == 0
    if expected is RuleStatus.FAIL:
        assert [(finding.code, finding.residual_t) for finding in audit.findings] == [("stockpile_capacity", 5)]


def test_stockpile_across_stages_and_missing_opening() -> None:
    """Carry documented inventory and reject dispatch unsupported by opening evidence."""
    nodes = (
        HaulNode("source", NodeKind.EXCAVATION),
        HaulNode("stock", NodeKind.STOCKPILE),
        HaulNode("sink", NodeKind.FILL),
    )
    operations = (
        NodeOperation(_S1, "source", _PASS, _UNBOUNDED),
        NodeOperation(_S1, "stock", _PASS, Capacity(20, _EVIDENCE)),
        NodeOperation(_S2, "stock", _PASS, Capacity(20, _EVIDENCE)),
        NodeOperation(_S2, "sink", _PASS, _UNBOUNDED),
    )
    graph = _graph(nodes, (_arc("in", "source", "stock", 500), _arc("out", "stock", "sink", 500, _S2)), operations)
    accounts = (
        _account("source", _LOOSE, production_t=20),
        _account("stock", _LOOSE, closing_t=20),
        _account("stock", _LOOSE, stage=_S2, opening_t=20),
        _account("sink", _LOOSE, stage=_S2, consumption_t=20),
    )
    flows = (_flow("load", "source", "stock", 20, ("in",)), _flow("unload", "stock", "sink", 20, ("out",), stage=_S2))
    stages = (HaulStage(_S1, (_ref("load"),), _EVIDENCE), HaulStage(_S2, (_ref("unload"),), _EVIDENCE))
    plan = _plan(graph, accounts, flows, stages=stages)
    audit = audit_haul_plan(graph, plan, tolerance_t=0)
    assert audit.status is _PASS
    assert [(sp.opening_t, sp.closing_t) for sp in audit.stockpiles] == [(0, 20), (20, 0)]
    missing = replace(
        plan, stages=stages[1:], flows=flows[1:], accounts=(replace(accounts[2], opening_t=None), accounts[3])
    )
    proof = audit_haul_plan(graph, missing, tolerance_t=_TOL)
    assert proof.status is RuleStatus.UNVERIFIED
    assert proof.balances[0].implied_closing_t is None
    wrong_opening = replace(plan, accounts=(*accounts[:2], replace(accounts[2], opening_t=19), accounts[3]))
    failure = audit_haul_plan(graph, wrong_opening, tolerance_t=_TOL)
    assert failure.status is RuleStatus.FAIL
    assert {f.code for f in failure.findings} == {"carryover_imbalance", "dry_mass_imbalance", "stockpile_shortage"}


def test_path_and_node_load_use_shared_capacity(fixed_plan: tuple[HaulGraphRevision, HaulPlan]) -> None:
    """Aggregate competing use and audit exact limits on shared arcs and transit nodes."""
    graph, plan = fixed_plan
    arcs = (
        _arc("road", "cut", "join", 1000),
        _arc("borrow", "pit", "join", 4000),
        _arc("shared", "join", "fill", 1000, capacity=Capacity(220, _EVIDENCE)),
        graph.arcs[2],
    )
    joined = replace(
        graph,
        nodes=(*graph.nodes, HaulNode("join", NodeKind.JUNCTION)),
        arcs=arcs,
        operations=(*graph.operations, NodeOperation(_S1, "join", _PASS, Capacity(220, _EVIDENCE))),
    )
    flows = (
        replace(plan.flows[0], path=("road", "shared")),
        replace(plan.flows[1], path=("borrow", "shared")),
        plan.flows[2],
    )
    updated = replace(plan, flows=flows)
    assert audit_haul_plan(joined, updated, tolerance_t=0).status is _PASS
    constrained = replace(
        joined,
        arcs=(*arcs[:2], replace(arcs[2], capacity=Capacity(219, _EVIDENCE)), arcs[3]),
        operations=(*joined.operations[:-1], replace(joined.operations[-1], capacity=Capacity(218, _EVIDENCE))),
    )
    failure = audit_haul_plan(constrained, updated, tolerance_t=_TOL)
    assert [(f.code, f.residual_t) for f in failure.findings] == [("node_capacity", 2), ("arc_capacity", 1)]

    reversed_path = replace(updated, flows=(replace(flows[0], path=("shared", "road")), *flows[1:]))
    failure = audit_haul_plan(joined, reversed_path, tolerance_t=_TOL)
    assert failure.status is RuleStatus.FAIL
    assert failure.legs[0].dry_t_km is None


def test_small_stock_transfer_above_a_large_capacity() -> None:
    """Resolve a 1 t exceedance even when the reported peak rounds to the limit."""
    graph, plan = _stock_case()
    limit = 1e16
    operations = (
        graph.operations[0],
        replace(graph.operations[1], capacity=Capacity(limit, _EVIDENCE)),
        graph.operations[2],
    )
    accounts = (
        replace(plan.accounts[0], production_t=1),
        replace(plan.accounts[1], opening_t=limit, closing_t=limit),
        replace(plan.accounts[2], consumption_t=1),
    )
    flows = tuple(replace(flow, dry_mass_t=1) for flow in plan.flows)
    stage = HaulStage(_S1, tuple(flow.event for flow in flows), _EVIDENCE)
    result = audit_haul_plan(
        replace(graph, operations=operations),
        replace(plan, stages=(stage,), accounts=accounts, flows=flows),
        tolerance_t=0,
    )
    assert result.status is RuleStatus.FAIL
    assert [(finding.code, finding.residual_t) for finding in result.findings] == [("stockpile_capacity", 1)]


def test_shared_arc_capacity_excess_below_reporting_resolution() -> None:
    """Summing signed loads and the limit preserves a one-tonne overload."""
    limit = 1e16
    graph = _graph(
        (HaulNode("cut", NodeKind.EXCAVATION), HaulNode("fill", NodeKind.FILL)),
        (_arc("main", "cut", "fill", 1000, capacity=Capacity(limit, _EVIDENCE)),),
    )
    accounts = (
        _account("cut", _LOOSE, _A, production_t=limit),
        _account("cut", _LOOSE, _B, production_t=1),
        _account("fill", _LOOSE, _A, consumption_t=limit),
        _account("fill", _LOOSE, _B, consumption_t=1),
    )
    flows = (_flow("A haul", "cut", "fill", limit, ("main",)), _flow("B haul", "cut", "fill", 1, ("main",), _B))
    result = audit_haul_plan(graph, _plan(graph, accounts, flows), tolerance_t=0)
    assert result.status is RuleStatus.FAIL
    assert [(finding.code, finding.residual_t) for finding in result.findings] == [("arc_capacity", 1)]


def test_known_overruns_survive_unknown_capacity_contributions(
    fixed_plan: tuple[HaulGraphRevision, HaulPlan],
) -> None:
    """Known nonnegative contributions can exceed a bound before evidence is complete."""
    graph, plan = fixed_plan
    pit = replace(graph.nodes[1], cumulative_capacity=Capacity(19, _EVIDENCE))
    graph = replace(graph, nodes=(graph.nodes[0], pit, *graph.nodes[2:]))
    plan = replace(plan, accounts=(*plan.accounts, _account("pit", _BANK, _B, production_t=None)))
    borrow = audit_haul_plan(graph, plan, tolerance_t=_TOL)
    assert borrow.status is RuleStatus.FAIL
    assert [(finding.code, finding.status, finding.residual_t) for finding in borrow.findings] == [
        ("cumulative_capacity", RuleStatus.FAIL, 1),
        ("balance_unknown", RuleStatus.UNVERIFIED, None),
    ]

    stock_graph, stock_plan = _stock_case()
    accounts = (*stock_plan.accounts, _account("stock", _LOOSE, _B, opening_t=6, closing_t=None))
    stockpile = audit_haul_plan(stock_graph, replace(stock_plan, accounts=accounts), tolerance_t=_TOL)
    assert stockpile.status is RuleStatus.FAIL
    assert [
        (finding.code, finding.residual_t) for finding in stockpile.findings if finding.status is RuleStatus.FAIL
    ] == [
        ("stockpile_capacity", 1),
    ]
    assert stockpile.stockpiles[0].closing_t is None


def test_known_intermediate_stockpile_subtotal_exceeds_limit() -> None:
    """A second material of unknown quantity cannot remove the known 25 t peak."""
    graph, plan = _stock_case()
    stage = HaulStage(_S1, (_ref("receipt"), _ref("dispatch")), _EVIDENCE)
    accounts = (*plan.accounts, _account("stock", _LOOSE, _B, opening_t=None, closing_t=None))
    updated = replace(plan, accounts=accounts, stages=(stage,))
    result = audit_haul_plan(graph, updated, tolerance_t=_TOL)
    assert result.status is RuleStatus.FAIL
    assert [(finding.code, finding.residual_t) for finding in result.findings if finding.status is RuleStatus.FAIL] == [
        ("stockpile_capacity", 5),
    ]
    assert result.stockpiles[0].maximum_t is None
    dispatched_first = replace(updated, stages=(replace(stage, inventory_order=(_ref("dispatch"), _ref("receipt"))),))
    assert audit_haul_plan(graph, dispatched_first, tolerance_t=_TOL).status is RuleStatus.UNVERIFIED
