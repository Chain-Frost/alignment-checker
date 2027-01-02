"""Bind exclusive placement volumes to independently replayed staged haul charges."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from math import fsum

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.earthworks import QuantityKey, Volume
from alignment_checker.formation import HeightCondition
from alignment_checker.materials import (
    ConversionRule,
    HaulGraphRevision,
    HaulPlan,
    MaterialMeasure,
    MaterialRef,
    MaterialState,
    NodeKind,
    audit_haul_plan,
    measure_dry_mass,
)
from alignment_checker.pricing import Charge, ChargeKey, FixedPlan, HardCheck, Ledger, MeasureUnit, ValueRange


@dataclass(frozen=True, slots=True)
class Deposit:
    """Approved mapping from an exclusive volume to one fill account and billing item.

    Density describes the placed state. Haul carries the same dry solids
    in the separately named transport state, without conversion losses.
    """

    quantity: QuantityKey
    density: ConversionRule
    destination: str
    transported: MaterialState
    charge: ChargeKey


@dataclass(frozen=True, slots=True)
class ConstructionBasis:
    """Approved takeoff, allocation and billing scope for one placement package."""

    revision: RevisionRef
    scenario: RevisionRef
    takeoff: RevisionRef
    exclusive: tuple[Volume, ...]
    allocation: HaulPlan
    graph: HaulGraphRevision
    approval: RevisionRef
    mass_rule: RevisionRef
    deposits: tuple[Deposit, ...]
    transport: tuple[ChargeKey, ...]


def _charge(key: ChargeKey, amount: float, evidence: RevisionRef) -> Charge:
    if key.ledger is not Ledger.CAPEX or key.support is not None:
        raise ValueError("Expected a whole-event capital charge")
    return Charge(key, ValueRange.exact(Decimal(str(amount))), evidence, RuleStatus.PASS)


def construction_plan(
    basis: ConstructionBasis,
    takeoff: RevisionRef,
    volumes: tuple[Volume, ...],
    graph: HaulGraphRevision,
    plan: HaulPlan,
    *,
    tolerance_t: float,
) -> FixedPlan:
    """Rebuild placement and transport charges for common corridor pricing.

    Parameters
    ----------
    basis, takeoff, volumes
        Approved bindings, current exclusive takeoff revision and reconciled
        placed quantities in m³. Each key must appear exactly once.
    graph, plan
        Physical network and current staged movements. Re-audited here.
    tolerance_t
        Project absolute mass discrepancy allowed per account in dry tonnes.

    Returns
    -------
    FixedPlan
        Unpriced CAPEX package for price_corridor. Transport is billed per
        stage, material and state at one blended rate per dry tonne-kilometre.

    Raises
    ------
    ValueError
        If scope, physical evidence, dry mass or billing coverage is inconsistent.
    """
    tolerance = finite_number(tolerance_t, "tolerance_t")
    if (
        tolerance < 0
        or volumes != basis.exclusive
        or (takeoff, graph, plan, plan.scenario)
        != (
            basis.takeoff,
            basis.graph,
            basis.allocation,
            basis.scenario,
        )
    ):
        raise ValueError("Stale construction basis or invalid tolerance")
    if type(volumes) is not tuple or type(basis.deposits) is not tuple or type(basis.transport) is not tuple:
        raise TypeError("Expected immutable construction inventory")
    data = {v.key: v.volume_m3 for v in volumes}
    if (
        not data
        or len(data) != len(volumes)
        or len(data) != len(basis.deposits)
        or set(data) != {d.quantity for d in basis.deposits}
    ):
        raise ValueError("Incomplete or duplicate placement scope")
    audit = audit_haul_plan(graph, plan, tolerance_t=tolerance)
    if audit.status is not RuleStatus.PASS or plan.transformations:
        raise ValueError("Expected verified haul without transformations")
    fill = {n.node_id for n in graph.nodes if n.kind is NodeKind.FILL}
    demand = {
        (a.stage, a.node_id, a.material, a.state): a.consumption_t
        for a in plan.accounts
        if a.node_id in fill and a.consumption_t != 0
    }
    charges: list[Charge] = []
    for d in basis.deposits:
        q, key, rule = d.quantity, d.charge, d.density
        if (
            q.condition is not HeightCondition.FILL
            or rule.state is not MaterialState.COMPACTED
            or q.state.project_id != basis.scenario.project_id
            or type(d.transported) is not MaterialState
            or key.unit is not MeasureUnit.M3
            or (key.material, key.state) != (q.item, q.state.entity_id)
            or rule.material.revision != q.item
        ):
            raise ValueError("Placement identity, state or units differ")
        if finite_number(data[q], "placement volume") <= 0:
            raise ValueError("Expected positive placement volume")
        measure = MaterialMeasure(rule.material, rule.state, takeoff, volume_m3=data[q])
        mass = measure_dry_mass(measure, rule)
        expected = demand.pop((key.stage, d.destination, rule.material, d.transported), None)
        if mass is None or expected is None or abs(expected - mass) > tolerance:
            raise ValueError("Missing density approval or placement mass mismatch")
        charges.append(_charge(key, data[q], takeoff))
    if demand:
        raise ValueError("Unpriced fill account")
    totals: dict[tuple[RevisionRef, RevisionRef, str], list[float]] = defaultdict(list)
    materials: dict[RevisionRef, MaterialRef] = {}
    for leg in audit.legs:
        flow = leg.flow
        ref = flow.material.revision
        if leg.dry_t_km is None or materials.setdefault(ref, flow.material) != flow.material:
            raise ValueError("Unresolved distance or conflicting material class")
        totals[flow.stage, ref, flow.state.value].append(leg.dry_t_km)
    for key in basis.transport:
        if key.unit is not MeasureUnit.DRY_T_KM or key.material is None or key.state is None:
            raise ValueError("Expected dry tonne-kilometres")
        quantities = totals.pop((key.stage, key.material, key.state), None)
        if not quantities:
            raise ValueError("Unexpected transport charge")
        charges.append(_charge(key, fsum(quantities), plan.revision))
    if totals:
        raise ValueError("Incomplete transport scope")
    check = HardCheck(basis.revision, basis.mass_rule, RuleStatus.PASS, basis.approval)
    return FixedPlan(
        basis.revision, basis.scenario, basis.approval, (Ledger.CAPEX,), tuple(charges), (basis.mass_rule,), (check,)
    )
