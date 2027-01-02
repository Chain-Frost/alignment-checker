"""Finite comparison of straight road grades and installed crossing arrangements."""

from dataclasses import dataclass, replace
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Context, Decimal
from fractions import Fraction as F
from math import inf, nextafter

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, frontier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity
from alignment_checker.crossing_cases import CaseAssessment, ModelCase, RequiredCase, assess_cases
from alignment_checker.culvert_catalogue import Installation, StockItem, generate_installations
from alignment_checker.culvert_geometry import CulvertGeometry, SiteLevel, ToeInvertPolicy, derive_culvert_geometry
from alignment_checker.culvert_screen import DesignFlow
from alignment_checker.events import WitnessScope
from alignment_checker.formation import Coverage, Side
from alignment_checker.pricing import (
    Charge,
    ChargeKey,
    Ledger,
    MeasureUnit,
    PricingResult,
    RateBook,
    ValueRange,
    price_plan,
)
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.survey_daylight import SurveyMesh
from alignment_checker.survey_volumes import GrossMeasures, survey_quantities
from alignment_checker.vertical import GradeLine, ReferenceOffset
from alignment_checker.waterways import CrossingInventory, CrossingOccurrence


@dataclass(frozen=True, slots=True)
class GradeChoice:
    """One explicitly revisioned grade and the independently derived site controls."""

    layout: RevisionRef
    profile: RevisionRef
    grade: GradeLine
    road: ReferenceOffset
    levels: tuple[SiteLevel, ...]


@dataclass(frozen=True, slots=True)
class CrossingStudy:
    """Common basis for all grade and catalogue combinations at one crossing."""

    ref: RevisionRef
    scope: WitnessScope
    mesh: SurveyMesh
    crossing: CrossingOccurrence
    inventory: CrossingInventory
    skew_ds_du: float
    crossfall: float
    invert_policy: ToeInvertPolicy
    position_tolerance_m: float
    angle_tolerance_rad: float
    limits: ProfileLimits
    hydraulic_rule: RevisionRef
    cases: tuple[RequiredCase, ...]
    flows: tuple[DesignFlow, ...]
    items: tuple[StockItem, ...]
    crown_rules: tuple[tuple[RevisionRef, Criterion], ...]
    book: RateBook
    fill_scope: str


@dataclass(frozen=True, slots=True)
class CrossingTrial:
    """Fresh assessment of one grade and one product including rejected options."""

    choice: GradeChoice
    geometry: CulvertGeometry
    installation: Installation
    gross: GrossMeasures
    crown_rule: Criterion
    crown_gap_m: F
    hydraulic: CaseAssessment
    combined: PricingResult
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class CrossingSearch:
    """Frontier over fully evaluated grades and a list of unsupported layouts."""

    scope: Scope
    trials: tuple[CrossingTrial, ...]
    unsupported: tuple[tuple[RevisionRef, str], ...]
    frontier: tuple[RevisionRef, ...]

    @property
    def complete(self) -> bool:
        """Report whether every combination has a decisive screening result."""
        return not self.unsupported and all(
            t.evidence.status(self.scope) is not RuleStatus.UNVERIFIED for t in self.trials
        )


def _range(value: F) -> ValueRange:
    # Outward conversion for repeating fractions. Ledger rounds aggregate
    # prices once at the project's reporting precision.
    def convert(rounding: str) -> Decimal:
        return Context(prec=20, rounding=rounding).divide(Decimal(value.numerator), Decimal(value.denominator))

    return ValueRange(convert(ROUND_FLOOR), convert(ROUND_HALF_EVEN), convert(ROUND_CEILING))


def outward_float(value: F, direction: float) -> float:
    """Enclose an exact objective endpoint toward the supplied infinity."""
    x = float(value)
    if (direction < 0 and x > value) or (direction > 0 and x < value):
        return nextafter(x, direction)
    return x


def _bind(study: CrossingStudy, choice: GradeChoice) -> WitnessScope:
    scope = study.scope
    g = scope.geometry
    p = replace(g.profile, elements=(choice.grade,), level_model=choice.profile, reference_offsets=(choice.road,))
    model = replace(
        scope.model,
        probes=tuple(replace(k, reference=choice.profile) for k in scope.model.probes),
        rules=tuple(replace(r, height_reference=choice.profile) for r in scope.model.rules),
    )
    return replace(scope, geometry=replace(g, profile=p), model=model)


def _prepare(study: CrossingStudy, choice: GradeChoice) -> tuple[CulvertGeometry, GrossMeasures, F, bool]:
    scope = _bind(study, choice)
    geo = derive_culvert_geometry(
        study.crossing,
        scope,
        study.mesh,
        inventory=study.inventory,
        ref=choice.layout,
        formation=scope.model.template.ref,
        skew_ds_du=study.skew_ds_du,
        crossfall=study.crossfall,
        road_reference=choice.road,
        invert_policy=study.invert_policy,
        position_tolerance_m=study.position_tolerance_m,
        angle_tolerance_rad=study.angle_tolerance_rad,
        supplementary_levels=choice.levels,
    )
    selected = {r.side: r.treatment for r in scope.model.rules if r.asset is scope.asset}
    q = survey_quantities(
        scope,
        study.mesh,
        source=choice.layout,
        left=selected[Side.LEFT],
        right=selected[Side.RIGHT],
        crossfall=study.crossfall,
    )
    if q.gross is None or q.gross.cut_m3 != 0:
        raise ValueError("Incomplete or mixed ground outside the fixed fill regime")
    widths = {t.ref: F(t.width_m) for t in scope.model.treatments}

    def gap(u: F) -> F:
        station = F(study.crossing.start.s_m) + u * F(study.skew_ds_du)
        subgrade = F(choice.grade.z_start_m) + F(choice.grade.grade_start_dz_ds) * station + F(study.crossfall) * u
        t = (u - F(geo.inlet.offset_m)) / (F(geo.outlet.offset_m) - F(geo.inlet.offset_m))
        return subgrade - ((1 - t) * F(geo.inlet_invert_m) + t * F(geo.outlet_invert_m))

    minimum = min(gap(widths[selected[Side.LEFT]]), gap(-widths[selected[Side.RIGHT]]))
    return geo, q.gross, minimum, study.limits.accepts(scope.geometry.profile)


def _price(study: CrossingStudy, installation: Installation, gross: GrossMeasures) -> PricingResult:
    plan = installation.pricing.plan
    model = study.scope.model
    key = ChargeKey(
        plan.scope_evidence,
        model.stage,
        plan.revision,
        study.fill_scope,
        Ledger.CAPEX,
        MeasureUnit.M3,
        model.fill.item,
        model.fill.material_state.entity_id,
    )
    bulk = Charge(key, _range(gross.fill_m3), plan.scope_evidence, RuleStatus.PASS)
    return price_plan(replace(plan, charges=(*plan.charges, bulk)), study.book)


def search_crossings(
    study: CrossingStudy, choices: tuple[GradeChoice, ...], models: tuple[ModelCase, ...] = ()
) -> CrossingSearch:
    """Recompute the full finite product and minimise scoped CAPEX and footprint.

    Parameters
    ----------
    study
        Fixed road, terrain, occurrence, event register, rates and stock.
        Each stock item needs one approved minimum internal crown to subgrade
        separation inclusive of the project roof and cover allowances.
    choices
        Explicit grades with unique layout and profile revisions.
    models
        Optional external evidence for the exact generated alternatives.

    Returns
    -------
    CrossingSearch
        Detailed trials, unsupported layouts and a provisional Pareto set
        when any otherwise eligible combination remains unverified.
    """
    if study.inventory.occurrences != (study.crossing,):
        raise ValueError("Require a complete inventory with exactly one crossing")
    return evaluate_site(study, choices, models)


def evaluate_site(
    study: CrossingStudy, choices: tuple[GradeChoice, ...], models: tuple[ModelCase, ...]
) -> CrossingSearch:
    """Assess one registered site, leaving inventory-wide acceptance to the caller."""
    if type(choices) is not tuple or not choices or type(models) is not tuple or type(study.crown_rules) is not tuple:
        raise ValueError("Expected immutable inputs and at least one grade")
    if any(
        len({r.entity_id for r in refs}) != len(choices)
        for refs in (tuple(c.layout for c in choices), tuple(c.profile for c in choices))
    ):
        raise ValueError("Repeated layout or profile")
    if study.inventory.coverage is not Coverage.COMPLETE or study.crossing not in study.inventory.occurrences:
        raise ValueError("Require a complete inventory with the selected crossing")
    if (
        type(study.items) is not tuple
        or not study.items
        or len({i.ref.entity_id for i in study.items}) != len(study.items)
    ):
        raise ValueError("Expected distinct stock arrangements")
    if len({c.road.level_model for c in choices}) != len(choices) or any(
        (c.road.offset_m, c.road.component_id) != (choices[0].road.offset_m, choices[0].road.component_id)
        for c in choices
    ):
        raise ValueError("Require distinct finished road revisions with a common reference mapping")
    if any(p.reference != study.scope.geometry.profile.level_model for p in study.scope.model.probes):
        raise ValueError("Only source subgrade height probes may be rebound")
    base = study.scope.geometry.profile
    sources = {r.level_model: r for r in base.reference_offsets}
    profile_ids = {c.profile for c in choices}
    finished_ids = {c.road.level_model for c in choices}
    if profile_ids.intersection(finished_ids | sources.keys()) or base.level_model in finished_ids:
        raise ValueError("Source and finished levels require separate revisions")
    for choice in choices:
        same_grade = base.elements == (choice.grade,)
        if choice.profile == base.level_model and not same_grade:
            raise ValueError("Changed grade reuses the source subgrade revision")
        old = sources.get(choice.road.level_model)
        if old is not None and (not same_grade or old != choice.road):
            raise ValueError("Changed road surface reuses a registered revision")
    rules = dict(study.crown_rules)
    if len(rules) != len(study.crown_rules) or set(rules) != {item.ref for item in study.items} or not rules:
        raise ValueError("Crown rules must cover the product inventory")
    registered: dict[RevisionRef, Criterion] = {}
    for rule in rules.values():
        if (
            registered.setdefault(rule.ref, rule) != rule
            or rule.metric != "subgrade.internal_crown_gap"
            or rule.unit != "m"
            or rule.asset != "road"
            or rule.direction is not Bound.MINIMUM
            or rule.severity is not Severity.HARD
            or rule.limit < 0
            or rule.ref.project_id != study.ref.project_id
        ):
            raise ValueError("Invalid crown criterion")
    crown_ref = replace(study.ref, entity_id=study.ref.entity_id + "/crown")
    scope = Scope(
        study.ref,
        (study.limits.rule, crown_ref, study.hydraulic_rule),
        (Objective("installed_and_bulk", study.book.financial.currency), Objective("occupied", "m2")),
    )
    trials: list[CrossingTrial] = []
    rejected: list[tuple[RevisionRef, str]] = []
    by_option: dict[RevisionRef, list[ModelCase]] = {}
    for m in models:
        by_option.setdefault(m.option.ref, []).append(m)
    for choice in choices:
        try:
            geo, gross, minimum, within = _prepare(study, choice)
        except ValueError as exc:
            rejected.append((choice.layout, str(exc)))
            continue
        levels = geo.to_crossing_levels()
        installations = generate_installations(
            levels,
            study.items,
            layout=choice.layout,
            stage=study.scope.model.stage,
            book=study.book,
            length_m=geo.length_m,
            inlet_invert_m=geo.inlet_invert_m,
            outlet_invert_m=geo.outlet_invert_m,
        )
        for inst in installations:
            if inst.option.generated_for != levels or inst.pricing.plan.scenario != choice.profile:
                raise ValueError("Stale generated design or cost")
            key = inst.option.ref
            hydraulic = assess_cases(levels, inst.option, study.cases, study.flows, tuple(by_option.pop(key, ())))
            rule = rules[inst.item.ref]
            clearance = minimum - F(inst.item.rise_mm, 1000)
            crown = RuleStatus.PASS if clearance >= F(rule.limit) else RuleStatus.FAIL
            if rule.source.approval is None:
                crown = RuleStatus.UNVERIFIED
            pricing = _price(study, inst, gross)
            cost = next(line.total for line in pricing.ledgers if line.ledger is Ledger.CAPEX)
            checks = (
                (study.limits.rule, RuleStatus.PASS if within else RuleStatus.FAIL),
                (crown_ref, crown),
                (study.hydraulic_rule, hydraulic.status),
            )
            values = (
                ()
                if cost is None
                else (
                    Interval(scope.objectives[0], outward_float(F(cost.low), -inf), outward_float(F(cost.high), inf)),
                    Interval(
                        scope.objectives[1],
                        outward_float(gross.footprint_m2, -inf),
                        outward_float(gross.footprint_m2, inf),
                    ),
                )
            )
            evidence = Evidence(key, study.ref, checks, values)
            trials.append(CrossingTrial(choice, geo, inst, gross, rule, clearance, hydraulic, pricing, evidence))
    if by_option:
        raise ValueError("Unused or stale hydraulic evidence")
    return CrossingSearch(scope, tuple(trials), tuple(rejected), frontier(scope, tuple(t.evidence for t in trials)))
