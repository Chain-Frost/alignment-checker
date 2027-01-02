"""Analytic controls for finite joint material, route and schedule selection."""

from dataclasses import replace
from fractions import Fraction

import pytest

from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.conversions import ConversionFacility, ConversionRecipe, ConversionYield
from alignment_checker.joint_haul import JointHaulAlternative, JointHaulRates, JointHaulSearch, optimise_joint_haul
from alignment_checker.materials import (
    Capacity,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialFlow,
    MaterialRef,
    MaterialState,
    NodeKind,
    NodeOperation,
)
from alignment_checker.scheduling import ScheduleEvent, SchedulePolicy


def _ref(entity: str, version: str = "1") -> RevisionRef:
    return RevisionRef("synthetic", entity, version)


def _control() -> tuple[
    HaulGraphRevision, HaulPlan, tuple[ConversionFacility, ...], JointHaulRates, tuple[JointHaulAlternative, ...]
]:
    stage, evidence = _ref("stage"), _ref("survey")
    low = MaterialRef(_ref("A"), "low yield")
    high = MaterialRef(_ref("B"), "high yield")
    fill = MaterialRef(_ref("fill"), "processed fill")
    scrap = MaterialRef(_ref("scrap"), "residual")
    bank, processed, loose = MaterialState.BANK, MaterialState.PROCESSED, MaterialState.LOOSE
    recipes = (
        ConversionRecipe(
            _ref("recipe-A"),
            low,
            bank,
            (ConversionYield(fill, processed, Fraction(3, 4)), ConversionYield(scrap, loose, Fraction(1, 4))),
        ),
        ConversionRecipe(_ref("recipe-B"), high, bank, (ConversionYield(fill, processed, Fraction(1)),)),
    )
    nodes = (
        HaulNode("low", NodeKind.BORROW, Capacity(8, evidence)),
        HaulNode("high", NodeKind.BORROW, Capacity(8, evidence)),
        HaulNode("yard", NodeKind.STOCKPILE),
        HaulNode("fill", NodeKind.FILL),
        HaulNode("tip", NodeKind.DISPOSAL, Capacity(8, evidence)),
    )
    graph = HaulGraphRevision(
        _ref("graph"),
        _ref("frame"),
        nodes,
        tuple(
            HaulArc(stage, arc, start, end, length, "haul", evidence, RuleStatus.PASS, Capacity(8, evidence))
            for arc, start, end, length in (
                ("short-low", "low", "yard", 1000),
                ("long-low", "low", "yard", 1500),
                ("high", "high", "yard", 4000),
                ("short-fill", "yard", "fill", 1000),
                ("long-fill", "yard", "fill", 2000),
                ("tip", "yard", "tip", 1000),
            )
        ),
        tuple(NodeOperation(stage, node.node_id, RuleStatus.PASS, Capacity(8, evidence)) for node in nodes),
    )
    requirements = HaulPlan(
        _ref("requirements"),
        _ref("scenario"),
        graph.revision,
        evidence,
        (HaulStage(stage),),
        (MaterialAccount(stage, "fill", fill, processed, evidence, consumption_t=6),),
    )

    def alternative(name: str, use_low: bool, receipt_arc: str) -> JointHaulAlternative:
        recipe = recipes[0 if use_low else 1]
        source = "low" if use_low else "high"
        mass, duration = (8, 2) if use_low else (6, 1)
        supply = recipe.input_material
        receipt = MaterialFlow(stage, _ref("receipt", name), source, "yard", supply, bank, mass, (receipt_arc,))
        conversion = recipe.author_event(stage, _ref("conversion", name), "yard", mass)
        dispatch = MaterialFlow(
            stage,
            _ref("delivery", name),
            "yard",
            "fill",
            fill,
            processed,
            6,
            ("short-fill" if use_low else "long-fill",),
        )
        accounts = (
            *requirements.accounts,
            MaterialAccount(stage, source, supply, bank, evidence, production_t=mass),
            MaterialAccount(stage, "yard", supply, bank, evidence),
            MaterialAccount(stage, "yard", fill, processed, evidence),
        )
        flows = (receipt, dispatch)
        events = (
            ScheduleEvent(receipt.event, duration, 0),
            ScheduleEvent(conversion.event, duration, 0),
            ScheduleEvent(dispatch.event, duration, 1),
        )
        if use_low:
            tip = MaterialFlow(stage, _ref("tip", name), "yard", "tip", scrap, loose, 2, ("tip",))
            flows += (tip,)
            accounts += (
                MaterialAccount(stage, "yard", scrap, loose, evidence),
                MaterialAccount(stage, "tip", scrap, loose, evidence, consumption_t=2),
            )
            events += (ScheduleEvent(tip.event, 1, 0),)
        plan = replace(requirements, revision=_ref(name), flows=flows, accounts=accounts, transformations=(conversion,))
        return JointHaulAlternative(plan, SchedulePolicy(_ref("timing", name), "hour", events, ()))

    return (
        graph,
        requirements,
        (ConversionFacility(stage, "yard", Capacity(8, evidence), recipes),),
        JointHaulRates(_ref("rates"), "AUD", "haul", Fraction(2), Fraction(3), Fraction(1), Fraction(4)),
        (
            alternative("cheap", True, "short-low"),
            alternative("fast", False, "high"),
            alternative("long", True, "long-low"),
        ),
    )


def _run(
    graph: HaulGraphRevision,
    requirements: HaulPlan,
    facilities: tuple[ConversionFacility, ...],
    rates: JointHaulRates,
    alternatives: tuple[JointHaulAlternative, ...],
    budget: int = 146,
) -> JointHaulSearch:
    return optimise_joint_haul(
        graph, requirements, facilities, rates, alternatives, tolerance_t=1e-9, prefix_budget=budget
    )


def test_joint_tradeoff_matches_independent_mass_cost_and_time() -> None:
    """Compare two yields and competing routes with precomputed serial scores."""
    graph, requirements, facilities, rates, alternatives = _control()
    result = _run(graph, requirements, facilities, rates, alternatives[::-1])
    assert result.stop is Stop.COMPLETE
    assert result.frontier_complete
    assert not result.infeasible
    assert result.prefixes_visited == 65 + 16 + 65
    # Each sequence needs its own borrow receipt and processing before fill delivery.
    # Cheap: 16 t·km, 8 t processed and borrowed, 2 t disposal, 2+2+2 hours.
    # Fast: 36 t·km, 6 t processed and borrowed, 0 t disposal, 1+1+1 hours.
    # Long: a further 4 t·km with the same timings as cheap.
    expected = {"cheap": (72, 6, 8), "fast": (96, 3, 6), "long": (80, 6, 8)}
    for trial in result.trials:
        best = trial.schedule.best
        assert best is not None
        assert (trial.cost, best.weighted_completion_ticks, best.audit.loads[0].used_t) == expected[
            trial.alternative.entity_id
        ]
        assert best.audit.status is RuleStatus.PASS
        assert all(balance.residual_t == 0 for balance in best.audit.haul.balances)
        assert tuple(event.entity_id for event in (best.plan.stages[0].inventory_order or ()))[:3] == (
            "receipt",
            "conversion",
            "delivery",
        )
    assert [trial.alternative.entity_id for trial in result.frontier] == ["cheap", "fast"]


def test_closed_path_and_unknown_recipe_do_not_enter_frontier() -> None:
    """Keep physical rejection separate from unresolved evidence."""
    graph, requirements, facilities, rates, alternatives = _control()
    closed = replace(graph, arcs=(replace(graph.arcs[0], access=RuleStatus.FAIL), *graph.arcs[1:]))
    approved = replace(facilities[0], recipes=facilities[0].recipes[:1])
    result = _run(closed, requirements, (approved,), rates, alternatives)
    assert result.stop is Stop.COMPLETE
    cheap, fast, long = result.trials
    assert cheap.schedule.infeasible
    assert fast.schedule.unverified == 1
    assert long.schedule.optimal
    assert result.frontier == (long,)
    assert not result.frontier_complete
    assert not result.infeasible
    assert _run(closed, requirements, facilities, rates, alternatives[:1]).infeasible


def test_shared_budget_and_cancellation_retain_incumbent() -> None:
    """Distinguish exact exhaustion from a cap before or during an alternative."""
    graph, requirements, facilities, rates, alternatives = _control()
    for budget, tried in ((65, 1), (66, 2), (145, 3)):
        result = _run(graph, requirements, facilities, rates, alternatives, budget)
        assert result.stop is Stop.CAPPED
        assert result.prefixes_visited == budget
        assert len(result.trials) == tried
        assert result.frontier[0].alternative == alternatives[0].plan.revision
        assert not result.frontier_complete
        assert not result.infeasible

    calls = 0

    def cancelled() -> bool:
        nonlocal calls
        calls += 1
        return calls == 66

    result = optimise_joint_haul(
        graph, requirements, facilities, rates, alternatives, tolerance_t=1e-9, prefix_budget=146, cancelled=cancelled
    )
    assert result.stop is Stop.CANCELLED
    assert result.prefixes_visited == 65
    assert result.frontier == result.trials[:1]
    assert not result.frontier_complete


def test_comparison_rejects_changed_demand_or_milestone() -> None:
    """Validate the comparison scope before using a search budget."""
    graph, requirements, facilities, rates, alternatives = _control()
    cheap, fast, _ = alternatives
    changed_demand = replace(fast.plan.accounts[0], consumption_t=5)
    changed = replace(fast, plan=replace(fast.plan, accounts=(changed_demand, *fast.plan.accounts[1:])))
    with pytest.raises(ValueError, match="boundary accounts"):
        _run(graph, requirements, facilities, rates, (cheap, changed), 1)

    events = fast.timing.events
    changed = replace(fast, timing=replace(fast.timing, events=(*events[:-1], replace(events[-1], weight=2))))
    with pytest.raises(ValueError, match="weighted delivery milestones"):
        _run(graph, requirements, facilities, rates, (cheap, changed), 1)

    with pytest.raises(ValueError, match="timing unit"):
        _run(
            graph,
            requirements,
            facilities,
            rates,
            (cheap, replace(fast, timing=replace(fast.timing, tick_unit="minute"))),
            1,
        )

    with pytest.raises(ValueError, match="exact plan event"):
        _run(
            graph,
            requirements,
            facilities,
            rates,
            (cheap, replace(fast, timing=replace(fast.timing, events=events[1:]))),
            1,
        )


def test_rates_apply_only_to_the_declared_distance_basis() -> None:
    """Reject incompatible distance meanings across otherwise comparable routes."""
    graph, requirements, facilities, rates, alternatives = _control()
    incompatible = replace(graph, arcs=(*graph.arcs[:-1], replace(graph.arcs[-1], path_basis="straight-line")))
    with pytest.raises(ValueError, match="rate's path basis"):
        _run(incompatible, requirements, facilities, rates, alternatives)


def test_common_rate_change_reorders_the_frontier() -> None:
    """Revalue all feasible alternatives on the same revised price basis."""
    graph, requirements, facilities, rates, alternatives = _control()
    rates = replace(rates, revision=_ref("rates", "2"), conversion_per_t=Fraction(30))
    result = _run(graph, requirements, facilities, rates, alternatives)
    assert result.rates == rates.revision
    assert result.frontier_complete
    assert [trial.cost for trial in result.trials] == [288, 258, 296]
    assert [trial.alternative.entity_id for trial in result.frontier] == ["fast"]


def test_requires_reference_coverage_and_preflights_catalogue() -> None:
    """Reject incomplete comparison inputs before the prefix cap is used."""
    graph, requirements, facilities, rates, alternatives = _control()
    cheap, fast, _ = alternatives
    with pytest.raises(ValueError, match="coverage revision"):
        _run(graph, replace(requirements, coverage=None), facilities, rates, alternatives, 1)

    flows = (replace(fast.plan.flows[0], origin="absent"), *fast.plan.flows[1:])
    malformed = replace(fast, plan=replace(fast.plan, flows=flows))
    with pytest.raises(ValueError, match="flow references an absent node"):
        _run(graph, requirements, facilities, rates, (cheap, malformed), 1)

    transformations = (replace(fast.plan.transformations[0], node_id="absent"),)
    malformed = replace(fast, plan=replace(fast.plan, transformations=transformations))
    with pytest.raises(ValueError, match="requires a physical material node"):
        _run(graph, requirements, facilities, rates, (cheap, malformed), 1)

    accounts = (replace(fast.plan.accounts[0], opening_t=1), *fast.plan.accounts[1:])
    malformed = replace(fast, plan=replace(fast.plan, accounts=accounts))
    with pytest.raises(ValueError, match="only be recorded at stockpiles"):
        _run(graph, requirements, facilities, rates, (cheap, malformed), 1)
