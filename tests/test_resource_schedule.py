"""Independent integer controls for concurrent material event scheduling."""

from dataclasses import replace
from fractions import Fraction
from itertools import product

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
from alignment_checker.resource_schedule import (
    ResourceCapacity,
    ResourcePolicy,
    audit_resource_schedule,
    optimise_resource_schedule,
)
from alignment_checker.scheduling import ScheduleEvent, SchedulePolicy

_TOLERANCE_T = 1e-9


def _ref(entity: str) -> RevisionRef:
    return RevisionRef("concurrent synthetic", entity, "1")


def _control() -> tuple[HaulGraphRevision, HaulPlan, tuple[ConversionFacility, ...], ResourcePolicy]:
    stage, basis = _ref("stage"), _ref("survey")
    rock, fill = MaterialRef(_ref("rock"), "bank rock"), MaterialRef(_ref("fill"), "fill")
    bank, processed = MaterialState.BANK, MaterialState.PROCESSED
    recipe = ConversionRecipe(_ref("recipe"), rock, bank, (ConversionYield(fill, processed, Fraction(1)),))
    graph = HaulGraphRevision(
        _ref("graph"),
        _ref("frame"),
        tuple(
            HaulNode(node, kind)
            for node, kind in (
                ("cut", NodeKind.EXCAVATION),
                ("yard", NodeKind.STOCKPILE),
                ("fill", NodeKind.FILL),
            )
        ),
        tuple(
            HaulArc(stage, arc, origin, destination, 1000, "haul", basis, RuleStatus.PASS, Capacity(mass, basis))
            for arc, origin, destination, mass in (
                ("receipt", "cut", "yard", 6),
                ("delivery", "yard", "fill", 6),
                ("direct", "cut", "fill", 4),
            )
        ),
        tuple(
            NodeOperation(stage, node, RuleStatus.PASS, Capacity(mass, basis))
            for node, mass in (("cut", 10), ("yard", 6), ("fill", 10))
        ),
    )
    plan = HaulPlan(
        _ref("plan"),
        _ref("scenario"),
        graph.revision,
        basis,
        (HaulStage(stage),),
        (
            MaterialAccount(stage, "cut", rock, bank, basis, production_t=10),
            MaterialAccount(stage, "yard", rock, bank, basis),
            MaterialAccount(stage, "yard", fill, processed, basis),
            MaterialAccount(stage, "fill", fill, processed, basis, consumption_t=6),
            MaterialAccount(stage, "fill", rock, bank, basis, consumption_t=4),
        ),
        (
            MaterialFlow(stage, _ref("a"), "cut", "yard", rock, bank, 6, ("receipt",)),
            MaterialFlow(stage, _ref("c"), "yard", "fill", fill, processed, 6, ("delivery",)),
            MaterialFlow(stage, _ref("d"), "cut", "fill", rock, bank, 4, ("direct",)),
        ),
        (recipe.author_event(stage, _ref("b"), "yard", 6),),
    )
    timings = SchedulePolicy(
        _ref("timings"),
        "hour",
        tuple(
            ScheduleEvent(_ref(event), duration, weight)
            for event, duration, weight in (("a", 2, 0), ("b", 1, 0), ("c", 2, 3), ("d", 2, 1))
        ),
        (),
    )
    policy = ResourcePolicy(
        timings,
        plan.revision,
        ((stage, 7),),
        tuple(
            (_ref(event), ((pool, 1),))
            for event, pool in (("a", "truck"), ("b", "plant"), ("c", "truck"), ("d", "truck"))
        ),
        (ResourceCapacity(stage, "truck", 2, basis), ResourceCapacity(stage, "plant", 1, basis)),
    )
    return graph, plan, (ConversionFacility(stage, "yard", Capacity(6, basis), (recipe,)),), policy


def _oracle(capacity: int) -> list[tuple[int, tuple[int, ...]]]:
    # A direct tick occupancy calculation on this exact fixture. Its two
    # draws at the cut sum to the 10 t fixed supply and each occurs once.
    feasible: list[tuple[int, tuple[int, ...]]] = []
    for a, b, c, d in product(range(6), range(7), range(6), range(6)):
        # Only receipt can supply the plant and only the plant can supply c.
        if a + 2 > b or b + 1 > c:
            continue
        if any(sum(start <= tick < start + 2 for start in (a, c, d)) > capacity for tick in range(7)):
            continue
        feasible.append((3 * (c + 2) + d + 2, (a, b, c, d)))
    return sorted(feasible)


@pytest.mark.parametrize(("capacity", "expected"), [(2, (17, (0, 2, 3, 0))), (1, (22, (0, 2, 3, 5)))])
def test_search_matches_independent_tick_oracle(capacity: int, expected: tuple[int, tuple[int, ...]]) -> None:
    """Compare the full discrete domain, overlapping and contending truck usage."""
    graph, plan, facilities, policy = _control()
    policy = replace(policy, capacities=(replace(policy.capacities[0], units=capacity), policy.capacities[1]))
    result = optimise_resource_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, schedule_budget=1512)
    assert result.stop is Stop.COMPLETE
    assert result.optimal
    assert result.schedules_audited == 1512
    oracle = _oracle(capacity)
    assert result.failed == 1512 - len(oracle)
    assert result.unverified == 0
    assert result.best is not None
    assert (
        (result.best.weighted_completion_ticks, tuple(tick for _, tick in result.best.starts)) == oracle[0] == expected
    )
    assert all(balance.residual_t == 0 for balance in result.best.physical.haul.balances)
    assert result.best.physical.haul.stockpiles[0].maximum_t == 6
    assert result.best.physical.haul.stockpiles[0].closing_t == 0

    reordered = replace(
        policy, timing=replace(policy.timing, events=policy.timing.events[::-1]), claims=policy.claims[::-1]
    )
    reassessed = audit_resource_schedule(
        graph,
        replace(plan, flows=plan.flows[::-1]),
        facilities,
        reordered,
        result.best.starts[::-1],
        tolerance_t=_TOLERANCE_T,
    )
    assert reassessed.starts == result.best.starts
    assert reassessed.plan.revision == result.best.plan.revision
    assert reassessed.status is RuleStatus.PASS


def test_start_shortage_even_when_completion_order_passes() -> None:
    """Reject a plant batch started before its feed arrives and check equal tick ties."""
    graph, plan, facilities, policy = _control()
    policy = replace(
        policy,
        timing=replace(
            policy.timing,
            events=(
                policy.timing.events[0],
                replace(policy.timing.events[1], duration_ticks=2),
                *policy.timing.events[2:],
            ),
        ),
    )
    starts = tuple(zip((_ref(event) for event in "abcd"), (0, 1, 3, 0), strict=True))
    audit = audit_resource_schedule(graph, plan, facilities, policy, starts, tolerance_t=_TOLERANCE_T)
    assert audit.physical.status is RuleStatus.PASS
    assert audit.status is RuleStatus.FAIL
    (finding,) = audit.findings
    assert (finding.code, finding.event, finding.tick, finding.deficit) == ("start_material_shortage", _ref("b"), 1, 6)

    equal_tick = ((_ref("a"), 0), (_ref("b"), 2), (_ref("c"), 4), (_ref("d"), 0))
    assert (
        audit_resource_schedule(graph, plan, facilities, policy, equal_tick, tolerance_t=_TOLERANCE_T).status
        is RuleStatus.PASS
    )


def test_precedence_limits_and_missing_capacity_are_distinct() -> None:
    """Check verified breaches, boundary equality and unresolved resource evidence."""
    graph, plan, facilities, policy = _control()
    starts = ((_ref("a"), 0), (_ref("b"), 2), (_ref("c"), 3), (_ref("d"), 0))
    open_capacity = replace(policy, capacities=policy.capacities[1:])
    audit = audit_resource_schedule(graph, plan, facilities, open_capacity, starts, tolerance_t=_TOLERANCE_T)
    assert audit.status is RuleStatus.UNVERIFIED
    assert [finding.code for finding in audit.findings] == ["resource_unverified"]

    limits = replace(policy, capacities=(replace(policy.capacities[0], units=1), policy.capacities[1]))
    audit = audit_resource_schedule(graph, plan, facilities, limits, starts, tolerance_t=_TOLERANCE_T)
    assert audit.status is RuleStatus.FAIL
    assert [(finding.code, finding.deficit) for finding in audit.findings] == [("resource_capacity", 1)]

    locked = replace(open_capacity, timing=replace(policy.timing, precedence=((_ref("c"), _ref("d")),)))
    audit = audit_resource_schedule(graph, plan, facilities, locked, starts, tolerance_t=_TOLERANCE_T)
    assert audit.status is RuleStatus.FAIL
    assert {finding.code for finding in audit.findings} == {"precedence", "resource_unverified"}

    starts = (*starts[:3], (_ref("d"), 5))
    audit = audit_resource_schedule(
        graph, plan, facilities, replace(locked, capacities=policy.capacities), starts, tolerance_t=_TOLERANCE_T
    )
    assert audit.status is RuleStatus.PASS
    late = (*starts[:3], (_ref("d"), 6))
    audit = audit_resource_schedule(graph, plan, facilities, policy, late, tolerance_t=_TOLERANCE_T)
    assert [finding.code for finding in audit.findings] == ["stage_window"]


def test_budget_cancellation_empty_domain_and_missing_inputs() -> None:
    """Retain verified candidates on stop while withholding overbroad conclusions."""
    graph, plan, facilities, policy = _control()
    capped = optimise_resource_schedule(graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, schedule_budget=122)
    assert capped.stop is Stop.CAPPED
    assert capped.schedules_audited == 122
    assert capped.best is not None
    assert not capped.optimal
    assert not capped.infeasible

    checks = 0

    def cancelled() -> bool:
        nonlocal checks
        checks += 1
        return checks == 123

    stopped = optimise_resource_schedule(
        graph, plan, facilities, policy, tolerance_t=_TOLERANCE_T, schedule_budget=1512, cancelled=cancelled
    )
    assert stopped == replace(capped, stop=Stop.CANCELLED)

    stage = plan.stages[0].revision
    impossible = optimise_resource_schedule(
        graph,
        plan,
        facilities,
        replace(policy, stage_deadlines=((stage, 0),)),
        tolerance_t=_TOLERANCE_T,
        schedule_budget=1,
    )
    assert impossible.infeasible
    assert impossible.schedules_audited == 0

    unverified = optimise_resource_schedule(
        graph,
        plan,
        facilities,
        replace(policy, stage_deadlines=((stage, 5),), capacities=()),
        tolerance_t=_TOLERANCE_T,
        schedule_budget=320,
    )
    assert unverified.stop is Stop.COMPLETE
    assert unverified.unverified > 0
    assert unverified.best is None
    assert not unverified.infeasible

    with pytest.raises(ValueError, match="every exact plan event"):
        optimise_resource_schedule(
            graph,
            plan,
            facilities,
            replace(policy, claims=policy.claims[:-1]),
            tolerance_t=_TOLERANCE_T,
            schedule_budget=1,
        )
    with pytest.raises(ValueError, match="integer start tick"):
        audit_resource_schedule(graph, plan, facilities, policy, ((_ref("a"), 0),), tolerance_t=_TOLERANCE_T)

    large = replace(policy, stage_deadlines=((stage, 10**30),))
    result = optimise_resource_schedule(graph, plan, facilities, large, tolerance_t=_TOLERANCE_T, schedule_budget=1)
    assert result.stop is Stop.CAPPED
    assert result.schedules_audited == 1


def test_stage_boundaries_preserve_carryover_and_reset_resource_clocks() -> None:
    """Allow forward stage dependencies across local clocks and reject reversal."""
    graph, plan, facilities, policy = _control()
    first, second = plan.stages[0].revision, _ref("stage 2")
    cut, rock_stock, fill_stock, fill_processed, fill_bank = plan.accounts
    plan = replace(
        plan,
        stages=(*plan.stages, HaulStage(second)),
        accounts=(
            replace(cut, production_t=6),
            rock_stock,
            replace(fill_stock, closing_t=6),
            replace(cut, stage=second, production_t=4),
            replace(fill_stock, stage=second, opening_t=6),
            replace(fill_processed, stage=second),
            replace(fill_bank, stage=second),
        ),
        flows=(plan.flows[0], *(replace(flow, stage=second) for flow in plan.flows[1:])),
    )
    graph = replace(
        graph,
        arcs=(graph.arcs[0], *(replace(arc, stage=second) for arc in graph.arcs[1:])),
        operations=(*graph.operations, *(replace(op, stage=second) for op in graph.operations)),
    )
    policy = replace(
        policy,
        timing=replace(policy.timing, precedence=((_ref("b"), _ref("c")),)),
        stage_deadlines=((first, 3), (second, 2)),
        capacities=(*policy.capacities, replace(policy.capacities[0], stage=second)),
    )
    starts = ((_ref("a"), 0), (_ref("b"), 2), (_ref("c"), 0), (_ref("d"), 0))
    audit = audit_resource_schedule(graph, plan, facilities, policy, starts, tolerance_t=_TOLERANCE_T)
    assert audit.status is RuleStatus.PASS
    assert audit.weighted_completion_ticks == 8
    assert [stock.opening_t for stock in audit.physical.haul.stockpiles] == [0, 6]
    assert [stock.closing_t for stock in audit.physical.haul.stockpiles] == [6, 0]

    reversed_policy = replace(policy, timing=replace(policy.timing, precedence=((_ref("c"), _ref("b")),)))
    audit = audit_resource_schedule(graph, plan, facilities, reversed_policy, starts, tolerance_t=_TOLERANCE_T)
    assert [finding.code for finding in audit.findings] == ["precedence"]
