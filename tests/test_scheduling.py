"""Independent controls for bounded construction order search."""

from dataclasses import replace
from fractions import Fraction
from itertools import permutations

import pytest

from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.conversions import ConversionFacility, ConversionRecipe, ConversionYield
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
from alignment_checker.scheduling import ScheduleEvent, SchedulePolicy, optimise_schedule

_TOLERANCE_T = 1e-9


def _ref(entity: str) -> RevisionRef:
    return RevisionRef("synthetic", entity, "1")


def _control() -> tuple[HaulGraphRevision, HaulPlan, tuple[ConversionFacility, ...], SchedulePolicy]:
    stage, evidence = _ref("stage"), _ref("survey")
    rock = MaterialRef(_ref("rock"), "bank rock")
    fill = MaterialRef(_ref("fill-class"), "processed fill")
    scrap = MaterialRef(_ref("scrap"), "residual")
    bank, processed, loose = MaterialState.BANK, MaterialState.PROCESSED, MaterialState.LOOSE
    recipe = ConversionRecipe(
        _ref("approved-recipe"),
        rock,
        bank,
        (ConversionYield(fill, processed, Fraction(2, 3)), ConversionYield(scrap, loose, Fraction(1, 3))),
    )
    facilities = (ConversionFacility(stage, "yard", Capacity(6, evidence), (recipe,)),)
    receipt = MaterialFlow(stage, _ref("a"), "cut", "yard", rock, bank, 6, ("receipt",))
    conversion = recipe.author_event(stage, _ref("b"), "yard", 6)
    dispatch = MaterialFlow(stage, _ref("c"), "yard", "fill", fill, processed, 8, ("dispatch",))
    tip = MaterialFlow(stage, _ref("d"), "yard", "tip", scrap, loose, 2, ("tip",))
    delivery = MaterialFlow(stage, _ref("e"), "yard", "fill", fill, processed, 4, ("dispatch",))
    graph = HaulGraphRevision(
        _ref("graph"),
        _ref("frame"),
        (
            HaulNode("cut", NodeKind.EXCAVATION),
            HaulNode("yard", NodeKind.STOCKPILE),
            HaulNode("fill", NodeKind.FILL),
            HaulNode("tip", NodeKind.DISPOSAL, Capacity(2, evidence)),
        ),
        tuple(
            HaulArc(
                stage, name, origin, destination, 1000, "haul", evidence, RuleStatus.PASS, Capacity(capacity, evidence)
            )
            for name, origin, destination, capacity in (
                ("receipt", "cut", "yard", 6),
                ("dispatch", "yard", "fill", 12),
                ("tip", "yard", "tip", 2),
            )
        ),
        tuple(
            NodeOperation(stage, node, RuleStatus.PASS, Capacity(capacity, evidence))
            for node, capacity in (("cut", 6), ("yard", 10), ("fill", 12), ("tip", 2))
        ),
    )
    plan = HaulPlan(
        _ref("plan"),
        _ref("scenario"),
        graph.revision,
        evidence,
        (HaulStage(stage),),
        (
            MaterialAccount(stage, "cut", rock, bank, evidence, production_t=6),
            MaterialAccount(stage, "yard", rock, bank, evidence),
            MaterialAccount(stage, "yard", fill, processed, evidence, opening_t=8),
            MaterialAccount(stage, "yard", scrap, loose, evidence),
            MaterialAccount(stage, "fill", fill, processed, evidence, consumption_t=12),
            MaterialAccount(stage, "tip", scrap, loose, evidence, consumption_t=2),
        ),
        (receipt, dispatch, tip, delivery),
        (conversion,),
    )
    policy = SchedulePolicy(
        _ref("timings"),
        "hour",
        tuple(
            ScheduleEvent(_ref(name), duration, weight)
            for name, duration, weight in (("a", 2, 1), ("b", 1, 1), ("c", 3, 1), ("d", 4, 1), ("e", 1, 4))
        ),
        (),
    )
    return graph, plan, facilities, policy


def _oracle() -> list[tuple[int, tuple[str, ...]]]:
    # Independent integer balance of rock, fill and scrap at the yard.
    changes = {"a": (6, 0, 0), "b": (-6, 4, 2), "c": (0, -8, 0), "d": (0, 0, -2), "e": (0, -4, 0)}
    durations = {"a": 2, "b": 1, "c": 3, "d": 4, "e": 1}
    weights = {"a": 1, "b": 1, "c": 1, "d": 1, "e": 4}
    eligible: list[tuple[int, tuple[str, ...]]] = []
    for order in permutations(changes):
        balance = (0, 8, 0)
        score = elapsed = 0
        for event in order:
            balance = tuple(i + delta for i, delta in zip(balance, changes[event], strict=True))
            if min(balance) < 0 or sum(balance) > 10:
                break
            elapsed += durations[event]
            score += elapsed * weights[event]
        else:
            assert balance == (0, 0, 0)
            eligible.append((score, order))
    return sorted(eligible)


def test_schedule_matches_independent_exhaustive_oracle() -> None:
    """Establish the eligible count, exact optimum, stock and dry-mass closure."""
    graph, plan, facilities, policy = _control()
    result = optimise_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, prefix_budget=326)
    assert result.stop is Stop.COMPLETE
    assert result.optimal
    assert not result.infeasible
    assert result.prefixes_visited == 326
    assert result.schedules_audited == 120
    oracle = _oracle()
    assert len(oracle) == 4
    assert result.failed == 120 - len(oracle)
    best = result.best
    assert best is not None
    stage = best.plan.stages[0]
    assert (best.weighted_completion_ticks, tuple(event.entity_id for event in stage.inventory_order or ())) == oracle[
        0
    ]
    assert oracle[0] == (29, ("e", "a", "b", "c", "d"))
    assert best.plan.revision != plan.revision
    assert stage.order_evidence == best.plan.revision
    assert best.audit.status is RuleStatus.PASS
    assert best.audit.haul.stockpiles[0].maximum_t == 10
    assert best.audit.haul.stockpiles[0].closing_t == 0
    assert [leg.dry_t_km for leg in best.audit.haul.legs] == [6, 8, 2, 4]
    assert [load.used_t for load in best.audit.loads] == [6]
    assert all(balance.residual_t == 0 for balance in best.audit.haul.balances)
    again = optimise_schedule(
        graph,
        replace(plan, flows=plan.flows[::-1]),
        facilities,
        replace(policy, events=policy.events[::-1]),
        tolerance_t=_TOLERANCE_T,
        prefix_budget=326,
    )
    assert again.best is not None
    assert again.best.plan.revision == best.plan.revision
    assert again.best.plan.stages == best.plan.stages


def test_event_precedence_and_intermediate_capacity_are_hard_constraints() -> None:
    """Lock a slower feasible order and then require a physical capacity breach."""
    graph, plan, facilities, policy = _control()
    locked = replace(policy, precedence=((_ref("d"), _ref("e")),))
    result = optimise_schedule(graph, plan, facilities, locked, tolerance_t=_TOLERANCE_T, prefix_budget=326)
    assert result.optimal
    assert result.best is not None
    assert result.best.weighted_completion_ticks == 68
    assert result.schedules_audited == 60

    impossible = replace(policy, precedence=((_ref("a"), _ref("c")), (_ref("a"), _ref("e"))))
    result = optimise_schedule(graph, plan, facilities, impossible, tolerance_t=_TOLERANCE_T, prefix_budget=326)
    assert result.infeasible
    assert result.failed == result.schedules_audited == 40
    assert result.first_failure is not None
    assert any(finding.code == "stockpile_capacity" for finding in result.first_failure.audit.haul.findings)

    cyclic = replace(policy, precedence=((_ref("a"), _ref("c")), (_ref("c"), _ref("a"))))
    result = optimise_schedule(graph, plan, facilities, cyclic, tolerance_t=_TOLERANCE_T, prefix_budget=326)
    assert result.infeasible
    assert result.schedules_audited == 0


def test_budget_preserves_a_verified_incumbent_separately_from_completion() -> None:
    """Exercise limits both before and after the first eligible plan."""
    graph, plan, facilities, policy = _control()
    early = optimise_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, prefix_budget=5)
    assert early.stop is Stop.CAPPED
    assert early.prefixes_visited == 5
    assert early.schedules_audited == 0
    assert early.best is None
    assert not early.infeasible

    near = optimise_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, prefix_budget=325)
    assert near.stop is Stop.CAPPED
    assert near.prefixes_visited == 325
    assert near.schedules_audited == 119
    assert near.best is not None
    assert near.best.audit.status is RuleStatus.PASS
    assert not near.optimal
    assert not near.infeasible


def test_missing_evidence_and_insufficient_capacity_have_distinct_outcomes() -> None:
    """Unknown approvals remain unresolved and a verified process breach fails."""
    graph, plan, facilities, policy = _control()
    missing = optimise_schedule(graph, plan, (), policy, tolerance_t=_TOLERANCE_T, prefix_budget=326)
    assert missing.stop is Stop.COMPLETE
    assert not missing.infeasible
    assert not missing.optimal
    assert missing.best is None
    assert missing.unverified == 4
    assert missing.first_unverified is not None
    assert {finding.code for finding in missing.first_unverified.audit.findings} == {
        "conversion_capacity_unverified",
        "conversion_recipe_unverified",
    }

    facility = replace(facilities[0], capacity=Capacity(5, _ref("limit")))
    failed = optimise_schedule(graph, plan, (facility,), policy, tolerance_t=_TOLERANCE_T, prefix_budget=326)
    assert failed.infeasible
    assert failed.unverified == 0
    assert failed.first_failure is not None
    assert [finding.code for finding in failed.first_failure.audit.findings] == ["conversion_capacity"]


def test_requires_complete_revision_bound_inputs() -> None:
    """Reject incomplete timings, foreign policies and invalid work caps."""
    graph, plan, facilities, policy = _control()
    with pytest.raises(ValueError, match="every exact plan event"):
        optimise_schedule(
            graph,
            plan,
            facilities,
            replace(policy, events=policy.events[1:]),
            tolerance_t=_TOLERANCE_T,
            prefix_budget=10,
        )

    with pytest.raises(ValueError, match="positive integer"):
        optimise_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, prefix_budget=0)

    with pytest.raises(ValueError, match="nonnegative"):
        optimise_schedule(graph, plan, facilities, policy, tolerance_t=-1, prefix_budget=10)


def test_cancellation_preserves_completed_assessments() -> None:
    """Stop between prefixes without discarding the assessed incumbent."""
    graph, plan, facilities, policy = _control()
    calls = 0

    def cancel() -> bool:
        nonlocal calls
        calls += 1
        return calls == 171

    result = optimise_schedule(
        graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, prefix_budget=326, cancelled=cancel
    )
    assert result.stop is Stop.CANCELLED
    assert result.prefixes_visited == 170
    assert result.best is not None
    assert result.best.audit.status is RuleStatus.PASS
    assert not result.optimal


def test_two_stages_preserve_stock_carryover_and_time_origins() -> None:
    """Split the control into two stages with 10 t of carried inventory."""
    graph, plan, facilities, policy = _control()
    second = _ref("second stage")
    _, bank_stock, fill_stock, scrap_stock, placement, disposal = plan.accounts
    plan = replace(
        plan,
        stages=(*plan.stages, HaulStage(second)),
        flows=tuple(replace(flow, stage=second) if flow.event.entity_id in ("c", "d") else flow for flow in plan.flows),
        accounts=(
            plan.accounts[0],
            bank_stock,
            replace(fill_stock, closing_t=8),
            replace(scrap_stock, closing_t=2),
            replace(placement, consumption_t=4),
            replace(fill_stock, stage=second, opening_t=8),
            replace(scrap_stock, stage=second, opening_t=2),
            replace(placement, stage=second, consumption_t=8),
            replace(disposal, stage=second),
        ),
    )
    graph = replace(
        graph,
        arcs=(*graph.arcs, *(replace(arc, stage=second) for arc in graph.arcs[1:])),
        operations=(*graph.operations, *(replace(op, stage=second) for op in graph.operations[1:])),
    )
    result = optimise_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, prefix_budget=250)
    assert result.optimal
    assert result.schedules_audited == 12
    assert result.failed == 10
    assert result.best is not None
    assert result.best.weighted_completion_ticks == 21
    assert [tuple(event.entity_id for event in stage.inventory_order or ()) for stage in result.best.plan.stages] == [
        ("e", "a", "b"),
        ("c", "d"),
    ]
    assert [stock.opening_t for stock in result.best.audit.haul.stockpiles] == [8, 10]
    assert [stock.closing_t for stock in result.best.audit.haul.stockpiles] == [10, 0]

    reversed_stages = replace(policy, precedence=((_ref("c"), _ref("a")),))
    result = optimise_schedule(graph, plan, facilities, reversed_stages, tolerance_t=_TOLERANCE_T, prefix_budget=250)
    assert result.infeasible
    assert result.schedules_audited == 0


def test_does_not_materialise_the_permutation_space() -> None:
    """Cap a stage with more events than the Python recursion limit."""
    graph, plan, facilities, policy = _control()
    events = tuple(replace(plan.flows[0], event=_ref(f"receipt-{index:04}")) for index in range(1200))
    plan = replace(plan, flows=events, transformations=())
    policy = replace(policy, events=tuple(ScheduleEvent(event.event, 1, 1) for event in events))
    result = optimise_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, prefix_budget=1200)
    assert result.stop is Stop.CAPPED
    assert result.prefixes_visited == 1200
    assert result.schedules_audited == 0
