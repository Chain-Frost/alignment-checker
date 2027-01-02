"""Cross-package inventory, physical ownership and final rounding controls."""

from dataclasses import replace
from decimal import Decimal

import pytest
from test_pricing import _book, _charge, _plan, _rate, _ref  # pyright: ignore[reportPrivateUsage]

from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor_capex import CapitalPackage, CorridorCapital, price_corridor
from alignment_checker.pricing import FixedPlan, MeasureUnit, RateBook

ROAD = _charge("road", MeasureUnit.M, "1")
PIPE = _charge("pipe", MeasureUnit.COUNT, "1")
BOOK = _book(_rate(ROAD, "1.005", "road"), _rate(PIPE, "2.005", "pipe"))
FIRST = _plan(ROAD)
SECOND = replace(
    _plan(PIPE),
    revision=_ref("pipe-plan"),
    hard_checks=(replace(FIRST.hard_checks[0], plan=_ref("pipe-plan")),),
)
INVENTORY = tuple(
    CapitalPackage(p.revision, p.scope_evidence, tuple(c.key for c in p.charges), p.required_rules)
    for p in (FIRST, SECOND)
)


def _price(*plans: FixedPlan, book: RateBook = BOOK) -> CorridorCapital:
    return price_corridor(_ref("all"), FIRST.scenario, _ref("coverage"), INVENTORY, plans, book)


def test_round_once() -> None:
    """Half-even package amounts lose one cent if independently rounded and added."""
    total = _price(SECOND, FIRST).combined
    assert total.eligible
    value = total.ledgers[0].total
    assert value is not None
    assert value.central == Decimal("3.01")
    assert not _price(FIRST, SECOND, book=_book(BOOK.rates[0])).combined.eligible
    assert not _price(FIRST, replace(SECOND, hard_checks=())).combined.eligible
    failed = replace(SECOND.hard_checks[0], status=RuleStatus.FAIL)
    assert _price(FIRST, replace(SECOND, hard_checks=(failed,))).combined.feasibility is RuleStatus.FAIL


def test_reconcile() -> None:
    """Missing, repeated, stale and overlapping work must be refused."""
    for plans in ((FIRST,), (FIRST, FIRST), (FIRST, replace(SECOND, scenario=_ref("other")))):
        with pytest.raises(ValueError, match="package"):
            _price(*plans)
    duplicate = replace(SECOND, charges=(ROAD,))
    same = replace(INVENTORY[1], charges=(ROAD.key,))
    with pytest.raises(ValueError, match="Overlapping"):
        price_corridor(_ref("all"), FIRST.scenario, _ref("coverage"), (INVENTORY[0], same), (FIRST, duplicate), BOOK)
