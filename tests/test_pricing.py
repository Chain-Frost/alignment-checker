"""Synthetic fixed-plan arithmetic, provenance and acceptance controls."""

from dataclasses import replace
from datetime import date
from decimal import ROUND_DOWN, Decimal, localcontext

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.pricing import (
    CarbonBasis,
    Charge,
    ChargeKey,
    ChargeSupport,
    FinancialBasis,
    FixedPlan,
    HardCheck,
    Ledger,
    MeasureUnit,
    PricingGap,
    Rate,
    RateBook,
    Rounding,
    RoundingPolicy,
    ValueRange,
    check_maximum,
    fixed_plan_delta,
    price_plan,
)
from alignment_checker.stationing import StationBranch, StationMap


def _ref(name: str, revision: str = "1") -> RevisionRef:
    return RevisionRef("synthetic", name, revision)


def _exact(value: str) -> ValueRange:
    return ValueRange.exact(Decimal(value))


_PLAN = _ref("fixed-plan")
_RULE = _ref("capacity-rule")
_STAGE = _ref("construction-stage")
_EVIDENCE = _ref("assessment")
_MATERIAL = _ref("suitable-A")
_ROAD = _ref("road")
_FRAME = _ref("frame")
_CENTS = RoundingPolicy(2, Rounding.HALF_EVEN)


def _charge(
    name: str,
    units: MeasureUnit,
    quantity: str,
    *,
    state: str | None = None,
    ledger: Ledger = Ledger.CAPEX,
    material: RevisionRef = _MATERIAL,
) -> Charge:
    key = ChargeKey(_ref("physical-work"), _STAGE, _ref(name), name, ledger, units, material if state else None, state)
    return Charge(key, _exact(quantity), _EVIDENCE, RuleStatus.PASS)


def _rate(charge: Charge, amount: str, *components: str) -> Rate:
    key = charge.key
    return Rate(
        key.ledger, key.stage, key.scope, key.unit, key.material, key.state, _exact(amount), components, _ref("quote")
    )


def _plan(*charges: Charge) -> FixedPlan:
    return FixedPlan(
        _PLAN,
        _ref("scenario"),
        _ref("pricing-scope"),
        tuple(dict.fromkeys(charge.key.ledger for charge in charges)),
        charges,
        (_RULE,),
        (HardCheck(_PLAN, _RULE, RuleStatus.PASS, _EVIDENCE),),
    )


def _book(*rates: Rate) -> RateBook:
    return RateBook(
        _ref("rate-book"),
        FinancialBasis(
            "AUD", date(2027, 1, 1), "synthetic excluding tax", "undiscounted fixed-base whole period", _CENTS
        ),
        CarbonBasis(_ref("carbon-method"), "project-specified boundary", "construction and one operating year", _CENTS),
        rates,
    )


def _support(start: float, end: float) -> ChargeSupport:
    return ChargeSupport(EngineeringLocation(_ROAD, _FRAME, start), EngineeringLocation(_ROAD, _FRAME, end))


def test_adr_fixed_plan_repricing_and_separate_ledgers() -> None:
    """Replay the ADR's 500 dry t·km and 110 compacted m³ with different rates."""
    site_haul = _charge("site-haul", MeasureUnit.DRY_T_KM, "400", state="loose")
    pit_haul = _charge("pit-haul", MeasureUnit.DRY_T_KM, "100", state="loose")
    fill = _charge("placement", MeasureUnit.M3, "110", state="compacted")
    operation = _charge("operating-hours", MeasureUnit.HOUR, "4", ledger=Ledger.OPEX)
    carbon = replace(fill, key=replace(fill.key, ledger=Ledger.CARBON))
    plan = _plan(site_haul, pit_haul, fill, operation, carbon)
    book = _book(
        _rate(site_haul, "2.00", "haul"),
        _rate(pit_haul, "2.00", "haul"),
        _rate(fill, "6.00", "placement"),
        _rate(operation, "5.00", "operating"),
        _rate(carbon, "0.50", "placement"),
    )
    revised_book = replace(
        book,
        revision=_ref("rate-book", "2"),
        rates=(_rate(site_haul, "2.50", "haul"), _rate(pit_haul, "2.50", "haul"), *book.rates[2:]),
    )
    baseline = price_plan(plan, book)
    revised = price_plan(plan, revised_book)
    assert baseline.plan is revised.plan is plan
    assert baseline.eligible
    assert revised.eligible
    assert [ledger.total for ledger in baseline.ledgers] == [_exact("1660.00"), _exact("20.00"), _exact("55.00")]
    assert [ledger.unit for ledger in revised.ledgers] == ["AUD", "AUD", "kgCO2e"]
    assert revised.ledgers[0].total == _exact("1910.00")
    assert fixed_plan_delta(baseline, revised, Ledger.CAPEX) == Decimal("250.00")
    assert fixed_plan_delta(baseline, revised, Ledger.OPEX) == Decimal("0.00")
    assert fixed_plan_delta(revised, baseline, Ledger.CAPEX) == Decimal("-250.00")
    reused_revision = price_plan(plan, replace(revised_book, revision=book.revision))
    with pytest.raises(ValueError, match="share an immutable revision"):
        fixed_plan_delta(baseline, reused_revision, Ledger.CAPEX)
    changed_inclusions = replace(
        revised_book, rates=(_rate(site_haul, "2.50", "haul", "loading"), *revised_book.rates[1:])
    )
    with pytest.raises(ValueError, match="same accounting inclusions"):
        fixed_plan_delta(baseline, price_plan(plan, changed_inclusions), Ledger.CAPEX)
    reordered = replace(
        changed_inclusions,
        revision=_ref("rate-book", "3"),
        rates=(replace(changed_inclusions.rates[0], components=("loading", "haul")), *changed_inclusions.rates[1:]),
    )
    assert fixed_plan_delta(price_plan(plan, changed_inclusions), price_plan(plan, reordered), Ledger.CAPEX) == 0
    changed_basis = replace(revised_book, financial=replace(book.financial, base_date=date(2027, 2, 1)))
    with pytest.raises(ValueError, match="matching valuation bases"):
        fixed_plan_delta(baseline, price_plan(plan, changed_basis), Ledger.CAPEX)
    with pytest.raises(ValueError, match="same fixed plan"):
        fixed_plan_delta(baseline, price_plan(replace(plan, scenario=_ref("different")), book), Ledger.CAPEX)


def test_corridor_placed_scopes_and_repeated_display_stations() -> None:
    """Value the corridor acceptance quantities while retaining both crossing locations."""
    stations = StationMap(_ROAD, _FRAME, (StationBranch("back", 0, 50, 0), StationBranch("ahead", 50, 100, 40)))
    first, second = stations.inverse(45)
    support = ChargeSupport(first.location, second.location)
    fill = _charge("compacted-fill", MeasureUnit.M3, "60", state="compacted")
    layer = _charge("placed-layer", MeasureUnit.M3, "10", state="placed", material=_ref("base"))
    fill = replace(fill, key=replace(fill.key, support=support))
    layer = replace(layer, key=replace(layer.key, event=fill.key.event, support=support))
    crossing = _charge("crossing", MeasureUnit.COUNT, "1")
    crossings = tuple(
        replace(crossing, key=replace(crossing.key, support=ChargeSupport(match.location, match.location)))
        for match in (first, second)
    )
    plan = _plan(fill, layer, *crossings)
    book = _book(_rate(fill, "6", "fill"), _rate(layer, "20", "layer"), _rate(crossing, "3", "crossing"))
    result = price_plan(plan, book)
    assert result.ledgers[0].total == _exact("566.00")
    assert [line.charge.key.support for line in result.ledgers[0].lines] == [
        support,
        support,
        _support(45, 45),
        _support(55, 55),
    ]
    assert {line.charge.key.state for line in result.ledgers[0].lines} == {"compacted", "placed", None}


def test_ranges_and_sum_before_rounding_ignore_ambient_decimal_context() -> None:
    """Use marginal outer bounds, central products and a declared final rounding."""
    a = _charge("a", MeasureUnit.COUNT, "1")
    b = _charge("b", MeasureUnit.COUNT, "1")
    varied = replace(a, quantity=ValueRange(Decimal("1"), Decimal("2"), Decimal("3")))
    rate = replace(_rate(a, "1", "a"), value=ValueRange(Decimal("1.000"), Decimal("1.0025"), Decimal("1.050")))
    plan = _plan(varied, b)
    book = _book(rate, _rate(b, "0.005", "b"))
    with localcontext(prec=1, rounding=ROUND_DOWN):
        ledger = price_plan(plan, book).ledgers[0]
    assert ledger.total == ValueRange(Decimal("1.00"), Decimal("2.01"), Decimal("3.16"))
    assert ledger.lines[0].value == ValueRange(Decimal("1.000"), Decimal("2.0050"), Decimal("3.150"))
    assert ledger.lines[1].value == _exact("0.005")
    half_up = replace(book, financial=replace(book.financial, rounding=RoundingPolicy(2, Rounding.HALF_UP)))
    assert price_plan(plan, half_up).ledgers[0].total == ValueRange(Decimal("1.01"), Decimal("2.01"), Decimal("3.16"))


def test_missing_quantity_rate_and_rule_remain_visible() -> None:
    """Retain multiple gaps and exclude an incomplete ledger from eligibility."""
    a = _charge("a", MeasureUnit.COUNT, "1")
    b = replace(_charge("b", MeasureUnit.COUNT, "5"), quantity=None, evidence=None, status=RuleStatus.UNVERIFIED)
    c = replace(_charge("c", MeasureUnit.COUNT, "2"), status=RuleStatus.UNVERIFIED)
    plan = replace(_plan(a, b, c), hard_checks=(), ledgers=(Ledger.CAPEX, Ledger.OPEX))
    result = price_plan(plan, _book(_rate(a, "0", "a"), _rate(c, "4", "c")))
    capex, opex, carbon = result.ledgers
    assert result.feasibility is RuleStatus.UNVERIFIED
    assert result.missing_rules == (_RULE,)
    assert not result.eligible
    assert (capex.status, opex.status, carbon.status) == (
        RuleStatus.UNVERIFIED,
        RuleStatus.UNVERIFIED,
        RuleStatus.NOT_APPLICABLE,
    )
    assert capex.total is opex.total is carbon.total is None
    assert [line.gaps for line in capex.lines] == [(), (PricingGap.QUANTITY, PricingGap.RATE), (PricingGap.QUANTITY,)]
    assert capex.lines[0].value == _exact("0")
    assert capex.lines[2].charge.quantity == _exact("2")
    with pytest.raises(ValueError, match="complete ledger totals"):
        fixed_plan_delta(result, result, Ledger.CAPEX)


@pytest.mark.parametrize(
    ("observed", "evidence", "status", "excess"),
    [
        ("20", _EVIDENCE, RuleStatus.PASS, "0"),
        ("20.0000000001", _EVIDENCE, RuleStatus.FAIL, "0.0000000001"),
        ("15", _EVIDENCE, RuleStatus.PASS, "0"),
        ("25", _EVIDENCE, RuleStatus.FAIL, "5"),
        ("15", None, RuleStatus.UNVERIFIED, None),
        (None, _EVIDENCE, RuleStatus.UNVERIFIED, None),
    ],
)
def test_capacity_is_independent_of_value(
    observed: str | None, evidence: RevisionRef | None, status: RuleStatus, excess: str | None
) -> None:
    """Preserve each physical check at, below and above a synthetic boundary."""
    charge = _charge("a", MeasureUnit.COUNT, "1")
    check = check_maximum(
        _PLAN,
        _RULE,
        limit=Decimal("20"),
        unit=MeasureUnit.DRY_T,
        observed=None if observed is None else Decimal(observed),
        observed_unit=MeasureUnit.DRY_T,
        evidence=evidence,
    )
    assert check.excess == (None if excess is None else Decimal(excess))
    missing = _ref("required-access")
    plan = replace(_plan(charge), hard_checks=(check,))
    value = price_plan(plan, _book(_rate(charge, "0", "a")))
    assert value.feasibility is status
    assert value.eligible == (status is RuleStatus.PASS)
    assert value.ledgers[0].total == _exact("0.00")
    incomplete = replace(plan, required_rules=(_RULE, missing))
    outcome = price_plan(incomplete, _book(_rate(charge, "0", "a")))
    assert outcome.feasibility is (RuleStatus.FAIL if status is RuleStatus.FAIL else RuleStatus.UNVERIFIED)
    assert outcome.missing_rules == (missing,)


def test_duplicate_ownership_and_inclusions() -> None:
    """Reject shared copies, repeat snapshots and all-in plus component charges."""
    haul = _charge("haul", MeasureUnit.DRY_T_KM, "500", state="loose")
    haul_rate = _rate(haul, "2", "haul")
    repeat = replace(haul, evidence=_ref("second-track-copy"))
    with pytest.raises(ValueError, match="Overlapping charge"):
        _plan(haul, repeat)
    staged = replace(haul, key=replace(haul.key, stage=_ref("second-stage")))
    with pytest.raises(ValueError, match="single physical owner and stage"):
        _plan(haul, staged)
    new_revision = replace(haul, key=replace(haul.key, event=_ref("haul", "2")))
    with pytest.raises(ValueError, match="at one revision"):
        _plan(haul, new_revision)
    material_revision = replace(haul, key=replace(haul.key, material=_ref("suitable-A", "2")))
    with pytest.raises(ValueError, match="one revision for each material"):
        _plan(haul, material_revision)
    another_owner = replace(haul, key=replace(haul.key, owner=_ref("another-owner")))
    with pytest.raises(ValueError, match="single physical owner and stage"):
        _plan(haul, another_owner)
    all_in = replace(haul, key=replace(haul.key, scope="all-in", unit=MeasureUnit.M3, state="bank"))
    with pytest.raises(ValueError, match="Overlapping charge"):
        price_plan(_plan(haul, all_in), _book(haul_rate, _rate(all_in, "5", "excavation", "haul")))
    with pytest.raises(ValueError, match="Duplicate rate"):
        _book(haul_rate, haul_rate)


def test_partial_overlap_and_adjacent_support() -> None:
    """Reject overlapping support and preserve adjacent owned charge partitions."""
    volume = _charge("placed-volume", MeasureUnit.M3, "12", state="compacted")
    first = replace(volume, key=replace(volume.key, support=_support(45, 50)))
    adjacent = replace(volume, key=replace(volume.key, support=_support(50, 55)))
    partial = replace(volume, key=replace(volume.key, support=_support(49, 55), scope="other"))
    book = _book(_rate(volume, "2", "placement"), _rate(partial, "3", "placement"))
    assert price_plan(_plan(first, adjacent), book).ledgers[0].total == _exact("48.00")
    with pytest.raises(ValueError, match="Overlapping charge"):
        price_plan(_plan(first, partial), book)


def test_invalid_evidence_unit_and_numeric_validation() -> None:
    """Reject untyped scales, incompatible bases and unsupported decimal inputs."""
    charge = _charge("placement", MeasureUnit.M3, "110", state="compacted")
    rate = _rate(charge, "6", "placement")
    with pytest.raises(ValueError, match="denominator"):
        price_plan(_plan(charge), _book(replace(rate, unit=MeasureUnit.DRY_T)))
    with pytest.raises(ValueError, match="single physical owner"):
        _plan(charge, replace(charge, key=replace(charge.key, owner=_ref("new-owner"))))
    with pytest.raises(ValueError, match="same project"):
        _plan(replace(charge, evidence=RevisionRef("foreign", "assessment", "1")))
    with pytest.raises(ValueError, match="requires its quantity and source"):
        replace(charge, evidence=None)
    with pytest.raises(ValueError, match="units differ"):
        check_maximum(
            _PLAN,
            _RULE,
            limit=Decimal("1"),
            unit=MeasureUnit.DRY_T,
            observed=Decimal("1"),
            observed_unit=MeasureUnit.M3,
            evidence=_EVIDENCE,
        )
    for invalid in ("NaN", "Infinity", "-1"):
        with pytest.raises(ValueError, match="finite and nonnegative"):
            _exact(invalid)
    with pytest.raises(ValueError, match="supported decimal arithmetic bounds"):
        price_plan(_plan(replace(charge, quantity=_exact("1e8000"))), _book(replace(rate, value=_exact("1e8000"))))
