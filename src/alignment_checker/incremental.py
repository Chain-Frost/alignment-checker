"""Reassess changed earthworks partitions and identify downstream work."""

from dataclasses import dataclass, field, fields, replace
from graphlib import CycleError, TopologicalSorter
from math import fsum

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef
from alignment_checker.corridor import CorridorAssessment, SectionInput, assess_reach
from alignment_checker.earthworks import EarthworksReach, QuantityKey, Volume, total_partition
from alignment_checker.formation import FormationEvidence, SectionRequest, SideSection
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Terrain
from alignment_checker.sections import EvaluatedSection, SectionModel, ZoneBinding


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


def _outputs(reach: ReachInput) -> set[RevisionRef]:
    return {reach.envelope, *(section.trace_ref for section in reach.sections)}


def _same_entity(old: RevisionRef, current: RevisionRef) -> bool:
    return (old.project_id, old.entity_id) == (current.project_id, current.entity_id)


def _compatible_geometry(old: AlignmentGeometry, current: AlignmentGeometry) -> bool:
    domain = old.plan.domain
    if (
        not _same_entity(domain.ref, current.plan.domain.ref)
        or not _same_entity(old.project.ref, current.project.ref)
        or not _same_entity(old.profile.level_model, current.profile.level_model)
        or old.project.spatial_contexts != current.project.spatial_contexts
    ):
        return False
    # Only the current alignment's pin may be substituted in the catalogue.
    if replace(domain, ref=current.plan.domain.ref) != current.plan.domain:
        return False
    domains = tuple(current.plan.domain if record == domain else record for record in old.project.alignments)
    if domains != current.project.alignments:
        return False
    return all(
        getattr(a, item.name) == getattr(b, item.name)
        for a, b, local in (
            (old.plan, current.plan, {"domain", "elements"}),
            (old.profile, current.profile, {"alignment", "level_model", "elements"}),
        )
        for item in fields(a)
        if item.compare and item.name not in local
    )


def _rebind_input(old: SectionInput, geometry: AlignmentGeometry, trace: RevisionRef) -> SectionInput:
    location = replace(old.request.location, alignment=geometry.profile.alignment)
    level = geometry.profile.level_model
    request = replace(old.request, location=location, reference_level=level)
    query = replace(old.terrain.sample.query, location=location, level_model=level)
    sample = replace(old.terrain.sample, query=query)
    return SectionInput(request, replace(old.terrain, sample=sample), trace)


def _snapshot_is_distinct(snapshot: RevisionRef, reach: ReachInput) -> bool:
    # The section-level evidence deduplicates sources as it is built. If
    # the old snapshot was also an independent source, rerun that assembly.
    model = reach.model
    return not (
        any(
            snapshot
            in (
                section.request.terrain,
                section.request.zone_context,
                section.request.template,
                section.request.rule_set,
                section.request.stage,
                section.request.operating_case,
                section.request.assessment_policy,
            )
            for section in reach.sections
        )
        or snapshot == model.template.criteria
        or any(treatment.ref == snapshot for treatment in model.treatments)
        or any(rule.ref == snapshot for rule in model.rules)
        or any(binding.transition.ref == snapshot for binding in model.transitions)
    )


def _rebind_evidence(evidence: FormationEvidence, snapshot: RevisionRef, *, unique: bool) -> FormationEvidence:
    sources = (snapshot, *evidence.sources[1:])
    return replace(evidence, sources=tuple(dict.fromkeys(sources)) if unique else sources)


def _rebind_side(side: SideSection, trace: RevisionRef, snapshot: RevisionRef) -> SideSection:
    hits = tuple(
        replace(hit, ref=RevisionRef(trace.project_id, f"{trace.entity_id}/{side.side}/{index}", trace.revision_id))
        for index, hit in enumerate(side.daylight_candidates)
    )
    selected = next(
        (new.ref for old, new in zip(side.daylight_candidates, hits, strict=True) if old.ref == side.daylight_selected),
        None,
    )
    return replace(
        side,
        daylight_candidates=hits,
        daylight_selected=selected,
        evidence=_rebind_evidence(side.evidence, snapshot, unique=False),
    )


def _rebind_evaluation(old: EvaluatedSection, section: SectionInput, snapshot: RevisionRef) -> EvaluatedSection:
    result = old.result
    evidence = _rebind_evidence(result.evidence, snapshot, unique=True)
    footprint = (
        replace(result.footprint, geometry=section.trace_ref, request=section.request, evidence=evidence)
        if result.footprint is not None
        else None
    )
    trace = (
        replace(old.trace, geometry=section.trace_ref, location=section.request.location)
        if old.trace is not None
        else None
    )
    sides = tuple(_rebind_side(side, section.trace_ref, snapshot) for side in result.sides)
    result = replace(result, request=section.request, sides=sides, footprint=footprint, evidence=evidence)
    return replace(old, result=result, trace=trace, sample=section.terrain.sample)


def _rebind_assessment(old: CorridorAssessment, reach: ReachInput, snapshot: RevisionRef) -> CorridorAssessment:
    evaluations = tuple(
        _rebind_evaluation(evaluation, section, snapshot)
        for evaluation, section in zip(old.evaluations, reach.sections, strict=True)
    )
    quantities = old.quantities
    if quantities is not None:
        envelope = quantities.sampled_envelope
        if envelope.ref != reach.envelope:
            envelope = replace(envelope, ref=reach.envelope)
        quantities = replace(
            quantities,
            sections=tuple(
                replace(section, result=evaluation.result, sample=evaluation.sample)
                for section, evaluation in zip(quantities.sections, evaluations, strict=True)
            ),
            sampled_envelope=envelope,
        )
    return CorridorAssessment(evaluations, quantities)


def _geometry_reuse(
    old: _AssessedReach,
    reach: ReachInput,
    geometry: AlignmentGeometry,
    old_snapshot: RevisionRef,
    unchanged_plan: set[str],
    unchanged_profile: set[str],
) -> _AssessedReach | None:
    first = old.inputs.sections[0].terrain.sample
    # Successful reach assessment proves the inward endpoints and all samples
    # use these elements. Equal records preserve the complete interval.
    if first.plan_element_id not in unchanged_plan or first.profile_element_id not in unchanged_profile:
        return None
    if len(old.inputs.sections) != len(reach.sections):
        return None
    sections = tuple(
        _rebind_input(section, geometry, current.trace_ref)
        for section, current in zip(old.inputs.sections, reach.sections, strict=True)
    )
    if replace(old.inputs, sections=sections, envelope=reach.envelope) != reach:
        return None
    snapshot = geometry.project.ref
    if old_snapshot != snapshot and not _snapshot_is_distinct(old_snapshot, old.inputs):
        return None
    if old.inputs == reach and old_snapshot == snapshot:
        return old
    return _AssessedReach(reach, _rebind_assessment(old.assessment, reach, snapshot))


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
        Changed reaches use the normal section and integration kernels.
        Reuse across geometry revisions requires equal covering elements,
        compatible metadata and otherwise equal resolved inputs and controls.
        Removed owners and changed revision bindings also seed invalidation.
    """
    project_id = geometry.project.project_id
    if previous is not None and previous.geometry.project.project_id != project_id:
        raise ValueError("Previous earthworks belong to a different project")
    _validate_partition(geometry, reaches, start_m, end_m)
    _references(changed_inputs, project_id)
    ordered_consumers = _consumer_order(consumers, project_id)
    previous_reaches = {entry.inputs.owner: entry for entry in previous.entries} if previous else {}
    previous_consumers = {consumer.name: consumer for consumer in previous.consumers} if previous else {}
    old_geometry = previous.geometry if previous is not None else None
    same_geometry = geometry == old_geometry
    unchanged_plan: set[str] = set()
    unchanged_profile: set[str] = set()
    current_owners = {reach.owner for reach in reaches}
    removed = tuple(owner for owner in previous_reaches if owner not in current_owners)
    changed: set[RevisionRef | str] = {*changed_inputs, *removed}
    if old_geometry is not None and not same_geometry:
        for version in (old_geometry, geometry):
            changed.update((version.project.ref, version.profile.alignment, version.profile.level_model))
        if _compatible_geometry(old_geometry, geometry):
            unchanged_plan = {
                element.element_id for element in set(old_geometry.plan.elements).intersection(geometry.plan.elements)
            }
            unchanged_profile = {
                element.element_id
                for element in set(old_geometry.profile.elements).intersection(geometry.profile.elements)
            }
    for owner in removed:
        changed.update(_sources(previous_reaches[owner].inputs))
        changed.update(_outputs(previous_reaches[owner].inputs))
    recomputed: list[RevisionRef] = []
    reused: list[RevisionRef] = []
    entries: list[_AssessedReach] = []
    for reach in reaches:
        old = previous_reaches.get(reach.owner)
        if old is not None and old_geometry is not None:
            retained = old if same_geometry and old.inputs == reach else None
            if unchanged_plan and unchanged_profile:
                retained = _geometry_reuse(
                    old, reach, geometry, old_geometry.project.ref, unchanged_plan, unchanged_profile
                )
            if retained is not None:
                entries.append(retained)
                reused.append(reach.owner)
                changed.update(_outputs(reach) ^ _outputs(old.inputs))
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
        changed.update(_outputs(reach))
        if old is not None:
            changed.update(_outputs(old.inputs))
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
