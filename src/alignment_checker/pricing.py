"""Value explicit fixed-plan charges and retain independent physical constraints."""

from dataclasses import dataclass
from datetime import date
from decimal import (
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    Context,
    Decimal,
    DecimalException,
    Inexact,
    InvalidOperation,
    Overflow,
    localcontext,
)
from enum import StrEnum, auto

from alignment_checker._validation import validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus


class Ledger(StrEnum):
    """Independent accounting categories."""

    CAPEX = auto()
    OPEX = auto()
    CARBON = auto()


class MeasureUnit(StrEnum):
    """Denominator units, with material state specified separately."""

    M = "m"
    M2 = "m2"
    M3 = "m3"
    DRY_T = "dry_t"
    DRY_T_KM = "dry_t_km"
    HOUR = "h"
    COUNT = "count"


class Rounding(StrEnum):
    """Supported final rounding modes."""

    HALF_EVEN = ROUND_HALF_EVEN
    HALF_UP = ROUND_HALF_UP


def _revision(value: object, project: str | None = None) -> None:
    if not isinstance(value, RevisionRef):
        raise TypeError("Expected a revision reference")
    if project is not None and value.project_id != project:
        raise ValueError("Revision references must belong to the same project")


def _nonnegative(value: object) -> None:
    if type(value) is not Decimal:
        raise TypeError("Quantities, amounts and limits must use Decimal")
    if not value.is_finite() or value < 0:
        raise ValueError("Quantities, amounts and limits must be finite and nonnegative")


@dataclass(frozen=True, slots=True)
class ValueRange:
    """An ordered lower, central and upper decimal value."""

    low: Decimal
    central: Decimal
    high: Decimal

    def __post_init__(self) -> None:
        """Validate the nonnegative ordered range."""
        for value in (self.low, self.central, self.high):
            _nonnegative(value)
        if not self.low <= self.central <= self.high:
            raise ValueError("Expected low <= central <= high")

    @classmethod
    def exact(cls, value: Decimal) -> ValueRange:
        """Represent a value with identical endpoints."""
        return cls(value, value, value)


@dataclass(frozen=True, slots=True)
class RoundingPolicy:
    """Round totals once to a decimal power, with exact intermediates."""

    places: int
    mode: Rounding

    def __post_init__(self) -> None:
        """Validate the supported rounding mode and precision."""
        if type(self.places) is not int or type(self.mode) is not Rounding:
            raise TypeError("Expected an integer decimal places and a Rounding mode")
        if not 0 <= self.places <= 18:
            raise ValueError("Supported decimal places range from 0 to 18")


@dataclass(frozen=True, slots=True)
class FinancialBasis:
    """Currency, base date and conventions for supplied common-basis amounts."""

    currency: str
    base_date: date
    price_convention: str
    cash_flow_basis: str
    rounding: RoundingPolicy

    def __post_init__(self) -> None:
        """Validate the declared money basis."""
        validate_identifier(self.currency)
        if len(self.currency) != 3 or not (
            self.currency.isascii() and self.currency.isalpha() and self.currency.isupper()
        ):
            raise ValueError("Currency must be a three-letter uppercase code")
        if type(self.base_date) is not date or type(self.rounding) is not RoundingPolicy:
            raise TypeError("Expected a price base date and a rounding policy")
        validate_identifier(self.price_convention)
        validate_identifier(self.cash_flow_basis)


@dataclass(frozen=True, slots=True)
class CarbonBasis:
    """Versioned CO2e method, assessment boundary and accounting period."""

    method: RevisionRef
    boundary: str
    period: str
    rounding: RoundingPolicy

    def __post_init__(self) -> None:
        """Validate the accounting method, boundary and period."""
        _revision(self.method)
        validate_identifier(self.boundary)
        validate_identifier(self.period)
        if type(self.rounding) is not RoundingPolicy:
            raise TypeError("Expected a carbon rounding policy")


@dataclass(frozen=True, slots=True)
class ChargeSupport:
    """Canonical point or half-open interval on one alignment and frame."""

    start: EngineeringLocation
    end: EngineeringLocation

    def __post_init__(self) -> None:
        """Validate a point or increasing interval in one canonical reference."""
        if type(self.start) is not EngineeringLocation or type(self.end) is not EngineeringLocation:
            raise TypeError("Expected engineering locations for charge support")
        if (self.start.alignment, self.start.spatial_context) != (self.end.alignment, self.end.spatial_context):
            raise ValueError("Charge support must use one alignment and frame")
        if self.start.s_m > self.end.s_m:
            raise ValueError("Charge support must follow increasing canonical station")


@dataclass(frozen=True, slots=True)
class ChargeKey:
    """Owned work-event identity and quantity/rate scope within a fixed plan.

    A missing support denotes the entire event as owned by this work.
    The material-state label is explicit whenever a material is supplied.
    """

    owner: RevisionRef
    stage: RevisionRef
    event: RevisionRef
    scope: str
    ledger: Ledger
    unit: MeasureUnit
    material: RevisionRef | None = None
    state: str | None = None
    support: ChargeSupport | None = None

    def __post_init__(self) -> None:
        """Validate owned scope and measurement identity."""
        _revision(self.owner)
        project = self.owner.project_id
        _revision(self.stage, project)
        _revision(self.event, project)
        _validate_measure(self.ledger, self.scope, self.unit, self.material, self.state)
        if self.material is not None:
            _revision(self.material, project)
        if self.support is not None:
            if type(self.support) is not ChargeSupport:
                raise TypeError("Expected canonical charge support")
            _revision(self.support.start.alignment, project)


def _validate_measure(
    ledger: Ledger, scope: str, unit: MeasureUnit, material: RevisionRef | None, state: str | None
) -> None:
    if type(ledger) is not Ledger or type(unit) is not MeasureUnit:
        raise TypeError("Expected a ledger and denominator unit")
    validate_identifier(scope)
    if (material is None) != (state is None):
        raise ValueError("Material and state must be specified together")
    if state is not None:
        validate_identifier(state)
    if material is None and unit in (MeasureUnit.M3, MeasureUnit.DRY_T, MeasureUnit.DRY_T_KM):
        raise ValueError("Material volume, mass and haul require explicit material and state")


@dataclass(frozen=True, slots=True)
class Charge:
    """Required event charge with quantity and quality evidence.

    A quantity with missing or unverified scope evidence remains visible as
    an unpriced line, even when a measured amount or rate is supplied.
    """

    key: ChargeKey
    quantity: ValueRange | None
    evidence: RevisionRef | None
    status: RuleStatus

    def __post_init__(self) -> None:
        """Validate quantity evidence and required charge applicability."""
        if type(self.key) is not ChargeKey or type(self.status) is not RuleStatus:
            raise TypeError("Expected a charge key and rule status")
        if self.quantity is not None and type(self.quantity) is not ValueRange:
            raise TypeError("Expected a decimal range")
        if self.evidence is not None:
            _revision(self.evidence, self.key.owner.project_id)
        if self.status is RuleStatus.NOT_APPLICABLE:
            raise ValueError("A required charge must be applicable")
        if self.status is RuleStatus.PASS and (self.evidence is None or self.quantity is None):
            raise ValueError("Verified charge requires its quantity and source")


@dataclass(frozen=True, slots=True)
class Rate:
    """Versioned-source rate per declared denominator for one stage and scope.

    Components resolve to stable accounting inclusion IDs within the owned
    event. All-in rates name every covered component.
    """

    ledger: Ledger
    stage: RevisionRef
    scope: str
    unit: MeasureUnit
    material: RevisionRef | None
    state: str | None
    value: ValueRange
    components: tuple[str, ...]
    source: RevisionRef

    def __post_init__(self) -> None:
        """Validate rate source, applicability and inclusion components."""
        _validate_measure(self.ledger, self.scope, self.unit, self.material, self.state)
        _revision(self.stage)
        _revision(self.source, self.stage.project_id)
        if self.material is not None:
            _revision(self.material, self.stage.project_id)
        if type(self.value) is not ValueRange or type(self.components) is not tuple:
            raise TypeError("Expected a rate range and immutable components")
        for component in self.components:
            validate_identifier(component)
        if not self.components or len(set(self.components)) != len(self.components):
            raise ValueError("A rate requires distinct inclusion components")


type _RateKey = tuple[Ledger, RevisionRef, str, RevisionRef | None, str | None]


def _rate_key(record: Rate | ChargeKey) -> _RateKey:
    return record.ledger, record.stage, record.scope, record.material, record.state


@dataclass(frozen=True, slots=True)
class RateBook:
    """Immutable dated/scope-specific rate and factor catalogue."""

    revision: RevisionRef
    financial: FinancialBasis
    carbon: CarbonBasis
    rates: tuple[Rate, ...]

    def __post_init__(self) -> None:
        """Validate the book bases and uniqueness of rate identities."""
        _revision(self.revision)
        if type(self.financial) is not FinancialBasis or type(self.carbon) is not CarbonBasis:
            raise TypeError("Expected financial and carbon bases")
        _revision(self.carbon.method, self.revision.project_id)
        if type(self.rates) is not tuple:
            raise TypeError("Rates must be an immutable tuple")
        for rate in self.rates:
            if type(rate) is not Rate:
                raise TypeError("Expected rate records")
            _revision(rate.stage, self.revision.project_id)
        if len({_rate_key(rate) for rate in self.rates}) != len(self.rates):
            raise ValueError("Duplicate rate in book")


@dataclass(frozen=True, slots=True)
class HardCheck:
    """An applicable or explicitly excluded rule with fixed-plan provenance."""

    plan: RevisionRef
    rule: RevisionRef
    status: RuleStatus
    evidence: RevisionRef | None
    excess: Decimal | None = None
    unit: MeasureUnit | None = None

    def __post_init__(self) -> None:
        """Validate physical rule provenance and any residual."""
        _revision(self.plan)
        _revision(self.rule, self.plan.project_id)
        if type(self.status) is not RuleStatus:
            raise TypeError("Expected a rule status")
        if self.evidence is not None:
            _revision(self.evidence, self.plan.project_id)
        if self.status is not RuleStatus.UNVERIFIED and self.evidence is None:
            raise ValueError("A resolved hard rule requires evidence")
        if self.unit is not None and type(self.unit) is not MeasureUnit:
            raise TypeError("Expected a physical unit")
        if self.excess is not None:
            _nonnegative(self.excess)
            if self.unit is None:
                raise ValueError("A hard-rule residual requires its unit")
            expected = RuleStatus.FAIL if self.excess > 0 else RuleStatus.PASS
            if self.status is not expected:
                raise ValueError("The hard-rule residual must agree with its status")


def check_maximum(
    plan: RevisionRef,
    rule: RevisionRef,
    *,
    limit: Decimal,
    unit: MeasureUnit,
    observed: Decimal | None,
    observed_unit: MeasureUnit,
    evidence: RevisionRef | None,
) -> HardCheck:
    """Check an inclusive upper limit in matching units using supplied evidence."""
    _nonnegative(limit)
    if type(unit) is not MeasureUnit or type(observed_unit) is not MeasureUnit:
        raise TypeError("Expected physical units")
    if unit is not observed_unit:
        raise ValueError("Observation and limit units differ")
    if observed is not None:
        _nonnegative(observed)
    if observed is None or evidence is None:
        return HardCheck(plan, rule, RuleStatus.UNVERIFIED, evidence, unit=unit)
    try:
        with localcontext(_arithmetic()):
            excess = max(Decimal(0), observed - limit)
    except DecimalException as exc:
        raise ValueError("Hard limit residual exceeds the supported decimal arithmetic bounds") from exc
    status = RuleStatus.FAIL if excess > 0 else RuleStatus.PASS
    return HardCheck(plan, rule, status, evidence, excess, unit)


@dataclass(frozen=True, slots=True)
class FixedPlan:
    """An immutable statement of charges, scope and physical rules for a plan.

    The scope evidence identifies the source of the required charge/ledger
    inventory and hard-rule register. An absent required rule stays unknown.
    """

    revision: RevisionRef
    scenario: RevisionRef
    scope_evidence: RevisionRef
    ledgers: tuple[Ledger, ...]
    charges: tuple[Charge, ...]
    required_rules: tuple[RevisionRef, ...]
    hard_checks: tuple[HardCheck, ...]

    def __post_init__(self) -> None:
        """Validate the fixed-plan scope and rule membership."""
        _revision(self.revision)
        project = self.revision.project_id
        _revision(self.scenario, project)
        _revision(self.scope_evidence, project)
        if any(
            type(items) is not tuple for items in (self.ledgers, self.charges, self.required_rules, self.hard_checks)
        ):
            raise TypeError("Expected immutable tuples for the fixed plan")
        if any(type(ledger) is not Ledger for ledger in self.ledgers):
            raise TypeError("Expected ledger members")
        if not self.ledgers or len(set(self.ledgers)) != len(self.ledgers):
            raise ValueError("Expected distinct applicable ledgers")
        for charge in self.charges:
            if type(charge) is not Charge:
                raise TypeError("Expected charge records")
            _revision(charge.key.owner, project)
            if charge.key.ledger not in self.ledgers:
                raise ValueError("Charge belongs to a ledger outside the plan scope")
        _check_ownership([(charge.key, (charge.key.scope,)) for charge in self.charges])
        for rule in self.required_rules:
            _revision(rule, project)
        if len({rule.entity_id for rule in self.required_rules}) != len(self.required_rules):
            raise ValueError("Duplicate required hard rule")
        for check in self.hard_checks:
            if type(check) is not HardCheck:
                raise TypeError("Expected hard-rule records")
            if check.plan != self.revision or check.rule not in self.required_rules:
                raise ValueError("Hard check does not match a required rule on this plan")
        if len({check.rule for check in self.hard_checks}) != len(self.hard_checks):
            raise ValueError("Duplicate hard check")


def _check_ownership(entries: list[tuple[ChargeKey, tuple[str, ...]]]) -> None:
    groups: dict[tuple[RevisionRef, RevisionRef | None, bool, str], list[ChargeSupport | None]] = {}
    events: dict[str, tuple[RevisionRef, RevisionRef, RevisionRef]] = {}
    stages: dict[str, RevisionRef] = {}
    materials: dict[str, RevisionRef] = {}
    for key, components in entries:
        binding = key.event, key.owner, key.stage
        if events.setdefault(key.event.entity_id, binding) != binding:
            raise ValueError("One lifecycle event must have a single physical owner and stage, at one revision")
        if stages.setdefault(key.stage.entity_id, key.stage) != key.stage:
            raise ValueError("A fixed plan must use one revision for each stage")
        if key.material is not None and materials.setdefault(key.material.entity_id, key.material) != key.material:
            raise ValueError("A fixed plan must use one revision for each material")
        for component in components:
            groups.setdefault((key.event, key.material, key.ledger is Ledger.CARBON, component), []).append(key.support)
    for supports in groups.values():
        if len(supports) < 2:
            continue
        canonical = [support for support in supports if support is not None]
        if len(canonical) != len(supports):
            raise ValueError("Overlapping charge coverage within an owned event")
        frames = {(support.start.alignment, support.start.spatial_context) for support in canonical}
        if len(frames) != 1:
            raise ValueError("Cannot reconcile charge coverage across alignment or frame identities")
        canonical.sort(key=lambda support: (support.start.s_m, support.end.s_m))
        previous = canonical[0]
        for current in canonical[1:]:
            if current.start.s_m < previous.end.s_m or current.start.s_m == previous.start.s_m:
                raise ValueError("Overlapping charge coverage within an owned event")
            previous = current


class PricingGap(StrEnum):
    """Reason a required line could not receive a value."""

    QUANTITY = auto()
    RATE = auto()


@dataclass(frozen=True, slots=True)
class PricedLine:
    """Source charge, matched rate and exact unrounded value when available."""

    charge: Charge
    rate: Rate | None
    value: ValueRange | None
    gaps: tuple[PricingGap, ...]


@dataclass(frozen=True, slots=True)
class LedgerResult:
    """One accounting category with explicit value coverage."""

    ledger: Ledger
    unit: str
    status: RuleStatus
    total: ValueRange | None
    lines: tuple[PricedLine, ...]


@dataclass(frozen=True, slots=True)
class PricingResult:
    """Separate ledgers and physical feasibility for one unchanged plan."""

    plan: FixedPlan
    book: RateBook
    feasibility: RuleStatus
    ledgers: tuple[LedgerResult, ...]
    missing_rules: tuple[RevisionRef, ...]

    @property
    def eligible(self) -> bool:
        """Indicate verified physical feasibility and complete in-scope values."""
        return self.feasibility is RuleStatus.PASS and all(
            item.status in (RuleStatus.PASS, RuleStatus.NOT_APPLICABLE) for item in self.ledgers
        )


def _arithmetic() -> Context:
    context = Context(
        prec=50,
        rounding=ROUND_HALF_EVEN,
        Emin=-9999,
        Emax=9999,
        capitals=1,
        clamp=0,
        flags=[],
        traps=[Inexact, InvalidOperation, Overflow],
    )
    return context


def _price_line(charge: Charge, rate: Rate | None) -> PricedLine:
    if rate is not None and rate.unit is not charge.key.unit:
        raise ValueError(f"Incompatible denominator unit for {charge.key.scope}")
    gaps: list[PricingGap] = []
    if charge.status is not RuleStatus.PASS or charge.quantity is None:
        gaps.append(PricingGap.QUANTITY)
    if rate is None:
        gaps.append(PricingGap.RATE)
    value = None
    if not gaps and charge.quantity is not None and rate is not None:
        quantity = charge.quantity
        value = ValueRange(
            quantity.low * rate.value.low,
            quantity.central * rate.value.central,
            quantity.high * rate.value.high,
        )
    return PricedLine(charge, rate, value, tuple(gaps))


def _ledger_result(plan: FixedPlan, book: RateBook, ledger: Ledger, lines: tuple[PricedLine, ...]) -> LedgerResult:
    unit, rounding = (
        ("kgCO2e", book.carbon.rounding)
        if ledger is Ledger.CARBON
        else (book.financial.currency, book.financial.rounding)
    )
    if ledger not in plan.ledgers:
        return LedgerResult(ledger, unit, RuleStatus.NOT_APPLICABLE, None, lines)
    values = [line.value for line in lines if line.value is not None]
    if not lines or len(values) != len(lines):
        return LedgerResult(ledger, unit, RuleStatus.UNVERIFIED, None, lines)
    low = sum((value.low for value in values), Decimal(0))
    central = sum((value.central for value in values), Decimal(0))
    high = sum((value.high for value in values), Decimal(0))
    with localcontext() as context:
        context.traps[Inexact] = False
        quantum = Decimal((0, (1,), -rounding.places))
        total = ValueRange(*(value.quantize(quantum, rounding=rounding.mode) for value in (low, central, high)))
    return LedgerResult(ledger, unit, RuleStatus.PASS, total, lines)


def price_plan(plan: FixedPlan, book: RateBook) -> PricingResult:
    """Value a fixed physical plan once, without remeasurement or ranking.

    Returns
    -------
    PricingResult
        A value ledger per category, source records and physical feasibility.
        A monetary or carbon result can coexist with a failed physical rule.
    """
    if type(plan) is not FixedPlan or type(book) is not RateBook:
        raise TypeError("Expected a fixed plan and a rate book")
    _revision(book.revision, plan.revision.project_id)
    rates = {_rate_key(rate): rate for rate in book.rates}
    lines_by_ledger: dict[Ledger, list[PricedLine]] = {ledger: [] for ledger in Ledger}
    inclusions: list[tuple[ChargeKey, tuple[str, ...]]] = []
    try:
        with localcontext(_arithmetic()):
            for charge in plan.charges:
                line = _price_line(charge, rates.get(_rate_key(charge.key)))
                lines_by_ledger[charge.key.ledger].append(line)
                if line.rate is not None:
                    inclusions.append((charge.key, line.rate.components))
            _check_ownership(inclusions)
            ledgers = tuple(_ledger_result(plan, book, ledger, tuple(lines_by_ledger[ledger])) for ledger in Ledger)
    except DecimalException as exc:
        raise ValueError("Valuation exceeds the supported decimal arithmetic bounds") from exc
    checks = {check.rule: check.status for check in plan.hard_checks}
    missing = tuple(rule for rule in plan.required_rules if rule not in checks)
    statuses = checks.values()
    if RuleStatus.FAIL in statuses:
        feasibility = RuleStatus.FAIL
    elif missing or RuleStatus.UNVERIFIED in statuses or RuleStatus.PASS not in statuses:
        feasibility = RuleStatus.UNVERIFIED
    else:
        feasibility = RuleStatus.PASS
    return PricingResult(plan, book, feasibility, ledgers, missing)


def fixed_plan_delta(baseline: PricingResult, revised: PricingResult, ledger: Ledger) -> Decimal:
    """Return the signed change of a complete, same-basis central ledger.

    The two results must retain the same fixed plan, including all physical
    input and constraint evidence, and preserve accounting inclusions.
    This calculation can diagnose sensitivity
    even when the physical plan is ineligible.
    """
    if type(ledger) is not Ledger:
        raise TypeError("Expected a ledger")
    if baseline.plan != revised.plan:
        raise ValueError("Rate sensitivity requires the same fixed plan")
    if baseline.book.revision == revised.book.revision and baseline.book != revised.book:
        raise ValueError("Conflicting rate books share an immutable revision")
    if ledger is Ledger.CARBON:
        same_basis = baseline.book.carbon == revised.book.carbon
    else:
        same_basis = baseline.book.financial == revised.book.financial
    if not same_basis:
        raise ValueError("Rate sensitivity requires matching valuation bases")
    original = next(item for item in baseline.ledgers if item.ledger is ledger)
    updated = next(item for item in revised.ledgers if item.ledger is ledger)
    if original.total is None or updated.total is None:
        raise ValueError("Rate sensitivity requires complete ledger totals")
    for before, after in zip(original.lines, updated.lines, strict=True):
        if before.rate is None or after.rate is None or set(before.rate.components) != set(after.rate.components):
            raise ValueError("Rate sensitivity requires the same accounting inclusions")
    try:
        with localcontext(_arithmetic()):
            return updated.total.central - original.total.central
    except DecimalException as exc:
        raise ValueError("Ledger change exceeds the supported decimal arithmetic bounds") from exc
