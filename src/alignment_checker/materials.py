"""Dry-solids measurements and independent assessment of fixed haul plans."""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum, auto
from fractions import Fraction
from math import fsum

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus


class MaterialState(StrEnum):
    """Physical state of a volume or its associated dry mass."""

    BANK = auto()
    LOOSE = auto()
    COMPACTED = auto()
    STOCKPILED = auto()
    PROCESSED = auto()


class NodeKind(StrEnum):
    """Physical function of a haul network node."""

    EXCAVATION = auto()
    BORROW = auto()
    FILL = auto()
    DISPOSAL = auto()
    TREATMENT = auto()
    STOCKPILE = auto()
    JUNCTION = auto()


def _nonnegative(value: float, name: str) -> float:
    number = finite_number(value, name)
    if number < 0:
        raise ValueError(f"{name} must be nonnegative")
    return number


def _mass(value: float | None, name: str) -> None:
    if value is not None:
        _nonnegative(value, name)


def _ref(value: RevisionRef) -> None:
    if type(value) is not RevisionRef:
        raise TypeError("Expected a revision reference")


def _same_project(project: RevisionRef, *refs: RevisionRef | None) -> None:
    _ref(project)
    for ref in refs:
        if ref is not None:
            _ref(ref)
            if ref.project_id != project.project_id:
                raise ValueError("Material and haul references must belong to the same project")


def _tuple[T](items: tuple[T, ...], item_type: type[T]) -> None:
    if type(items) is not tuple or any(type(item) is not item_type for item in items):
        raise TypeError(f"Expected a tuple of {item_type.__name__} records")


@dataclass(frozen=True, slots=True)
class MaterialRef:
    """Identify a material revision and its declared class."""

    revision: RevisionRef
    class_id: str

    def __post_init__(self) -> None:
        """Validate identity."""
        _ref(self.revision)
        validate_identifier(self.class_id)


def _material(material: MaterialRef, state: MaterialState) -> None:
    if type(material) is not MaterialRef or type(state) is not MaterialState:
        raise TypeError("Expected a material reference and state")


@dataclass(frozen=True, slots=True)
class MaterialMeasure:
    """A measured volume in m³ or dry-solids mass in t on a named state.

    Evidence identifies the accepted source and coverage for this measure.
    Missing evidence leaves the measure unverified. Supply exactly one
    measured basis. Convert with a density scoped to this material and state.
    """

    material: MaterialRef
    state: MaterialState
    evidence: RevisionRef | None
    volume_m3: float | None = None
    dry_mass_t: float | None = None

    def __post_init__(self) -> None:
        """Validate measurement basis and numeric values."""
        _material(self.material, self.state)
        _same_project(self.material.revision, self.evidence)
        if (self.volume_m3 is None) == (self.dry_mass_t is None):
            raise ValueError("Supply exactly one measured basis")
        _mass(self.volume_m3, "volume_m3")
        _mass(self.dry_mass_t, "dry_mass_t")


@dataclass(frozen=True, slots=True)
class ConversionRule:
    """An approved dry bulk density in t/m³ scoped to one material state."""

    revision: RevisionRef
    material: MaterialRef
    state: MaterialState
    dry_density_t_m3: float
    approval: RevisionRef | None

    def __post_init__(self) -> None:
        """Validate density and scope."""
        _material(self.material, self.state)
        _same_project(self.revision, self.material.revision, self.approval)
        if finite_number(self.dry_density_t_m3, "dry_density_t_m3") <= 0:
            raise ValueError("dry_density_t_m3 must be positive")


def _density(measure: MaterialMeasure, rule: ConversionRule | None) -> float | None:
    if rule is None:
        return None
    if type(rule) is not ConversionRule:
        raise TypeError("Expected a conversion rule")
    if (measure.material, measure.state) != (rule.material, rule.state):
        raise ValueError("Conversion rule does not match the measured material and state")
    return rule.dry_density_t_m3 if rule.approval is not None else None


def _conversion(value: float, source: float, operation: str) -> float:
    value = finite_number(value, operation)
    if value == 0 and source > 0:
        raise ValueError(f"{operation} underflow")
    return value


def measure_dry_mass(measure: MaterialMeasure, rule: ConversionRule | None = None) -> float | None:
    """Return dry solids in tonnes, or None when evidence is unresolved."""
    density = _density(measure, rule)
    if measure.evidence is None:
        return None
    if measure.dry_mass_t is not None:
        return measure.dry_mass_t
    if measure.volume_m3 is None or density is None:
        return None
    return _conversion(measure.volume_m3 * density, measure.volume_m3, "dry mass")


def measure_volume(measure: MaterialMeasure, rule: ConversionRule | None = None) -> float | None:
    """Return cubic metres in the named state, or None for unresolved evidence."""
    density = _density(measure, rule)
    if measure.evidence is None:
        return None
    if measure.volume_m3 is not None:
        return measure.volume_m3
    if measure.dry_mass_t is None or density is None:
        return None
    return _conversion(measure.dry_mass_t / density, measure.dry_mass_t, "volume")


@dataclass(frozen=True, slots=True)
class Capacity:
    """Declared dry-tonne limit with approval evidence.

    A missing limit with evidence declares no applicable finite bound.
    Without evidence, the capacity is unknown.
    """

    limit_t: float | None
    evidence: RevisionRef | None

    def __post_init__(self) -> None:
        """Validate capacity and evidence."""
        _mass(self.limit_t, "limit_t")
        if self.evidence is not None:
            _ref(self.evidence)


@dataclass(frozen=True, slots=True)
class HaulNode:
    """A stable graph node and cumulative capacity.

    Cumulative bounds apply to borrow production or disposal consumption.
    Stockpile capacity is applied per stage to combined on-hand mass.
    """

    node_id: str
    kind: NodeKind
    cumulative_capacity: Capacity | None = None

    def __post_init__(self) -> None:
        """Validate node and cumulative capacity scope."""
        validate_identifier(self.node_id)
        if type(self.kind) is not NodeKind:
            raise TypeError("Expected a node kind")
        if self.cumulative_capacity is not None:
            if type(self.cumulative_capacity) is not Capacity:
                raise TypeError("Expected a capacity")
            if self.kind not in (NodeKind.BORROW, NodeKind.DISPOSAL):
                raise ValueError("Cumulative capacity applies to borrow and disposal")


@dataclass(frozen=True, slots=True)
class NodeOperation:
    """Stage-specific node access and dry-tonne capacity evidence.

    Access uses PASS for evidenced permission, FAIL for closure, and
    UNVERIFIED for missing evidence. A missing capacity is unresolved.
    """

    stage: RevisionRef
    node_id: str
    access: RuleStatus
    capacity: Capacity

    def __post_init__(self) -> None:
        """Validate declared operation."""
        _ref(self.stage)
        validate_identifier(self.node_id)
        _access(self.access, self.capacity, self.stage)


def _access(access: RuleStatus, capacity: Capacity, project: RevisionRef) -> None:
    if type(access) is not RuleStatus or type(capacity) is not Capacity:
        raise TypeError("Expected typed access status and capacity")
    if access is RuleStatus.NOT_APPLICABLE:
        raise ValueError("Access must be open, closed or unresolved")
    _same_project(project, capacity.evidence)


@dataclass(frozen=True, slots=True)
class HaulArc:
    """A directed stage-qualified route segment with metres on a named path basis."""

    stage: RevisionRef
    arc_id: str
    origin: str
    destination: str
    length_m: float | None
    path_basis: str
    route: RevisionRef | None
    access: RuleStatus
    capacity: Capacity

    def __post_init__(self) -> None:
        """Validate arc geometry declarations and operation."""
        for identifier in (self.arc_id, self.origin, self.destination, self.path_basis):
            validate_identifier(identifier)
        if self.origin == self.destination:
            raise ValueError("A haul arc must connect different nodes")
        _same_project(self.stage, self.route)
        _access(self.access, self.capacity, self.stage)
        _mass(self.length_m, "length_m")


@dataclass(frozen=True, slots=True)
class HaulGraphRevision:
    """Pinned sparse graph, spatial context and stage-specific access inputs."""

    revision: RevisionRef
    spatial_context: RevisionRef
    nodes: tuple[HaulNode, ...]
    arcs: tuple[HaulArc, ...]
    operations: tuple[NodeOperation, ...]

    def __post_init__(self) -> None:
        """Reject duplicate and dangling graph records."""
        _same_project(self.revision, self.spatial_context)
        _ref(self.spatial_context)
        _tuple(self.nodes, HaulNode)
        _tuple(self.arcs, HaulArc)
        _tuple(self.operations, NodeOperation)
        nodes = _unique(self.nodes, lambda node: node.node_id)
        _unique(self.arcs, lambda arc: (arc.stage, arc.arc_id))
        _unique(self.operations, lambda op: (op.stage, op.node_id))
        for node in self.nodes:
            if node.cumulative_capacity is not None:
                _same_project(self.revision, node.cumulative_capacity.evidence)
        for arc in self.arcs:
            _same_project(self.revision, arc.stage)
            if arc.origin not in nodes or arc.destination not in nodes:
                raise ValueError("Haul arc references an absent node")
        for op in self.operations:
            _same_project(self.revision, op.stage)
            if op.node_id not in nodes:
                raise ValueError("Node operation references an absent node")


@dataclass(frozen=True, slots=True)
class MaterialPortion:
    """Dry tonnes of one material in one state."""

    material: MaterialRef
    state: MaterialState
    dry_mass_t: float

    def __post_init__(self) -> None:
        """Validate identity, state and dry mass."""
        _material(self.material, self.state)
        _nonnegative(self.dry_mass_t, "dry_mass_t")


@dataclass(frozen=True, slots=True)
class MaterialAccount:
    """Physical production, consumption and inventory for one stage/node/material/state.

    A zero explicitly declares no quantity. None marks an unknown quantity.
    Evidence covers the quantity basis, ownership and suitability for the
    account's application. Track storage at stockpile nodes only.
    """

    stage: RevisionRef
    node_id: str
    material: MaterialRef
    state: MaterialState
    evidence: RevisionRef | None
    production_t: float | None = 0
    consumption_t: float | None = 0
    opening_t: float | None = 0
    closing_t: float | None = 0

    def __post_init__(self) -> None:
        """Validate scope and quantity inputs."""
        validate_identifier(self.node_id)
        _material(self.material, self.state)
        _same_project(self.stage, self.material.revision, self.evidence)
        for field in ("production_t", "consumption_t", "opening_t", "closing_t"):
            _mass(getattr(self, field), field)


@dataclass(frozen=True, slots=True)
class MaterialTransformation:
    """One approved local state change or processing event, including residuals."""

    stage: RevisionRef
    event: RevisionRef
    node_id: str
    input: MaterialPortion
    outputs: tuple[MaterialPortion, ...]
    approval: RevisionRef | None

    def __post_init__(self) -> None:
        """Validate complete, distinct, project-bound declaration."""
        validate_identifier(self.node_id)
        _tuple(self.outputs, MaterialPortion)
        if not self.outputs or type(self.input) is not MaterialPortion:
            raise ValueError("A transformation needs one input and declared outputs")
        _same_project(self.stage, self.event, self.approval, self.input.material.revision)
        _ref(self.event)
        _unique(self.outputs, lambda portion: (portion.material, portion.state))
        for output in self.outputs:
            _same_project(self.stage, output.material.revision)
            if (output.material, output.state) == (self.input.material, self.input.state):
                raise ValueError("Transformation outputs must declare a changed state or material")


@dataclass(frozen=True, slots=True)
class MaterialFlow:
    """An authored transfer event, carrying dry tonnes unchanged along a directed path."""

    stage: RevisionRef
    event: RevisionRef
    origin: str
    destination: str
    material: MaterialRef
    state: MaterialState
    dry_mass_t: float
    path: tuple[str, ...] | None

    def __post_init__(self) -> None:
        """Validate flow identity and declared path."""
        _ref(self.event)
        _material(self.material, self.state)
        _same_project(self.stage, self.event, self.material.revision)
        for identifier in (self.origin, self.destination):
            validate_identifier(identifier)
        if self.origin == self.destination or _nonnegative(self.dry_mass_t, "dry_mass_t") == 0:
            raise ValueError("A transfer requires positive mass and different endpoints")
        if self.path is not None:
            _tuple(self.path, str)
            for arc in self.path:
                validate_identifier(arc)
            if not self.path or len(set(self.path)) != len(self.path):
                raise ValueError("An explicit flow path must contain distinct directed arcs")


@dataclass(frozen=True, slots=True)
class HaulStage:
    """Stage revision and optional evidenced ordering of stockpile events.

    The order lists every event that changes stockpile inventory in the stage.
    Stage chronology follows the order of stages in the plan.
    """

    revision: RevisionRef
    inventory_order: tuple[RevisionRef, ...] | None = None
    order_evidence: RevisionRef | None = None

    def __post_init__(self) -> None:
        """Validate chronology declarations."""
        _same_project(self.revision, self.order_evidence)
        if self.inventory_order is not None:
            _tuple(self.inventory_order, RevisionRef)
            _same_project(self.revision, *self.inventory_order)
            if len(set(self.inventory_order)) != len(self.inventory_order):
                raise ValueError("Duplicate event in inventory order")


@dataclass(frozen=True, slots=True)
class HaulPlan:
    """A scenario-bound fixed allocation with independently assessable physical evidence."""

    revision: RevisionRef
    scenario: RevisionRef
    graph: RevisionRef
    coverage: RevisionRef | None
    stages: tuple[HaulStage, ...]
    accounts: tuple[MaterialAccount, ...]
    flows: tuple[MaterialFlow, ...] = ()
    transformations: tuple[MaterialTransformation, ...] = ()

    def __post_init__(self) -> None:
        """Reject duplicate scopes, mixed projects and unscoped stage events."""
        _ref(self.scenario)
        _ref(self.graph)
        _same_project(self.revision, self.scenario, self.graph, self.coverage)
        _tuple(self.stages, HaulStage)
        _tuple(self.accounts, MaterialAccount)
        _tuple(self.flows, MaterialFlow)
        _tuple(self.transformations, MaterialTransformation)
        stages = _unique(self.stages, lambda stage: stage.revision.entity_id)
        _unique(self.accounts, _account_key)
        events: dict[str, tuple[RevisionRef, RevisionRef]] = {}
        for stage in self.stages:
            _same_project(self.revision, stage.revision)
        for item in (*self.accounts, *self.flows, *self.transformations):
            stage = stages.get(item.stage.entity_id)
            if stage is None or stage.revision != item.stage:
                raise ValueError("Haul item references a stage outside the plan")
            if isinstance(item, (MaterialFlow, MaterialTransformation)):
                if item.event.entity_id in events:
                    raise ValueError("Duplicate physical event in haul plan")
                events[item.event.entity_id] = item.stage, item.event
        for stage in self.stages:
            for event in stage.inventory_order or ():
                if events.get(event.entity_id) != (stage.revision, event):
                    raise ValueError("Inventory order references an absent stage event")


@dataclass(frozen=True, slots=True)
class HaulFinding:
    """A hard failure or evidence gap with its physical location and residual."""

    code: str
    status: RuleStatus
    stage: RevisionRef | None = None
    node_id: str | None = None
    event: RevisionRef | None = None
    arc_id: str | None = None
    material: MaterialRef | None = None
    state: MaterialState | None = None
    residual_t: float | None = None


@dataclass(frozen=True, slots=True)
class HaulLegAudit:
    """Distance evidence and findings for an individual transfer."""

    flow: MaterialFlow
    distance_m: float | None
    dry_t_km: float | None
    status: RuleStatus


@dataclass(frozen=True, slots=True)
class MaterialBalance:
    """Closing mass derived from the declared movement ledger and its discrepancy."""

    account: MaterialAccount
    implied_closing_t: float | None
    residual_t: float | None


@dataclass(frozen=True, slots=True)
class StockpileAudit:
    """Opening, closing and extrema for one stockpile and stage in dry tonnes."""

    stage: RevisionRef
    node_id: str
    opening_t: float | None
    closing_t: float | None
    minimum_t: float | None
    maximum_t: float | None


@dataclass(frozen=True, slots=True)
class CapacityBalance:
    """Cumulative borrow or disposal rights and signed remaining dry tonnes."""

    node_id: str
    capacity: Capacity | None
    used_t: float | None
    remaining_t: float | None


@dataclass(frozen=True, slots=True)
class HaulAudit:
    """Audit results on pinned scenario, plan and graph revisions."""

    plan: RevisionRef
    graph: RevisionRef
    scenario: RevisionRef
    status: RuleStatus
    legs: tuple[HaulLegAudit, ...]
    balances: tuple[MaterialBalance, ...]
    stockpiles: tuple[StockpileAudit, ...]
    capacity_balances: tuple[CapacityBalance, ...]
    findings: tuple[HaulFinding, ...]


type _AccountKey = tuple[RevisionRef, str, MaterialRef, MaterialState]
type _StageNode = tuple[RevisionRef, str]
type _StageArc = tuple[RevisionRef, str]


def _account_key(account: MaterialAccount) -> _AccountKey:
    return account.stage, account.node_id, account.material, account.state


def _unique[T, K](items: tuple[T, ...], key: Callable[[T], K]) -> dict[K, T]:
    result: dict[K, T] = {}
    for item in items:
        identifier = key(item)
        if identifier in result:
            raise ValueError(f"Duplicate haul scope: {identifier}")
        result[identifier] = item
    return result


def _status(findings: list[HaulFinding]) -> RuleStatus:
    statuses = {finding.status for finding in findings}
    if RuleStatus.FAIL in statuses:
        return RuleStatus.FAIL
    if RuleStatus.UNVERIFIED in statuses:
        return RuleStatus.UNVERIFIED
    return RuleStatus.PASS


def _optional_sum(values: Iterable[float | None]) -> float | None:
    known: list[float] = []
    for value in values:
        if value is None:
            return None
        known.append(value)
    return fsum(known)


def _capacity(
    capacity: Capacity | None,
    amounts_t: Iterable[float | None] | Fraction,
    tolerance_t: float,
    *,
    code: str,
    stage: RevisionRef | None = None,
    node_id: str | None = None,
    arc_id: str | None = None,
) -> HaulFinding | None:
    if capacity is None or capacity.evidence is None:
        return HaulFinding(f"{code}_unknown", RuleStatus.UNVERIFIED, stage, node_id, arc_id=arc_id)
    if capacity.limit_t is None:
        return None
    incomplete = False
    if isinstance(amounts_t, Fraction):
        excess = amounts_t - Fraction(capacity.limit_t)
    else:
        known = [-capacity.limit_t]
        for amount in amounts_t:
            if amount is None:
                incomplete = True
            else:
                known.append(amount)
        excess = fsum(known)
    if excess > tolerance_t:
        return HaulFinding(code, RuleStatus.FAIL, stage, node_id, arc_id=arc_id, residual_t=float(excess))
    if incomplete:
        return HaulFinding(f"{code}_usage_unknown", RuleStatus.UNVERIFIED, stage, node_id, arc_id=arc_id)
    return None


def _node_access(
    key: _StageNode, operations: dict[_StageNode, NodeOperation], *, event: RevisionRef | None = None
) -> HaulFinding | None:
    stage, node = key
    op = operations.get(key)
    if op is None or op.access is RuleStatus.UNVERIFIED:
        return HaulFinding("node_access_unknown", RuleStatus.UNVERIFIED, stage, node, event)
    if op.access is RuleStatus.FAIL:
        return HaulFinding("node_closed", RuleStatus.FAIL, stage, node, event)
    return None


def _leg(
    flow: MaterialFlow,
    arcs: dict[_StageArc, HaulArc],
    arc_loads: defaultdict[_StageArc, list[float]],
    route_nodes: defaultdict[_StageNode, list[float]],
) -> tuple[HaulLegAudit, list[HaulFinding]]:
    stage, event = flow.stage, flow.event
    findings: list[HaulFinding] = []
    distances: list[float] = []
    current: str | None = flow.origin
    basis: str | None = None
    missing = flow.path is None
    if flow.path is None:
        findings.append(HaulFinding("route_unknown", RuleStatus.UNVERIFIED, stage, event=event))
    else:
        for arc_id in flow.path:
            arc = arcs.get((stage, arc_id))
            if arc is None:
                findings.append(HaulFinding("arc_unknown", RuleStatus.UNVERIFIED, stage, event=event, arc_id=arc_id))
                current = None
                missing = True
                continue
            if current is not None and arc.origin != current:
                findings.append(HaulFinding("route_disconnected", RuleStatus.FAIL, stage, event=event, arc_id=arc_id))
            current = arc.destination
            arc_loads[stage, arc_id].append(flow.dry_mass_t)
            if arc.access is RuleStatus.FAIL:
                findings.append(HaulFinding("arc_closed", RuleStatus.FAIL, stage, event=event, arc_id=arc_id))
            if arc.access is RuleStatus.UNVERIFIED:
                findings.append(
                    HaulFinding("arc_access_unknown", RuleStatus.UNVERIFIED, stage, event=event, arc_id=arc_id)
                )
            if arc.length_m is None or arc.route is None:
                findings.append(
                    HaulFinding("distance_unverified", RuleStatus.UNVERIFIED, stage, event=event, arc_id=arc_id)
                )
                missing = True
            else:
                distances.append(arc.length_m)
            if basis is not None and arc.path_basis != basis:
                findings.append(
                    HaulFinding("mixed_path_basis", RuleStatus.UNVERIFIED, stage, event=event, arc_id=arc_id)
                )
                missing = True
            basis = arc.path_basis
            if arc.destination != flow.destination:
                route_nodes[stage, arc.destination].append(flow.dry_mass_t)
        if (stage, flow.path[-1]) in arcs and current != flow.destination:
            findings.append(HaulFinding("wrong_destination", RuleStatus.FAIL, stage, event=event))
    status = _status(findings)
    disconnected = any(finding.code in ("route_disconnected", "wrong_destination") for finding in findings)
    distance = None if missing or disconnected else fsum(distances)
    dry_t_km = None
    if distance is not None:
        km = _conversion(distance / 1000, distance, "route kilometres")
        dry_t_km = _conversion(flow.dry_mass_t * km, km, "dry tonne-kilometres")
    return HaulLegAudit(flow, distance, dry_t_km, status), findings


def _validate_accounts(accounts: dict[_AccountKey, MaterialAccount], nodes: dict[str, HaulNode]) -> None:
    for account in accounts.values():
        node = nodes.get(account.node_id)
        if node is None:
            raise ValueError("Material account references an absent node")
        if node.kind is not NodeKind.STOCKPILE and (account.opening_t != 0 or account.closing_t != 0):
            raise ValueError("Inventory can only be recorded at stockpiles")
        if node.kind not in (NodeKind.EXCAVATION, NodeKind.BORROW) and account.production_t != 0:
            raise ValueError("Production requires an excavation or borrow node")
        if node.kind not in (NodeKind.FILL, NodeKind.DISPOSAL) and account.consumption_t != 0:
            raise ValueError("Consumption requires a fill or disposal node")


def _balance(
    account: MaterialAccount,
    changes: list[float],
    tolerance: float,
    findings: list[HaulFinding],
) -> MaterialBalance:
    def finding(code: str, status: RuleStatus, residual: float | None = None) -> HaulFinding:
        return HaulFinding(
            code,
            status,
            account.stage,
            account.node_id,
            material=account.material,
            state=account.state,
            residual_t=residual,
        )

    opening, production, consumption, closing = (
        account.opening_t,
        account.production_t,
        account.consumption_t,
        account.closing_t,
    )
    if account.evidence is None:
        findings.append(finding("account_evidence_missing", RuleStatus.UNVERIFIED))
    if opening is None or production is None or consumption is None:
        findings.append(finding("balance_unknown", RuleStatus.UNVERIFIED))
        return MaterialBalance(account, None, None)
    implied = fsum((opening, production, -consumption, *changes))
    if closing is None:
        findings.append(finding("balance_unknown", RuleStatus.UNVERIFIED))
        return MaterialBalance(account, implied, None)
    residual = fsum((opening, production, -consumption, -closing, *changes))
    if abs(residual) > tolerance:
        findings.append(finding("dry_mass_imbalance", RuleStatus.FAIL, residual))
    return MaterialBalance(account, implied, residual)


def _inventory(
    plan: HaulPlan,
    nodes: dict[str, HaulNode],
    accounts: dict[_AccountKey, MaterialAccount],
    stock_events: dict[RevisionRef, dict[RevisionRef, dict[_AccountKey, list[float]]]],
    operations: dict[_StageNode, NodeOperation],
    tolerance: float,
    findings: list[HaulFinding],
) -> tuple[StockpileAudit, ...]:
    groups: defaultdict[_StageNode, list[MaterialAccount]] = defaultdict(list)
    stages = {stage.revision: stage for stage in plan.stages}
    indices = {stage.revision: index for index, stage in enumerate(plan.stages)}
    for account in accounts.values():
        if nodes[account.node_id].kind is not NodeKind.STOCKPILE:
            continue
        stage, node, material, state = _account_key(account)
        groups[stage, node].append(account)
        index = indices[stage]
        if index > 0:
            previous = accounts.get((plan.stages[index - 1].revision, node, material, state))
            if previous is None or previous.closing_t is None or account.opening_t is None:
                findings.append(
                    HaulFinding("carryover_unknown", RuleStatus.UNVERIFIED, stage, node, material=material, state=state)
                )
            elif abs(residual := account.opening_t - previous.closing_t) > tolerance:
                findings.append(
                    HaulFinding(
                        "carryover_imbalance",
                        RuleStatus.FAIL,
                        stage,
                        node,
                        material=material,
                        state=state,
                        residual_t=residual,
                    )
                )
        if index + 1 < len(stages) and (account.closing_t is None or account.closing_t > tolerance):
            following = plan.stages[index + 1].revision
            if (following, node, material, state) not in accounts:
                findings.append(
                    HaulFinding(
                        "carryover_unknown", RuleStatus.UNVERIFIED, following, node, material=material, state=state
                    )
                )

    ordered: defaultdict[_StageNode, list[dict[_AccountKey, list[float]]]] = defaultdict(list)
    unresolved: set[_StageNode] = set()
    for stage, events in stock_events.items():
        spec = stages[stage]
        for event in spec.inventory_order or ():
            # Multiple states can change atomically at a single node and event.
            by_node: defaultdict[str, dict[_AccountKey, list[float]]] = defaultdict(dict)
            for key, delta in events.get(event, {}).items():
                by_node[key[1]][key] = delta
            for node, changes in by_node.items():
                ordered[stage, node].append(changes)
        omitted = set(events).difference(spec.inventory_order or ())
        if spec.order_evidence is None:
            omitted.update(events)
        for event, changes in events.items():
            if event in omitted:
                unresolved.update((key[0], key[1]) for key in changes)

    results: list[StockpileAudit] = []
    for (stage, node), group in groups.items():
        key = stage, node
        opening, opening_complete = _stock_mass(account.opening_t for account in group)
        closing, closing_complete = _stock_mass(account.closing_t for account in group)
        minimum, peak, known_peak = _inventory_extrema(key, group, ordered[key], key in unresolved, tolerance, findings)
        maximum = max(opening, closing, known_peak)
        op = operations.get(key)
        capacity = op.capacity if op is not None else None
        if op is not None and capacity is not None and capacity.limit_t is not None and peak is None:
            findings.append(HaulFinding("inventory_capacity_unverified", RuleStatus.UNVERIFIED, stage, node))
        if finding := _capacity(capacity, maximum, tolerance, code="stockpile_capacity", stage=stage, node_id=node):
            findings.append(finding)
        results.append(
            StockpileAudit(
                stage,
                node,
                float(opening) if opening_complete else None,
                float(closing) if closing_complete else None,
                float(minimum) if minimum is not None else None,
                float(peak) if peak is not None else None,
            )
        )
    return tuple(results)


def _stock_mass(values: Iterable[float | None]) -> tuple[Fraction, bool]:
    total = Fraction(0)
    complete = True
    for value in values:
        if value is None:
            complete = False
        else:
            total += Fraction(value)
    return total, complete


def _inventory_extrema(
    key: _StageNode,
    accounts: list[MaterialAccount],
    events: list[dict[_AccountKey, list[float]]],
    unresolved: bool,
    tolerance: float,
    findings: list[HaulFinding],
) -> tuple[Fraction | None, Fraction | None, Fraction]:
    stage, node = key
    if unresolved:
        # Ordering also matters to availability within each material/state.
        findings.append(HaulFinding("inventory_order_unknown", RuleStatus.UNVERIFIED, stage, node))
        return None, None, Fraction(0)
    masses = {
        _account_key(account): Fraction(account.opening_t) for account in accounts if account.opening_t is not None
    }
    complete = len(masses) == len(accounts)
    total = sum(masses.values(), Fraction(0))
    minimum = maximum = total
    for changes in events:
        # Only the known inventory is needed to bound a possible exceedance from below.
        for account_key, quantities in changes.items():
            if account_key not in masses:
                complete = False
                continue
            diff = sum(map(Fraction, quantities), Fraction(0))
            mass = masses[account_key] + diff
            masses[account_key] = mass
            total += diff
            if mass < -tolerance:
                findings.append(
                    HaulFinding(
                        "stockpile_shortage",
                        RuleStatus.FAIL,
                        stage,
                        node,
                        material=account_key[2],
                        state=account_key[3],
                        residual_t=float(-mass),
                    )
                )
        minimum = min(minimum, total)
        maximum = max(maximum, total)
    return (minimum, maximum, maximum) if complete else (None, None, maximum)


def audit_haul_plan(graph: HaulGraphRevision, plan: HaulPlan, *, tolerance_t: float) -> HaulAudit:
    """Audit fixed paths, explicit state transitions, inventory and dry mass.

    Parameters
    ----------
    graph : HaulGraphRevision
        Directed, stage-specific routes, operational permissions and capacity evidence.
    plan : HaulPlan
        Pinned physical accounts, material movements and stockpile chronology.
    tolerance_t : float
        Explicit absolute dry-mass tolerance in tonnes. No default is supplied.

    Returns
    -------
    HaulAudit
        Physical diagnostics, per-leg distances and dry tonne-kilometres.
        A distance can be measured on a closed path. Use the overall outcome
        to assess plan feasibility and retain all concurrent findings.
    """
    tolerance = _nonnegative(tolerance_t, "tolerance_t")
    if graph.revision != plan.graph:
        raise ValueError("Haul plan is pinned to a different graph revision")
    nodes = {node.node_id: node for node in graph.nodes}
    arcs = {(arc.stage, arc.arc_id): arc for arc in graph.arcs}
    operations = {(op.stage, op.node_id): op for op in graph.operations}
    accounts = {_account_key(account): account for account in plan.accounts}
    _validate_accounts(accounts, nodes)
    findings: list[HaulFinding] = []
    if plan.coverage is None or not accounts:
        findings.append(HaulFinding("plan_coverage_unknown", RuleStatus.UNVERIFIED))
    legs: list[HaulLegAudit] = []
    arc_loads: defaultdict[_StageArc, list[float]] = defaultdict(list)
    route_nodes: defaultdict[_StageNode, list[float]] = defaultdict(list)
    stage_usage: defaultdict[_StageNode, list[float | None]] = defaultdict(list)
    changes: defaultdict[_AccountKey, list[float]] = defaultdict(list)
    stock_events: dict[RevisionRef, dict[RevisionRef, dict[_AccountKey, list[float]]]] = {}

    def change(key: _AccountKey, event: RevisionRef, delta: float) -> None:
        changes[key].append(delta)
        if nodes[key[1]].kind is NodeKind.STOCKPILE:
            per_event = stock_events.setdefault(key[0], {}).setdefault(event, {})
            per_event.setdefault(key, []).append(delta)

    for flow in plan.flows:
        if flow.origin not in nodes or flow.destination not in nodes:
            raise ValueError("Haul flow references an absent node")
        leg, leg_findings = _leg(flow, arcs, arc_loads, route_nodes)
        legs.append(leg)
        findings.extend(leg_findings)
        change((flow.stage, flow.origin, flow.material, flow.state), flow.event, -flow.dry_mass_t)
        change((flow.stage, flow.destination, flow.material, flow.state), flow.event, flow.dry_mass_t)
        for node in (flow.origin, flow.destination):
            if nodes[node].kind in (NodeKind.TREATMENT, NodeKind.STOCKPILE, NodeKind.JUNCTION):
                stage_usage[flow.stage, node].append(flow.dry_mass_t if node == flow.destination else 0)
            else:
                # Operation access still applies when a malformed allocation reports zero local quantity.
                stage_usage[flow.stage, node].append(0)
    for item in plan.transformations:
        node = nodes.get(item.node_id)
        if node is None or node.kind is NodeKind.JUNCTION:
            raise ValueError("A transformation requires a physical material node")
        stage, key = item.stage, (item.stage, item.node_id)
        if item.approval is None:
            findings.append(HaulFinding("conversion_unapproved", RuleStatus.UNVERIFIED, *key, item.event))
        source = item.input
        residual = fsum((-source.dry_mass_t, *(output.dry_mass_t for output in item.outputs)))
        if abs(residual) > tolerance:
            findings.append(HaulFinding("processing_imbalance", RuleStatus.FAIL, *key, item.event, residual_t=residual))
        change((*key, source.material, source.state), item.event, -source.dry_mass_t)
        for output in item.outputs:
            change((*key, output.material, output.state), item.event, output.dry_mass_t)
        stage_usage[key].append(0)

    for key in changes:
        if key in accounts:
            continue
        stage, node_id, material, state = key
        findings.append(
            HaulFinding("account_missing", RuleStatus.UNVERIFIED, stage, node_id, material=material, state=state)
        )

    cumulative: defaultdict[str, list[float | None]] = defaultdict(list)
    for account in plan.accounts:
        kind = nodes[account.node_id].kind
        key = account.stage, account.node_id
        if kind in (NodeKind.EXCAVATION, NodeKind.BORROW) and account.production_t != 0:
            stage_usage[key].append(account.production_t)
            if kind is NodeKind.BORROW:
                cumulative[account.node_id].append(account.production_t)
        if kind in (NodeKind.FILL, NodeKind.DISPOSAL) and account.consumption_t != 0:
            stage_usage[key].append(account.consumption_t)
            if kind is NodeKind.DISPOSAL:
                cumulative[account.node_id].append(account.consumption_t)
    for key, loads in route_nodes.items():
        stage_usage[key].extend(loads)
    for key, usage in stage_usage.items():
        stage, node_id = key
        if finding := _node_access(key, operations):
            findings.append(finding)
        if nodes[node_id].kind is NodeKind.STOCKPILE:
            continue
        op = operations.get(key)
        cap = op.capacity if op is not None else None
        if finding := _capacity(cap, usage, tolerance, code="node_capacity", stage=stage, node_id=node_id):
            findings.append(finding)
    capacity_balances: list[CapacityBalance] = []
    for node in graph.nodes:
        if node.kind not in (NodeKind.BORROW, NodeKind.DISPOSAL):
            continue
        amounts = cumulative[node.node_id]
        usage = _optional_sum(amounts)
        cap = node.cumulative_capacity
        remaining = None
        if usage is not None and cap is not None and cap.evidence is not None and cap.limit_t is not None:
            excess = _optional_sum((*amounts, -cap.limit_t))
            remaining = -excess if excess is not None else None
        capacity_balances.append(CapacityBalance(node.node_id, cap, usage, remaining))
        if usage != 0 and (
            finding := _capacity(cap, amounts, tolerance, code="cumulative_capacity", node_id=node.node_id)
        ):
            findings.append(finding)
    for (stage, arc_id), loads in arc_loads.items():
        arc = arcs[stage, arc_id]
        if finding := _capacity(arc.capacity, loads, tolerance, code="arc_capacity", stage=stage, arc_id=arc_id):
            findings.append(finding)
    balances = tuple(
        _balance(account, changes[_account_key(account)], tolerance, findings) for account in plan.accounts
    )
    stockpiles = _inventory(plan, nodes, accounts, stock_events, operations, tolerance, findings)
    return HaulAudit(
        plan.revision,
        graph.revision,
        plan.scenario,
        _status(findings),
        tuple(legs),
        balances,
        stockpiles,
        tuple(capacity_balances),
        tuple(findings),
    )
