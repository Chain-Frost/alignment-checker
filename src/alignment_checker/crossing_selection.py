"""Compare configured culvert and floodway options at one road crossing."""

from dataclasses import dataclass, replace
from datetime import date

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.crossing_cases import ModelCase
from alignment_checker.crossing_search import CrossingStudy, CrossingTrial, GradeChoice, search_crossings
from alignment_checker.events import WitnessScope
from alignment_checker.floodway_parameters import (
    FloodwayAssessment,
    FloodwayDesign,
    FloodwayEvent,
    FloodwayResult,
    FloodwayReview,
    assess_floodway,
)
from alignment_checker.pricing import FixedPlan, Ledger, PricingResult, ValueRange, price_plan
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.waterways import CrossingOccurrence


@dataclass(frozen=True, slots=True)
class FloodwayReviewBasis:
    """Site and resolved formation inputs covered by an independent review."""

    scope: WitnessScope
    crossing: CrossingOccurrence
    stage: RevisionRef
    crossfall: float


@dataclass(frozen=True, slots=True)
class BoundFloodwayReview:
    """Retain the site inputs affirmed by the reviewer with the approved result."""

    review: FloodwayReview
    basis: FloodwayReviewBasis


@dataclass(frozen=True, slots=True)
class FloodwayCandidate:
    """One configured design with applicable reviewed results and a CAPEX plan."""

    design: FloodwayDesign
    results: tuple[FloodwayResult, ...]
    reviews: tuple[BoundFloodwayReview, ...]
    cost_plan: FixedPlan | None


@dataclass(frozen=True, slots=True)
class CrossingAlternative:
    """Retain one screening outcome, including unsupported and rejected options."""

    ref: RevisionRef
    status: RuleStatus
    capex: ValueRange | None
    issues: tuple[str, ...]
    culvert: CrossingTrial | None = None
    floodway: FloodwayAssessment | None = None
    floodway_cost: PricingResult | None = None


@dataclass(frozen=True, slots=True)
class CrossingSelection:
    """Results for the listed alternatives under the declared comparison basis."""

    crossing: CrossingOccurrence
    profile: RevisionRef
    cost_scope: RevisionRef
    alternatives: tuple[CrossingAlternative, ...]
    contenders: tuple[RevisionRef, ...]
    selected: RevisionRef | None

    @property
    def complete(self) -> bool:
        """Return whether every alternative has a decisive screening status."""
        return all(row.status is not RuleStatus.UNVERIFIED for row in self.alternatives)


def _capex(pricing: PricingResult) -> ValueRange | None:
    return next((line.total for line in pricing.ledgers if line.ledger is Ledger.CAPEX), None)


def _capex_row(study: CrossingStudy, candidate: FloodwayCandidate, cost_scope: RevisionRef) -> PricingResult | None:
    plan = candidate.cost_plan
    if plan is None:
        return None
    design = candidate.design
    if (
        plan.revision != design.option.ref
        or plan.scenario != design.geometry.profile.level_model
        or plan.scope_evidence != cost_scope
        or plan.ledgers != (Ledger.CAPEX,)
        or not plan.charges
        or any(charge.key.stage != study.inventory.basis.stage for charge in plan.charges)
    ):
        raise ValueError("Floodway CAPEX plan must cover the current option, profile, stage and scope")
    return price_plan(plan, study.book)


def _floodway(
    study: CrossingStudy,
    geometry: AlignmentGeometry,
    floodway_events: tuple[FloodwayEvent, ...],
    candidate: FloodwayCandidate,
    as_of: date,
    cost_scope: RevisionRef,
    review_basis: FloodwayReviewBasis,
) -> CrossingAlternative:
    design = candidate.design
    option = design.option
    basis = study.inventory.basis
    if (
        design.formation != study.scope.model.template.ref
        or design.terrain != study.scope.terrain
        or design.scenario != basis.scenario
        or design.stage != basis.stage.entity_id
        or not option.start_m <= study.crossing.start.s_m <= study.crossing.end.s_m <= option.end_m
    ):
        raise ValueError("Floodway design must cover the current crossing and match its formation, terrain and stage")
    if {event.ref: event for event in option.events} != {event.ref: event for event in floodway_events}:
        raise ValueError("Floodway design must match the independently supplied case and limits inventory")
    if type(candidate.reviews) is not tuple or any(type(item) is not BoundFloodwayReview for item in candidate.reviews):
        raise TypeError("Require immutable floodway reviews bound to their approved site inputs")
    reviews = tuple(item.review for item in candidate.reviews if item.basis == review_basis)
    assessment = assess_floodway(geometry, design, as_of, results=candidate.results, reviews=reviews)
    pricing = _capex_row(study, candidate, cost_scope)
    capex = None if pricing is None else _capex(pricing)
    issues: list[str] = []
    if len(reviews) != len(candidate.reviews):
        issues.append("STALE_FLOODWAY_REVIEW_BASIS")
    grade_pass = study.limits.accepts(geometry.profile)
    if not grade_pass:
        issues.append("PROFILE_LIMITS_FAILED")
    if pricing is None or capex is None:
        issues.append("MISSING_CAPEX")
    elif pricing.plan.required_rules and pricing.feasibility is not RuleStatus.PASS:
        issues.append("CAPEX_PLAN_HARD_CHECKS")
    if (
        not grade_pass
        or assessment.status is RuleStatus.FAIL
        or (pricing is not None and pricing.feasibility is RuleStatus.FAIL)
    ):
        status = RuleStatus.FAIL
    elif assessment.status is RuleStatus.UNVERIFIED or issues:
        status = RuleStatus.UNVERIFIED
    else:
        status = RuleStatus.PASS
    return CrossingAlternative(option.ref, status, capex, tuple(issues), floodway=assessment, floodway_cost=pricing)


def select_crossing(
    study: CrossingStudy,
    choice: GradeChoice,
    floodway_events: tuple[FloodwayEvent, ...],
    floodways: tuple[FloodwayCandidate, ...],
    as_of: date,
    *,
    cost_scope: RevisionRef,
    models: tuple[ModelCase, ...] = (),
) -> CrossingSelection:
    """Screen both configured crossing types and select only a proven CAPEX minimum.

    Parameters
    ----------
    study, choice
        Current single-crossing study and one fixed grade. Culvert geometry,
        quantities, mandatory hydraulic cases and prices are recomputed.
    floodway_events
        Independently issued floodway limits and boundary conditions, with
        one floodway event per culvert case using the case revision as its
        event reference. Match the flow in m³/s and tailwater RL in m.
    floodways
        Listed floodway designs, independently reviewed outputs and CAPEX plans.
        Every design must apply to the exact grade and cover the crossing.
    as_of
        Date of the floodway assessment.
    cost_scope
        Project-issued evidence that the CAPEX inventories cover comparable
        work, including affected road works, under the common study rate book.
    models
        Optional current external culvert cases for the fresh alternatives.

    Returns
    -------
    CrossingSelection
        All listed options and their evidence. A passing option remains a
        contender unless another passing cost interval is strictly below it.
        Missing evidence, exact ties and overlapping bounds withhold selection.

    Raises
    ------
    ValueError
        Inconsistent option, cost, case or evidence bindings, or incomplete
        crossing inventory.
    """
    project = study.ref.project_id
    if (
        cost_scope.project_id != project
        or type(as_of) is not date
        or any(type(items) is not tuple or not items for items in (study.cases, floodway_events, floodways))
    ):
        raise ValueError("Require the project cost scope, assessment date, cases and configured floodways")
    events = {event.ref: event for event in floodway_events}
    required = {(row.event, row.case) for row in study.cases}
    if (
        len(events) != len(floodway_events)
        or len({case for _, case in required}) != len(study.cases)
        or set(events) != {case for _, case in required}
        or any(
            (flow.event, flow.case) not in required
            or flow.crossing != study.crossing.key
            or flow.datum != study.scope.geometry.profile.vertical_datum
            or (events[flow.case].flow_m3_s, events[flow.case].tailwater_rl_m)
            != (flow.discharge_m3_s, flow.tailwater_rl_m)
            for flow in study.flows
        )
    ):
        raise ValueError("Floodway and culvert boundary conditions must match the mandatory case inventory")

    original = study.scope.geometry
    profile = replace(
        original.profile, elements=(choice.grade,), level_model=choice.profile, reference_offsets=(choice.road,)
    )
    geometry = replace(original, profile=profile)
    assessed = search_crossings(study, (choice,), models)
    rows = [
        CrossingAlternative(
            trial.installation.option.ref,
            trial.evidence.status(assessed.scope),
            _capex(trial.combined),
            (),
            culvert=trial,
        )
        for trial in assessed.trials
    ]
    if assessed.unsupported:
        reason = assessed.unsupported[0][1]
        rows.extend(
            CrossingAlternative(
                replace(choice.layout, entity_id=f"{choice.layout.entity_id}/item/{item.ref.entity_id}"),
                RuleStatus.UNVERIFIED,
                None,
                (reason,),
            )
            for item in study.items
        )
    review_basis = FloodwayReviewBasis(
        study.scope, study.crossing, study.inventory.basis.stage, finite_number(study.crossfall, "crossfall")
    )
    rows.extend(
        _floodway(study, geometry, floodway_events, candidate, as_of, cost_scope, review_basis)
        for candidate in floodways
    )
    if len({row.ref.entity_id for row in rows}) != len(rows):
        raise ValueError("Repeated crossing alternative")
    passing = {row.ref: row.capex for row in rows if row.status is RuleStatus.PASS and row.capex is not None}
    upper = min((amount.high for amount in passing.values()), default=None)
    contenders = tuple(ref for ref, amount in passing.items() if upper is not None and amount.low <= upper)
    selected = None
    if len(contenders) == 1 and all(row.status is not RuleStatus.UNVERIFIED for row in rows):
        selected = contenders[0]
    return CrossingSelection(study.crossing, choice.profile, cost_scope, tuple(rows), contenders, selected)
