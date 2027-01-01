"""Propose and independently audit fixed-stage dry-material allocations."""

from collections import defaultdict, deque
from dataclasses import KW_ONLY, dataclass, replace
from enum import StrEnum, auto
from fractions import Fraction
from math import fsum, isfinite
from sys import float_info

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.materials import (
    Capacity,
    HaulArc,
    HaulAudit,
    HaulGraphRevision,
    HaulPlan,
    MaterialFlow,
    NodeKind,
    audit_haul_plan,
)
from alignment_checker.pricing import FinancialBasis

_SOURCE = frozenset((NodeKind.BORROW, NodeKind.EXCAVATION))
_SINK = frozenset((NodeKind.FILL, NodeKind.DISPOSAL))
_HIGHS_TOLERANCE = 1e-10


def _nonnegative(value: float, name: str) -> float:
    number = finite_number(value, name)
    if number < 0:
        raise ValueError(f"{name} must be nonnegative")
    return number


@dataclass(frozen=True, slots=True)
class HaulArcRate:
    """An arc-specific common-basis cost per dry tonne-kilometre."""

    arc_id: str
    money_per_dry_t_km: float
    evidence: RevisionRef

    def __post_init__(self) -> None:
        """Validate the rate and its provenance."""
        validate_identifier(self.arc_id)
        _nonnegative(self.money_per_dry_t_km, "money_per_dry_t_km")
        if type(self.evidence) is not RevisionRef:
            raise TypeError("Expected a rate evidence revision")


@dataclass(frozen=True, slots=True)
class HaulAllocationRates:
    """A revisioned set of arc rates for the selected stage and graph."""

    revision: RevisionRef
    financial: FinancialBasis
    arcs: tuple[HaulArcRate, ...]
    _: KW_ONLY
    graph: RevisionRef
    stage: RevisionRef

    def __post_init__(self) -> None:
        """Validate unique arc identifiers and same-project rate evidence."""
        refs = (self.revision, self.graph, self.stage)
        if any(type(ref) is not RevisionRef for ref in refs) or type(self.financial) is not FinancialBasis:
            raise TypeError("Expected rate-set, graph and stage revisions and a financial basis")
        if any(ref.project_id != self.revision.project_id for ref in refs):
            raise ValueError("Rate-set references belong to different projects")
        if type(self.arcs) is not tuple or any(type(rate) is not HaulArcRate for rate in self.arcs):
            raise TypeError("Expected a tuple of arc rates")
        if len({rate.arc_id for rate in self.arcs}) != len(self.arcs):
            raise ValueError("Duplicate rate for an arc")
        if any(rate.evidence.project_id != self.revision.project_id for rate in self.arcs):
            raise ValueError("Rate evidence belongs to a different project")


class AllocationStatus(StrEnum):
    """Outcome of the bounded allocation proposal and its physical recheck."""

    AUDITED = auto()
    MISSING_EVIDENCE = auto()
    INFEASIBLE = auto()
    SOLVER_INFEASIBLE = auto()
    SOLVER_LIMIT = auto()
    SOLVER_FAILURE = auto()
    AUDIT_REJECTED = auto()


@dataclass(frozen=True, slots=True)
class HaulAllocationResult:
    """Proposal outcome bound to the requested plan and monetary basis.

    The objective is a floating-point sum of arc haul charges in the rate-set
    currency. A cost is returned only for an independently passing proposal.
    Solver fields preserve the backend termination separately from this outcome.
    """

    status: AllocationStatus
    requested_plan: RevisionRef
    rates: HaulAllocationRates
    message: str
    solver_status: int | None = None
    solver_message: str | None = None
    plan: HaulPlan | None = None
    audit: HaulAudit | None = None
    cost: float | None = None
    solver_objective: float | None = None


@dataclass(frozen=True, slots=True)
class _Node:
    kind: NodeKind
    fixed_t: float
    limit_t: float | None


def _known_limit(*capacities: Capacity | None) -> float | None:
    return min(
        (cap.limit_t for cap in capacities if cap is not None and cap.evidence is not None and cap.limit_t is not None),
        default=None,
    )


def _cost_per_t(length_m: float, rate: HaulArcRate) -> float:
    cost = length_m / 1000 * rate.money_per_dry_t_km
    if not isfinite(cost) or (cost == 0 and length_m > 0 and rate.money_per_dry_t_km > 0):
        raise ValueError(f"Arc cost per dry tonne cannot be represented: {rate.arc_id}")
    return cost


def _find_path(
    origin: str,
    demand: dict[str, float],
    outgoing: dict[str, list[int]],
    arcs: list[HaulArc],
    remaining: list[float],
) -> tuple[str, tuple[int, ...]] | None:
    parents: dict[str, int] = {}
    pending = deque((origin,))
    visited = {origin}
    while pending:
        node = pending.popleft()
        if demand.get(node, 0) > 0:
            path: list[int] = []
            current = node
            while current != origin:
                index = parents[current]
                path.append(index)
                current = arcs[index].origin
            return node, tuple(reversed(path))
        for index in outgoing.get(node, ()):
            dest = arcs[index].destination
            if remaining[index] > 0 and dest not in visited:
                pending.append(dest)
                visited.add(dest)
                parents[dest] = index
    return None


def _materialise(
    template: HaulPlan,
    nodes: dict[str, _Node],
    arcs: list[HaulArc],
    loads: list[float],
) -> HaulPlan:
    demand = {node_id: node.fixed_t for node_id, node in nodes.items() if node.kind in _SINK}
    outgoing: dict[str, list[int]] = defaultdict(list)
    for index, arc in enumerate(arcs):
        outgoing[arc.origin].append(index)
    sample = template.accounts[0]
    flows: list[MaterialFlow] = []
    borrowed: dict[str, list[float]] = defaultdict(list)
    for origin, node in nodes.items():
        if node.kind not in _SOURCE:
            continue
        supply = fsum(loads[index] for index in outgoing.get(origin, ()))
        while supply > 0 and (route := _find_path(origin, demand, outgoing, arcs, loads)) is not None:
            destination, indices = route
            amount = min(supply, demand[destination], *(loads[index] for index in indices))
            for index in indices:
                loads[index] -= amount
            supply -= amount
            demand[destination] -= amount
            number = len(flows) + 1
            event = replace(template.revision, entity_id=f"{template.revision.entity_id}/haul/{number}")
            flows.append(
                MaterialFlow(
                    sample.stage,
                    event,
                    origin,
                    destination,
                    sample.material,
                    sample.state,
                    amount,
                    tuple(arcs[index].arc_id for index in indices),
                )
            )
            if node.kind is NodeKind.BORROW:
                borrowed[origin].append(amount)
    accounts = tuple(
        replace(account, production_t=fsum(borrowed[account.node_id]))
        if nodes[account.node_id].kind is NodeKind.BORROW
        else account
        for account in template.accounts
    )
    return replace(template, accounts=accounts, flows=tuple(flows))


def _exact_shortfall(nodes: dict[str, _Node], arcs: list[HaulArc]) -> str | None:
    """Check exact necessary mass bounds for the reduced network."""
    incoming: dict[str, list[float | None]] = defaultdict(list)
    outgoing: dict[str, list[float | None]] = defaultdict(list)
    for arc in arcs:
        outgoing[arc.origin].append(arc.capacity.limit_t)
        incoming[arc.destination].append(arc.capacity.limit_t)
    fixed_supply = total_demand = borrow = Fraction(0)
    unlimited_borrow = False
    for node_id, node in nodes.items():
        caps = outgoing[node_id] if node.kind in _SOURCE else incoming[node_id]
        arc_bound = None if None in caps else sum((Fraction(cap) for cap in caps if cap is not None), Fraction(0))
        node_bound = Fraction(node.limit_t) if node.limit_t is not None else None
        bounds = (value for value in (arc_bound, node_bound) if value is not None)
        limit = min(bounds, default=None)
        quantity = Fraction(node.fixed_t)
        if limit is not None and quantity > limit:
            return f"Fixed quantity at {node_id} exceeds its exact local bound"
        if node.kind is NodeKind.BORROW:
            if limit is None:
                unlimited_borrow = True
            else:
                borrow += limit
        elif node.kind is NodeKind.EXCAVATION:
            fixed_supply += quantity
        elif node.kind in _SINK:
            total_demand += quantity
    if fixed_supply > total_demand:
        return "Fixed excavation exceeds total sink demand"
    if not unlimited_borrow and fixed_supply + borrow < total_demand:
        return "Total evidenced source bounds cannot meet sink demand"
    return None


def _run_highs(
    nodes: dict[str, _Node], arcs: list[HaulArc], costs: list[float], time_limit_s: float | None
) -> tuple[int, str, list[float] | None, float | None]:
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix

    equal: list[float] = []
    upper: list[float] = []
    eq_row: dict[str, int] = {}
    ub_row: dict[str, int] = {}
    for node_id, node in nodes.items():
        if node.kind is not NodeKind.BORROW:
            eq_row[node_id] = len(equal)
            equal.append(node.fixed_t)
        if node.limit_t is not None:
            ub_row[node_id] = len(upper)
            upper.append(node.limit_t)
    eq_rows: list[int] = []
    eq_cols: list[int] = []
    eq_values: list[float] = []
    ub_rows: list[int] = []
    ub_cols: list[int] = []
    for i, arc in enumerate(arcs):
        if arc.origin in eq_row:
            eq_rows.append(eq_row[arc.origin])
            eq_cols.append(i)
            eq_values.append(-1.0 if nodes[arc.origin].kind is NodeKind.JUNCTION else 1.0)
        eq_rows.append(eq_row[arc.destination])
        eq_cols.append(i)
        eq_values.append(1.0)
        capped_node_ids = (arc.origin, arc.destination) if nodes[arc.origin].kind in _SOURCE else (arc.destination,)
        for node_id in capped_node_ids:
            if node_id in ub_row:
                ub_rows.append(ub_row[node_id])
                ub_cols.append(i)
    a_eq = coo_matrix((eq_values, (eq_rows, eq_cols)), shape=(len(equal), len(arcs))).tocsc()
    a_ub = coo_matrix(([1.0] * len(ub_rows), (ub_rows, ub_cols)), shape=(len(upper), len(arcs))).tocsc()
    cost_scale = max(costs) or 1.0
    scaled_costs = [cost / cost_scale for cost in costs]
    if any(cost > 0 and scaled < _HIGHS_TOLERANCE for cost, scaled in zip(costs, scaled_costs, strict=True)):
        raise ValueError("Nonzero arc costs span more than the supported HiGHS dual-feasibility scale")
    result = linprog(
        scaled_costs,
        A_eq=a_eq,
        b_eq=equal,
        A_ub=a_ub,
        b_ub=upper,
        bounds=[(0.0, arc.capacity.limit_t) for arc in arcs],
        method="highs",
        options={
            "primal_feasibility_tolerance": _HIGHS_TOLERANCE,
            "dual_feasibility_tolerance": _HIGHS_TOLERANCE,
            "time_limit": time_limit_s if time_limit_s is not None else float_info.max,
        },
    )
    if result.status != 0 or result.x is None or result.fun is None:
        return int(result.status), str(result.message), None, None
    return int(result.status), str(result.message), [float(load) for load in result.x], float(result.fun) * cost_scale


def allocate_haul(
    graph: HaulGraphRevision,
    template: HaulPlan,
    rates: HaulAllocationRates,
    *,
    tolerance_t: float,
    tolerance_cost: float,
    time_limit_s: float | None = None,
) -> HaulAllocationResult:
    """Minimise variable haul cost and audit the reconstructed fixed plan.

    Parameters
    ----------
    graph : HaulGraphRevision
        Pinned directed graph. Within the selected stage, potential paths
        join excavation/borrow to fill/disposal through junctions.
    template : HaulPlan
        New plan revision, coverage, one stage and homogeneous accounts.
        Excavation production and sink consumption are fixed. Borrow
        production must be zero on input and is determined by its capacities.
    rates : HaulAllocationRates
        Arc costs per dry tonne-kilometre on a single financial basis.
    tolerance_t, tolerance_cost : float
        Absolute tolerances in dry tonnes (physical audit) and currency
        units (objective replay). These do not modify LP bounds.
    time_limit_s : float or None, optional
        Positive HiGHS time limit in seconds, if specified.

    Returns
    -------
    HaulAllocationResult
        Audited proposal, evidence gaps, exact local contradiction, or
        separate backend and audit outcomes.
    """
    tolerance_t = _nonnegative(tolerance_t, "tolerance_t")
    tolerance_cost = _nonnegative(tolerance_cost, "tolerance_cost")
    if time_limit_s is not None and finite_number(time_limit_s, "time_limit_s") <= 0:
        raise ValueError("time_limit_s must be positive")
    if not graph.revision == template.graph == rates.graph:
        raise ValueError("Graph, template and rate revisions must match the declared project and graph")
    if len(template.stages) != 1 or template.flows or template.transformations:
        raise ValueError("Allocation requires a one-stage template without flows or transformations")
    stage = template.stages[0]
    if rates.stage != stage.revision:
        raise ValueError("Rates are pinned to a different stage revision")
    if stage.inventory_order is not None or stage.order_evidence is not None:
        raise ValueError("Allocation does not support stockpile chronology")
    if len({(account.material, account.state) for account in template.accounts}) > 1:
        raise ValueError("Allocation requires one material revision and state")
    if template.coverage is None or not template.accounts:
        return HaulAllocationResult(
            AllocationStatus.MISSING_EVIDENCE, template.revision, rates, "Missing template coverage or accounts"
        )

    graph_nodes = {node.node_id: node for node in graph.nodes}
    operations = {op.node_id: op for op in graph.operations if op.stage == stage.revision}
    accounts = {account.node_id: account for account in template.accounts}
    if any(node_id not in graph_nodes for node_id in accounts):
        raise ValueError("An account refers to an absent graph node")
    missing: list[str] = []
    nodes: dict[str, _Node] = {}
    stage_arcs = {arc.arc_id: arc for arc in graph.arcs if arc.stage == stage.revision}
    rate_by_arc = {rate.arc_id: rate for rate in rates.arcs}
    if rate_by_arc.keys() - stage_arcs.keys():
        raise ValueError("A rate refers to an absent arc in the selected stage")
    relevant = set(accounts) | {node for arc in stage_arcs.values() for node in (arc.origin, arc.destination)}
    blocked: set[str] = set()
    unknown: set[str] = set()
    for node_id in sorted(relevant):
        node = graph_nodes[node_id]
        account = accounts.get(node_id)
        operation = operations.get(node_id)
        limits = (operation.capacity if operation is not None else None,)
        if node.kind in (NodeKind.BORROW, NodeKind.DISPOSAL):
            limits += (node.cumulative_capacity,)
        limit = _known_limit(*limits)
        if (operation is not None and operation.access is RuleStatus.FAIL) or limit == 0:
            blocked.add(node_id)
            limit = 0.0
        elif (
            operation is None
            or operation.access is RuleStatus.UNVERIFIED
            or any(cap is None or cap.evidence is None for cap in limits)
        ):
            unknown.add(node_id)
        fixed = 0.0
        if account is not None:
            if node.kind not in _SOURCE | _SINK:
                raise ValueError("Material accounts must be at excavation, borrow, fill or disposal nodes")
            if (
                any(
                    value is None
                    for value in (account.production_t, account.consumption_t, account.opening_t, account.closing_t)
                )
                or account.evidence is None
            ):
                missing.append(f"account {node_id}")
            if (
                account.opening_t not in (0, None)
                or account.closing_t not in (0, None)
                or (node.kind is not NodeKind.EXCAVATION and account.production_t not in (0, None))
                or (node.kind not in _SINK and account.consumption_t not in (0, None))
            ):
                raise ValueError("Account quantities do not match the fixed-stage node roles")
            fixed = float((account.production_t if node.kind is NodeKind.EXCAVATION else account.consumption_t) or 0)
        nodes[node_id] = _Node(node.kind, fixed, limit)

    arcs: list[HaulArc] = []
    costs: list[float] = []
    for arc_id, arc in sorted(stage_arcs.items()):
        if arc.access is RuleStatus.FAIL or _known_limit(arc.capacity) == 0 or {arc.origin, arc.destination} & blocked:
            continue
        origin = nodes[arc.origin]
        destination = nodes[arc.destination]
        if origin.kind not in _SOURCE | {NodeKind.JUNCTION} or destination.kind not in _SINK | {NodeKind.JUNCTION}:
            raise ValueError(f"Unsupported node role on potential arc {arc_id}")
        if any(
            nodes[node_id].kind is not NodeKind.JUNCTION and node_id not in accounts
            for node_id in (arc.origin, arc.destination)
        ):
            raise ValueError(f"Potential arc {arc_id} uses a terminal without a material account")
        rate = rate_by_arc.get(arc_id)
        if (
            arc.access is RuleStatus.UNVERIFIED
            or arc.capacity.evidence is None
            or arc.length_m is None
            or arc.route is None
            or rate is None
            or {arc.origin, arc.destination} & unknown
        ):
            missing.append(f"arc {arc_id}")
            continue
        arcs.append(arc)
        costs.append(_cost_per_t(arc.length_m, rate))
    if missing:
        return HaulAllocationResult(AllocationStatus.MISSING_EVIDENCE, template.revision, rates, ", ".join(missing))
    if len({arc.path_basis for arc in arcs}) > 1:
        raise ValueError("Potential arcs must use one common path basis")
    if contradiction := _exact_shortfall(nodes, arcs):
        return HaulAllocationResult(AllocationStatus.INFEASIBLE, template.revision, rates, contradiction)

    solver_status: int | None = None
    solver_message: str | None = None
    solver_objective: float | None = None
    loads: list[float] = []
    try:
        if arcs:
            solver_status, solver_message, solution, value = _run_highs(nodes, arcs, costs, time_limit_s)
            if solution is None or value is None:
                status = {
                    1: AllocationStatus.SOLVER_LIMIT,
                    2: AllocationStatus.SOLVER_INFEASIBLE,
                }.get(solver_status, AllocationStatus.SOLVER_FAILURE)
                return HaulAllocationResult(
                    status, template.revision, rates, "HiGHS terminated", solver_status, solver_message
                )
            loads, solver_objective = solution, value
            if (
                len(loads) != len(arcs)
                or any(not isfinite(load) or load < 0 for load in loads)
                or not isfinite(solver_objective)
            ):
                raise ValueError("HiGHS supplied invalid loads or objective")
        primal_cost = fsum(load * coefficient for load, coefficient in zip(loads, costs, strict=True))
        plan = _materialise(template, nodes, arcs, loads)
        audit = audit_haul_plan(graph, plan, tolerance_t=tolerance_t)
        coefficients = {arc.arc_id: cost for arc, cost in zip(arcs, costs, strict=True)}
        cost = fsum(flow.dry_mass_t * coefficients[arc_id] for flow in plan.flows for arc_id in (flow.path or ()))
    except (ImportError, ValueError, OverflowError, RuntimeError) as exc:
        return HaulAllocationResult(
            AllocationStatus.SOLVER_FAILURE, template.revision, rates, str(exc), solver_status, solver_message
        )
    if audit.status is not RuleStatus.PASS or not isfinite(cost) or abs(cost - primal_cost) > tolerance_cost:
        return HaulAllocationResult(
            AllocationStatus.AUDIT_REJECTED,
            template.revision,
            rates,
            "Physical audit or independent objective replay failed",
            solver_status,
            solver_message,
            plan,
            audit,
            solver_objective=solver_objective,
        )
    return HaulAllocationResult(
        AllocationStatus.AUDITED,
        template.revision,
        rates,
        "Fixed plan passed its physical audit",
        solver_status,
        solver_message,
        plan,
        audit,
        cost,
        solver_objective,
    )
