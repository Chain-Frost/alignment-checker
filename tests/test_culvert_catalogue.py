"""Synthetic stock and schedule controls for concrete culverts."""

from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext

import pytest
from corridor_control import ref
from test_culvert_screen import HIGH, SITE

from alignment_checker.contracts import RuleStatus
from alignment_checker.culvert_catalogue import Installation, StockItem, generate_installations
from alignment_checker.culvert_screen import screen_culverts
from alignment_checker.pricing import (
    CarbonBasis,
    FinancialBasis,
    Ledger,
    MeasureUnit,
    Rate,
    RateBook,
    Rounding,
    RoundingPolicy,
    ValueRange,
)

STAGE = ref("construction")
ROUNDING = RoundingPolicy(2, Rounding.HALF_EVEN)
PIPE = StockItem(ref("P900"), "pipe", 900, 900, 0.013, 1, "pipe", "ends")
BOX = StockItem(ref("B1200"), "box", 1200, 900, 0.013, 1, "box", "ends")
TWIN = replace(PIPE, ref=ref("P900x2"), count=2)


def rate(scope: str, unit: MeasureUnit, value: int) -> Rate:
    """Give each synthetic rate an independent inclusion and source."""
    return Rate(Ledger.CAPEX, STAGE, scope, unit, None, None, ValueRange.exact(Decimal(value)), (scope,), ref(scope))


BOOK = RateBook(
    ref("costs"),
    FinancialBasis("AUD", date(2027, 1, 1), "ex tax", "base", ROUNDING),
    CarbonBasis(ref("method"), "construction", "build", ROUNDING),
    (rate("pipe", MeasureUnit.M, 100), rate("box", MeasureUnit.M, 150), rate("ends", MeasureUnit.COUNT, 500)),
)


def _generate(book: RateBook = BOOK, length: float = 40) -> tuple[Installation, ...]:
    return generate_installations(
        SITE,
        (PIPE, BOX, TWIN),
        layout=ref("layout"),
        stage=STAGE,
        book=book,
        length_m=length,
        inlet_invert_m=10,
        outlet_invert_m=9.5,
    )


def test_installed() -> None:
    """Charge ends once even for a pair, then solve the actual generated definitions."""
    rows = _generate()
    assert [r.cost for r in rows] == [ValueRange.exact(Decimal(c)) for c in (4500, 6500, 8500)]
    assert all(not r.pricing.eligible for r in rows)
    results = screen_culverts(SITE, (HIGH,), tuple(r.option for r in rows))
    assert [r.status for r in results] == [RuleStatus.FAIL, RuleStatus.PASS, RuleStatus.UNVERIFIED]
    assert "representative_barrel_equal_flow" in results[-1].events[0].diagnostics


def test_unpriced_and_range() -> None:
    """Propagate missing rates and preserve independent decimal rate bounds."""
    assert _generate(replace(BOOK, rates=BOOK.rates[:-1]))[0].cost is None
    pipe = replace(BOOK.rates[0], value=ValueRange(Decimal(90), Decimal(100), Decimal(110)))
    with localcontext() as ctx:
        ctx.prec = 2
        row = _generate(replace(BOOK, rates=(pipe, *BOOK.rates[1:])), 40.25)[2]
    assert row.cost == ValueRange(Decimal(7745), Decimal(8550), Decimal(9355))


def test_conflicting_rates() -> None:
    """Reject duplicate inclusions, invalid dimensions and adverse grades."""
    with pytest.raises(ValueError, match="Overlapping"):
        _generate(replace(BOOK, rates=(*BOOK.rates[:2], replace(BOOK.rates[-1], components=("pipe",)))))
    with pytest.raises(ValueError, match="equal"):
        replace(PIPE, rise_mm=1200)
    with pytest.raises(ValueError, match="positive"):
        replace(BOX, count=True)
    with pytest.raises(ValueError, match="descending"):
        generate_installations(
            SITE,
            (PIPE,),
            layout=ref("layout"),
            stage=STAGE,
            book=BOOK,
            length_m=30,
            inlet_invert_m=9,
            outlet_invert_m=10,
        )


def test_stale_levels() -> None:
    """Changing the profile or resolved formation invalidates a generated installation."""
    box = _generate()[1].option
    for site in (
        replace(SITE, profile=ref("higher")),
        replace(SITE, formation=ref("other")),
        replace(SITE, levels_m=SITE.levels_m[:1]),
    ):
        with pytest.raises(ValueError, match="Stale generated"):
            screen_culverts(site, (HIGH,), (box,))
