"""Propose fixed-stage haul plans with shared rights across material classes."""

from collections import defaultdict
from dataclasses import KW_ONLY, dataclass, field, replace
from fractions import Fraction
from math import fsum, isfinite
from sys import float_info

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.allocation import (
    _HIGHS_TOLERANCE,  # pyright: ignore[reportPrivateUsage]
    _SINK,  # pyright: ignore[reportPrivateUsage]
    _SOURCE,  # pyright: ignore[reportPrivateUsage]
    AllocationStatus,
    HaulAllocationRates,
    HaulAllocationResult,
    _cost_per_t,  # pyright: ignore[reportPrivateUsage]
    _exact_shortfall,  # pyright: ignore[reportPrivateUsage]
    _known_limit,  # pyright: ignore[reportPrivateUsage]
    _materialise,  # pyright: ignore[reportPrivateUsage]
    _Node,  # pyright: ignore[reportPrivateUsage]
    _nonnegative,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.materials import (
    Capacity,
    HaulArc,
    HaulGraphRevision,
    HaulPlan,
    MaterialAccount,
    MaterialFlow,
    MaterialRef,
    MaterialState,
    NodeKind,
    audit_haul_plan,
)

type _Commodity = tuple[MaterialRef, MaterialState]


@dataclass(frozen=True, slots=True)
class SharedHaulClass:
    """Bind one unchanged material and state to its authorised stage arc inventory.

    Evidence covers the applicability and completeness of the inventory for
    this commodity, within the graph, scenario and stage of the template.
    An omitted arc is unavailable to the commodity. An explicitly empty
    inventory can establish infeasibility for nonzero requirements.
    """

    material: MaterialRef
    state: MaterialState
    arc_ids: tuple[str, ...]
    evidence: RevisionRef | None
    _: KW_ONLY
    graph: RevisionRef
    stage: RevisionRef
    scenario: RevisionRef

    def __post_init__(self) -> None:
        """Validate commodity identity, unique arc identifiers and evidence project."""
        if type(self.material) is not MaterialRef or type(self.state) is not MaterialState:
            raise TypeError("Expected a material reference and state")
        if type(self.arc_ids) is not tuple:
            raise TypeError("Expected a tuple of arc identifiers")
        for arc_id in self.arc_ids:
            validate_identifier(arc_id)
        if len(set(self.arc_ids)) != len(self.arc_ids):
            raise ValueError("Duplicate arc in commodity inventory")
        refs: tuple[RevisionRef, ...] = (self.graph, self.stage, self.scenario)
        if self.evidence is not None:
            refs += (self.evidence,)
        if any(type(ref) is not RevisionRef for ref in refs):
            raise TypeError("Expected graph, stage, scenario and evidence revisions")
        if any(ref.project_id != self.material.revision.project_id for ref in refs):
            raise ValueError("Inventory scope belongs to a different project")


@dataclass(frozen=True, slots=True)
class SharedHaulResult(HaulAllocationResult):
    """Fixed-stage allocation outcome with its applicable commodity rights."""

    classes: tuple[SharedHaulClass, ...] = field(kw_only=True)


@dataclass(frozen=True, slots=True)
class _Network:
    template: HaulPlan
    nodes: dict[str, _Node]
    arcs: list[HaulArc]


def _build_networks(
    graph: HaulGraphRevision,
    template: HaulPlan,
    rates: HaulAllocationRates,
    classes: tuple[SharedHaulClass, ...],
) -> tuple[list[_Network], dict[str, float], list[str]]:
    stage = template.stages[0].revision
    graph_nodes = {node.node_id: node for node in graph.nodes}
    operations = {op.node_id: op for op in graph.operations if op.stage == stage}
    stage_arcs = {arc.arc_id: arc for arc in graph.arcs if arc.stage == stage}
    rate_by_arc = {rate.arc_id: rate for rate in rates.arcs}
    if rate_by_arc.keys() - stage_arcs.keys():
        raise ValueError("A rate refers to an absent arc in the selected stage")
    account_groups: defaultdict[_Commodity, list[MaterialAccount]] = defaultdict(list)
    for account in template.accounts:
        account_groups[account.material, account.state].append(account)
    class_keys = {(item.material, item.state) for item in classes}
    if len(class_keys) != len(classes) or class_keys != account_groups.keys():
        raise ValueError("Every material and state requires exactly one inventory and a terminal account")

    missing: list[str] = []
    costs: dict[str, float] = {}
    networks: list[_Network] = []
    for index, item in enumerate(classes, 1):
        if item.evidence is None:
            missing.append(f"commodity {index} arc inventory")
        if set(item.arc_ids) - stage_arcs.keys():
            raise ValueError("A commodity inventory refers to an absent arc in the selected stage")
        accounts = {account.node_id: account for account in account_groups[item.material, item.state]}
        relevant = set(accounts)
        for arc_id in item.arc_ids:
            arc = stage_arcs[arc_id]
            relevant.update((arc.origin, arc.destination))
        if relevant - graph_nodes.keys():
            raise ValueError("A terminal account refers to an absent graph node")
        nodes: dict[str, _Node] = {}
        unknown: set[str] = set()
        for node_id in sorted(relevant):
            node = graph_nodes[node_id]
            operation = operations.get(node_id)
            capacities: tuple[Capacity | None, ...] = (None if operation is None else operation.capacity,)
            if node.kind in (NodeKind.BORROW, NodeKind.DISPOSAL):
                capacities += (node.cumulative_capacity,)
            limit = _known_limit(*capacities)
            if operation is not None and operation.access is RuleStatus.FAIL:
                limit = 0.0
            elif (
                operation is None
                or operation.access is RuleStatus.UNVERIFIED
                or any(cap is None or cap.evidence is None for cap in capacities)
            ):
                unknown.add(node_id)
            account = accounts.get(node_id)
            fixed = 0.0 if account is None else _fixed_quantity(account, node.kind, index, missing)
            nodes[node_id] = _Node(node.kind, fixed, limit)

        arcs: list[HaulArc] = []
        for arc_id in sorted(item.arc_ids):
            arc = stage_arcs[arc_id]
            origin, destination = nodes[arc.origin], nodes[arc.destination]
            if (
                arc.access is RuleStatus.FAIL
                or _known_limit(arc.capacity) == 0
                or origin.limit_t == 0
                or destination.limit_t == 0
            ):
                continue
            if origin.kind not in _SOURCE | {NodeKind.JUNCTION} or destination.kind not in _SINK | {NodeKind.JUNCTION}:
                raise ValueError(f"Unsupported node role on commodity {index} arc {arc_id}")
            if any(
                nodes[node_id].kind is not NodeKind.JUNCTION and node_id not in accounts
                for node_id in (arc.origin, arc.destination)
            ):
                raise ValueError(f"Commodity {index} arc {arc_id} uses a terminal without its material account")
            rate = rate_by_arc.get(arc_id)
            if (
                arc.access is RuleStatus.UNVERIFIED
                or arc.capacity.evidence is None
                or arc.length_m is None
                or arc.route is None
                or rate is None
                or arc.origin in unknown
                or arc.destination in unknown
            ):
                missing.append(f"commodity {index} arc {arc_id}")
                continue
            arcs.append(arc)
            costs[arc_id] = _cost_per_t(arc.length_m, rate)
        networks.append(_Network(replace(template, accounts=tuple(accounts.values())), nodes, arcs))
    return networks, costs, missing


def _fixed_quantity(account: MaterialAccount, kind: NodeKind, index: int, missing: list[str]) -> float:
    if kind not in _SOURCE | _SINK:
        raise ValueError("Material accounts must be at excavation, borrow, fill or disposal nodes")
    if account.evidence is None or None in (
        account.production_t,
        account.consumption_t,
        account.opening_t,
        account.closing_t,
    ):
        missing.append(f"commodity {index} account {account.node_id}")
    if (
        account.opening_t not in (0, None)
        or account.closing_t not in (0, None)
        or (kind is not NodeKind.EXCAVATION and account.production_t not in (0, None))
        or (kind not in _SINK and account.consumption_t not in (0, None))
    ):
        raise ValueError("Account quantities do not match the fixed-stage node roles")
    return float((account.production_t if kind is NodeKind.EXCAVATION else account.consumption_t) or 0)


def _exact_shared_shortfall(networks: list[_Network]) -> str | None:
    fixed: defaultdict[str, Fraction] = defaultdict(Fraction)
    limits: dict[str, float] = {}
    for index, network in enumerate(networks, 1):
        if contradiction := _exact_shortfall(network.nodes, network.arcs):
            return f"Commodity {index}: {contradiction}"
        for node_id, node in network.nodes.items():
            fixed[node_id] += Fraction(node.fixed_t)
            if node.limit_t is not None:
                limits[node_id] = node.limit_t
    for node_id, limit in limits.items():
        if fixed[node_id] > Fraction(limit):
            return f"Fixed quantities across commodities exceed the shared bound at {node_id}"
    return None


def _run_highs(
    networks: list[_Network], coefficients: list[float], time_limit_s: float | None
) -> tuple[int, str, list[float] | None, float | None]:
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix

    equal: list[float] = []
    upper: list[float] = []
    eq_rows: list[int] = []
    eq_cols: list[int] = []
    eq_values: list[float] = []
    ub_rows: list[int] = []
    ub_cols: list[int] = []
    node_rows: dict[str, int] = {}
    arc_rows: dict[str, int] = {}
    column = 0
    for network in networks:
        conservation: dict[str, int] = {}
        for node_id, node in network.nodes.items():
            if node.kind is not NodeKind.BORROW:
                conservation[node_id] = len(equal)
                equal.append(-node.fixed_t if node.kind is NodeKind.EXCAVATION else node.fixed_t)
            if node.limit_t is not None and node_id not in node_rows:
                node_rows[node_id] = len(upper)
                upper.append(node.limit_t)
        for arc in network.arcs:
            if arc.origin in conservation:
                eq_rows.append(conservation[arc.origin])
                eq_cols.append(column)
                eq_values.append(-1.0)
            eq_rows.append(conservation[arc.destination])
            eq_cols.append(column)
            eq_values.append(1.0)

            if arc.capacity.limit_t is not None:
                if arc.arc_id not in arc_rows:
                    arc_rows[arc.arc_id] = len(upper)
                    upper.append(arc.capacity.limit_t)
                ub_rows.append(arc_rows[arc.arc_id])
                ub_cols.append(column)
            capped_nodes = (
                (arc.origin, arc.destination) if network.nodes[arc.origin].kind in _SOURCE else (arc.destination,)
            )
            for node_id in capped_nodes:
                if node_id in node_rows:
                    ub_rows.append(node_rows[node_id])
                    ub_cols.append(column)
            column += 1

    a_eq = coo_matrix((eq_values, (eq_rows, eq_cols)), shape=(len(equal), column)).tocsc()
    a_ub = coo_matrix(([1.0] * len(ub_rows), (ub_rows, ub_cols)), shape=(len(upper), column)).tocsc()
    cost_scale = max(coefficients) or 1.0
    scaled = [cost / cost_scale for cost in coefficients]
    if any(cost > 0 and value < _HIGHS_TOLERANCE for cost, value in zip(coefficients, scaled, strict=True)):
        raise ValueError("Nonzero arc costs span more than the supported HiGHS dual-feasibility scale")
    result = linprog(
        scaled,
        A_eq=a_eq,
        b_eq=equal,
        A_ub=a_ub,
        b_ub=upper,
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


def _reconstruct(template: HaulPlan, networks: list[_Network], loads: list[float]) -> HaulPlan:
    flows: list[MaterialFlow] = []
    accounts: list[MaterialAccount] = []
    start = 0
    for network in networks:
        end = start + len(network.arcs)
        plan = _materialise(network.template, network.nodes, network.arcs, loads[start:end])
        accounts.extend(plan.accounts)
        for flow in plan.flows:
            event = replace(template.revision, entity_id=f"{template.revision.entity_id}/haul/{len(flows) + 1}")
            flows.append(replace(flow, event=event))
        start = end
    return replace(template, accounts=tuple(accounts), flows=tuple(flows))


def allocate_shared_haul(
    graph: HaulGraphRevision,
    template: HaulPlan,
    rates: HaulAllocationRates,
    classes: tuple[SharedHaulClass, ...],
    *,
    tolerance_t: float,
    tolerance_cost: float,
    time_limit_s: float | None = None,
) -> SharedHaulResult:
    """Minimise shared single-stage haul cost and audit the reconstructed plan.

    Parameters
    ----------
    graph : HaulGraphRevision
        Pinned directed graph with distances in metres on one path basis.
        Node and arc limits use dry tonnes. Borrow and disposal cumulative
        capacities are the remaining rights for the requested stage.
    template : HaulPlan
        Covered one-stage plan with fixed terminal accounts in dry tonnes.
        Fill and disposal consumption and excavation production are fixed.
        Borrow production starts at zero and is determined by the solver.
        Supply no flows, transformations, or inventory.
    rates : HaulAllocationRates
        Stage-scoped arc rates in currency per dry tonne-kilometre,
        applicable to each commodity using the respective arc.
    classes : tuple of SharedHaulClass
        One evidence-backed directed arc inventory per material and state.
        Arc and node limits apply to total use across all inventories.
    tolerance_t, tolerance_cost : float
        Absolute tolerances for physical replay in dry tonnes and for
        objective replay in currency units. LP bounds use the supplied limits.
    time_limit_s : float or None, optional
        Positive HiGHS solve time limit in seconds, if specified.

    Returns
    -------
    SharedHaulResult
        Audited plan and replayed arc cost, or an explicit evidence,
        infeasibility, solver or audit outcome.
    """
    tolerance_t = _nonnegative(tolerance_t, "tolerance_t")
    tolerance_cost = _nonnegative(tolerance_cost, "tolerance_cost")
    if time_limit_s is not None and finite_number(time_limit_s, "time_limit_s") <= 0:
        raise ValueError("time_limit_s must be positive")
    if not graph.revision == template.graph == rates.graph:
        raise ValueError("Graph, template and rate graph revisions must agree")
    if len(template.stages) != 1 or template.flows or template.transformations:
        raise ValueError("Shared allocation requires a one-stage template without flows or transformations")
    stage = template.stages[0]
    if rates.stage != stage.revision:
        raise ValueError("Rates are pinned to a different stage revision")
    if stage.inventory_order is not None or stage.order_evidence is not None:
        raise ValueError("Shared allocation does not support stockpile chronology")
    if type(classes) is not tuple or any(type(item) is not SharedHaulClass for item in classes):
        raise TypeError("Expected a tuple of shared haul classes")
    scope = (graph.revision, stage.revision, template.scenario)
    if any((item.graph, item.stage, item.scenario) != scope for item in classes):
        raise ValueError("Commodity inventory is pinned to a different graph, stage or scenario")
    if template.coverage is None or not template.accounts:
        return SharedHaulResult(
            AllocationStatus.MISSING_EVIDENCE,
            template.revision,
            rates,
            "Missing template coverage or accounts",
            classes=classes,
        )
    networks, costs, missing = _build_networks(graph, template, rates, classes)
    if missing:
        return SharedHaulResult(
            AllocationStatus.MISSING_EVIDENCE, template.revision, rates, ", ".join(missing), classes=classes
        )
    if len({arc.path_basis for network in networks for arc in network.arcs}) > 1:
        raise ValueError("Potential arcs must use one common path basis")
    if contradiction := _exact_shared_shortfall(networks):
        return SharedHaulResult(AllocationStatus.INFEASIBLE, template.revision, rates, contradiction, classes=classes)

    coefficients = [costs[arc.arc_id] for network in networks for arc in network.arcs]
    solver_status: int | None = None
    solver_message: str | None = None
    solver_objective: float | None = None
    loads: list[float] = []
    try:
        if coefficients:
            solver_status, solver_message, solution, solver_objective = _run_highs(networks, coefficients, time_limit_s)
            if solution is None or solver_objective is None:
                status = {
                    1: AllocationStatus.SOLVER_LIMIT,
                    2: AllocationStatus.SOLVER_INFEASIBLE,
                }.get(solver_status, AllocationStatus.SOLVER_FAILURE)
                return SharedHaulResult(
                    status, template.revision, rates, "HiGHS terminated", solver_status, solver_message, classes=classes
                )
            loads = solution
            if (
                len(loads) != len(coefficients)
                or any(not isfinite(load) or load < 0 for load in loads)
                or not isfinite(solver_objective)
            ):
                raise ValueError("HiGHS supplied invalid loads or objective")
        primal_cost = fsum(load * coefficient for load, coefficient in zip(loads, coefficients, strict=True))
        plan = _reconstruct(template, networks, loads)
        audit = audit_haul_plan(graph, plan, tolerance_t=tolerance_t)
        replay_cost = fsum(flow.dry_mass_t * costs[arc_id] for flow in plan.flows for arc_id in (flow.path or ()))
    except (ImportError, ValueError, OverflowError, RuntimeError) as exc:
        return SharedHaulResult(
            AllocationStatus.SOLVER_FAILURE,
            template.revision,
            rates,
            str(exc),
            solver_status,
            solver_message,
            classes=classes,
        )
    rights = {(item.material, item.state): frozenset(item.arc_ids) for item in classes}
    permitted = all(
        flow.path is not None and rights.get((flow.material, flow.state), frozenset()).issuperset(flow.path)
        for flow in plan.flows
    )
    if (
        audit.status is not RuleStatus.PASS
        or not permitted
        or not isfinite(primal_cost)
        or not isfinite(replay_cost)
        or abs(replay_cost - primal_cost) > tolerance_cost
    ):
        return SharedHaulResult(
            AllocationStatus.AUDIT_REJECTED,
            template.revision,
            rates,
            "Physical audit, class rights or independent objective replay failed",
            solver_status,
            solver_message,
            plan,
            audit,
            solver_objective=solver_objective,
            classes=classes,
        )
    return SharedHaulResult(
        AllocationStatus.AUDITED,
        template.revision,
        rates,
        "Shared plan passed its physical audit",
        solver_status,
        solver_message,
        plan,
        audit,
        replay_cost,
        solver_objective,
        classes=classes,
    )
