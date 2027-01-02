"""Compare finite material, routing and conversion alternatives with audited schedules."""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef
from alignment_checker.conversions import ConversionFacility
from alignment_checker.materials import (
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    MaterialRef,
    MaterialState,
    NodeKind,
)
from alignment_checker.scheduling import ScheduledPlan, SchedulePolicy, ScheduleSearch, optimise_schedule


@dataclass(frozen=True, slots=True)
class JointHaulRates:
    """Versioned common monetary basis and exact nonnegative unit rates.

    The revision identifies the approved sources, price date and cost scope.
    Provide currency units per dry tonne-kilometre for haul and per input,
    produced or consumed dry tonne for processing, borrow or disposal.
    """

    revision: RevisionRef
    currency: str
    path_basis: str
    haul_per_t_km: Fraction
    conversion_per_t: Fraction
    borrow_per_t: Fraction
    disposal_per_t: Fraction

    def __post_init__(self) -> None:
        """Require explicit rates, including zeros, on one currency basis."""
        if type(self.revision) is not RevisionRef:
            raise TypeError("Expected a rate revision")
        validate_identifier(self.currency)
        validate_identifier(self.path_basis)
        if (
            len(self.currency) != 3
            or not self.currency.isascii()
            or not self.currency.isalpha()
            or not self.currency.isupper()
        ):
            raise ValueError("Expected a three-letter uppercase currency code")
        for rate in (self.haul_per_t_km, self.conversion_per_t, self.borrow_per_t, self.disposal_per_t):
            if type(rate) is not Fraction or rate < 0:
                raise ValueError("Expected nonnegative fractional unit rates")


@dataclass(frozen=True, slots=True)
class JointHaulAlternative:
    """One authored plan and timing inputs for its exact event revisions."""

    plan: HaulPlan
    timing: SchedulePolicy

    def __post_init__(self) -> None:
        """Require a typed, revision-bound plan and timing policy."""
        if type(self.plan) is not HaulPlan or type(self.timing) is not SchedulePolicy:
            raise TypeError("Expected a haul plan and schedule policy")


@dataclass(frozen=True, slots=True)
class JointHaulTrial:
    """One catalogue member, schedule search and eligible incumbent cost."""

    alternative: RevisionRef
    schedule: ScheduleSearch
    cost: Fraction | None


@dataclass(frozen=True, slots=True)
class JointHaulSearch:
    """Finite catalogue outcomes and the nondominated assessed incumbents."""

    requirements: RevisionRef
    rates: RevisionRef
    currency: str
    tick_unit: str
    stop: Stop
    prefixes_visited: int
    alternatives_total: int
    trials: tuple[JointHaulTrial, ...]
    frontier: tuple[JointHaulTrial, ...]

    @property
    def frontier_complete(self) -> bool:
        """Whether the frontier is exact for the declared catalogue and order model."""
        return self.stop is Stop.COMPLETE and all(trial.schedule.unverified == 0 for trial in self.trials)

    @property
    def infeasible(self) -> bool:
        """Whether the assessed catalogue has no feasible schedule and no evidence gaps."""
        return self.frontier_complete and not self.frontier


type _AccountKey = tuple[RevisionRef, str, MaterialRef, MaterialState, str]
type _Milestone = tuple[RevisionRef, str, MaterialRef, MaterialState, float, int]


def _fixed_accounts(plan: HaulPlan, nodes: dict[str, HaulNode]) -> dict[_AccountKey, float | None]:
    fixed: dict[_AccountKey, float | None] = {}
    for account in plan.accounts:
        node = nodes.get(account.node_id)
        if node is None:
            raise ValueError("Material account references an absent graph node")
        kind = node.kind
        if kind is not NodeKind.STOCKPILE and (account.opening_t != 0 or account.closing_t != 0):
            raise ValueError("Inventory can only be recorded at stockpiles")
        if kind not in (NodeKind.EXCAVATION, NodeKind.BORROW) and account.production_t != 0:
            raise ValueError("Production requires an excavation or borrow node")
        if kind not in (NodeKind.FILL, NodeKind.DISPOSAL) and account.consumption_t != 0:
            raise ValueError("Consumption requires a fill or disposal node")
        key = account.stage, account.node_id, account.material, account.state
        if kind is not NodeKind.BORROW and account.production_t != 0:
            fixed[(*key, "production")] = account.production_t
        if kind is not NodeKind.DISPOSAL and account.consumption_t != 0:
            fixed[(*key, "consumption")] = account.consumption_t
        if account.stage == plan.stages[0].revision and account.opening_t != 0:
            fixed[(*key, "opening")] = account.opening_t
        if account.stage == plan.stages[-1].revision and account.closing_t != 0:
            fixed[(*key, "closing")] = account.closing_t
    return fixed


def _milestones(alternative: JointHaulAlternative, kinds: dict[str, NodeKind]) -> dict[str, _Milestone]:
    plan, timing = alternative.plan, alternative.timing
    if timing.revision.project_id != plan.revision.project_id:
        raise ValueError("Timing policy must belong to the plan project")
    if {event.event for event in timing.events} != {work.event for work in (*plan.flows, *plan.transformations)}:
        raise ValueError("Timing inputs must cover every exact plan event revision")
    flows = {flow.event: flow for flow in plan.flows}
    result: dict[str, _Milestone] = {}
    for event in timing.events:
        if event.weight == 0:
            continue
        flow = flows.get(event.event)
        if flow is None or kinds.get(flow.destination) is not NodeKind.FILL:
            raise ValueError("Weighted milestones must be deliveries to fill nodes")
        result[event.event.entity_id] = (
            flow.stage,
            flow.destination,
            flow.material,
            flow.state,
            flow.dry_mass_t,
            event.weight,
        )
    if not result:
        raise ValueError("Expected at least one weighted delivery milestone")
    return result


def _cost(best: ScheduledPlan, kinds: dict[str, NodeKind], rates: JointHaulRates) -> Fraction:
    haul = Fraction()
    for leg in best.audit.haul.legs:
        if leg.distance_m is None:
            raise ValueError("Audited haul cost requires a verified distance")
        haul += Fraction(leg.flow.dry_mass_t) * Fraction(leg.distance_m) / 1000
    converted = sum((Fraction(event.input.dry_mass_t) for event in best.plan.transformations), Fraction())
    borrowed = disposed = Fraction()
    for account in best.plan.accounts:
        kind = kinds[account.node_id]
        if kind is NodeKind.BORROW and account.production_t is not None:
            borrowed += Fraction(account.production_t)
        if kind is NodeKind.DISPOSAL and account.consumption_t is not None:
            disposed += Fraction(account.consumption_t)
    return (
        haul * rates.haul_per_t_km
        + converted * rates.conversion_per_t
        + borrowed * rates.borrow_per_t
        + disposed * rates.disposal_per_t
    )


def _frontier(trials: list[JointHaulTrial]) -> tuple[JointHaulTrial, ...]:
    eligible = [
        (trial.cost, trial.schedule.best.weighted_completion_ticks, trial)
        for trial in trials
        if trial.cost is not None and trial.schedule.best is not None
    ]
    eligible.sort(key=lambda entry: entry[:2])
    frontier: list[JointHaulTrial] = []
    last: tuple[Fraction, int] | None = None
    for cost, score, trial in eligible:
        if last is None or score < last[1] or (cost, score) == last:
            frontier.append(trial)
            last = cost, score
    return tuple(frontier)


def optimise_joint_haul(
    graph: HaulGraphRevision,
    requirements: HaulPlan,
    facilities: tuple[ConversionFacility, ...],
    rates: JointHaulRates,
    alternatives: tuple[JointHaulAlternative, ...],
    *,
    tolerance_t: float,
    prefix_budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> JointHaulSearch:
    """Screen cost and weighted delivery time across a finite authored catalogue.

    Parameters
    ----------
    graph : HaulGraphRevision
        Common pinned routes, stages, access and capacity evidence.
    requirements : HaulPlan
        Reference scenario, graph, stage order and fixed accounts. Its event
        lists are unused. Fix all production except borrow, all consumption
        except disposal, and the horizon opening and closing inventories.
    facilities : tuple[ConversionFacility, ...]
        Common process approvals and input dry-tonne capacities.
    rates : JointHaulRates
        Shared haul, conversion, borrow and disposal price basis.
    alternatives : tuple[JointHaulAlternative, ...]
        Explicit selections of material, routes, recipes and quantities.
        Timing policies share the tick unit and weighted delivery milestones.
    tolerance_t : float
        Absolute dry-tonne tolerance for the independent audit. Fixed account
        and milestone inputs must match exactly.
    prefix_budget : int
        Total positive scheduling prefix cap across alternatives.
    cancelled : Callable[[], bool] or None
        Stop request polled by the scheduler between prefixes.

    Returns
    -------
    JointHaulSearch
        Nondominated verified schedules, partial incumbents and search evidence.
        Exactness is limited to the supplied alternatives and serial order model.
    """
    if type(prefix_budget) is not int or prefix_budget <= 0:
        raise ValueError("prefix_budget must be a positive integer")
    tolerance = finite_number(tolerance_t, "tolerance_t")
    if tolerance < 0:
        raise ValueError("tolerance_t must be nonnegative")
    if (
        type(alternatives) is not tuple
        or not alternatives
        or any(type(a) is not JointHaulAlternative for a in alternatives)
    ):
        raise ValueError("Expected a nonempty tuple of haul alternatives")
    if type(rates) is not JointHaulRates:
        raise TypeError("Expected common joint haul rates")
    stages = tuple(stage.revision for stage in requirements.stages)
    if not stages or requirements.graph != graph.revision or rates.revision.project_id != graph.revision.project_id:
        raise ValueError("Requirements and rates must match the graph project and declare at least one stage")
    revisions = {alternative.plan.revision for alternative in alternatives}
    if len(revisions) != len(alternatives):
        raise ValueError("Expected distinct alternative plan revisions")
    if type(facilities) is not tuple or any(type(facility) is not ConversionFacility for facility in facilities):
        raise TypeError("Expected a tuple of conversion facilities")
    if requirements.coverage is None:
        raise ValueError("Reference requirements need a coverage revision")
    nodes = {node.node_id: node for node in graph.nodes}
    kinds = {node_id: node.kind for node_id, node in nodes.items()}
    fixed = _fixed_accounts(requirements, nodes)
    if None in fixed.values():
        raise ValueError("Fixed boundary quantities require known dry mass")
    if not any(key[-1] == "consumption" and kinds[key[1]] is NodeKind.FILL for key in fixed):
        raise ValueError("Requirements must include a positive fill demand")
    if any(account.evidence is None for account in requirements.accounts):
        raise ValueError("Reference accounts require quantity evidence")
    facility_keys = {(facility.stage, facility.node_id) for facility in facilities}
    if len(facility_keys) != len(facilities) or any(
        stage not in stages or kinds.get(node) in (None, NodeKind.JUNCTION) for stage, node in facility_keys
    ):
        raise ValueError("Facilities must name distinct physical stage and node pairs")
    arc_bases = {(arc.stage, arc.arc_id): arc.path_basis for arc in graph.arcs}
    tick_unit = alternatives[0].timing.tick_unit
    milestones = _milestones(alternatives[0], kinds)
    for alternative in alternatives:
        plan = alternative.plan
        if (
            plan.graph != graph.revision
            or plan.scenario != requirements.scenario
            or tuple(stage.revision for stage in plan.stages) != stages
            or _fixed_accounts(plan, nodes) != fixed
        ):
            raise ValueError("Alternatives must preserve the fixed scenario, graph, stages and boundary accounts")
        if any(flow.origin not in nodes or flow.destination not in nodes for flow in plan.flows):
            raise ValueError("Haul flow references an absent node")
        if any(kinds.get(event.node_id) in (None, NodeKind.JUNCTION) for event in plan.transformations):
            raise ValueError("A transformation requires a physical material node")
        if alternative.timing.tick_unit != tick_unit or _milestones(alternative, kinds) != milestones:
            raise ValueError("Alternatives must share the timing unit and weighted delivery milestones")
        if any(
            arc_bases.get((flow.stage, arc), rates.path_basis) != rates.path_basis
            for flow in plan.flows
            for arc in flow.path or ()
        ):
            raise ValueError("Alternative haul routes must match the rate's path basis")

    trials: list[JointHaulTrial] = []
    used = 0
    stop = Stop.COMPLETE
    for alternative in sorted(alternatives, key=lambda a: (a.plan.revision.entity_id, a.plan.revision.revision_id)):
        if used == prefix_budget:
            stop = Stop.CAPPED
            break
        schedule = optimise_schedule(
            graph,
            alternative.plan,
            facilities,
            alternative.timing,
            tolerance_t=tolerance,
            prefix_budget=prefix_budget - used,
            cancelled=cancelled,
        )
        used += schedule.prefixes_visited
        cost = _cost(schedule.best, kinds, rates) if schedule.best is not None else None
        trials.append(JointHaulTrial(alternative.plan.revision, schedule, cost))
        if schedule.stop is not Stop.COMPLETE:
            stop = schedule.stop
            break
    return JointHaulSearch(
        requirements.revision,
        rates.revision,
        rates.currency,
        tick_unit,
        stop,
        used,
        len(alternatives),
        tuple(trials),
        _frontier(trials),
    )
