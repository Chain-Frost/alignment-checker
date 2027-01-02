"""Evaluate an ordered set of formation inputs against one pinned alignment."""

from dataclasses import dataclass
from itertools import pairwise

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.earthworks import EarthworksReach, SectionSlice, integrate_reach
from alignment_checker.formation import SectionRequest, TransitionKind
from alignment_checker.geometry import Approach
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import EvaluatedSection, SectionModel, TerrainProfile, ZoneBinding, evaluate_section


@dataclass(frozen=True, slots=True)
class SectionInput:
    """Bind a transverse terrain observation to a requested section and trace ID."""

    request: SectionRequest
    terrain: TerrainProfile
    trace_ref: RevisionRef


@dataclass(frozen=True, slots=True)
class CorridorAssessment:
    """Preserve section diagnostics even when no quantity estimate is available."""

    evaluations: tuple[EvaluatedSection, ...]
    quantities: EarthworksReach | None


def assess_reach(
    geometry: AlignmentGeometry,
    model: SectionModel,
    inputs: tuple[SectionInput, ...],
    *,
    zones: tuple[ZoneBinding, ...],
    owner: RevisionRef,
    envelope: RevisionRef,
    max_candidates: int,
    area_tolerance_m2: float,
) -> CorridorAssessment:
    """Evaluate one homogeneous partition, retaining unresolved sections.

    Parameters
    ----------
    geometry, model : AlignmentGeometry, SectionModel
        Resolved alignment and formation inputs for a single project stage.
    inputs : tuple of SectionInput
        Ascending sections at all sampling stations. Use the limit from above
        at the start and from below at the end of the partition.
    zones : tuple of ZoneBinding
        Spatial applicability and coverage in the resolved frame.
    owner, envelope : RevisionRef
        Physical owner and new revision of the sampled plan envelope.
    max_candidates : int
        Per-side bound on treatment candidates.
    area_tolerance_m2 : float
        Allowed reported section area discrepancy in square metres.

    Returns
    -------
    CorridorAssessment
        All transverse results, with quantities only for fully resolved inputs.
        Caller must isolate terrain, zone, height and ownership events and
        independently verify intervening coverage before accepting clearance.
    """
    if type(inputs) is not tuple or len(inputs) < 2 or any(type(i) is not SectionInput for i in inputs):
        raise ValueError("Expected at least two immutable section inputs")
    stations = tuple(i.request.location.s_m for i in inputs)
    if any(b <= a for a, b in pairwise(stations)):
        raise ValueError("Section stations must increase")
    if any(stations[0] < event < stations[-1] for event in model.station_boundaries()):
        raise ValueError("Split at authored rule and transition boundaries")
    if len({i.trace_ref for i in inputs} | {envelope}) != len(inputs) + 1:
        raise ValueError("Traces and envelope require distinct revisions")
    evaluated: list[EvaluatedSection] = []
    for index, item in enumerate(inputs):
        sample = item.terrain.sample
        query = sample.query
        if (index == 0 and query.approach is not Approach.FROM_HIGHER_S) or (
            index == len(inputs) - 1 and query.approach is not Approach.FROM_LOWER_S
        ):
            raise ValueError("Endpoint approach must face into the assessed partition")
        if (query.kind, query.component_id, query.level_model) != (
            geometry.profile.kind,
            geometry.profile.component_id,
            geometry.profile.level_model,
        ) or geometry.sample(query) != sample:
            raise ValueError("Terrain sample does not match the pinned profile and plan")
        first = inputs[0].terrain.sample
        if (sample.plan_element_id, sample.profile_element_id) != (first.plan_element_id, first.profile_element_id):
            raise ValueError("Split at every plan and profile element boundary")
        evaluated.append(
            evaluate_section(
                geometry.project,
                item.request,
                item.terrain,
                model,
                trace_ref=item.trace_ref,
                zones=zones,
                max_candidates=max_candidates,
                reach_endpoint=index in (0, len(inputs) - 1),
            )
        )
    quantities = None
    if all(e.result.status is RuleStatus.PASS for e in evaluated):
        quantities = integrate_reach(
            geometry,
            tuple(SectionSlice(e.result, e.sample, e.layers) for e in evaluated),
            transitions=tuple(
                (binding.side, binding.transition)
                for binding in model.transitions
                if binding.transition.kind is TransitionKind.CONTINUOUS
                and binding.transition.start_m <= stations[0]
                and binding.transition.end_m >= stations[-1]
            ),
            owner=owner,
            envelope=envelope,
            area_tolerance_m2=area_tolerance_m2,
        )
    return CorridorAssessment(tuple(evaluated), quantities)
