"""Allocate independently scoped geological material classes and price audited events."""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from math import fsum

from alignment_checker._validation import finite_number
from alignment_checker.allocation import AllocationStatus, HaulAllocationRates
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geology import GeologicalBalance
from alignment_checker.materials import (
    ConversionRule,
    HaulAudit,
    HaulGraphRevision,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialPortion,
    MaterialRef,
    MaterialState,
    MaterialTransformation,
    NodeKind,
    audit_haul_plan,
    measure_dry_mass,
)
from alignment_checker.pricing import Charge, ChargeKey, FixedPlan, HardCheck, Ledger, MeasureUnit, ValueRange
from alignment_checker.staged_haul import StagedHaulResult, allocate_staged_haul

_BANK = MaterialState.BANK
_LOOSE = MaterialState.LOOSE
_COMPACTED = MaterialState.COMPACTED


@dataclass(frozen=True, slots=True)
class GeologicalHaulClass:
    """Approved terminal and arc inventory for one unchanged material revision.

    Evidence covers the reuse and destination suitability of every grouped
    stratum, including borrowed material. Loading and placement approvals
    authorise the local mass-conserving state changes.
    """

    material: MaterialRef
    arc_ids: tuple[str, ...]
    evidence: RevisionRef
    loading_approval: RevisionRef | None = None
    placement_approval: RevisionRef | None = None
    excavation: str | None = None
    fill: str | None = None
    borrow: str | None = None
    spoil: str | None = None


@dataclass(frozen=True, slots=True)
class _PricingEvidence:
    """Pin the exact physical inputs and plan accepted for pricing."""

    balance: GeologicalBalance
    graph: HaulGraphRevision
    classes: tuple[GeologicalHaulClass, ...]
    conversions: tuple[ConversionRule, ...]
    rates: HaulAllocationRates
    plan: HaulPlan
    tolerance_t: float


@dataclass(frozen=True, slots=True)
class GeologicalHaulResult:
    """Source evidence, solver outcomes and aggregate physical replay."""

    balance: GeologicalBalance
    status: AllocationStatus
    message: str
    classes: tuple[GeologicalHaulClass, ...]
    conversions: tuple[ConversionRule, ...]
    rates: HaulAllocationRates
    allocations: tuple[StagedHaulResult, ...] = ()
    plan: HaulPlan | None = None
    audit: HaulAudit | None = None
    _pricing_evidence: _PricingEvidence | None = field(default=None, repr=False)

    def verify_for_pricing(self) -> tuple[HaulPlan, HaulAudit]:
        """Require exact pricing inputs and independently replay physical evidence."""
        plan, audit = self.plan, self.audit
        if (
            self.status is not AllocationStatus.AUDITED
            or plan is None
            or audit is None
            or audit.status is not RuleStatus.PASS
        ):
            raise ValueError("Pricing requires an audited geological haul plan")
        evidence = self._pricing_evidence
        if (
            evidence is None
            or (audit.plan, audit.graph, audit.scenario) != (plan.revision, plan.graph, plan.scenario)
            or (self.balance, self.classes, self.conversions, self.rates, plan)
            != (evidence.balance, evidence.classes, evidence.conversions, evidence.rates, evidence.plan)
        ):
            raise ValueError("Pricing requires the exact audited geological inputs and haul plan")
        if audit != audit_haul_plan(evidence.graph, plan, tolerance_t=evidence.tolerance_t):
            raise ValueError("Pricing requires audit evidence matching the physical replay")
        return plan, audit


def _validate_volumes(balance: GeologicalBalance) -> None:
    removals = balance.removals
    if (
        any(r.base not in balance.bases or not 0 <= r.additional_m3 <= r.bank_m3 or r.bank_m3 <= 0 for r in removals)
        or len({r.base for r in removals}) != len(removals)
        or sum(r.additional_m3 for r in removals) != balance.replacement_m3
        or sum(r.bank_m3 for r in removals) != balance.gross.cut_m3 + balance.replacement_m3
    ):
        raise ValueError("Geological removals do not reconcile with gross cut and replacement")
    fill = tuple(v for v in (balance.gross.fill_m3, balance.replacement_m3) if v)
    if len(balance.measures) != len(removals) + len(fill):
        raise ValueError("Geological material measures do not cover all nonzero volumes")
    expected = (
        *((r.material, _BANK, float(r.bank_m3)) for r in removals),
        *((None, _COMPACTED, float(v)) for v in fill),
    )
    for measure, (material, state, volume) in zip(balance.measures, expected, strict=True):
        if (
            (material is not None and material != measure.material)
            or state is not measure.state
            or measure.evidence != balance.approval
            or volume != measure.volume_m3
            or not 0 < finite_number(volume, "geological volume")
        ):
            raise ValueError("Geological material measure differs from its measured volume or provenance")


def _restore_states(
    plan: HaulPlan, item: GeologicalHaulClass
) -> tuple[list[MaterialAccount], list[MaterialTransformation]]:
    accounts: list[MaterialAccount] = []
    changes: list[MaterialTransformation] = []
    for account in plan.accounts:
        node = account.node_id
        if account.production_t and node in (item.excavation, item.borrow):
            source, target, mass, approval = _BANK, _LOOSE, account.production_t, item.loading_approval
            accounts.append(replace(account, state=_BANK))
            accounts.append(replace(account, production_t=0))
        elif account.consumption_t and node == item.fill:
            source, target, mass, approval = _LOOSE, _COMPACTED, account.consumption_t, item.placement_approval
            accounts.append(replace(account, state=_COMPACTED))
            accounts.append(replace(account, consumption_t=0))
        else:
            accounts.append(account)
            continue
        event = replace(plan.revision, entity_id=f"{plan.revision.entity_id}/state/{len(changes) + 1}")
        changes.append(
            MaterialTransformation(
                account.stage,
                event,
                node,
                MaterialPortion(item.material, source, mass),
                (MaterialPortion(item.material, target, mass),),
                approval,
            )
        )
    return accounts, changes


def allocate_geological_haul(
    balance: GeologicalBalance,
    graph: HaulGraphRevision,
    rates: HaulAllocationRates,
    classes: tuple[GeologicalHaulClass, ...],
    conversions: tuple[ConversionRule, ...],
    *,
    plan_revision: RevisionRef,
    scenario: RevisionRef,
    coverage: RevisionRef,
    tolerance_t: float,
    tolerance_cost: float,
) -> GeologicalHaulResult:
    """Allocate classified bank cut and compacted fill over independent networks.

    Parameters
    ----------
    balance, graph, rates
        Geological quantities, directed graph in the same spatial frame, and
        explicit variable path costs per dry tonne-kilometre for one stage.
    classes, conversions
        One approved partition for each participating material and approved
        dry densities in tonnes per cubic metre for each measured state.
    plan_revision, scenario, coverage
        New assessed plan identity, scenario and approved scope evidence.
    tolerance_t, tolerance_cost
        Absolute dry-tonne physical and unrounded currency replay tolerances.

    Returns
    -------
    GeologicalHaulResult
        Per-class solver evidence and independently audited physical accounts.
    """
    if balance.frame != graph.spatial_context or graph.revision != rates.graph:
        raise ValueError("Geology, graph and rates must share their pinned frame and graph")
    scope = (balance.approval, balance.frame, balance.ground, balance.design, *balance.bases)
    if any(ref.project_id != graph.revision.project_id for ref in (*scope, plan_revision, scenario, coverage)):
        raise ValueError("Geology and haul scope must belong to one project")
    if any(finite_number(value, "audit tolerance") < 0 for value in (tolerance_t, tolerance_cost)):
        raise ValueError("Expected nonnegative audit tolerances")
    _validate_volumes(balance)
    outcome = GeologicalHaulResult(balance, AllocationStatus.MISSING_EVIDENCE, "", classes, conversions, rates)
    density = {(rule.material, rule.state): rule for rule in conversions}
    partition = {item.material: item for item in classes}
    if len(density) != len(conversions) or len(partition) != len(classes):
        raise ValueError("Duplicate density or geological haul material")
    if not balance.measures or any(measure.material not in partition for measure in balance.measures):
        return replace(outcome, message="Missing quantities or haul partition")
    mass_parts: dict[tuple[MaterialRef, MaterialState], list[float]] = defaultdict(list)
    for measure in balance.measures:
        key = measure.material, measure.state
        mass = measure_dry_mass(measure, density.get(key))
        if mass is None:
            return replace(
                outcome,
                message=f"Missing approved {measure.state.value} dry density for {measure.material.revision.entity_id}",
            )
        mass_parts[key].append(mass)
    masses = {key: fsum(values) for key, values in mass_parts.items()}

    nodes = {node.node_id: node for node in graph.nodes}
    arcs = {arc.arc_id: arc for arc in graph.arcs if arc.stage == rates.stage}
    operations = {op.node_id: op for op in graph.operations if op.stage == rates.stage}
    arc_rates = {rate.arc_id: rate for rate in rates.arcs}
    if arc_rates.keys() - arcs.keys():
        raise ValueError("A rate refers to an absent arc in the selected stage")
    candidates: list[StagedHaulResult] = []
    all_accounts: list[MaterialAccount] = []
    all_changes: list[MaterialTransformation] = []
    seen_nodes: set[str] = set()
    stage = HaulStage(rates.stage)
    for index, item in enumerate(classes, 1):
        refs = (item.material.revision, item.evidence, item.loading_approval, item.placement_approval)
        if any(ref is not None and ref.project_id != graph.revision.project_id for ref in refs):
            raise ValueError("Haul class evidence belongs to a different project")
        bank = masses.get((item.material, _BANK), 0.0)
        fill = masses.get((item.material, _COMPACTED), 0.0)
        if not bank and not fill:
            raise ValueError("Haul partition has no matching geological quantities")
        if (bank and item.excavation is None) or (fill and item.fill is None):
            return replace(outcome, message="Missing excavation or fill terminal")
        if ((bank or (fill > bank and item.borrow is not None)) and item.loading_approval is None) or (
            fill and item.placement_approval is None
        ):
            return replace(outcome, message="Missing state transition approval")
        terminal_specs = (
            (item.excavation, NodeKind.EXCAVATION, bank, 0.0),
            (item.fill, NodeKind.FILL, 0.0, fill),
            (item.borrow, NodeKind.BORROW, 0.0, 0.0),
            (item.spoil, NodeKind.DISPOSAL, 0.0, max(0.0, bank - fill)),
        )
        accounts: list[MaterialAccount] = []
        for node, kind, production, consumption in terminal_specs:
            if node is None:
                continue
            if node not in nodes or nodes[node].kind is not kind:
                raise ValueError(f"Expected a {kind.value} terminal at {node}")
            accounts.append(
                MaterialAccount(stage.revision, node, item.material, _LOOSE, item.evidence, production, consumption)
            )
        if len(set(item.arc_ids)) != len(item.arc_ids) or set(item.arc_ids) - arcs.keys():
            raise ValueError("Haul partition has duplicate or absent stage arcs")
        links = tuple(arcs[arc_id] for arc_id in item.arc_ids)
        included = {account.node_id for account in accounts} | {
            end for arc in links for end in (arc.origin, arc.destination)
        }
        if seen_nodes & included:
            raise ValueError("Geological haul partitions must use disjoint nodes and capacity rights")
        seen_nodes.update(included)
        revision = replace(plan_revision, entity_id=f"{plan_revision.entity_id}/class/{index}")
        subgraph = replace(
            graph,
            revision=replace(revision, entity_id=f"{revision.entity_id}/graph"),
            nodes=tuple(nodes[node] for node in sorted(included)),
            arcs=links,
            operations=tuple(operations[node] for node in sorted(included & operations.keys())),
        )
        subrates = replace(
            rates,
            revision=replace(revision, entity_id=f"{revision.entity_id}/rates"),
            graph=subgraph.revision,
            arcs=tuple(arc_rates[arc_id] for arc_id in item.arc_ids if arc_id in arc_rates),
        )
        template = HaulPlan(revision, scenario, subgraph.revision, item.evidence, (stage,), tuple(accounts))
        solved = allocate_staged_haul(
            subgraph, template, (subrates,), tolerance_t=tolerance_t, tolerance_cost=tolerance_cost
        )
        candidates.append(solved)
        if solved.status is not AllocationStatus.AUDITED or solved.plan is None:
            return replace(outcome, status=solved.status, message=solved.message, allocations=tuple(candidates))
        restored, changes = _restore_states(solved.plan, item)
        all_accounts.extend(restored)
        all_changes.extend(changes)

    plan = HaulPlan(
        plan_revision,
        scenario,
        graph.revision,
        coverage,
        (stage,),
        tuple(all_accounts),
        tuple(flow for candidate in candidates if candidate.plan for flow in candidate.plan.flows),
        tuple(all_changes),
    )
    audit = audit_haul_plan(graph, plan, tolerance_t=tolerance_t)
    status = AllocationStatus.AUDITED if audit.status is RuleStatus.PASS else AllocationStatus.AUDIT_REJECTED
    pricing_evidence = (
        _PricingEvidence(balance, graph, classes, conversions, rates, plan, tolerance_t)
        if status is AllocationStatus.AUDITED
        else None
    )
    return replace(
        outcome,
        status=status,
        message="Aggregate geological haul audit",
        allocations=tuple(candidates),
        plan=plan,
        audit=audit,
        _pricing_evidence=pricing_evidence,
    )


class GeologicalChargeKind(StrEnum):
    """Explicit physical basis for each supported pricing scope."""

    EXCAVATION = "excavation"
    PLACEMENT = "placement"
    BORROW = "borrow"
    SPOIL = "spoil"
    HAUL = "haul"


@dataclass(frozen=True, slots=True)
class GeologicalChargeScope:
    """One declared quantity kind, rate scope and pricing ledger."""

    kind: GeologicalChargeKind
    scope: str
    ledger: Ledger


def geological_haul_price_plan(
    result: GeologicalHaulResult,
    *,
    owner: RevisionRef,
    scope_evidence: RevisionRef,
    haul_rule: RevisionRef,
    charges: tuple[GeologicalChargeScope, ...],
) -> FixedPlan:
    """Build required charges from accepted physical events for fixed-plan repricing.

    The caller selects applicable cost scopes and supplies the rate book to
    pricing.price_plan. The arc rates used in allocation remain separate.
    """
    plan, audit = result.verify_for_pricing()
    if not charges or len({(charge.kind, charge.ledger) for charge in charges}) != len(charges):
        raise ValueError("Declare distinct applicable quantity kinds per ledger")
    stage = plan.stages[0].revision
    lines: list[Charge] = []

    def add(
        scope: GeologicalChargeScope,
        event: RevisionRef,
        material: MaterialRef,
        state: MaterialState,
        unit: MeasureUnit,
        amount: float,
        evidence: RevisionRef,
    ) -> None:
        value = Decimal(str(amount))
        key = ChargeKey(owner, stage, event, scope.scope, scope.ledger, unit, material.revision, state.value)
        lines.append(Charge(key, ValueRange(value, value, value), evidence, RuleStatus.PASS))

    for scope in charges:
        if scope.kind in (GeologicalChargeKind.EXCAVATION, GeologicalChargeKind.PLACEMENT):
            expected_state = _BANK if scope.kind is GeologicalChargeKind.EXCAVATION else _COMPACTED
            for index, measure in enumerate(result.balance.measures, 1):
                if measure.state is expected_state and measure.volume_m3 is not None:
                    event = replace(plan.revision, entity_id=f"{plan.revision.entity_id}/volume/{index}")
                    add(
                        scope,
                        event,
                        measure.material,
                        measure.state,
                        MeasureUnit.M3,
                        measure.volume_m3,
                        result.balance.approval,
                    )
        elif scope.kind is GeologicalChargeKind.HAUL:
            for leg in audit.legs:
                if leg.dry_t_km is None:
                    raise ValueError("Audited haul leg lacks a dry tonne-kilometre value")
                flow = leg.flow
                add(scope, flow.event, flow.material, flow.state, MeasureUnit.DRY_T_KM, leg.dry_t_km, plan.revision)
        else:
            rights = {right.node_id for right in audit.capacity_balances}
            for index, account in enumerate(plan.accounts, 1):
                if account.node_id not in rights:
                    continue
                amount = account.production_t if scope.kind is GeologicalChargeKind.BORROW else account.consumption_t
                if amount:
                    event = replace(plan.revision, entity_id=f"{plan.revision.entity_id}/rights/{index}")
                    add(scope, event, account.material, account.state, MeasureUnit.DRY_T, amount, plan.revision)
    ledgers = tuple(dict.fromkeys(charge.ledger for charge in charges))
    return FixedPlan(
        plan.revision,
        plan.scenario,
        scope_evidence,
        ledgers,
        tuple(lines),
        (haul_rule,),
        (HardCheck(plan.revision, haul_rule, audit.status, plan.revision),),
    )
