"""Reassess changed earthworks partitions and identify downstream work."""

from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from math import fsum

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef
from alignment_checker.corridor import CorridorAssessment, SectionInput, assess_reach
from alignment_checker.earthworks import EarthworksReach, QuantityKey, Volume, total_partition
from alignment_checker.formation import SectionRequest
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Terrain
from alignment_checker.sections import SectionModel, ZoneBinding


@dataclass(frozen=True, slots=True)
class ReachInput:
    """Current, resolved inputs to one earthworks reach.

    ``sections`` are in canonical ground metres and include both one-sided
    endpoints. Split at changes of assigned terrain, geometry or treatment as
    required by the reach kernel. ``source_revisions`` pins additional inputs
    used to resolve this reach, for example local survey coverage or a sampling
    method revision. Supply the current inputs, including unresolved sections.
    """

    model: SectionModel
    sections: tuple[SectionInput, ...]
    zones: tuple[ZoneBinding, ...]
    owner: RevisionRef
    envelope: RevisionRef
    max_candidates: int
    area_tolerance_m2: float
    source_revisions: tuple[RevisionRef, ...] = ()

    def __post_init__(self) -> None:
        """Require immutable inputs and valid assessment controls."""
        if (
            type(self.model) is not SectionModel
            or type(self.sections) is not tuple
            or any(type(section) is not SectionInput for section in self.sections)
            or type(self.zones) is not tuple
            or any(type(zone) is not ZoneBinding for zone in self.zones)
            or type(self.owner) is not RevisionRef
            or type(self.envelope) is not RevisionRef
        ):
            raise TypeError("Expected resolved, immutable reach inputs")
        if len(self.sections) < 2:
            raise ValueError("A reach requires at least two sections")
        _references(self.source_revisions, self.owner.project_id)
        if type(self.max_candidates) is not int or self.max_candidates < 1:
            raise ValueError("max_candidates must be a positive integer")
        if finite_number(self.area_tolerance_m2, "area_tolerance_m2") < 0:
            raise ValueError("area_tolerance_m2 must be nonnegative")


@dataclass(frozen=True, slots=True)
class Consumer:
    """Declare a downstream calculation and everything that can affect it.

    Inputs are reach owners, external source revisions or names of other
    consumers. An empty tuple declares global dependence within the call.
    Names are local to the graph. Include off-site and project-wide effects,
    such as shared drainage networks and mass haul, in these bindings.
    """

    name: str
    inputs: tuple[RevisionRef | str, ...] = ()

    def __post_init__(self) -> None:
        """Check immutable graph edges and case-sensitive names."""
        validate_identifier(self.name)
        if type(self.inputs) is not tuple:
            raise TypeError("Expected immutable consumer inputs")
        for item in self.inputs:
            if type(item) is not RevisionRef:
                validate_identifier(item)
        if len(set(self.inputs)) != len(self.inputs):
            raise ValueError("Duplicate consumer input")


@dataclass(frozen=True, slots=True)
class _AssessedReach:
    inputs: ReachInput
    assessment: CorridorAssessment


@dataclass(frozen=True, slots=True)
class CorridorRevision:
    """Result and in-memory reuse evidence for an ordered corridor partition.

    Recalculation fills ``volumes`` only when every current reach has a
    quantity estimate. ``affected`` lists dependent calculations in dependency
    order. The caller must execute those calculations with the new evidence.
    Pass only a result obtained from ``recalculate`` as a previous revision.
    """

    volumes: tuple[Volume, ...] | None
    recomputed: tuple[RevisionRef, ...]
    reused: tuple[RevisionRef, ...]
    removed: tuple[RevisionRef, ...]
    affected: tuple[str, ...]
    geometry: AlignmentGeometry = field(repr=False)
    entries: tuple[_AssessedReach, ...] = field(repr=False)
    consumers: tuple[Consumer, ...] = field(repr=False)

    @property
    def assessments(self) -> tuple[CorridorAssessment, ...]:
        """Return section diagnostics and quantities in current reach order."""
        return tuple(entry.assessment for entry in self.entries)


def _references(references: tuple[RevisionRef, ...], project_id: str) -> None:
    if type(references) is not tuple or any(type(ref) is not RevisionRef for ref in references):
        raise TypeError("Expected immutable revision references")
    if len(set(references)) != len(references) or any(ref.project_id != project_id for ref in references):
        raise ValueError("References must be distinct and belong to the current project")


def terrain_sources(terrain: Terrain, start_m: float, end_m: float) -> tuple[RevisionRef, ...]:
    """List the regional and all intersecting patch revisions for a reach.

    Bounds are canonical baseline ground metres. Include seam contacts on
    either side conservatively. Use the current terrain assignment to resolve
    section observations and split reaches at terrain seams before assessment.
    """
    start = finite_number(start_m, "start_m")
    end = finite_number(end_m, "end_m")
    if not 0 <= start < end:
        raise ValueError("Expected an increasing nonnegative terrain interval")
    return tuple(
        dict.fromkeys(
            (
                terrain.regional.source.ref,
                *(
                    patch.surface.source.ref
                    for patch in terrain.patches
                    if patch.start_m <= end and patch.end_m >= start
                ),
            )
        )
    )


def _context(request: SectionRequest) -> tuple[object, ...]:
    return (
        request.location.alignment,
        request.location.spatial_context,
        request.asset,
        request.stage,
        request.operating_case,
        request.assessment_policy,
    )


def _validate_partition(
    geometry: AlignmentGeometry, reaches: tuple[ReachInput, ...], start_m: float, end_m: float
) -> None:
    start = finite_number(start_m, "start_m")
    end = finite_number(end_m, "end_m")
    if type(reaches) is not tuple or not reaches or any(type(reach) is not ReachInput for reach in reaches):
        raise ValueError("Expected a nonempty immutable reach partition")
    if not 0 <= start < end <= geometry.profile.plan_length_m:
        raise ValueError("Expected a positive partition extent within the current alignment")
    project_id = geometry.project.project_id
    _references(tuple(reach.owner for reach in reaches), project_id)
    if len({reach.owner.entity_id for reach in reaches}) != len(reaches):
        raise ValueError("A reach owner entity may occur only once in a partition")
    _references(
        tuple(ref for reach in reaches for ref in (reach.envelope, *(s.trace_ref for s in reach.sections))), project_id
    )
    context = _context(reaches[0].sections[0].request)
    cursor = start
    for reach in reaches:
        first = reach.sections[0].request
        for section in reach.sections:
            request = section.request
            if (
                _context(request) != context
                or request.location.alignment != geometry.profile.alignment
                or request.location.spatial_context != geometry.profile.spatial_context
                or request.terrain != first.terrain
            ):
                raise ValueError("Incompatible partition contexts or mixed terrain within a reach")
        last = reach.sections[-1].request.location.s_m
        if first.location.s_m != cursor or last <= cursor:
            raise ValueError("Station gap or ownership overlap")
        cursor = last
    if cursor != end:
        raise ValueError("Incomplete or excessive partition extent")


def _sources(reach: ReachInput) -> set[RevisionRef]:
    return {reach.sections[0].request.terrain, *reach.source_revisions}


def _consumer_order(consumers: tuple[Consumer, ...], project_id: str) -> tuple[Consumer, ...]:
    if type(consumers) is not tuple or any(type(consumer) is not Consumer for consumer in consumers):
        raise TypeError("Expected immutable consumers")
    by_name = {consumer.name: consumer for consumer in consumers}
    if len(by_name) != len(consumers):
        raise ValueError("Duplicate consumer name")
    graph: dict[str, tuple[str, ...]] = {}
    for consumer in consumers:
        names = tuple(item for item in consumer.inputs if isinstance(item, str))
        if any(name not in by_name for name in names):
            raise ValueError("Unknown upstream consumer")
        _references(tuple(item for item in consumer.inputs if isinstance(item, RevisionRef)), project_id)
        graph[consumer.name] = names
    try:
        return tuple(by_name[name] for name in TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("Cyclic consumer dependencies") from exc


def _total(entries: tuple[_AssessedReach, ...], start_m: float, end_m: float) -> tuple[Volume, ...] | None:
    quantities: list[EarthworksReach] = []
    for entry in entries:
        if entry.assessment.quantities is None:
            return None
        quantities.append(entry.assessment.quantities)
    if len({entry.inputs.sections[0].request.terrain for entry in entries}) == 1:
        return total_partition(tuple(quantities), start_m=start_m, end_m=end_m)
    # A staged terrain assignment permits different terrain sources on
    # adjacent reaches. Partition and all other context checks already ran.
    volumes: dict[QuantityKey, list[float]] = {}
    for reach in quantities:
        for part in reach.volumes:
            volumes.setdefault(part.key, []).append(part.volume_m3)
    return tuple(Volume(key, fsum(values)) for key, values in volumes.items())


def recalculate(
    geometry: AlignmentGeometry,
    reaches: tuple[ReachInput, ...],
    *,
    start_m: float,
    end_m: float,
    previous: CorridorRevision | None = None,
    consumers: tuple[Consumer, ...] = (),
    changed_inputs: tuple[RevisionRef, ...] = (),
) -> CorridorRevision:
    """Evaluate changed reaches and propagate invalidation through the declared graph.

    Parameters
    ----------
    geometry : AlignmentGeometry
        The current pinned geometry and resolved project snapshot.
    reaches : tuple of ReachInput
        Current ordered reaches of one alignment, stage and operating case.
    start_m, end_m : float
        Required contiguous extent in canonical ground metres.
    previous : CorridorRevision or None
        An earlier result from this process. Omitting it forces a full run.
    consumers : tuple of Consumer
        Current downstream dependency graph, including remote effects.
    changed_inputs : tuple of RevisionRef
        Explicit external changes for downstream consumers. Earthworks always
        use the current resolved ``geometry`` and ``reaches`` supplied here.

    Returns
    -------
    CorridorRevision
        Changed reaches use the normal section and integration kernels. Exact
        equality includes revision pins, resolved values and numerical controls.
        Removed reach owners and changed source bindings also seed invalidation.
    """
    project_id = geometry.project.project_id
    if previous is not None and previous.geometry.project.project_id != project_id:
        raise ValueError("Previous earthworks belong to a different project")
    _validate_partition(geometry, reaches, start_m, end_m)
    _references(changed_inputs, project_id)
    ordered_consumers = _consumer_order(consumers, project_id)
    previous_reaches = {entry.inputs.owner: entry for entry in previous.entries} if previous else {}
    previous_consumers = {consumer.name: consumer for consumer in previous.consumers} if previous else {}
    same_geometry = previous is not None and geometry == previous.geometry
    current_owners = {reach.owner for reach in reaches}
    removed = tuple(owner for owner in previous_reaches if owner not in current_owners)
    changed: set[RevisionRef | str] = {*changed_inputs, *removed}
    for owner in removed:
        changed.update(_sources(previous_reaches[owner].inputs))
    recomputed: list[RevisionRef] = []
    reused: list[RevisionRef] = []
    entries: list[_AssessedReach] = []
    for reach in reaches:
        old = previous_reaches.get(reach.owner)
        if same_geometry and old is not None and old.inputs == reach:
            entries.append(old)
            reused.append(reach.owner)
            continue
        assessment = assess_reach(
            geometry,
            reach.model,
            reach.sections,
            zones=reach.zones,
            owner=reach.owner,
            envelope=reach.envelope,
            max_candidates=reach.max_candidates,
            area_tolerance_m2=reach.area_tolerance_m2,
        )
        entries.append(_AssessedReach(reach, assessment))
        recomputed.append(reach.owner)
        changed.add(reach.owner)
        changed.update(_sources(reach) ^ (_sources(old.inputs) if old is not None else set()))
    affected: list[str] = []
    global_change = bool(changed)
    for consumer in ordered_consumers:
        if (
            previous_consumers.get(consumer.name) != consumer
            or changed.intersection(consumer.inputs)
            or (not consumer.inputs and global_change)
        ):
            affected.append(consumer.name)
            changed.add(consumer.name)
    assessed = tuple(entries)
    return CorridorRevision(
        _total(assessed, start_m, end_m),
        tuple(recomputed),
        tuple(reused),
        removed,
        tuple(affected),
        geometry,
        assessed,
        consumers,
    )
