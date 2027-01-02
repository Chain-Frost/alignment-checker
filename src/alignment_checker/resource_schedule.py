"""Finite concurrent scheduling for fixed, nonpreemptive haul events."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from fractions import Fraction
from hashlib import sha256
from json import dumps
from typing import Literal

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.conversions import ConversionFacility, ConversionSequenceAudit, audit_conversion_sequence
from alignment_checker.materials import HaulGraphRevision, HaulPlan, MaterialFlow, MaterialRef, MaterialState
from alignment_checker.scheduling import ScheduleEvent, SchedulePolicy

type _Commodity = tuple[RevisionRef, str, MaterialRef, MaterialState]
type _Pool = tuple[RevisionRef, str]
type _Starts = tuple[tuple[RevisionRef, int], ...]


@dataclass(frozen=True, slots=True)
class ResourceCapacity:
    """Fixed renewable capacity in whole resource units for one stage and pool."""

    stage: RevisionRef
    pool: str
    units: int
    evidence: RevisionRef

    def __post_init__(self) -> None:
        """Require a nonnegative count and pinned evidence in the stage project."""
        validate_identifier(self.pool)
        if type(self.units) is not int or self.units < 0:
            raise ValueError("Resource capacity must be a nonnegative integer")
        if type(self.stage) is not RevisionRef or type(self.evidence) is not RevisionRef:
            raise TypeError("Resource capacity requires stage and evidence revisions")
        if self.stage.project_id != self.evidence.project_id:
            raise ValueError("Resource capacity evidence must belong to the stage project")


@dataclass(frozen=True, slots=True)
class ResourcePolicy:
    """Fixed-plan concurrent scope with stage deadlines and full event resource claims.

    Deadlines are stage-relative ticks with completion allowed at the deadline.
    Each event requires a tuple of (pool, positive units) claims. An empty tuple
    explicitly declares that the event uses none of the scoped resources.
    """

    timing: SchedulePolicy
    plan: RevisionRef
    stage_deadlines: tuple[tuple[RevisionRef, int], ...]
    claims: tuple[tuple[RevisionRef, tuple[tuple[str, int], ...]], ...]
    capacities: tuple[ResourceCapacity, ...]


@dataclass(frozen=True, slots=True)
class ResourceFinding:
    """Temporal failure or evidence gap in a submitted schedule."""

    code: str
    status: RuleStatus
    stage: RevisionRef
    tick: int | None = None
    event: RevisionRef | None = None
    pool: str | None = None
    deficit: int | Fraction | None = None


@dataclass(frozen=True, slots=True)
class ResourceScheduleAudit:
    """Independent time, resource, start-material and existing physical checks."""

    plan: HaulPlan
    policy: RevisionRef
    starts: _Starts
    weighted_completion_ticks: int
    findings: tuple[ResourceFinding, ...]
    physical: ConversionSequenceAudit

    @property
    def status(self) -> Literal[RuleStatus.PASS, RuleStatus.FAIL, RuleStatus.UNVERIFIED]:
        """Give established failures precedence over evidence gaps."""
        statuses = {self.physical.status, *(finding.status for finding in self.findings)}
        if RuleStatus.FAIL in statuses:
            return RuleStatus.FAIL
        if RuleStatus.UNVERIFIED in statuses:
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS


@dataclass(frozen=True, slots=True)
class ResourceScheduleSearch:
    """Finite search outcomes and independently verified incumbent."""

    stop: Stop
    schedules_audited: int
    failed: int
    unverified: int
    best: ResourceScheduleAudit | None
    first_failure: ResourceScheduleAudit | None
    first_unverified: ResourceScheduleAudit | None

    @property
    def optimal(self) -> bool:
        """Require complete assessment of the declared domain for an optimum."""
        return self.stop is Stop.COMPLETE and self.unverified == 0 and self.best is not None

    @property
    def infeasible(self) -> bool:
        """Require a fully assessed domain with no eligible or unresolved schedule."""
        return self.stop is Stop.COMPLETE and self.unverified == 0 and self.best is None


def _pairs[K, V](entries: tuple[tuple[K, V], ...], label: str) -> dict[K, V]:
    if type(entries) is not tuple or any(type(pair) is not tuple or len(pair) != 2 for pair in entries):
        raise TypeError(f"{label} must be an immutable tuple of pairs")
    result = dict(entries)
    if len(result) != len(entries):
        raise ValueError(f"Duplicate key in {label}")
    return result


@dataclass(frozen=True, slots=True)
class _Event:
    stage: RevisionRef
    timing: ScheduleEvent
    claims: tuple[tuple[str, int], ...]
    withdrawal: tuple[_Commodity, Fraction]
    outputs: tuple[tuple[_Commodity, Fraction], ...]


@dataclass(frozen=True, slots=True)
class _Inputs:
    events: dict[RevisionRef, _Event]
    deadlines: dict[RevisionRef, int]
    capacities: dict[_Pool, int]
    initial: dict[_Commodity, Fraction]
    tolerance: float


def _prepare(graph: HaulGraphRevision, plan: HaulPlan, policy: ResourcePolicy, tolerance_t: float) -> _Inputs:
    tolerance = finite_number(tolerance_t, "tolerance_t")
    if tolerance < 0:
        raise ValueError("tolerance_t must be nonnegative")
    if graph.revision != plan.graph or policy.plan != plan.revision:
        raise ValueError("Resource scheduling requires the pinned graph and plan")
    if type(policy.timing) is not SchedulePolicy or policy.timing.revision.project_id != plan.revision.project_id:
        raise ValueError("Timing policy must belong to the pinned plan project")
    stage_order = {stage.revision: index for index, stage in enumerate(plan.stages)}
    deadlines = _pairs(policy.stage_deadlines, "stage deadlines")
    if deadlines.keys() != stage_order.keys() or any(type(tick) is not int or tick < 0 for tick in deadlines.values()):
        raise ValueError("Every stage requires one nonnegative integer deadline")

    moves = {move.event: move for move in (*plan.flows, *plan.transformations)}
    timings = {entry.event: entry for entry in policy.timing.events}
    claims = _pairs(policy.claims, "event resource claims")
    if claims.keys() != moves.keys() or timings.keys() != moves.keys():
        raise ValueError("Timing and resource claims must cover every exact plan event revision")
    if type(policy.capacities) is not tuple or any(
        type(capacity) is not ResourceCapacity for capacity in policy.capacities
    ):
        raise TypeError("Expected an immutable tuple of resource capacities")
    capacities = {(capacity.stage, capacity.pool): capacity.units for capacity in policy.capacities}
    if len(capacities) != len(policy.capacities) or any(stage not in stage_order for stage, _ in capacities):
        raise ValueError("Resource capacities require unique pools in exact plan stages")

    events: dict[RevisionRef, _Event] = {}
    for event in sorted(moves, key=lambda ref: (stage_order[moves[ref].stage], ref.entity_id)):
        move = moves[event]
        resources = _pairs(claims[event], "event pool claims")
        for pool, units in resources.items():
            validate_identifier(pool)
            if type(units) is not int or units <= 0:
                raise ValueError("Event resource claims must be positive integers")
        if isinstance(move, MaterialFlow):
            mass = Fraction(move.dry_mass_t)
            withdrawal = ((move.stage, move.origin, move.material, move.state), mass)
            outputs = (((move.stage, move.destination, move.material, move.state), mass),)
        else:
            portion = move.input
            withdrawal = ((move.stage, move.node_id, portion.material, portion.state), Fraction(portion.dry_mass_t))
            outputs = tuple(
                ((move.stage, move.node_id, output.material, output.state), Fraction(output.dry_mass_t))
                for output in move.outputs
            )
        events[event] = _Event(move.stage, timings[event], tuple(sorted(resources.items())), withdrawal, outputs)

    initial = {
        (account.stage, account.node_id, account.material, account.state): (
            Fraction(account.opening_t) + Fraction(account.production_t)
        )
        for account in plan.accounts
        if account.opening_t is not None and account.production_t is not None
    }
    return _Inputs(events, deadlines, capacities, initial, tolerance)


def _candidate_audit(
    graph: HaulGraphRevision,
    plan: HaulPlan,
    facilities: tuple[ConversionFacility, ...],
    policy: ResourcePolicy,
    inputs: _Inputs,
    starts: dict[RevisionRef, int],
) -> ResourceScheduleAudit:
    stage_order = {stage.revision: index for index, stage in enumerate(plan.stages)}
    finishes = {event: starts[event] + spec.timing.duration_ticks for event, spec in inputs.events.items()}
    findings: list[ResourceFinding] = []
    for before, after in sorted(policy.timing.precedence, key=lambda pair: tuple(ref.entity_id for ref in pair)):
        earlier, later = inputs.events[before].stage, inputs.events[after].stage
        if stage_order[earlier] > stage_order[later] or (earlier == later and finishes[before] > starts[after]):
            findings.append(ResourceFinding("precedence", RuleStatus.FAIL, later, starts[after], after))

    # Release resources and credit outputs before starts at a shared boundary.
    # Tie-break between individual completions is also the physical replay order.
    timeline: list[tuple[int, int, bool, str, RevisionRef]] = []
    for event, spec in inputs.events.items():
        start, finish = starts[event], finishes[event]
        if start < 0 or finish > inputs.deadlines[spec.stage]:
            findings.append(ResourceFinding("stage_window", RuleStatus.FAIL, spec.stage, start, event))
        index = stage_order[spec.stage]
        timeline.extend(((index, start, True, event.entity_id, event), (index, finish, False, event.entity_id, event)))

    available = inputs.initial.copy()
    tolerance = Fraction(inputs.tolerance)
    usage: defaultdict[_Pool, int] = defaultdict(int)
    unknown_pools: set[_Pool] = set()
    order: defaultdict[RevisionRef, list[RevisionRef]] = defaultdict(list)
    for _, tick, starting, _, event in sorted(timeline):
        spec = inputs.events[event]
        for pool, units in spec.claims:
            scope = spec.stage, pool
            usage[scope] += units if starting else -units
            if starting:
                limit = inputs.capacities.get(scope)
                if limit is None:
                    if scope not in unknown_pools:
                        findings.append(
                            ResourceFinding("resource_unverified", RuleStatus.UNVERIFIED, spec.stage, tick, event, pool)
                        )
                        unknown_pools.add(scope)
                elif usage[scope] > limit:
                    findings.append(
                        ResourceFinding(
                            "resource_capacity", RuleStatus.FAIL, spec.stage, tick, event, pool, usage[scope] - limit
                        )
                    )

        if starting:
            key, mass = spec.withdrawal
            if key not in available:
                findings.append(
                    ResourceFinding("start_material_unverified", RuleStatus.UNVERIFIED, spec.stage, tick, event)
                )
            else:
                available[key] -= mass
                if available[key] < -tolerance:
                    findings.append(
                        ResourceFinding(
                            "start_material_shortage", RuleStatus.FAIL, spec.stage, tick, event, deficit=-available[key]
                        )
                    )
        else:
            order[spec.stage].append(event)
            for key, mass in spec.outputs:
                if key in available:
                    available[key] += mass

    lineage = (
        (plan.revision.project_id, plan.revision.entity_id, plan.revision.revision_id),
        (policy.timing.revision.entity_id, policy.timing.revision.revision_id),
        tuple(tuple((event.entity_id, event.revision_id) for event in order[stage.revision]) for stage in plan.stages),
    )
    digest = sha256(dumps(lineage, ensure_ascii=True).encode("utf-8")).hexdigest()
    revision = RevisionRef(plan.revision.project_id, plan.revision.entity_id, f"resource-order-{digest}")
    stages = tuple(
        replace(stage, inventory_order=tuple(order[stage.revision]), order_evidence=revision) for stage in plan.stages
    )
    candidate = replace(plan, revision=revision, stages=stages)
    physical = audit_conversion_sequence(graph, candidate, facilities, tolerance_t=inputs.tolerance)
    score = sum(spec.timing.weight * finishes[event] for event, spec in inputs.events.items())
    return ResourceScheduleAudit(
        candidate,
        policy.timing.revision,
        tuple((event, starts[event]) for event in inputs.events),
        score,
        tuple(findings),
        physical,
    )


def audit_resource_schedule(
    graph: HaulGraphRevision,
    plan: HaulPlan,
    facilities: tuple[ConversionFacility, ...],
    policy: ResourcePolicy,
    starts: _Starts,
    *,
    tolerance_t: float,
) -> ResourceScheduleAudit:
    """Recheck a submitted concurrent schedule without invoking search.

    Parameters
    ----------
    graph, plan, facilities
        Pinned physical haul inputs, dry-tonne quantities and conversion scopes.
    policy : ResourcePolicy
        Project timing, stage deadlines, renewable equipment claims and limits.
    starts : tuple of (RevisionRef, int)
        One stage-relative start tick for each exact plan event revision.
    tolerance_t : float
        Nonnegative absolute dry-tonne tolerance. Time and resource counts are exact.
    """
    inputs = _prepare(graph, plan, policy, tolerance_t)
    tick_by_event = _pairs(starts, "event starts")
    if any(type(tick) is not int for tick in tick_by_event.values()) or tick_by_event.keys() != inputs.events.keys():
        raise ValueError("One integer start tick is required for every exact plan event")
    return _candidate_audit(graph, plan, facilities, policy, inputs, tick_by_event)


def _start_vectors(latest: tuple[int, ...]) -> Iterator[tuple[int, ...]]:
    if any(last < 0 for last in latest):
        return
    starts = [0] * len(latest)
    while True:
        yield tuple(starts)
        for index in range(len(starts) - 1, -1, -1):
            if starts[index] < latest[index]:
                starts[index] += 1
                break
            starts[index] = 0
        else:
            return


def optimise_resource_schedule(
    graph: HaulGraphRevision,
    plan: HaulPlan,
    facilities: tuple[ConversionFacility, ...],
    policy: ResourcePolicy,
    *,
    tolerance_t: float,
    schedule_budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> ResourceScheduleSearch:
    """Enumerate bounded stage-local starts and minimise weighted completion ticks.

    Parameters
    ----------
    graph, plan, facilities, policy, tolerance_t
        The same physical and scheduling basis as in the independent audit.
    schedule_budget : int
        Positive maximum number of complete start vectors audited.
    cancelled : Callable[[], bool] or None
        Stop request polled before each candidate audit.

    Returns
    -------
    ResourceScheduleSearch
        Exact audited outcomes on visited candidates and a deterministic incumbent.
    """
    if type(schedule_budget) is not int or schedule_budget <= 0:
        raise ValueError("schedule_budget must be a positive integer")
    inputs = _prepare(graph, plan, policy, tolerance_t)
    latest = tuple(inputs.deadlines[spec.stage] - spec.timing.duration_ticks for spec in inputs.events.values())
    best = first_failure = first_unverified = None
    audited = failed = unverified = 0
    stop = Stop.COMPLETE
    for vector in _start_vectors(latest):
        if cancelled is not None and cancelled():
            stop = Stop.CANCELLED
            break
        if audited == schedule_budget:
            stop = Stop.CAPPED
            break
        audit = _candidate_audit(graph, plan, facilities, policy, inputs, dict(zip(inputs.events, vector, strict=True)))
        audited += 1
        match audit.status:
            case RuleStatus.FAIL:
                failed += 1
                if first_failure is None:
                    first_failure = audit
            case RuleStatus.UNVERIFIED:
                unverified += 1
                if first_unverified is None:
                    first_unverified = audit
            case RuleStatus.PASS:
                if best is None or audit.weighted_completion_ticks < best.weighted_completion_ticks:
                    best = audit
    return ResourceScheduleSearch(stop, audited, failed, unverified, best, first_failure, first_unverified)
