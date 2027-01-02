"""Bounded staged allocation of one dry material and state, with fixed-plan replay."""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from fractions import Fraction
from itertools import pairwise
from math import fsum, isfinite
from sys import float_info

from alignment_checker._validation import finite_number

# Reuse the fixed-stage numerical and path conventions without changing its API.
from alignment_checker.allocation import (
    _HIGHS_TOLERANCE,  # pyright: ignore[reportPrivateUsage]
    AllocationStatus,
    HaulAllocationRates,
    _cost_per_t,  # pyright: ignore[reportPrivateUsage]
    _find_path,  # pyright: ignore[reportPrivateUsage]
    _known_limit,  # pyright: ignore[reportPrivateUsage]
    _nonnegative,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.materials import (
    HaulArc,
    HaulAudit,
    HaulGraphRevision,
    HaulPlan,
    MaterialAccount,
    MaterialFlow,
    MaterialRef,
    MaterialState,
    NodeKind,
    NodeOperation,
    audit_haul_plan,
)

_SOURCES = frozenset((NodeKind.EXCAVATION, NodeKind.BORROW))
_SINKS = frozenset((NodeKind.FILL, NodeKind.DISPOSAL))
_RIGHTS = frozenset((NodeKind.BORROW, NodeKind.DISPOSAL))
_STOCK = NodeKind.STOCKPILE
_JUNCTION = NodeKind.JUNCTION
type _StageNode = tuple[RevisionRef, str]
type _Commodity = tuple[MaterialRef, MaterialState]
type _InventoryKey = tuple[RevisionRef, str, _Commodity]


@dataclass(frozen=True, slots=True)
class FixedMassBalance:
    """Describe all fixed horizon masses before optional borrow, in dry t.

    Positive net indicates surplus. The net is summed directly over
    signed inputs to preserve small differences between large totals.
    The supplied audit tolerance is diagnostic only.
    """

    supply_t: float
    demand_t: float
    net_t: float
    audit_tolerance_t: float


@dataclass(frozen=True, slots=True)
class StagedHaulResult:
    """Allocation outcome, revision-bound rates and independently replayed plan."""

    status: AllocationStatus
    requested_plan: RevisionRef
    rates: tuple[HaulAllocationRates, ...]
    message: str
    solver_status: int | None = None
    solver_message: str | None = None
    plan: HaulPlan | None = None
    audit: HaulAudit | None = None
    cost: float | None = None
    solver_objective: float | None = None
    fixed_mass: FixedMassBalance | None = None


@dataclass(slots=True)
class _Rows:
    rhs: list[float] = field(default_factory=list[float])
    rows: list[int] = field(default_factory=list[int])
    cols: list[int] = field(default_factory=list[int])
    data: list[float] = field(default_factory=list[float])

    def add(self, rhs: float) -> int:
        self.rhs.append(rhs)
        return len(self.rhs) - 1

    def use(self, row: int | None, column: int, coefficient: float = 1.0) -> None:
        if row is not None:
            self.rows.append(row)
            self.cols.append(column)
            self.data.append(coefficient)


@dataclass(slots=True)
class _Model:
    balance: _Rows = field(default_factory=_Rows)
    capacity: _Rows = field(default_factory=_Rows)
    bounds: list[tuple[float, float | None]] = field(default_factory=list[tuple[float, float | None]])
    costs: list[float] = field(default_factory=list[float])

    def column(self, limit: float | None = None, cost: float = 0.0) -> int:
        self.bounds.append((0.0, limit))
        self.costs.append(cost)
        return len(self.bounds) - 1


@dataclass(slots=True)
class _Phase:
    arcs: list[HaulArc] = field(default_factory=list[HaulArc])
    columns: list[int] = field(default_factory=list[int])
    balance: dict[str, int] = field(default_factory=dict[str, int])
    origins: list[str] = field(default_factory=list[str])
    destinations: list[str] = field(default_factory=list[str])


@dataclass(frozen=True, slots=True)
class _Stage:
    dispatch: _Phase = field(default_factory=_Phase)
    receipt: _Phase = field(default_factory=_Phase)


@dataclass(slots=True)
class _Problem:
    model: _Model
    stages: dict[RevisionRef, dict[_Commodity, _Stage]]
    carry: dict[_InventoryKey, int]
    kinds: dict[str, NodeKind]


def _fixed(account: MaterialAccount, kind: NodeKind) -> float:
    return float((account.production_t if kind is NodeKind.EXCAVATION else account.consumption_t) or 0)


def _validate_accounts(
    template: HaulPlan, kinds: dict[str, NodeKind], accounts: dict[_StageNode, MaterialAccount]
) -> str | None:
    first, last = template.stages[0].revision, template.stages[-1].revision
    missing: str | None = None
    for (stage, node), account in accounts.items():
        kind = kinds.get(node)
        if kind not in _SOURCES | _SINKS | {_STOCK}:
            raise ValueError("Material accounts require supported terminal nodes")
        if (
            (kind is not NodeKind.EXCAVATION and account.production_t not in (0, None))
            or (kind not in _SINKS and account.consumption_t not in (0, None))
            or ((kind is not _STOCK or stage != first) and account.opening_t not in (0, None))
            or ((kind is not _STOCK or stage != last) and account.closing_t not in (0, None))
        ):
            raise ValueError("Account quantities do not match the stage and terminal role")
        if account.evidence is None or None in (
            account.production_t,
            account.consumption_t,
            account.opening_t,
            account.closing_t,
        ):
            missing = missing or f"Unresolved account quantities or evidence at {stage.entity_id}/{node}"
    for node in sorted({node for _, node in accounts if kinds[node] is _STOCK}):
        if any((stage.revision, node) not in accounts for stage in template.stages):
            missing = missing or f"Missing consecutive stockpile accounts at {node}"
    return missing


def _fixed_mass(template: HaulPlan, tolerance_t: float) -> FixedMassBalance:
    # Validated templates contain only zero placeholders for variable flows.
    supply = [value for a in template.accounts for value in (a.production_t, a.opening_t) if value]
    demand = [value for a in template.accounts for value in (a.consumption_t, a.closing_t) if value]
    return FixedMassBalance(
        fsum(supply),
        fsum(demand),
        fsum((*supply, *(-x for x in demand))),
        tolerance_t,
    )


def _usable_arcs(
    graph: HaulGraphRevision,
    template: HaulPlan,
    rate_sets: tuple[HaulAllocationRates, ...],
    kinds: dict[str, NodeKind],
    operations: dict[_StageNode, NodeOperation],
    account_nodes: set[_StageNode],
) -> tuple[dict[RevisionRef, list[tuple[HaulArc, float]]], str | None]:
    stages = {stage.revision: stage for stage in template.stages}
    arcs = {(arc.stage, arc.arc_id): arc for arc in graph.arcs if arc.stage in stages}
    rates = {(book.stage, rate.arc_id): rate for book in rate_sets for rate in book.arcs}
    if rates.keys() - arcs.keys():
        raise ValueError("A rate refers to an absent arc in its stage")
    rights = {node.node_id: node.cumulative_capacity for node in graph.nodes if node.kind in _RIGHTS}
    missing_rights = {node for node, cap in rights.items() if cap is None or cap.evidence is None}
    usable: dict[RevisionRef, list[tuple[HaulArc, float]]] = defaultdict(list)
    missing: str | None = None
    for arc in sorted(arcs.values(), key=lambda item: (item.stage.entity_id, item.arc_id)):
        origin, destination = kinds[arc.origin], kinds[arc.destination]
        endpoints = (arc.origin, arc.destination)
        ops = tuple(operations.get((arc.stage, node)) for node in endpoints)
        caps = tuple(op.capacity if op is not None else None for op in ops)
        if (
            arc.access is RuleStatus.FAIL
            or _known_limit(arc.capacity, *caps, *(rights.get(node) for node in endpoints)) == 0
            or any(op is not None and op.access is RuleStatus.FAIL for op in ops)
        ):
            continue
        if (
            origin not in _SOURCES | {_JUNCTION, _STOCK}
            or destination not in _SINKS | {_JUNCTION, _STOCK}
            or (origin is _STOCK and destination is _STOCK)
        ):
            raise ValueError(f"Unsupported potential movement at {arc.stage.entity_id}/{arc.arc_id}")
        rate = rates.get((arc.stage, arc.arc_id))
        if (
            arc.access is not RuleStatus.PASS
            or arc.capacity.evidence is None
            or arc.length_m is None
            or arc.route is None
            or rate is None
            or any(op is None or op.access is not RuleStatus.PASS or op.capacity.evidence is None for op in ops)
            or any(node in missing_rights for node in endpoints)
            or any(kinds[node] is not _JUNCTION and (arc.stage, node) not in account_nodes for node in endpoints)
            or (_STOCK in (origin, destination) and stages[arc.stage].order_evidence is None)
        ):
            missing = missing or f"Unresolved movement evidence at {arc.stage.entity_id}/{arc.arc_id}"
        else:
            usable[arc.stage].append((arc, _cost_per_t(arc.length_m, rate)))
    if len({arc.path_basis for items in usable.values() for arc, _ in items}) > 1:
        raise ValueError("Potential arcs must use one common path basis")
    return dict(usable), missing


def _commodity_key(commodity: _Commodity) -> tuple[str, str, str, MaterialState]:
    material, state = commodity
    return material.revision.entity_id, material.revision.revision_id, material.class_id, state


def _commodity_accounts(template: HaulPlan) -> dict[_Commodity, dict[_StageNode, MaterialAccount]]:
    accounts: dict[_Commodity, dict[_StageNode, MaterialAccount]] = defaultdict(dict)
    for account in template.accounts:
        accounts[account.material, account.state][account.stage, account.node_id] = account
    return dict(sorted(accounts.items(), key=lambda item: _commodity_key(item[0])))


def _add_stage_balances(
    model: _Model,
    phases: _Stage,
    kinds: dict[str, NodeKind],
    accounts: dict[str, MaterialAccount],
    arcs: list[tuple[HaulArc, float]],
    opening: dict[str, int],
    closing: dict[str, int],
) -> None:
    dispatch, receipt = phases.dispatch, phases.receipt
    relevant = accounts.keys() | {node for arc, _ in arcs for node in (arc.origin, arc.destination)}
    for node in sorted(relevant):
        kind = kinds[node]
        account = accounts.get(node)
        fixed = _fixed(account, kind) if account is not None else 0.0
        if kind in _SOURCES:
            receipt.origins.append(node)
            if kind is NodeKind.EXCAVATION:
                receipt.balance[node] = model.balance.add(-fixed)
        elif kind in _SINKS:
            dispatch.destinations.append(node)
            receipt.destinations.append(node)
            dispatch.balance[node] = receipt.balance[node] = model.balance.add(fixed)
        elif kind is _JUNCTION:
            dispatch.balance[node] = model.balance.add(0.0)
            receipt.balance[node] = model.balance.add(0.0)
        else:
            if account is None:
                raise ValueError("Missing stockpile account")
            dispatch.origins.append(node)
            dispatch.balance[node] = model.balance.add(-float(account.opening_t or 0))
            receipt.destinations.append(node)
            receipt.balance[node] = model.balance.add(float(account.closing_t or 0))
            remaining = model.column()
            model.balance.use(dispatch.balance[node], remaining, -1)
            model.balance.use(receipt.balance[node], remaining)
            if node in opening:
                model.balance.use(dispatch.balance[node], opening[node])
            if node in closing:
                model.balance.use(receipt.balance[node], closing[node], -1)


def _build_problem(
    template: HaulPlan,
    kinds: dict[str, NodeKind],
    operations: dict[_StageNode, NodeOperation],
    accounts: dict[_Commodity, dict[_StageNode, MaterialAccount]],
    usable: dict[RevisionRef, list[tuple[HaulArc, float]]],
    cumulative: dict[str, float],
) -> _Problem:
    model = _Model()
    stage_refs = tuple(stage.revision for stage in template.stages)
    stages = {stage: {commodity: _Stage() for commodity in accounts} for stage in stage_refs}
    carry: dict[_InventoryKey, int] = {}
    cumulative_rows = {node: model.capacity.add(limit) for node, limit in sorted(cumulative.items())}
    stage_accounts: dict[tuple[RevisionRef, _Commodity], dict[str, MaterialAccount]] = defaultdict(dict)
    for commodity, items in accounts.items():
        for (stage, node), account in items.items():
            stage_accounts[stage, commodity][node] = account
    previous: RevisionRef | None = None
    following = dict(pairwise(stage_refs))
    for stage, phases_by_commodity in stages.items():
        stage_arcs = usable.get(stage, [])
        next_stage = following.get(stage)
        node_rows: dict[str, int] = {}
        carry_rows: dict[str, int] = {}
        for node in sorted({node for arc, _ in stage_arcs for node in (arc.origin, arc.destination)}):
            limit = _known_limit(operations[stage, node].capacity)
            if kinds[node] is not _STOCK and limit is not None:
                node_rows[node] = model.capacity.add(limit)
        arc_rows: dict[str, int] = {}
        for arc, _ in stage_arcs:
            if (limit := arc.capacity.limit_t) is not None:
                arc_rows[arc.arc_id] = model.capacity.add(limit)
        for commodity, phases in phases_by_commodity.items():
            entries = stage_accounts[stage, commodity]
            arcs = [
                (arc, cost)
                for arc, cost in stage_arcs
                if all(kinds[node] is _JUNCTION or node in entries for node in (arc.origin, arc.destination))
            ]
            opening: dict[str, int] = {}
            closing: dict[str, int] = {}
            for node in sorted(entries):
                if kinds[node] is not _STOCK:
                    continue
                if previous is not None:
                    opening[node] = carry[previous, node, commodity]
                if next_stage is not None:
                    limit = _known_limit(operations[stage, node].capacity, operations[next_stage, node].capacity)
                    if limit is not None and node not in carry_rows:
                        carry_rows[node] = model.capacity.add(limit)
                    closing[node] = carry[stage, node, commodity] = model.column()
                    model.capacity.use(carry_rows.get(node), closing[node])
            _add_stage_balances(model, phases, kinds, entries, arcs, opening, closing)
            for arc, cost in arcs:
                origin, destination = kinds[arc.origin], kinds[arc.destination]
                for phase, eligible in (
                    (phases.dispatch, origin not in _SOURCES and destination is not _STOCK),
                    (phases.receipt, origin is not _STOCK),
                ):
                    if eligible:
                        column = model.column(cost=cost)
                        phase.arcs.append(arc)
                        phase.columns.append(column)
                        model.balance.use(phase.balance.get(arc.origin), column, -1)
                        model.balance.use(phase.balance[arc.destination], column)
                        model.capacity.use(arc_rows.get(arc.arc_id), column)
                        model.capacity.use(node_rows.get(arc.destination), column)
                        if origin in _SOURCES:
                            model.capacity.use(node_rows.get(arc.origin), column)
                            model.capacity.use(cumulative_rows.get(arc.origin), column)
                        if destination is NodeKind.DISPOSAL:
                            model.capacity.use(cumulative_rows.get(arc.destination), column)
        previous = stage
    return _Problem(model, stages, carry, kinds)


def _run_highs(model: _Model, time_limit_s: float | None) -> tuple[int, str, list[float] | None, float | None]:
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix

    balance, capacity = model.balance, model.capacity
    size = len(model.bounds)
    if size == 0:
        raise ValueError("Empty model must be handled before HiGHS")
    a_eq = coo_matrix((balance.data, (balance.rows, balance.cols)), shape=(len(balance.rhs), size)).tocsc()
    a_ub = coo_matrix((capacity.data, (capacity.rows, capacity.cols)), shape=(len(capacity.rhs), size)).tocsc()
    scale = max(model.costs) or 1.0
    scaled_costs = [cost / scale for cost in model.costs]
    if any(cost > 0 and scaled < _HIGHS_TOLERANCE for cost, scaled in zip(model.costs, scaled_costs, strict=True)):
        raise ValueError("Nonzero arc costs span more than the supported HiGHS dual-feasibility scale")
    result = linprog(
        scaled_costs,
        A_eq=a_eq,
        b_eq=balance.rhs,
        A_ub=a_ub,
        b_ub=capacity.rhs,
        bounds=model.bounds,
        method="highs",
        options={
            "primal_feasibility_tolerance": _HIGHS_TOLERANCE,
            "dual_feasibility_tolerance": _HIGHS_TOLERANCE,
            "time_limit": time_limit_s if time_limit_s is not None else float_info.max,
        },
    )
    if result.status != 0 or result.x is None or result.fun is None:
        return int(result.status), str(result.message), None, None
    return int(result.status), str(result.message), [float(load) for load in result.x], float(result.fun) * scale


def _paths(phase: _Phase, loads: list[float]) -> list[tuple[str, str, float, tuple[str, ...]]]:
    outgoing: dict[str, list[int]] = defaultdict(list)
    incoming: dict[str, list[float]] = defaultdict(list)
    remaining = [loads[column] for column in phase.columns]
    for index, arc in enumerate(phase.arcs):
        outgoing[arc.origin].append(index)
        incoming[arc.destination].append(remaining[index])
    demand = {node: fsum(incoming[node]) for node in phase.destinations}
    result: list[tuple[str, str, float, tuple[str, ...]]] = []
    for origin in phase.origins:
        while (route := _find_path(origin, demand, outgoing, phase.arcs, remaining)) is not None:
            destination, indices = route
            amount = min(demand[destination], *(remaining[index] for index in indices))
            for index in indices:
                remaining[index] -= amount
            demand[destination] -= amount
            result.append((origin, destination, amount, tuple(phase.arcs[index].arc_id for index in indices)))
    return result


def _materialise(template: HaulPlan, problem: _Problem, loads: list[float]) -> HaulPlan:
    flows: list[MaterialFlow] = []
    borrowed: dict[_InventoryKey, list[float]] = defaultdict(list)
    orders: dict[RevisionRef, list[RevisionRef]] = defaultdict(list)
    previous = dict(zip(problem.stages, (None, *tuple(problem.stages)[:-1]), strict=True))
    for stage, phases in problem.stages.items():
        for phase_name in ("dispatch", "receipt"):
            for commodity, movement in phases.items():
                material, state = commodity
                phase = movement.dispatch if phase_name == "dispatch" else movement.receipt
                for origin, destination, amount, path in _paths(phase, loads):
                    event = replace(template.revision, entity_id=f"{template.revision.entity_id}/haul/{len(flows) + 1}")
                    flows.append(MaterialFlow(stage, event, origin, destination, material, state, amount, path))
                    if problem.kinds[origin] is NodeKind.BORROW:
                        borrowed[stage, origin, commodity].append(amount)
                    if _STOCK in (problem.kinds[origin], problem.kinds[destination]):
                        orders[stage].append(event)
    accounts: list[MaterialAccount] = []
    for account in template.accounts:
        stage, node = account.stage, account.node_id
        commodity = account.material, account.state
        if problem.kinds[node] is NodeKind.BORROW:
            account = replace(account, production_t=fsum(borrowed[stage, node, commodity]))
        if problem.kinds[node] is _STOCK:
            prior = previous[stage]
            opening = account.opening_t if prior is None else loads[problem.carry[prior, node, commodity]]
            column = problem.carry.get((stage, node, commodity))
            closing = account.closing_t if column is None else loads[column]
            account = replace(account, opening_t=opening, closing_t=closing)
        accounts.append(account)
    stages = tuple(replace(stage, inventory_order=tuple(orders[stage.revision])) for stage in template.stages)
    return replace(template, stages=stages, accounts=tuple(accounts), flows=tuple(flows))


def _replay_scope(template: HaulPlan, plan: HaulPlan, kinds: dict[str, NodeKind]) -> bool:
    if plan.transformations:
        return False
    first, last = template.stages[0].revision, template.stages[-1].revision
    fixed_accounts: list[MaterialAccount] = []
    for account in plan.accounts:
        kind = kinds.get(account.node_id)
        if kind is NodeKind.BORROW:
            account = replace(account, production_t=0)
        elif kind is _STOCK:
            account = replace(
                account,
                opening_t=account.opening_t if account.stage == first else 0,
                closing_t=account.closing_t if account.stage == last else 0,
            )
        fixed_accounts.append(account)
    fixed_stages = tuple(replace(stage, inventory_order=None) for stage in plan.stages)
    return replace(plan, accounts=tuple(fixed_accounts), stages=fixed_stages, flows=()) == template


def _replay_timing(plan: HaulPlan, kinds: dict[str, NodeKind]) -> bool:
    events = {flow.event: flow for flow in plan.flows}
    for stage in plan.stages:
        receiving = False
        for event in stage.inventory_order or ():
            flow = events[event]
            if kinds[flow.destination] is _STOCK:
                if kinds[flow.origin] is _STOCK:
                    return False
                receiving = True
            elif receiving and kinds[flow.origin] is _STOCK:
                return False
    return True


def _replay_cost(graph: HaulGraphRevision, audit: HaulAudit, rates: tuple[HaulAllocationRates, ...]) -> float:
    lengths = {(arc.stage, arc.arc_id): arc.length_m for arc in graph.arcs}
    unit_rates = {(book.stage, rate.arc_id): rate.money_per_dry_t_km for book in rates for rate in book.arcs}
    charges: list[float] = []
    for leg in audit.legs:
        flow = leg.flow
        for arc_id in flow.path or ():
            key = flow.stage, arc_id
            length = lengths[key]
            if length is None:
                raise ValueError("An audited arc lost its distance evidence")
            charges.append(flow.dry_mass_t * (length / 1000 * unit_rates[key]))
    return fsum(charges)


def allocate_staged_haul(
    graph: HaulGraphRevision,
    template: HaulPlan,
    rates: tuple[HaulAllocationRates, ...],
    *,
    tolerance_t: float,
    tolerance_cost: float,
    time_limit_s: float | None = None,
) -> StagedHaulResult:
    """Propose and audit a minimum variable arc-cost allocation across stages.

    Parameters
    ----------
    graph : HaulGraphRevision
        Pinned staged network with dry-tonne capacity and access evidence.
    template : HaulPlan
        New plan revision, ordered stages and one material/state. Declare fixed
        excavation, sink demand, initial stock and final stock. Set borrow
        production and intermediate inventory fields to zero as decision
        placeholders. Supply order evidence authorising stockpile dispatch from
        opening inventory before receipts. Leave flows, transformations and
        inventory event orders unset.
    rates : tuple of HaulAllocationRates
        One arc rate set per stage on a common financial basis.
    tolerance_t, tolerance_cost : float
        Absolute physical replay tolerance in dry tonnes and objective replay
        tolerance in currency units. The LP retains the stated bounds.
    time_limit_s : float or None, optional
        Positive HiGHS solve limit in seconds. Replay and model preparation run
        outside that limit.

    Returns
    -------
    StagedHaulResult
        Separately reported backend and ledger outcomes. An audited cost
        covers variable arc charges within the submitted scope.
    """
    return _allocate(
        graph,
        template,
        rates,
        tolerance_t=tolerance_t,
        tolerance_cost=tolerance_cost,
        time_limit_s=time_limit_s,
        shared=False,
    )


def _allocate(
    graph: HaulGraphRevision,
    template: HaulPlan,
    rates: tuple[HaulAllocationRates, ...],
    *,
    tolerance_t: float,
    tolerance_cost: float,
    time_limit_s: float | None,
    shared: bool,
) -> StagedHaulResult:
    tolerance_t = _nonnegative(tolerance_t, "tolerance_t")
    tolerance_cost = _nonnegative(tolerance_cost, "tolerance_cost")
    if time_limit_s is not None and finite_number(time_limit_s, "time_limit_s") <= 0:
        raise ValueError("time_limit_s must be positive")
    if graph.revision != template.graph or any(book.graph != graph.revision for book in rates):
        raise ValueError("Graph, template and rate sets must pin the same graph")
    if not template.stages or template.flows or template.transformations:
        raise ValueError("A staged allocation template requires stages without flows or transformations")
    if any(stage.inventory_order is not None for stage in template.stages):
        raise ValueError("The template may supply ordering evidence but must leave event orders unset")
    accounts = _commodity_accounts(template)
    if not shared and len(accounts) > 1:
        raise ValueError("Allocation requires one material revision and state")
    base = StagedHaulResult(AllocationStatus.MISSING_EVIDENCE, template.revision, rates, "")
    stage_refs = {stage.revision for stage in template.stages}
    rated_stages = {book.stage for book in rates}
    if len(rated_stages) != len(rates) or rated_stages - stage_refs:
        raise ValueError("Duplicate rates or rates pinned to a stage outside the plan")
    if len({book.financial for book in rates}) > 1:
        raise ValueError("Stage rate sets must use the same financial basis")
    if template.coverage is None or not template.accounts or stage_refs != rated_stages:
        return replace(base, message="Missing template coverage, accounts or stage rates")
    kinds = {node.node_id: node.kind for node in graph.nodes}
    for items in accounts.values():
        if gap := _validate_accounts(template, kinds, items):
            return replace(base, message=gap)
    try:
        base = replace(base, fixed_mass=_fixed_mass(template, tolerance_t))
    except OverflowError:
        # The optional diagnostic must not override established closures.
        base = replace(base, fixed_mass=None)
    operations = {(op.stage, op.node_id): op for op in graph.operations}
    contradiction: str | None = None
    active_disposal: set[str] = set()
    fixed_by_node: dict[_StageNode, list[MaterialAccount]] = defaultdict(list)
    for account in template.accounts:
        fixed_by_node[account.stage, account.node_id].append(account)
    for (stage, node), entries in fixed_by_node.items():
        kind = kinds[node]
        fixed = sum((Fraction(_fixed(entry, kind)) for entry in entries), Fraction(0))
        if kind is NodeKind.DISPOSAL and fixed > 0:
            active_disposal.add(node)
        op = operations.get((stage, node))
        if op is not None and op.access is RuleStatus.FAIL and fixed > 0:
            contradiction = f"Fixed production or consumption at closed node {stage.entity_id}/{node}"
        elif (kind is _STOCK or fixed > 0) and (
            op is None or op.capacity.evidence is None or (fixed > 0 and op.access is RuleStatus.UNVERIFIED)
        ):
            return replace(base, message=f"Unresolved node operation at {stage.entity_id}/{node}")
        elif op is not None and (limit := _known_limit(op.capacity)) is not None:
            opening = sum((Fraction(entry.opening_t or 0) for entry in entries), Fraction(0))
            closing = sum((Fraction(entry.closing_t or 0) for entry in entries), Fraction(0))
            if max(fixed, opening, closing) > limit:
                contradiction = f"Fixed quantity exceeds stage capacity at {stage.entity_id}/{node}"
    cumulative: dict[str, float] = {}
    for node in graph.nodes:
        cap = node.cumulative_capacity
        if node.node_id in active_disposal and (cap is None or cap.evidence is None):
            return replace(base, message=f"Unresolved cumulative capacity at {node.node_id}")
        if (limit := _known_limit(cap)) is not None:
            cumulative[node.node_id] = limit
    usable, gap = _usable_arcs(graph, template, rates, kinds, operations, set(fixed_by_node))
    if gap:
        return replace(base, message=gap)
    if contradiction:
        return replace(base, status=AllocationStatus.INFEASIBLE, message=contradiction)
    problem = _build_problem(template, kinds, operations, accounts, usable, cumulative)
    outcome = base
    try:
        if problem.model.bounds:
            status, message, loads, objective = _run_highs(problem.model, time_limit_s)
            outcome = replace(base, solver_status=status, solver_message=message, solver_objective=objective)
        elif any(problem.model.balance.rhs):
            return replace(
                base, status=AllocationStatus.INFEASIBLE, message="Nonzero balance without decision variables"
            )
        else:
            status, message, loads, objective = 0, "", [], 0.0
        if status != 0 or loads is None or objective is None:
            terminations = {1: AllocationStatus.SOLVER_LIMIT, 2: AllocationStatus.SOLVER_INFEASIBLE}
            return replace(outcome, status=terminations.get(status, AllocationStatus.SOLVER_FAILURE), message=message)
        if (
            len(loads) != len(problem.model.costs)
            or any(not isfinite(x) or x < 0 for x in loads)
            or not isfinite(objective)
        ):
            raise ValueError("HiGHS supplied invalid loads or objective")
        primal = fsum(x * c for x, c in zip(loads, problem.model.costs, strict=True))
        plan = _materialise(template, problem, loads)
        if not _replay_scope(template, plan, kinds):
            return replace(
                outcome, status=AllocationStatus.AUDIT_REJECTED, message="Plan scope or fixed accounts changed"
            )
        audit = audit_haul_plan(graph, plan, tolerance_t=tolerance_t)
        if audit.status is RuleStatus.PASS and _replay_timing(plan, kinds):
            cost = _replay_cost(graph, audit, rates)
            if (
                isfinite(cost)
                and isfinite(primal)
                and abs(cost - primal) <= tolerance_cost
                and abs(cost - objective) <= tolerance_cost
            ):
                return replace(
                    outcome,
                    status=AllocationStatus.AUDITED,
                    message="Ledger and arc costs replayed",
                    plan=plan,
                    audit=audit,
                    cost=cost,
                )
        return replace(
            outcome,
            status=AllocationStatus.AUDIT_REJECTED,
            message="Independent ledger or objective replay failed",
            plan=plan,
            audit=audit,
        )
    except (ImportError, OverflowError, RuntimeError, ValueError) as exc:
        return replace(outcome, status=AllocationStatus.SOLVER_FAILURE, message=str(exc))
