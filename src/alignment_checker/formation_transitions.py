"""Derive side transitions at station-controlled treatment changes."""

from dataclasses import dataclass, replace
from itertools import pairwise

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.formation import AssetKind, ComponentOperator, Side, Transition, TransitionKind, TreatmentRule
from alignment_checker.project import AlignmentDomain
from alignment_checker.sections import SectionModel, SideTransition, SideTreatment


@dataclass(frozen=True, slots=True)
class TransitionRule:
    """Approve a directed treatment change within a pinned formation scope.

    Parameters
    ----------
    ref, alignment, template, rule_set : RevisionRef
        Approval, alignment, common template and selection rule revisions.
    side : Side
        Side affected by this approval.
    source, target : RevisionRef
        Resolved treatments in increasing canonical station order.
    kind : TransitionKind
        Explicit continuous or abrupt change.
    before_m, after_m : float
        Nonnegative canonical horizontal distances from the detected seam
        to the start and end respectively. Both are positive for continuous changes and zero for abrupt changes.
    endpoint_policy, method : RevisionRef or None
        Pinned endpoint policy and, for continuous changes, interpolation method.
    """

    ref: RevisionRef
    alignment: RevisionRef
    template: RevisionRef
    rule_set: RevisionRef
    side: Side
    source: RevisionRef
    target: RevisionRef
    kind: TransitionKind
    before_m: float
    after_m: float
    endpoint_policy: RevisionRef
    method: RevisionRef | None

    def __post_init__(self) -> None:
        """Check the approval scope and dimension convention."""
        if type(self.ref) is not RevisionRef or type(self.side) is not Side:
            raise TypeError("Expected a revisioned side-specific transition approval")
        if any(
            type(ref) is not RevisionRef or ref.project_id != self.ref.project_id
            for ref in (self.alignment, self.template, self.rule_set)
        ):
            raise ValueError("Transition approval scope must belong to its project")
        before = finite_number(self.before_m, "distance before seam")
        after = finite_number(self.after_m, "distance after seam")
        if min(before, after) < 0:
            raise ValueError("Transition distances must be nonnegative")
        if self.kind is TransitionKind.CONTINUOUS and min(before, after) == 0:
            raise ValueError("A continuous transition must extend to both sides of the seam")
        Transition(
            self.ref, self.source, self.target, 0, max(before, after), self.kind, self.endpoint_policy, self.method
        )
        object.__setattr__(self, "before_m", before)
        object.__setattr__(self, "after_m", after)


def _winner(eligible: tuple[TreatmentRule, ...], side: Side, station: float) -> RevisionRef:
    if not eligible:
        raise ValueError(f"Missing {side} selector coverage at station {station}")
    priority = max(rule.priority for rule in eligible)
    treatments = {rule.treatment for rule in eligible if rule.priority == priority}
    if len(treatments) != 1:
        raise ValueError(f"Conflicting {side} selectors at station {station}")
    return treatments.pop()


def _side_runs(
    rules: tuple[TreatmentRule, ...], side: Side, length_m: float
) -> tuple[tuple[float, RevisionRef], ...]:
    family = tuple(rule for rule in rules if rule.side is side)
    if any(rule.stations.end_m > length_m for rule in family):
        raise ValueError(f"{side} selector extends beyond the alignment")
    predicates = {(rule.height_probe, rule.height_reference, rule.condition, rule.height_band) for rule in family}
    if len(predicates) > 1 or any(rule.zone is not None for rule in family):
        raise ValueError(f"{side} selectors require one unzoned height predicate")

    bounds = sorted({0.0, length_m, *(s for rule in family for s in (rule.stations.start_m, rule.stations.end_m))})
    runs: list[tuple[float, RevisionRef]] = []
    for start in bounds[:-1]:
        active = tuple(rule for rule in family if rule.stations.start_m <= start < rule.stations.end_m)
        winner = _winner(active, side, start)
        at_station = tuple(rule for rule in family if rule.stations.contains(start))
        if at_station != active and _winner(at_station, side, start) != winner:
            raise ValueError(f"{side} selector changes only at station {start}")
        if not runs or runs[-1][1] != winner:
            runs.append((start, winner))
    terminal = tuple(rule for rule in family if rule.stations.contains(length_m))
    if _winner(terminal, side, length_m) != runs[-1][1]:
        raise ValueError(f"{side} selector changes only at the terminal station")
    return tuple(runs)


def _path(treatment: SideTreatment) -> tuple[str, tuple[tuple[str, bool], ...]]:
    return treatment.platform_slot, tuple((leg.slot, leg.daylight) for leg in treatment.legs)


def derive_formation_transitions(
    domain: AlignmentDomain, model: SectionModel, asset: AssetKind, rules: tuple[TransitionRule, ...]
) -> SectionModel:
    """Build standard side bindings from approved station-controlled transitions.

    Parameters
    ----------
    domain, model : AlignmentDomain, SectionModel
        Project-resolved domain and common template with an empty transition
        inventory. Each side uses one unzoned height predicate for all its
        station selectors. Eligibility of that predicate is verified separately.
    asset : AssetKind
        The single asset for which the selection rules were resolved.
    rules : tuple of TransitionRule
        Project-approved transition catalogue for this domain and model.
        Every actual directed seam requires exactly one matching approval.

    Returns
    -------
    SectionModel
        A model carrying the derived bindings in canonical order. Use the
        standard section and transition assessors to check their realised
        geometry and the applicable corridor checks for longitudinal coverage.

    Raises
    ------
    TypeError
        Wrong domain, model, asset or approval inventory type.
    ValueError
        Missing, ambiguous or incompatible approval or selection support,
        including windows that collapse or conflict at working precision.
    """
    if type(domain) is not AlignmentDomain or type(model) is not SectionModel or type(asset) is not AssetKind:
        raise TypeError("Expected a resolved alignment domain, section model and asset")
    if type(rules) is not tuple or any(type(rule) is not TransitionRule for rule in rules):
        raise TypeError("Expected an immutable transition approval catalogue")
    if domain.ref.project_id != model.template.ref.project_id:
        raise ValueError("Alignment and formation scope must belong to the same project")
    if asset not in model.template.assets or any(rule.asset is not asset for rule in model.rules):
        raise ValueError("Resolve formation selectors for a single asset")
    if model.transitions:
        raise ValueError("Derivation requires an empty transition inventory")

    treatments = {treatment.ref: treatment for treatment in model.treatments}
    wall_slots = {part.slot for part in model.template.components if part.component.operator is ComponentOperator.WALL}
    approvals: dict[tuple[Side, RevisionRef, RevisionRef], TransitionRule] = {}
    refs: set[RevisionRef] = set()
    for rule in rules:
        if (rule.alignment, rule.template, rule.rule_set) != (domain.ref, model.template.ref, model.rule_set):
            raise ValueError("Transition approval does not match the resolved alignment and formation scope")
        key = (rule.side, rule.source, rule.target)
        if key in approvals or rule.ref in refs:
            raise ValueError("Transition approvals must have unique revision and directed pair")
        if rule.source not in treatments or rule.target not in treatments:
            raise ValueError("Approved transition requires both resolved treatments")
        if rule.endpoint_policy != model.endpoint_policy or (
            rule.kind is TransitionKind.CONTINUOUS and rule.method != model.linear_method
        ):
            raise ValueError("Transition approval does not match the resolved endpoint policy or method")
        refs.add(rule.ref)
        approvals[key] = rule

    bindings: list[SideTransition] = []
    for side in Side:
        runs = _side_runs(model.rules, side, domain.length_m)
        for index, ((source_start, source), (seam, target)) in enumerate(pairwise(runs)):
            approval = approvals.get((side, source, target))
            if approval is None:
                raise ValueError(f"Missing approved {side} transition at station {seam}")
            target_end = runs[index + 2][0] if index + 2 < len(runs) else domain.length_m
            start, end = seam - approval.before_m, seam + approval.after_m
            if start < source_start or end > target_end:
                raise ValueError(f"{side} transition window exceeds its adjacent treatment runs at station {seam}")
            if (approval.before_m > 0 and start == seam) or (approval.after_m > 0 and end == seam):
                raise ValueError(f"{side} transition window collapses at station {seam}")
            endpoints = (treatments[source], treatments[target])
            if any(leg.slot in wall_slots for treatment in endpoints for leg in treatment.legs):
                raise ValueError(f"Unsupported {side} wall treatment at station {seam}")
            if approval.kind is TransitionKind.CONTINUOUS and _path(endpoints[0]) != _path(endpoints[1]):
                raise ValueError(f"Incompatible {side} treatments for continuous transition at station {seam}")
            if bindings and bindings[-1].side is side and start <= bindings[-1].transition.end_m:
                raise ValueError(f"{side} transition windows overlap or touch at station {seam}")
            ref = RevisionRef(
                approval.ref.project_id, f"{approval.ref.entity_id}/transition/{seam.hex()}", approval.ref.revision_id
            )
            transition = Transition(
                ref, source, target, start, end, approval.kind, approval.endpoint_policy, approval.method
            )
            bindings.append(SideTransition(side, transition))
    ordered = tuple(sorted(bindings, key=lambda binding: (binding.transition.start_m, binding.side.value)))
    return replace(model, transitions=ordered)
