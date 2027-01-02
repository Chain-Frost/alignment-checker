"""Compare finite crossing configurations using reviewed whole-corridor events."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from itertools import islice, product
from math import prod
from typing import TYPE_CHECKING

from alignment_checker._validation import validate_identifier
from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Criterion, Departure, DesignBasis, Observation, Report, Scope, Severity
from alignment_checker.formation import AssetKind, Coverage
from alignment_checker.pricing import (
    ChargeKey,
    FixedPlan,
    HardCheck,
    Ledger,
    PricingResult,
    RateBook,
    ValueRange,
    price_plan,
)

if TYPE_CHECKING:
    from alignment_checker.waterways import CrossingKey


@dataclass(frozen=True, slots=True)
class CrossingOption:
    """Pin an installed culvert group, a floodway or both at one occurrence.

    The option revision resolves the combined layout, including the installed
    geometry, materials, levels, blockage and any associated works. Supply the
    individual structure design revisions, including explicit relief structures.
    """

    ref: RevisionRef
    culverts: tuple[RevisionRef, ...] = ()
    floodway: RevisionRef | None = None


@dataclass(frozen=True, slots=True)
class CrossingCatalogue:
    """List the considered installed alternatives at an occurrence."""

    crossing: CrossingKey
    options: tuple[CrossingOption, ...]


@dataclass(frozen=True, slots=True)
class AlignmentAlternative:
    """Pin an alignment, profile, terrain and resolved formation snapshot."""

    ref: RevisionRef
    alignment: RevisionRef
    profile: RevisionRef
    terrain: RevisionRef
    formation: RevisionRef
    vertical_datum: str
    crossing_inventory: RevisionRef
    required_crossings: tuple[CrossingKey, ...]
    catalogues: tuple[CrossingCatalogue, ...]


@dataclass(frozen=True, slots=True)
class CoupledEvent:
    """Pin the common event, boundary inputs, model basis and hard criteria.

    Resolve the boundary revision to sourced inflows in m³/s (or hydrographs)
    and downstream conditions, with water levels in metres on the study datum.
    The model basis resolves the approved method and applicability requirements.
    """

    event: RevisionRef
    case: RevisionRef
    boundary: RevisionRef
    model_basis: RevisionRef
    criteria: DesignBasis


@dataclass(frozen=True, slots=True)
class CoupledScope:
    """Pin one comparable road assessment and required hard-rule inventories.

    Capital stages declare the permitted charge stages. An empty tuple permits
    charges only in the hydraulic assessment stage.
    """

    ref: RevisionRef
    scenario: RevisionRef
    stage: RevisionRef
    rate_book: RevisionRef
    cost_scope: RevisionRef
    hard_rules: tuple[RevisionRef, ...]
    events: tuple[CoupledEvent, ...]
    capital_stages: tuple[RevisionRef, ...] = ()


@dataclass(frozen=True, slots=True)
class CoupledConfiguration:
    """One installed assignment in catalogue order and its exact assessment scope."""

    scope: CoupledScope
    alternative: AlignmentAlternative
    options: tuple[CrossingOption, ...]


@dataclass(frozen=True, slots=True)
class CoupledObservation:
    """Whole-configuration model output for a mandatory event and case.

    Coverage includes all interacting structures, overflow and bypass paths,
    relevant receptors and the required spatial and temporal model domain.
    Observations are closed intervals in the units of their approved criteria.
    """

    configuration: CoupledConfiguration
    event: CoupledEvent
    model: RevisionRef
    result: RevisionRef
    coverage: Coverage
    completed: bool
    qa_passed: bool
    observations: tuple[Observation, ...]


@dataclass(frozen=True, slots=True)
class CoupledReview:
    """Paired event output and independent approval of the exact result."""

    current: CoupledObservation
    approval: RevisionRef | None
    approved: CoupledObservation | None


@dataclass(frozen=True, slots=True)
class CapitalEvidence:
    """Independent required charge inventory and actual plan for one configuration."""

    configuration: CoupledConfiguration
    inventory: RevisionRef
    charges: tuple[ChargeKey, ...]
    plan: FixedPlan


@dataclass(frozen=True, slots=True)
class ConfigurationEvidence:
    """Current independently checked hard outcomes and optional model and cost evidence.

    The revision identifies the independently audited configuration in project
    records. Hard checks and any capital plan use this revision as their plan.
    """

    configuration: CoupledConfiguration
    ref: RevisionRef
    checks: tuple[HardCheck, ...]
    events: tuple[CoupledReview, ...]
    capital: CapitalEvidence | None = None


@dataclass(frozen=True, slots=True)
class EventTrial:
    """An event's current review, independent limit replay and disposition."""

    event: CoupledEvent
    status: RuleStatus
    issue: str | None
    review: CoupledReview | None = None
    report: Report | None = None


@dataclass(frozen=True, slots=True)
class ConfigurationTrial:
    """Audit trail for one attempted alternative and installed assignment."""

    configuration: CoupledConfiguration
    status: RuleStatus
    evidence: ConfigurationEvidence | None
    events: tuple[EventTrial, ...]
    pricing: PricingResult | None
    capex: ValueRange | None
    issues: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CoupledSelection:
    """Ranked screening evidence over the attempted finite catalogue."""

    total_configurations: int
    stop: Stop
    trials: tuple[ConfigurationTrial, ...]
    contenders: tuple[CoupledConfiguration, ...]
    selected: CoupledConfiguration | None

    @property
    def all_failed(self) -> bool:
        """Return whether every declared configuration has a proven hard failure."""
        return self.stop is Stop.COMPLETE and all(row.status is RuleStatus.FAIL for row in self.trials)


def _project(project: str, *refs: RevisionRef) -> None:
    if any(type(ref) is not RevisionRef or ref.project_id != project for ref in refs):
        raise ValueError("Expected current revision references in the comparison project")


def _unique(project: str, refs: tuple[RevisionRef, ...]) -> None:
    _project(project, *refs)
    if not refs or len({ref.entity_id for ref in refs}) != len(refs):
        raise ValueError("Expected a nonempty inventory of distinct revision identities")


def _validate(scope: CoupledScope, alternatives: tuple[AlignmentAlternative, ...], book: RateBook) -> int:
    project = scope.ref.project_id
    _project(project, scope.ref, scope.scenario, scope.stage, scope.rate_book, scope.cost_scope)
    if scope.rate_book != book.revision:
        raise ValueError("Stale comparison rate book")
    if any(type(items) is not tuple for items in (scope.hard_rules, scope.events, scope.capital_stages, alternatives)):
        raise ValueError("Expected immutable rule, case and alignment inventories")
    _unique(project, scope.hard_rules)
    _unique(project, scope.capital_stages or (scope.stage,))
    _unique(project, tuple(event.case for event in scope.events))
    bases: dict[RevisionRef, DesignBasis] = {}
    criteria: dict[RevisionRef, Criterion] = {}
    departures: dict[RevisionRef, Departure] = {}
    for event in scope.events:
        basis = event.criteria
        _project(project, event.event, event.case, event.boundary, event.model_basis, basis.ref)
        if not any(
            rule.asset == AssetKind.ROAD.value and rule.severity is Severity.HARD for rule in event.criteria.rules
        ):
            raise ValueError("Require applicable road hard criteria for every case")
        for rule in basis.rules:
            if criteria.setdefault(rule.ref, rule) != rule:
                raise ValueError("Conflicting criterion definitions at one revision")
        for departure in basis.departures:
            if departures.setdefault(departure.ref, departure) != departure:
                raise ValueError("Conflicting departure definitions at one revision")
        if bases.setdefault(basis.ref, basis) != basis:
            raise ValueError("Conflicting design basis definitions at one revision")
    _unique(project, tuple(alt.ref for alt in alternatives))
    datum = alternatives[0].vertical_datum
    validate_identifier(datum)
    definitions: dict[RevisionRef, CrossingOption] = {}
    total = 0
    for alt in alternatives:
        _project(project, alt.alignment, alt.profile, alt.terrain, alt.formation, alt.crossing_inventory)
        if alt.vertical_datum != datum:
            raise ValueError("Expected a common comparison vertical datum")
        if type(alt.catalogues) is not tuple or type(alt.required_crossings) is not tuple:
            raise ValueError("Expected immutable crossing inventories")
        required = set(alt.required_crossings)
        provided = {catalogue.crossing for catalogue in alt.catalogues}
        if (
            not required
            or len(required) != len(alt.required_crossings)
            or len(provided) != len(alt.catalogues)
            or required != provided
        ):
            raise ValueError("Missing, extra or repeated crossing occurrence")
        installed_at: dict[str, CrossingKey] = {}
        for catalogue in alt.catalogues:
            key = catalogue.crossing
            _project(project, key.graph, key.alignment, key.reach)
            if key.alignment != alt.alignment or type(key.ordinal) is not int or key.ordinal < 0:
                raise ValueError("Stale or invalid crossing occurrence")
            if type(catalogue.options) is not tuple:
                raise ValueError("Expected immutable crossing options")
            _unique(project, tuple(option.ref for option in catalogue.options))
            for option in catalogue.options:
                if definitions.setdefault(option.ref, option) != option:
                    raise ValueError("Conflicting installed designs at one option revision")
                if type(option.culverts) is not tuple or (not option.culverts and option.floodway is None):
                    raise ValueError("Require explicit installed culverts or floodway")
                structures = option.culverts if option.floodway is None else (*option.culverts, option.floodway)
                _unique(project, structures)
                for structure in structures:
                    if installed_at.setdefault(structure.entity_id, key) != key:
                        raise ValueError("Installed structure identity is assigned to multiple crossings")
        total += prod(len(catalogue.options) for catalogue in alt.catalogues)
    return total


def _enumerate(scope: CoupledScope, alternatives: tuple[AlignmentAlternative, ...]) -> Iterator[CoupledConfiguration]:
    for alternative in alternatives:
        for options in product(*(catalogue.options for catalogue in alternative.catalogues)):
            yield CoupledConfiguration(scope, alternative, options)


def _event_trial(
    config: CoupledConfiguration, event: CoupledEvent, review: CoupledReview | None, as_of: date
) -> EventTrial:
    if review is None:
        return EventTrial(event, RuleStatus.UNVERIFIED, "MISSING_EVENT")
    obs = review.current
    project = config.scope.ref.project_id
    _project(project, obs.model, obs.result)
    if obs.configuration != config or obs.event != event:
        return EventTrial(event, RuleStatus.UNVERIFIED, "STALE_EVENT_BINDING", review)
    if review.approval is None or review.approved is None:
        return EventTrial(event, RuleStatus.UNVERIFIED, "MISSING_EVENT_REVIEW", review)
    _project(project, review.approval)
    if review.approved != obs:
        return EventTrial(event, RuleStatus.UNVERIFIED, "STALE_EVENT_REVIEW", review)
    if obs.completed is not True or obs.qa_passed is not True or obs.coverage is not Coverage.COMPLETE:
        return EventTrial(event, RuleStatus.UNVERIFIED, "INCOMPLETE_OR_UNSUITABLE_MODEL", review)
    local = Scope(
        config.alternative.ref,
        config.scope.scenario,
        config.scope.stage.entity_id,
        event.case.entity_id,
        AssetKind.ROAD.value,
    )
    if any(item.scope != local or item.evidence != obs.result for item in obs.observations):
        return EventTrial(event, RuleStatus.UNVERIFIED, "STALE_EVENT_MEASUREMENT", review)
    report = event.criteria.assess(local, as_of, obs.observations)
    if report.conflicts:
        return EventTrial(event, RuleStatus.UNVERIFIED, "CONFLICTING_EVENT_CRITERIA", review, report)
    statuses = tuple(
        item.effective.status
        for item in report.results
        if item.rule.asset == AssetKind.ROAD.value and item.rule.severity is Severity.HARD
    )
    if RuleStatus.FAIL in statuses:
        return EventTrial(event, RuleStatus.FAIL, "EVENT_HARD_LIMIT", review, report)
    if all(status is RuleStatus.PASS for status in statuses):
        return EventTrial(event, RuleStatus.PASS, None, review, report)
    return EventTrial(event, RuleStatus.UNVERIFIED, "UNRESOLVED_EVENT_CRITERIA", review, report)


def _capital(
    config: CoupledConfiguration, evidence: ConfigurationEvidence, book: RateBook
) -> tuple[PricingResult | None, str | None]:
    capital = evidence.capital
    if capital is None:
        return None, "MISSING_CAPEX"
    scope = config.scope
    plan = capital.plan
    stages = set(scope.capital_stages or (scope.stage,))
    _project(scope.ref.project_id, capital.inventory)
    if (
        capital.configuration != config
        or plan.revision != evidence.ref
        or plan.scenario != scope.scenario
        or plan.scope_evidence != scope.cost_scope
        or plan.required_rules != scope.hard_rules
        or plan.hard_checks != evidence.checks
        or any(charge.key.stage not in stages for charge in plan.charges)
    ):
        return None, "STALE_CAPEX_BINDING"
    if (
        plan.ledgers != (Ledger.CAPEX,)
        or type(capital.charges) is not tuple
        or not capital.charges
        or len(capital.charges) != len(plan.charges)
        or set(capital.charges) != {charge.key for charge in plan.charges}
    ):
        return None, "INCOMPLETE_OR_INCOMPARABLE_CAPEX_SCOPE"
    pricing = price_plan(plan, book)
    if not any(row.ledger is Ledger.CAPEX and row.total is not None for row in pricing.ledgers):
        return pricing, "UNPRICED_CAPEX"
    return pricing, None


def _assess(
    config: CoupledConfiguration, evidence: ConfigurationEvidence | None, book: RateBook, as_of: date
) -> ConfigurationTrial:
    if evidence is None or evidence.configuration != config:
        issue = "MISSING_CONFIGURATION_EVIDENCE" if evidence is None else "STALE_CONFIGURATION_EVIDENCE"
        return ConfigurationTrial(config, RuleStatus.UNVERIFIED, evidence, (), None, None, (issue,))
    scope = config.scope
    _project(scope.ref.project_id, evidence.ref)
    if type(evidence.checks) is not tuple or type(evidence.events) is not tuple:
        raise ValueError("Expected immutable whole-configuration hard checks and event evidence")
    checks = {check.rule: check.status for check in evidence.checks}
    if len(checks) != len(evidence.checks) or any(
        check.plan != evidence.ref or check.rule not in scope.hard_rules for check in evidence.checks
    ):
        raise ValueError("Unexpected, duplicate or stale configuration hard check")
    statuses = tuple(checks.get(rule, RuleStatus.UNVERIFIED) for rule in scope.hard_rules)
    issues: list[str] = []
    if RuleStatus.FAIL in statuses:
        issues.append("CONFIGURATION_HARD_FAILURE")
    elif any(status is not RuleStatus.PASS for status in statuses):
        issues.append("UNRESOLVED_CONFIGURATION_HARD_CHECKS")
    reviews = {review.current.event.case.entity_id: review for review in evidence.events}
    if len(reviews) != len(evidence.events) or set(reviews).difference(event.case.entity_id for event in scope.events):
        raise ValueError("Unexpected or duplicate coupled case evidence")
    rows = tuple(_event_trial(config, event, reviews.get(event.case.entity_id), as_of) for event in scope.events)
    issues.extend(row.issue for row in rows if row.issue is not None)
    pricing, issue = _capital(config, evidence, book)
    if issue is not None:
        issues.append(issue)
    capex = None if pricing is None else next(row.total for row in pricing.ledgers if row.ledger is Ledger.CAPEX)
    if RuleStatus.FAIL in statuses or any(row.status is RuleStatus.FAIL for row in rows):
        status = RuleStatus.FAIL
    elif issues:
        status = RuleStatus.UNVERIFIED
    else:
        status = RuleStatus.PASS
    return ConfigurationTrial(config, status, evidence, rows, pricing, capex, tuple(issues))


def select_coupled_crossings(
    scope: CoupledScope,
    alternatives: tuple[AlignmentAlternative, ...],
    assess: Callable[[CoupledConfiguration], ConfigurationEvidence | None],
    book: RateBook,
    as_of: date,
    *,
    budget: int,
) -> CoupledSelection:
    """Enumerate assignments and select a proven finite-catalogue CAPEX minimum.

    Parameters
    ----------
    scope, alternatives
        Independently issued mandatory comparison cases, gates and complete
        finite catalogues. Enumerate each alternative and its installed options
        in declaration order. Stage and vertical datum are common to the scan.
    assess
        Resolve fresh evidence on the whole assignment, including reviewed
        model output and other applicable hard checks. Return None for an
        unresolved configuration. Isolated results cannot replace coupled runs.
    book, as_of
        Common CAPEX rate book and criteria assessment date.
    budget
        Positive maximum number of configuration assessments, including gaps and
        failures. Counting catalogue combinations does not consume this budget.

    Returns
    -------
    CoupledSelection
        Attempted rows and verified provisional contenders. Missing evidence,
        incomplete enumeration and overlapping or tied prices withhold selection.
    """
    if type(budget) is not int or budget <= 0 or type(as_of) is not date:
        raise ValueError("Expected a positive configuration budget and an assessment date")
    total = _validate(scope, alternatives, book)
    audit_refs: set[RevisionRef] = set()
    result_refs: dict[RevisionRef, CoupledObservation] = {}
    rows: list[ConfigurationTrial] = []
    for config in islice(_enumerate(scope, alternatives), min(total, budget)):
        row = _assess(config, assess(config), book, as_of)
        if row.evidence is not None and row.evidence.configuration == config:
            ref = row.evidence.ref
            if ref in audit_refs:
                raise ValueError("Configuration evidence revision is assigned to multiple configurations")
            audit_refs.add(ref)
        for event in row.events:
            if event.review is not None:
                obs = event.review.current
                if (
                    obs.configuration == config
                    and obs.event == event.event
                    and result_refs.setdefault(obs.result, obs) != obs
                ):
                    raise ValueError("Conflicting coupled model outputs at one result revision")
        rows.append(row)
    trials = tuple(rows)
    priced = tuple(
        (row.configuration, row.capex) for row in trials if row.status is RuleStatus.PASS and row.capex is not None
    )
    upper = min((amount.high for _, amount in priced), default=None)
    contenders = tuple(config for config, amount in priced if upper is not None and amount.low <= upper)
    stop = Stop.COMPLETE if len(trials) == total else Stop.CAPPED
    complete = stop is Stop.COMPLETE and all(row.status is not RuleStatus.UNVERIFIED for row in trials)
    return CoupledSelection(
        total, stop, trials, contenders, contenders[0] if complete and len(contenders) == 1 else None
    )
