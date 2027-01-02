"""Bounded construction order search over prescribed material events."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from hashlib import sha256
from json import dumps

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.conversions import ConversionFacility, ConversionSequenceAudit, audit_conversion_sequence
from alignment_checker.materials import HaulGraphRevision, HaulPlan, HaulStage


@dataclass(frozen=True, slots=True)
class ScheduleEvent:
    """Prescribed event duration in project ticks and dimensionless completion weight."""

    event: RevisionRef
    duration_ticks: int
    weight: int

    def __post_init__(self) -> None:
        """Require an exact event identity and nonnegative integer priority."""
        if type(self.event) is not RevisionRef:
            raise TypeError("Expected an event revision")
        if type(self.duration_ticks) is not int or self.duration_ticks <= 0:
            raise ValueError("Duration must be a positive integer number of ticks")
        if type(self.weight) is not int or self.weight < 0:
            raise ValueError("Weight must be a nonnegative integer")


@dataclass(frozen=True, slots=True)
class SchedulePolicy:
    """Versioned timing inputs and required before/after event pairs.

    The policy revision resolves the approved event durations, tick unit,
    completion weights and precedence requirements in project evidence.
    """

    revision: RevisionRef
    tick_unit: str
    events: tuple[ScheduleEvent, ...]
    precedence: tuple[tuple[RevisionRef, RevisionRef], ...]

    def __post_init__(self) -> None:
        """Reject mutable, duplicate and foreign declarations."""
        if type(self.revision) is not RevisionRef:
            raise TypeError("Expected a schedule policy revision")
        validate_identifier(self.tick_unit)
        if type(self.events) is not tuple or any(type(event) is not ScheduleEvent for event in self.events):
            raise TypeError("Expected an immutable tuple of schedule events")
        events = {entry.event for entry in self.events}
        if len(events) != len(self.events) or any(event.project_id != self.revision.project_id for event in events):
            raise ValueError("Expected distinct events in the policy project")
        if type(self.precedence) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(event) is not RevisionRef or event not in events for event in pair)
            for pair in self.precedence
        ):
            raise ValueError("Precedence must reference exact event revisions in the policy")
        if len(set(self.precedence)) != len(self.precedence):
            raise ValueError("Duplicate precedence requirement")


@dataclass(frozen=True, slots=True)
class ScheduledPlan:
    """A candidate chronology, its exact weighted completion score and physical audit."""

    plan: HaulPlan
    weighted_completion_ticks: int
    audit: ConversionSequenceAudit


@dataclass(frozen=True, slots=True)
class ScheduleSearch:
    """Report search termination, auditable witnesses and the eligible incumbent."""

    policy: RevisionRef
    stop: Stop
    prefixes_visited: int
    schedules_audited: int
    failed: int
    unverified: int
    best: ScheduledPlan | None
    first_failure: ScheduledPlan | None
    first_unverified: ScheduledPlan | None

    @property
    def optimal(self) -> bool:
        """Report proven optimality within the specified finite scheduling problem."""
        return self.stop is Stop.COMPLETE and self.unverified == 0 and self.best is not None

    @property
    def infeasible(self) -> bool:
        """Report exhaustion of the precedence domain with no eligible or unresolved plan."""
        return self.stop is Stop.COMPLETE and self.unverified == 0 and self.best is None


def _prefixes(
    stage_events: tuple[tuple[RevisionRef, ...], ...],
    predecessors: dict[RevisionRef, set[RevisionRef]],
) -> Iterator[tuple[RevisionRef, ...] | None]:
    # An explicit DFS stack avoids both recursion depth limits and factorial storage.
    choices_by_depth = tuple(events for events in stage_events for _ in events)
    total = len(choices_by_depth)
    if total == 0:
        yield ()
        return

    chosen: set[RevisionRef] = set()
    prefix: list[RevisionRef] = []
    choices = [iter(choices_by_depth[0])]
    yield None  # The empty prefix consumes a work unit.
    while choices:
        event = next(choices[-1], None)
        if event is None:
            choices.pop()
            if prefix:
                chosen.remove(prefix.pop())
        elif event not in chosen and predecessors[event] <= chosen:
            prefix.append(event)
            chosen.add(event)
            if len(prefix) == total:
                yield tuple(prefix)
                chosen.remove(prefix.pop())
            else:
                choices.append(iter(choices_by_depth[len(prefix)]))
                yield None


def _candidate(
    plan: HaulPlan,
    policy: SchedulePolicy,
    stage_events: tuple[tuple[RevisionRef, ...], ...],
    order: tuple[RevisionRef, ...],
    timings: dict[RevisionRef, ScheduleEvent],
) -> tuple[HaulPlan, int]:
    lineage = (
        (plan.revision.project_id, plan.revision.entity_id, plan.revision.revision_id),
        (policy.revision.entity_id, policy.revision.revision_id),
        tuple((event.entity_id, event.revision_id) for event in order),
    )
    digest = sha256(dumps(lineage, ensure_ascii=True).encode("utf-8")).hexdigest()
    revision = RevisionRef(plan.revision.project_id, plan.revision.entity_id, f"schedule-{digest}")
    stages: list[HaulStage] = []
    start = score = 0
    for stage, events in zip(plan.stages, stage_events, strict=True):
        end = start + len(events)
        sequence = order[start:end]
        stages.append(replace(stage, inventory_order=sequence, order_evidence=revision))
        elapsed = 0
        for event in sequence:
            timing = timings[event]
            elapsed += timing.duration_ticks
            score += elapsed * timing.weight
        start = end
    return replace(plan, revision=revision, stages=tuple(stages)), score


def optimise_schedule(
    graph: HaulGraphRevision,
    plan: HaulPlan,
    facilities: tuple[ConversionFacility, ...],
    policy: SchedulePolicy,
    *,
    tolerance_t: float,
    prefix_budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> ScheduleSearch:
    """Minimise weighted completion time for fixed, serial construction events.

    Parameters
    ----------
    graph : HaulGraphRevision
        Pinned stage-specific routes, access and capacity evidence.
    plan : HaulPlan
        Fixed chronological stages, accounts, quantities, paths and recipes.
        Existing stage orders are replaced. Encode required ordering in policy.
    facilities : tuple[ConversionFacility, ...]
        Provided recipe approvals and processing capacities by stage and node.
    policy : SchedulePolicy
        Exact timing and precedence inputs for every event. Duration uses one
        project-defined tick unit. The objective sums weight times completion
        ticks with each stage timed from zero.
    tolerance_t : float
        Absolute dry-tonne tolerance for independent physical checks.
    prefix_budget : int
        Positive cap on visited prefixes, including the empty prefix and each
        complete order. One additional prefix may be probed to detect exhaustion.
    cancelled : Callable[[], bool] or None
        Stop request checked between prefixes, outside the physical audit.

    Returns
    -------
    ScheduleSearch
        A deterministic, independently assessed incumbent when available.
        Only exhausted search without unresolved schedules proves optimality
        or infeasibility in the declared domain.
    """
    if type(prefix_budget) is not int or prefix_budget <= 0:
        raise ValueError("prefix_budget must be a positive integer")
    tolerance = finite_number(tolerance_t, "tolerance_t")
    if tolerance < 0:
        raise ValueError("tolerance_t must be nonnegative")
    if graph.revision != plan.graph or policy.revision.project_id != plan.revision.project_id:
        raise ValueError("Schedule graph and policy must match the pinned plan project and graph")
    event_stages: dict[RevisionRef, list[RevisionRef]] = {stage.revision: [] for stage in plan.stages}
    for item in (*plan.flows, *plan.transformations):
        event_stages[item.stage].append(item.event)
    stage_events = tuple(tuple(sorted(events, key=lambda event: event.entity_id)) for events in event_stages.values())
    timings = {entry.event: entry for entry in policy.events}
    predecessors: dict[RevisionRef, set[RevisionRef]] = {event: set() for events in stage_events for event in events}
    if timings.keys() != predecessors.keys():
        raise ValueError("Timing inputs must cover every exact plan event revision")
    for before, after in policy.precedence:
        predecessors[after].add(before)

    best = first_failure = first_unverified = None
    visited = audited = failed = unverified = 0
    stop = Stop.COMPLETE
    for order in _prefixes(stage_events, predecessors):
        if cancelled is not None and cancelled():
            stop = Stop.CANCELLED
            break
        if visited == prefix_budget:
            stop = Stop.CAPPED
            break
        visited += 1
        if order is None:
            continue
        candidate, score = _candidate(plan, policy, stage_events, order, timings)
        audit = audit_conversion_sequence(graph, candidate, facilities, tolerance_t=tolerance)
        assessed = ScheduledPlan(candidate, score, audit)
        audited += 1
        if audit.status is RuleStatus.FAIL:
            failed += 1
            if first_failure is None:
                first_failure = assessed
        elif audit.status is RuleStatus.UNVERIFIED:
            unverified += 1
            if first_unverified is None:
                first_unverified = assessed
        elif audit.status is RuleStatus.PASS and (best is None or score < best.weighted_completion_ticks):
            best = assessed

    return ScheduleSearch(
        policy.revision, stop, visited, audited, failed, unverified, best, first_failure, first_unverified
    )
