"""One-sided construction work on a stepped platform."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from corridor_control import STAGE, model_for, ref, round_trip, section_at

from alignment_checker.earthworks import QuantityKey
from alignment_checker.formation import HeightCondition, Side, StationSpan, Transition, TransitionKind
from alignment_checker.geometry import Approach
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
from alignment_checker.recost import Placement, Repriced, WorkBand, reprice_formation
from alignment_checker.sections import SideTransition

ROAD = round_trip()
FILL = QuantityKey(ref("fill"), ref("compacted"), HeightCondition.FILL, False)
BASE = QuantityKey(ref("base"), ref("placed"), HeightCondition.FILL, True)
SCOPES = tuple(
    Placement((ref(rule),), (ref("right"),), key, scope)
    for rule in ("left", "widen")
    for key, scope in ((FILL, rule), (BASE, "layer"))
)
CENTS = RoundingPolicy(2, Rounding.HALF_EVEN)
BOOK = RateBook(
    ref("prices"),
    FinancialBasis("AUD", date(2027, 1, 1), "synthetic", "base", CENTS),
    CarbonBasis(ref("method"), "fixture", "construction", CENTS),
    tuple(
        Rate(
            Ledger.CAPEX,
            STAGE,
            scope,
            MeasureUnit.M3,
            k.item,
            k.state.entity_id,
            ValueRange.exact(Decimal(rate)),
            (scope,),
            ref("source"),
        )
        for k, scope, rate in ((FILL, "left", 2), (FILL, "widen", 3), (BASE, "layer", 4))
    ),
)


def band(start: int, end: int) -> WorkBand:
    """Resolve approach-specific traces, including duplicate boundary stations."""
    return WorkBand(
        ref(f"band-{start}"),
        tuple(
            replace(section_at(ROAD, s, side), trace_ref=ref(f"{start}-{s}"))
            for s, side in ((start, Approach.FROM_HIGHER_S), (end, Approach.FROM_LOWER_S))
        ),
    )


def quote(
    split: int,
    *,
    book: RateBook = BOOK,
    scopes: tuple[Placement, ...] = SCOPES,
    bands: tuple[WorkBand, ...] | None = None,
) -> Repriced:
    """Widen the left side by two metres at the authored transition."""
    model = model_for()
    left, right = model.rules
    fill = model.treatments[0]
    wide = replace(fill, ref=ref("wide"), width_m=4)
    policy = ref("abrupt")
    change = SideTransition(
        Side.LEFT, Transition(ref("change"), fill.ref, wide.ref, split, split, TransitionKind.ABRUPT, policy, None)
    )
    model = replace(
        model,
        rules=(
            replace(left, stations=StationSpan(0, split, False)),
            right,
            replace(left, ref=ref("widen"), treatment=wide.ref, stations=StationSpan(split, 100, True)),
        ),
        treatments=(fill, wide),
        transitions=(change,),
        endpoint_policy=policy,
    )
    return reprice_formation(
        ROAD.geometry,
        model,
        bands if bands is not None else (band(0, split), band(split, 100)),
        zones=(),
        owner=ref("owner"),
        event=ref(f"work-{split}"),
        scenario=ref(f"scenario-{split}"),
        schedule=ref("mapping"),
        placements=scopes,
        book=book,
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )


@pytest.mark.parametrize("split", [20, 40, 75])
def test_widening(split: int) -> None:
    """Narrow and wide fill areas are 6 and 8 m². Layers add 1 and 1.5 m²."""
    result = quote(split)
    assert result.pricing is not None
    assert len(result.charges) == 4
    total = next(x.total for x in result.pricing.ledgers if x.ledger is Ledger.CAPEX)
    assert total == ValueRange.exact(Decimal(16 * split + 30 * (100 - split)))
    assert not result.pricing.eligible


def test_gaps() -> None:
    """No partial totals for missing rates, scope or station coverage."""
    assert quote(40, scopes=SCOPES[:-1]).pricing is None
    missing = quote(40, book=replace(BOOK, rates=BOOK.rates[:-1]))
    assert missing.pricing is not None
    assert all(x.total is None for x in missing.pricing.ledgers)
    with pytest.raises(ValueError, match="Ambiguous"):
        quote(40, scopes=SCOPES * 2)
    for start in (39, 41):
        with pytest.raises(ValueError, match="Gap"):
            quote(40, bands=(band(0, 40), band(start, 100)))
