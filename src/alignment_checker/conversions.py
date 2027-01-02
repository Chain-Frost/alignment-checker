"""Evidence-bound conversion and ordered construction checks for fixed haul plans."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.materials import (
    Capacity,
    HaulAudit,
    HaulFinding,
    HaulGraphRevision,
    HaulPlan,
    MaterialFlow,
    MaterialPortion,
    MaterialRef,
    MaterialState,
    MaterialTransformation,
    NodeKind,
    audit_haul_plan,
)

type _Commodity = tuple[MaterialRef, MaterialState]
type _NodeCommodity = tuple[str, MaterialRef, MaterialState]
type _StageNode = tuple[RevisionRef, str]
type _Movement = MaterialFlow | MaterialTransformation


@dataclass(frozen=True, slots=True)
class ConversionYield:
    """One explicit product or residual and its exact fraction of input dry solids."""

    material: MaterialRef
    state: MaterialState
    share: Fraction

    def __post_init__(self) -> None:
        """Validate the output commodity and its strictly positive share."""
        if type(self.material) is not MaterialRef or type(self.state) is not MaterialState:
            raise TypeError("Expected a material reference and state")
        if type(self.share) is not Fraction:
            raise TypeError("Expected an exact fractional dry-mass share")
        if not 0 < self.share <= 1:
            raise ValueError("An output share must be in (0, 1]")


@dataclass(frozen=True, slots=True)
class ConversionRecipe:
    """Approved transition from one commodity into distinct products and residuals."""

    approval: RevisionRef
    input_material: MaterialRef
    input_state: MaterialState
    outputs: tuple[ConversionYield, ...]

    def __post_init__(self) -> None:
        """Reject mixed projects, duplicate or unchanged commodities and incomplete yields."""
        if type(self.approval) is not RevisionRef or type(self.input_material) is not MaterialRef:
            raise TypeError("Expected a recipe approval and input material reference")
        if type(self.input_state) is not MaterialState:
            raise TypeError("Expected an input material state")
        if type(self.outputs) is not tuple or any(type(output) is not ConversionYield for output in self.outputs):
            raise TypeError("Expected a tuple of conversion yields")
        commodities = {(output.material, output.state) for output in self.outputs}
        if len(commodities) != len(self.outputs) or (self.input_material, self.input_state) in commodities:
            raise ValueError("Recipe outputs must change commodity and be distinct")
        if any(
            material.revision.project_id != self.approval.project_id
            for material in (self.input_material, *(output.material for output in self.outputs))
        ):
            raise ValueError("Recipe references must belong to the same project")
        if sum(output.share for output in self.outputs) != 1:
            raise ValueError("Recipe yields must account for all input dry mass")

    def author_event(
        self, stage: RevisionRef, event: RevisionRef, node_id: str, input_t: float
    ) -> MaterialTransformation:
        """Create a local event with a declared input amount in dry tonnes.

        Output dry tonnes are rounded to binary64. Audit the event against the
        independently supplied facility, approval, material accounts and schedule.
        """
        mass = finite_number(input_t, "input_t")
        if mass <= 0:
            raise ValueError("A conversion event requires positive input dry mass")
        outputs = tuple(
            MaterialPortion(output.material, output.state, float(Fraction(mass) * output.share))
            for output in self.outputs
        )
        if any(output.dry_mass_t == 0 for output in outputs):
            raise ValueError("A nonzero conversion output rounds to zero dry tonnes")
        return MaterialTransformation(
            stage,
            event,
            node_id,
            MaterialPortion(self.input_material, self.input_state, mass),
            outputs,
            self.approval,
        )


@dataclass(frozen=True, slots=True)
class ConversionFacility:
    """Stage and node scoped recipes with a shared capacity in input dry tonnes."""

    stage: RevisionRef
    node_id: str
    capacity: Capacity
    recipes: tuple[ConversionRecipe, ...]

    def __post_init__(self) -> None:
        """Validate the facility's scope and exact recipe approvals."""
        validate_identifier(self.node_id)
        if type(self.stage) is not RevisionRef or type(self.capacity) is not Capacity:
            raise TypeError("Expected a stage revision and processing capacity")
        if type(self.recipes) is not tuple or any(type(recipe) is not ConversionRecipe for recipe in self.recipes):
            raise TypeError("Expected a tuple of conversion recipes")
        approvals = tuple(recipe.approval for recipe in self.recipes)
        if len({approval.entity_id for approval in approvals}) != len(approvals):
            raise ValueError("Duplicate conversion approval entity at one facility")
        if any(
            ref is not None and ref.project_id != self.stage.project_id for ref in (*approvals, self.capacity.evidence)
        ):
            raise ValueError("Facility references must belong to the same project")


@dataclass(frozen=True, slots=True)
class ConversionLoad:
    """Submitted stage processing load and signed remaining authorized input dry tonnes.

    Quantities outside the finite binary64 range are reported as None.
    """

    stage: RevisionRef
    node_id: str
    capacity: Capacity | None
    used_t: float | None
    remaining_t: float | None


@dataclass(frozen=True, slots=True)
class ConversionSequenceAudit:
    """Independent material audit with supplemental process and chronology findings."""

    haul: HaulAudit
    loads: tuple[ConversionLoad, ...]
    findings: tuple[HaulFinding, ...]

    @property
    def status(self) -> RuleStatus:
        """Give established failures precedence over unresolved evidence."""
        statuses = {self.haul.status, *(finding.status for finding in self.findings)}
        if RuleStatus.FAIL in statuses:
            return RuleStatus.FAIL
        if RuleStatus.UNVERIFIED in statuses:
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS


def _check_recipe(
    item: MaterialTransformation, recipe: ConversionRecipe | None, tolerance: Fraction, findings: list[HaulFinding]
) -> None:
    stage, node, event = item.stage, item.node_id, item.event
    if item.input.dry_mass_t == 0:
        findings.append(HaulFinding("conversion_input_zero", RuleStatus.FAIL, stage, node, event))
    if recipe is None:
        findings.append(HaulFinding("conversion_recipe_unverified", RuleStatus.UNVERIFIED, stage, node, event))
        return
    if (item.input.material, item.input.state) != (recipe.input_material, recipe.input_state):
        findings.append(HaulFinding("conversion_input_mismatch", RuleStatus.FAIL, stage, node, event))
    actual: dict[_Commodity, float] = {(output.material, output.state): output.dry_mass_t for output in item.outputs}
    if actual.keys() != {(output.material, output.state) for output in recipe.outputs}:
        findings.append(HaulFinding("conversion_outputs_mismatch", RuleStatus.FAIL, stage, node, event))
    for output in recipe.outputs:
        observed = actual.get((output.material, output.state))
        if observed is None:
            continue
        residual = Fraction(observed) - Fraction(item.input.dry_mass_t) * output.share
        if abs(residual) > tolerance:
            findings.append(
                HaulFinding(
                    "conversion_yield_mismatch",
                    RuleStatus.FAIL,
                    stage,
                    node,
                    event,
                    material=output.material,
                    state=output.state,
                    residual_t=float(residual),
                )
            )


def _report_mass(value: Fraction) -> float | None:
    try:
        return float(value)
    except OverflowError:
        return None


def _check_processes(
    plan: HaulPlan,
    facilities: dict[_StageNode, ConversionFacility],
    tolerance: Fraction,
    findings: list[HaulFinding],
) -> tuple[ConversionLoad, ...]:
    approvals = {
        (facility.stage, facility.node_id, recipe.approval): recipe
        for facility in facilities.values()
        for recipe in facility.recipes
    }
    loads: dict[_StageNode, Fraction] = dict.fromkeys(facilities, Fraction())
    for item in plan.transformations:
        key = item.stage, item.node_id
        loads[key] = loads.get(key, Fraction()) + Fraction(item.input.dry_mass_t)
        recipe = approvals.get((*key, item.approval)) if item.approval is not None else None
        _check_recipe(item, recipe, tolerance, findings)

    results: list[ConversionLoad] = []
    for (stage, node), amount in loads.items():
        facility = facilities.get((stage, node))
        capacity = facility.capacity if facility is not None else None
        remaining = None
        if capacity is None or capacity.evidence is None:
            if amount > 0:
                findings.append(HaulFinding("conversion_capacity_unverified", RuleStatus.UNVERIFIED, stage, node))
        elif capacity.limit_t is not None:
            remaining = Fraction(capacity.limit_t) - amount
            if remaining < -tolerance:
                findings.append(
                    HaulFinding(
                        "conversion_capacity", RuleStatus.FAIL, stage, node, residual_t=_report_mass(-remaining)
                    )
                )
        used_t = _report_mass(amount)
        remaining_t = _report_mass(remaining) if remaining is not None else None
        if used_t is None or (remaining is not None and remaining_t is None):
            findings.append(HaulFinding("conversion_load_unrepresentable", RuleStatus.UNVERIFIED, stage, node))
        results.append(ConversionLoad(stage, node, capacity, used_t, remaining_t))
    return tuple(results)


def _check_order(plan: HaulPlan, stockpiles: set[str], tolerance: Fraction, findings: list[HaulFinding]) -> None:
    movements: defaultdict[RevisionRef, dict[RevisionRef, _Movement]] = defaultdict(dict)
    for movement in (*plan.flows, *plan.transformations):
        movements[movement.stage][movement.event] = movement
    available: defaultdict[RevisionRef, dict[_NodeCommodity, Fraction]] = defaultdict(dict)
    for account in plan.accounts:
        if account.node_id not in stockpiles and account.production_t is not None:
            available[account.stage][account.node_id, account.material, account.state] = Fraction(account.production_t)

    def withdraw(movement: _Movement, key: _NodeCommodity, mass: float) -> None:
        inventory = available[movement.stage]
        if key not in inventory:
            return
        inventory[key] -= Fraction(mass)
        if inventory[key] < -tolerance:
            node, material, state = key
            findings.append(
                HaulFinding(
                    "sequenced_material_shortage",
                    RuleStatus.FAIL,
                    movement.stage,
                    node,
                    movement.event,
                    material=material,
                    state=state,
                    residual_t=_report_mass(-inventory[key]),
                )
            )

    for stage in plan.stages:
        events = movements[stage.revision]
        if not events:
            continue
        order = stage.inventory_order
        if order is None or stage.order_evidence is None or set(order) != events.keys():
            findings.append(HaulFinding("construction_order_unverified", RuleStatus.UNVERIFIED, stage.revision))
            continue
        inventory = available[stage.revision]
        for event in order:
            item = events[event]
            if isinstance(item, MaterialFlow):
                withdraw(item, (item.origin, item.material, item.state), item.dry_mass_t)
                target = item.destination, item.material, item.state
                if target in inventory:
                    inventory[target] += Fraction(item.dry_mass_t)
            else:
                withdraw(item, (item.node_id, item.input.material, item.input.state), item.input.dry_mass_t)
                for output in item.outputs:
                    target = item.node_id, output.material, output.state
                    if target in inventory:
                        inventory[target] += Fraction(output.dry_mass_t)


def audit_conversion_sequence(
    graph: HaulGraphRevision,
    plan: HaulPlan,
    facilities: tuple[ConversionFacility, ...],
    *,
    tolerance_t: float,
) -> ConversionSequenceAudit:
    """Audit a prescribed multi-commodity haul and conversion sequence.

    Parameters
    ----------
    graph : HaulGraphRevision
        Stage-specific routes and operating evidence for the pinned haul graph.
    plan : HaulPlan
        Fixed accounts, explicit movements and evidenced order of all flow and
        transformation events. Each stage credits local production before its
        first event and debits local consumption after its last event.
    facilities : tuple[ConversionFacility, ...]
        Process scope, capacity and explicit recipe approvals per stage and node.
    tolerance_t : float
        Caller-supplied absolute dry-tonne audit tolerance.

    Returns
    -------
    ConversionSequenceAudit
        Base haul audit and supplemental process-load and event-order evidence.
        Findings refer to the submitted schedule and quantities.
    """
    audit = audit_haul_plan(graph, plan, tolerance_t=tolerance_t)
    tolerance = Fraction(tolerance_t)
    if type(facilities) is not tuple or any(type(facility) is not ConversionFacility for facility in facilities):
        raise TypeError("Expected a tuple of conversion facilities")
    nodes = {node.node_id: node.kind for node in graph.nodes}
    stages = {stage.revision for stage in plan.stages}
    by_stage_node: dict[_StageNode, ConversionFacility] = {}
    for facility in facilities:
        key = facility.stage, facility.node_id
        if facility.stage not in stages or nodes.get(facility.node_id) in (None, NodeKind.JUNCTION):
            raise ValueError("Facility requires a physical node and stage in the plan")
        if key in by_stage_node:
            raise ValueError("Duplicate conversion facility at one stage and node")
        by_stage_node[key] = facility

    findings: list[HaulFinding] = []
    loads = _check_processes(plan, by_stage_node, tolerance, findings)
    _check_order(plan, {node for node, kind in nodes.items() if kind is NodeKind.STOCKPILE}, tolerance, findings)
    return ConversionSequenceAudit(audit, loads, tuple(findings))
