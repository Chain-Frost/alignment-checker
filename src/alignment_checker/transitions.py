"""Assess declared formation transitions against pinned one-sided sections."""

from dataclasses import dataclass
from enum import StrEnum, auto
from itertools import pairwise

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor import SectionInput
from alignment_checker.formation import TransitionKind
from alignment_checker.geometry import Approach
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import EvaluatedSection, SectionModel, SideTransition, ZoneBinding, evaluate_section


class TransitionIssue(StrEnum):
    """Explain incomplete or incompatible sampled transition evidence."""

    MISSING_BOUNDARY = auto()
    SAMPLE_BUDGET_EXHAUSTED = auto()
    SECTION_UNVERIFIED = auto()
    OBSERVED_TOPOLOGY_CHANGE = auto()


@dataclass(frozen=True, slots=True)
class TransitionAssessment:
    """Status and evidence at supplied sections only.

    Canonical split stations cover this transition's authored endpoints.
    Successful observations do not establish coverage between sections.
    """

    snapshot: RevisionRef
    binding: SideTransition
    status: RuleStatus
    sections: tuple[EvaluatedSection, ...]
    issues: tuple[TransitionIssue, ...]

    @property
    def split_stations_m(self) -> tuple[float, ...]:
        """Return the distinct transition boundaries in canonical metres."""
        transition = self.binding.transition
        if transition.kind is TransitionKind.ABRUPT:
            return (transition.start_m,)
        return transition.start_m, transition.end_m


def assess_transition(
    geometry: AlignmentGeometry,
    model: SectionModel,
    binding: SideTransition,
    inputs: tuple[SectionInput, ...],
    *,
    zones: tuple[ZoneBinding, ...],
    max_candidates: int,
    max_sections: int,
) -> TransitionAssessment:
    """Evaluate supplied terrain and explicit boundary approaches for a transition.

    Parameters
    ----------
    geometry, model, binding
        Resolved alignment, formation model and exact authored side binding.
    inputs : tuple of SectionInput
        Continuous transitions require both endpoints facing into the span.
        Supply any interior observations in strictly increasing station order.
        Abrupt transitions require the lower-side section followed by the
        higher-side section at the same station.
    zones : tuple of ZoneBinding
        Zone catalogue and survey evidence passed to the local section kernel.
    max_candidates, max_sections : int
        Explicit positive bounds on alternatives per side and sections per call.

    Returns
    -------
    TransitionAssessment
        Section observations, diagnostics and station-splitting events. PASS
        covers the supplied observations and their expected endpoint selections.
        A changed realised slot sequence in a continuous transition requires
        separately resolved topology events and leaves this assessment unverified.

    Raises
    ------
    ValueError
        Incompatible model, sample identity, query direction or station ordering.
    """
    if type(binding) is not SideTransition or binding not in model.transitions:
        raise ValueError("Expected an authored side transition in the exact section model")
    if type(max_sections) is not int or max_sections < 2:
        raise ValueError("The section budget must admit both boundary observations")
    if type(max_candidates) is not int or max_candidates < 1:
        raise ValueError("The candidate budget must be a positive integer")
    if type(inputs) is not tuple:
        raise TypeError("Transition section inputs must be an immutable tuple")

    transition = binding.transition
    start, end = transition.start_m, transition.end_m
    if end > geometry.plan.domain.length_m:
        raise ValueError("Transition extends beyond the alignment domain")
    abrupt = transition.kind is TransitionKind.ABRUPT
    if abrupt and start in (0, geometry.plan.domain.length_m):
        raise ValueError("An abrupt transition requires two available approaches")

    def unresolved(issue: TransitionIssue) -> TransitionAssessment:
        return TransitionAssessment(geometry.project.ref, binding, RuleStatus.UNVERIFIED, (), (issue,))

    if len(inputs) > max_sections:
        return unresolved(TransitionIssue.SAMPLE_BUDGET_EXHAUSTED)
    if any(type(item) is not SectionInput for item in inputs):
        raise TypeError("Expected typed transition section inputs")
    stations = tuple(item.request.location.s_m for item in inputs)
    if (
        any(not start <= station <= end for station in stations)
        or (abrupt and len(inputs) > 2)
        or (not abrupt and any(b <= a for a, b in pairwise(stations)))
    ):
        raise ValueError("Unexpected transition station inventory")
    if len(inputs) < 2 or (stations[0], stations[-1]) != (start, end):
        return unresolved(TransitionIssue.MISSING_BOUNDARY)
    approaches = (inputs[0].terrain.sample.query.approach, inputs[-1].terrain.sample.query.approach)
    expected = (Approach.FROM_LOWER_S, Approach.FROM_HIGHER_S)
    if approaches != (expected if abrupt else expected[::-1]):
        raise ValueError("Transition boundaries require the declared one-sided approaches")
    if len({item.trace_ref for item in inputs}) != len(inputs):
        raise ValueError("Transition observations require distinct trace revisions")

    first = inputs[0].request
    profile = geometry.profile
    observations: list[EvaluatedSection] = []
    for item in inputs:
        query = item.terrain.sample.query
        if (query.kind, query.component_id, query.level_model) != (
            profile.kind,
            profile.component_id,
            profile.level_model,
        ) or geometry.sample(query) != item.terrain.sample:
            raise ValueError("Terrain sample must match the pinned plan and profile")
        request = item.request
        if (request.asset, request.terrain, request.zone_context) != (first.asset, first.terrain, first.zone_context):
            raise ValueError("Transition observations require the same asset, terrain and zone catalogue")
        observations.append(
            evaluate_section(
                geometry.project,
                request,
                item.terrain,
                model,
                trace_ref=item.trace_ref,
                zones=zones,
                max_candidates=max_candidates,
            )
        )

    issues: list[TransitionIssue] = []
    statuses = {observation.result.status for observation in observations}
    if RuleStatus.UNVERIFIED in statuses:
        issues.append(TransitionIssue.SECTION_UNVERIFIED)
    if not abrupt:
        paths = {
            tuple(line.component_slot for line in side.breaklines)
            for observation in observations
            if observation.result.status is RuleStatus.PASS
            for side in observation.result.sides
            if side.side is binding.side
        }
        if len(paths) > 1:
            issues.append(TransitionIssue.OBSERVED_TOPOLOGY_CHANGE)
    if RuleStatus.FAIL in statuses:
        status = RuleStatus.FAIL
    else:
        status = RuleStatus.UNVERIFIED if issues else RuleStatus.PASS
    return TransitionAssessment(geometry.project.ref, binding, status, tuple(observations), tuple(issues))
