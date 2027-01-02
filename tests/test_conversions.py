"""Independent synthetic checks for bounded conversion and construction order."""

from dataclasses import replace
from fractions import Fraction
from itertools import permutations

import pytest

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.conversions import (
    ConversionFacility,
    ConversionRecipe,
    ConversionSequenceAudit,
    ConversionYield,
    audit_conversion_sequence,
)
from alignment_checker.materials import (
    Capacity,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialFlow,
    MaterialPortion,
    MaterialRef,
    MaterialState,
    NodeKind,
    NodeOperation,
)

_TOLERANCE_T = 1e-9


def _ref(entity: str, revision: str = "1") -> RevisionRef:
    return RevisionRef("synthetic", entity, revision)


def _plan() -> tuple[HaulGraphRevision, HaulPlan, tuple[ConversionFacility, ...]]:
    """Model 100 t cut, 80 t product and 20 t residual; store and then place product."""
    first, second, evidence = _ref("strip"), _ref("place"), _ref("survey")
    ore = MaterialRef(_ref("rock"), "rock")
    product = MaterialRef(_ref("graded"), "fill")
    scrap = MaterialRef(_ref("reject"), "waste")
    bank, processed, loose, compacted = (
        MaterialState.BANK,
        MaterialState.PROCESSED,
        MaterialState.LOOSE,
        MaterialState.COMPACTED,
    )
    nodes = (
        HaulNode("cut", NodeKind.EXCAVATION),
        HaulNode("plant", NodeKind.TREATMENT),
        HaulNode("yard", NodeKind.STOCKPILE),
        HaulNode("tip", NodeKind.DISPOSAL, Capacity(20, evidence)),
        HaulNode("fill", NodeKind.FILL),
    )
    routes = (
        (first, "mine", "cut", "plant", 1_000, 100),
        (first, "yard", "plant", "yard", 2_000, 80),
        (first, "tip", "plant", "tip", 3_000, 20),
        (second, "place", "yard", "fill", 4_000, 80),
    )
    arcs = tuple(
        HaulArc(stage, path, source, target, distance, "haul path", evidence, RuleStatus.PASS, Capacity(cap, evidence))
        for stage, path, source, target, distance, cap in routes
    )

    operations = tuple(
        NodeOperation(stage, node, RuleStatus.PASS, Capacity(cap, evidence))
        for stage, node, cap in (
            (first, "cut", 100),
            (first, "plant", 100),
            (first, "yard", 80),
            (first, "tip", 20),
            (second, "yard", 80),
            (second, "fill", 80),
        )
    )
    graph = HaulGraphRevision(_ref("graph"), _ref("frame"), nodes, arcs, operations)
    wash = ConversionRecipe(
        _ref("grade-rock"),
        ore,
        bank,
        (ConversionYield(product, processed, Fraction(4, 5)), ConversionYield(scrap, loose, Fraction(1, 5))),
    )
    place = ConversionRecipe(
        _ref("place-fill"), product, processed, (ConversionYield(product, compacted, Fraction(1)),)
    )
    facilities = (
        ConversionFacility(first, "plant", Capacity(100, evidence), (wash,)),
        ConversionFacility(second, "fill", Capacity(80, evidence), (place,)),
    )
    flows = (
        MaterialFlow(first, _ref("mine"), "cut", "plant", ore, bank, 100, ("mine",)),
        MaterialFlow(first, _ref("store"), "plant", "yard", product, processed, 80, ("yard",)),
        MaterialFlow(first, _ref("dump"), "plant", "tip", scrap, loose, 20, ("tip",)),
        MaterialFlow(second, _ref("deliver"), "yard", "fill", product, processed, 80, ("place",)),
    )
    transformations = (
        wash.author_event(first, _ref("process"), "plant", 100),
        place.author_event(second, _ref("compact"), "fill", 80),
    )
    stages = (
        HaulStage(first, (_ref("mine"), _ref("process"), _ref("store"), _ref("dump")), evidence),
        HaulStage(second, (_ref("deliver"), _ref("compact")), evidence),
    )
    accounts = (
        MaterialAccount(first, "cut", ore, bank, evidence, production_t=100),
        MaterialAccount(first, "plant", ore, bank, evidence),
        MaterialAccount(first, "plant", product, processed, evidence),
        MaterialAccount(first, "plant", scrap, loose, evidence),
        MaterialAccount(first, "yard", product, processed, evidence, closing_t=80),
        MaterialAccount(first, "tip", scrap, loose, evidence, consumption_t=20),
        MaterialAccount(second, "yard", product, processed, evidence, opening_t=80),
        MaterialAccount(second, "fill", product, processed, evidence),
        MaterialAccount(second, "fill", product, compacted, evidence, consumption_t=80),
    )
    return (
        graph,
        HaulPlan(_ref("plan"), _ref("scenario"), graph.revision, evidence, stages, accounts, flows, transformations),
        facilities,
    )


def _codes(result: ConversionSequenceAudit) -> set[str]:
    return {finding.code for finding in result.findings}


def test_ordered_two_stage_product_residual_and_placement() -> None:
    """Check dry tonnes and transport measures against independently computed totals."""
    graph, plan, facilities = _plan()
    result = audit_conversion_sequence(graph, plan, facilities, tolerance_t=_TOLERANCE_T)
    cut_t = 100
    product_t, scrap_t = cut_t * 4 / 5, cut_t / 5
    assert result.status is RuleStatus.PASS
    assert result.haul.status is RuleStatus.PASS
    assert result.findings == ()
    assert [load.used_t for load in result.loads] == [cut_t, product_t]
    assert [load.remaining_t for load in result.loads] == [0, 0]
    assert [output.dry_mass_t for output in plan.transformations[0].outputs] == [product_t, scrap_t]
    assert plan.accounts[-1].consumption_t == product_t
    assert [leg.dry_t_km for leg in result.haul.legs] == [cut_t, product_t * 2, scrap_t * 3, product_t * 4]
    assert [stock.maximum_t for stock in result.haul.stockpiles] == [product_t, product_t]
    assert [stock.closing_t for stock in result.haul.stockpiles] == [product_t, 0]
    assert all(balance.residual_t == 0 for balance in result.haul.balances)


@pytest.mark.parametrize("stage_index", [0, 1])
def test_balanced_ledger_does_not_authorize_processing_before_delivery(stage_index: int) -> None:
    """Confirm a 100 t or 80 t causal deficit despite identical horizon totals."""
    graph, plan, facilities = _plan()
    stages = list(plan.stages)
    stage = stages[stage_index]
    order = stage.inventory_order
    assert order is not None
    stages[stage_index] = replace(stage, inventory_order=(order[1], order[0], *order[2:]))
    result = audit_conversion_sequence(graph, replace(plan, stages=tuple(stages)), facilities, tolerance_t=_TOLERANCE_T)
    assert result.haul.status is RuleStatus.PASS
    assert result.status is RuleStatus.FAIL
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert (finding.code, finding.event, finding.residual_t) == (
        "sequenced_material_shortage",
        order[1],
        (100, 80)[stage_index],
    )


@pytest.mark.parametrize("with_evidence", [True, False])
def test_missing_complete_order_preserves_hard_route_failure(with_evidence: bool) -> None:
    """Preserve a verified closure and unverified sequence independently."""
    graph, plan, facilities = _plan()
    stage = plan.stages[0]
    # All stockpile changes remain ordered, while receipt at the plant is omitted.
    unordered = replace(stage, inventory_order=(_ref("process"), _ref("store"), _ref("dump")))
    if not with_evidence:
        unordered = replace(stage, inventory_order=stage.inventory_order, order_evidence=None)
    closed = replace(graph.arcs[0], access=RuleStatus.FAIL)
    plan = replace(plan, stages=(unordered, plan.stages[1]))
    assert audit_conversion_sequence(graph, plan, facilities, tolerance_t=_TOLERANCE_T).status is RuleStatus.UNVERIFIED
    result = audit_conversion_sequence(
        replace(graph, arcs=(closed, *graph.arcs[1:])), plan, facilities, tolerance_t=_TOLERANCE_T
    )
    assert result.status is RuleStatus.FAIL
    assert "construction_order_unverified" in _codes(result)
    assert any(finding.code == "arc_closed" for finding in result.haul.findings)


def test_process_cap_is_independent_of_inbound_route_and_node_limits() -> None:
    """Apply capacity to total input across multiple events at the same facility."""
    graph, plan, facilities = _plan()
    stage = plan.stages[0]
    first_event = facilities[0].recipes[0].author_event(stage.revision, _ref("process"), "plant", 60)
    second_event = facilities[0].recipes[0].author_event(stage.revision, _ref("process2"), "plant", 40)
    stage = replace(
        stage, inventory_order=(_ref("mine"), first_event.event, second_event.event, _ref("store"), _ref("dump"))
    )
    plan = replace(
        plan, stages=(stage, plan.stages[1]), transformations=(first_event, second_event, plan.transformations[1])
    )
    capacity = facilities[0].capacity
    result = audit_conversion_sequence(
        graph,
        plan,
        (replace(facilities[0], capacity=replace(capacity, limit_t=99)), facilities[1]),
        tolerance_t=_TOLERANCE_T,
    )
    assert result.haul.status is RuleStatus.PASS
    assert result.status is RuleStatus.FAIL
    assert _codes(result) == {"conversion_capacity"}
    assert result.loads[0].used_t == 100
    assert result.loads[0].remaining_t == -1
    assert result.findings[0].residual_t == 1


def test_yield_and_stale_approval_are_checked_separately() -> None:
    """Detect shifted yields even when dry mass remains conserved and retain a stale approval gap."""
    graph, plan, facilities = _plan()
    event, place = plan.transformations
    good, scrap = event.outputs
    skewed = replace(event, outputs=(replace(good, dry_mass_t=79), replace(scrap, dry_mass_t=21)))
    stale = replace(place, approval=_ref("place-fill", "old"))
    result = audit_conversion_sequence(
        graph, replace(plan, transformations=(skewed, stale)), facilities, tolerance_t=_TOLERANCE_T
    )
    assert result.status is RuleStatus.FAIL
    assert sorted(
        finding.residual_t or 0 for finding in result.findings if finding.code == "conversion_yield_mismatch"
    ) == [-1, 1]
    assert "conversion_recipe_unverified" in _codes(result)
    assert not any(finding.code == "processing_imbalance" for finding in result.haul.findings)


def test_missing_evidence_is_distinct_from_outside_limit_and_unbounded() -> None:
    """Keep quantity and balance evidence while reporting missing recipe or capacity evidence."""
    graph, plan, facilities = _plan()
    no_limit = replace(facilities[0], capacity=Capacity(None, _ref("unbounded")))
    unknown = replace(facilities[1], capacity=Capacity(70, None))
    result = audit_conversion_sequence(graph, plan, (no_limit, unknown), tolerance_t=_TOLERANCE_T)
    assert result.status is RuleStatus.UNVERIFIED
    assert _codes(result) == {"conversion_capacity_unverified"}
    assert [load.remaining_t for load in result.loads] == [None, None]
    missing = audit_conversion_sequence(graph, plan, (no_limit,), tolerance_t=_TOLERANCE_T)
    assert missing.status is RuleStatus.UNVERIFIED
    assert _codes(missing) == {"conversion_capacity_unverified", "conversion_recipe_unverified"}


def test_identity_binding_is_independent_of_matched_quantity() -> None:
    """Require the approved material revision and exact declared output set."""
    graph, plan, facilities = _plan()
    first, second = plan.transformations
    first = replace(
        first, input=replace(first.input, material=replace(first.input.material, revision=_ref("rock", "old")))
    )
    second = replace(second, outputs=(MaterialPortion(second.input.material, MaterialState.LOOSE, 80),))
    result = audit_conversion_sequence(
        graph, replace(plan, transformations=(first, second)), facilities, tolerance_t=_TOLERANCE_T
    )
    assert result.status is RuleStatus.FAIL
    assert _codes(result) == {"conversion_input_mismatch", "conversion_outputs_mismatch"}


def test_separate_stage_stock_carryover_failure_survives_order_verification() -> None:
    """Detect a phantom opening balance while preserving the processing loads."""
    graph, plan, facilities = _plan()
    accounts = list(plan.accounts)
    accounts[6] = replace(accounts[6], opening_t=81, closing_t=1)
    result = audit_conversion_sequence(
        graph, replace(plan, accounts=tuple(accounts)), facilities, tolerance_t=_TOLERANCE_T
    )
    assert result.status is RuleStatus.FAIL
    assert "carryover_imbalance" in {finding.code for finding in result.haul.findings}
    assert result.findings == ()


def test_recipe_and_facility_invariants() -> None:
    """Reject malformed share declarations and duplicate facility scope."""
    graph, plan, facilities = _plan()
    recipe = facilities[0].recipes[0]
    with pytest.raises(ValueError, match="all input dry mass"):
        replace(recipe, outputs=recipe.outputs[:1])
    with pytest.raises(ValueError, match="be distinct"):
        replace(recipe, outputs=(recipe.outputs[0], recipe.outputs[0]))
    with pytest.raises(ValueError, match="positive input"):
        recipe.author_event(plan.stages[0].revision, _ref("zero"), "plant", 0)
    with pytest.raises(ValueError, match="Duplicate conversion facility"):
        audit_conversion_sequence(graph, plan, (*facilities, facilities[0]), tolerance_t=_TOLERANCE_T)


def test_every_first_stage_order_matches_the_independent_precedence_control() -> None:
    """Only mine then process then either ordering of product and residual is feasible."""
    graph, plan, facilities = _plan()
    first_stage, last_stage = plan.stages
    by_name = {event.entity_id: event for event in first_stage.inventory_order or ()}
    expected = {
        ("mine", "process", "store", "dump"),
        ("mine", "process", "dump", "store"),
    }
    eligible: set[tuple[str, ...]] = set()
    for order in permutations(by_name):
        stages = replace(first_stage, inventory_order=tuple(by_name[name] for name in order)), last_stage
        result = audit_conversion_sequence(graph, replace(plan, stages=stages), facilities, tolerance_t=_TOLERANCE_T)
        if result.status is RuleStatus.PASS:
            eligible.add(order)
    assert eligible == expected


@pytest.mark.parametrize(
    ("process_limit_t", "remaining_t", "status"),
    [
        (1e306, None, RuleStatus.FAIL),
        (1e308, -1e308, RuleStatus.FAIL),
        (None, None, RuleStatus.UNVERIFIED),
    ],
)
def test_unrepresentable_processing_total_preserves_the_exact_capacity_decision(
    process_limit_t: float | None, remaining_t: float | None, status: RuleStatus
) -> None:
    """Keep verified capacity breaches and flag load reporting overflow."""
    stage, evidence = _ref("single stage"), _ref("survey")
    first = MaterialRef(_ref("initial"), "rock")
    second = MaterialRef(_ref("intermediate"), "fill")
    state = MaterialState.STOCKPILED
    mass_t = 1e308
    graph = HaulGraphRevision(
        _ref("graph"),
        _ref("frame"),
        (HaulNode("yard", NodeKind.STOCKPILE),),
        (),
        (NodeOperation(stage, "yard", RuleStatus.PASS, Capacity(mass_t, evidence)),),
    )
    recipes = (
        ConversionRecipe(_ref("forward"), first, state, (ConversionYield(second, state, Fraction(1)),)),
        ConversionRecipe(_ref("reverse"), second, state, (ConversionYield(first, state, Fraction(1)),)),
    )
    events = tuple(
        recipe.author_event(stage, _ref(f"batch {index}"), "yard", mass_t) for index, recipe in enumerate(recipes)
    )
    plan = HaulPlan(
        _ref("plan"),
        _ref("scenario"),
        graph.revision,
        evidence,
        (HaulStage(stage, tuple(event.event for event in events), evidence),),
        (
            MaterialAccount(stage, "yard", first, state, evidence, opening_t=mass_t, closing_t=mass_t),
            MaterialAccount(stage, "yard", second, state, evidence),
        ),
        transformations=events,
    )
    facility = ConversionFacility(stage, "yard", Capacity(process_limit_t, evidence), recipes)
    result = audit_conversion_sequence(graph, plan, (facility,), tolerance_t=_TOLERANCE_T)
    assert result.haul.status is RuleStatus.PASS
    assert result.status is status
    assert result.loads[0].used_t is None
    assert result.loads[0].remaining_t == remaining_t
    assert "conversion_load_unrepresentable" in _codes(result)
    breaches = [finding for finding in result.findings if finding.code == "conversion_capacity"]
    if process_limit_t is None:
        assert breaches == []
    else:
        (breach,) = breaches
        assert breach.status is RuleStatus.FAIL
        assert breach.residual_t == (-remaining_t if remaining_t is not None else None)
