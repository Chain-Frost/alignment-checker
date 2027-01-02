"""Rebuild measured construction quantities and reject stale or incomplete coverage."""

from dataclasses import replace
from decimal import Decimal

import pytest
from test_materials import (
    _A,  # pyright: ignore[reportPrivateUsage]
    _EVIDENCE,  # pyright: ignore[reportPrivateUsage]
    _LOOSE,  # pyright: ignore[reportPrivateUsage]
    _S1,  # pyright: ignore[reportPrivateUsage]
    _account,  # pyright: ignore[reportPrivateUsage]
    _arc,  # pyright: ignore[reportPrivateUsage]
    _flow,  # pyright: ignore[reportPrivateUsage]
    _graph,  # pyright: ignore[reportPrivateUsage]
    _plan,  # pyright: ignore[reportPrivateUsage]
    _ref,  # pyright: ignore[reportPrivateUsage]
)
from test_pricing import _book, _rate  # pyright: ignore[reportPrivateUsage]

from alignment_checker.construction import ConstructionBasis, Deposit, construction_plan
from alignment_checker.earthworks import QuantityKey, Volume
from alignment_checker.formation import HeightCondition
from alignment_checker.materials import ConversionRule, HaulNode, MaterialState, NodeKind
from alignment_checker.pricing import ChargeKey, Ledger, MeasureUnit, ValueRange, price_plan

GRAPH = _graph(
    (HaulNode("cut", NodeKind.EXCAVATION), HaulNode("fill", NodeKind.FILL)), (_arc("link", "cut", "fill", 2500),)
)
PLAN = _plan(
    GRAPH,
    (_account("cut", _LOOSE, production_t=12), _account("fill", _LOOSE, consumption_t=12)),
    (_flow("load", "cut", "fill", 12, ("link",)),),
)
KEY = QuantityKey(_A.revision, _ref("compacted"), HeightCondition.FILL, False)
VOLUMES = (Volume(KEY, 6),)
DENSITY = ConversionRule(_ref("density"), _A, MaterialState.COMPACTED, 2, _EVIDENCE)
PLACE = ChargeKey(_ref("road"), _S1, _ref("deposit"), "place", Ledger.CAPEX, MeasureUnit.M3, _A.revision, "compacted")
MOVE = ChargeKey(_ref("road"), _S1, _ref("transfer"), "haul", Ledger.CAPEX, MeasureUnit.DRY_T_KM, _A.revision, "loose")
BASIS = ConstructionBasis(
    _ref("package"),
    PLAN.scenario,
    _ref("takeoff"),
    VOLUMES,
    PLAN,
    GRAPH,
    _EVIDENCE,
    _ref("mass"),
    (Deposit(KEY, DENSITY, "fill", _LOOSE, PLACE),),
    (MOVE,),
)


def test_measured_cost() -> None:
    """6 m³ at 3 plus 12 t along 2.5 km at 2 gives 78 AUD."""
    plan = construction_plan(BASIS, BASIS.takeoff, VOLUMES, GRAPH, PLAN, tolerance_t=0)
    place, move = plan.charges
    result = price_plan(plan, _book(_rate(place, "3", "place"), _rate(move, "2", "haul")))
    assert result.eligible
    assert result.ledgers[0].total == ValueRange.exact(Decimal("78"))
    assert not price_plan(plan, _book(_rate(place, "3", "place"))).eligible


@pytest.mark.parametrize(
    "basis",
    [
        replace(BASIS, scenario=_ref("other")),
        replace(BASIS, transport=()),
        replace(BASIS, transport=(MOVE, MOVE)),
        replace(BASIS, exclusive=(Volume(KEY, 5),)),
        replace(BASIS, deposits=BASIS.deposits * 2),
        *(
            replace(BASIS, deposits=(replace(BASIS.deposits[0], density=density),))
            for density in (
                replace(DENSITY, approval=None),
                replace(DENSITY, dry_density_t_m3=3),
                replace(DENSITY, state=MaterialState.LOOSE),
            )
        ),
    ],
)
def test_inconsistent_scope(basis: ConstructionBasis) -> None:
    """Withhold measurements on stale scope, missing coverage or mass discrepancy."""
    with pytest.raises(ValueError, match=r"basis|transport|placement|Placement"):
        construction_plan(basis, BASIS.takeoff, VOLUMES, GRAPH, PLAN, tolerance_t=0)


def test_replay() -> None:
    """A revised movement with the same plan identifier must still balance."""
    bad = replace(PLAN, flows=(replace(PLAN.flows[0], dry_mass_t=11),))
    with pytest.raises(ValueError, match="verified haul"):
        construction_plan(replace(BASIS, allocation=bad), BASIS.takeoff, VOLUMES, GRAPH, bad, tolerance_t=0)


def test_stale_distance() -> None:
    """An old package must not authorise different distances under the same graph ID."""
    changed = replace(GRAPH, arcs=(replace(GRAPH.arcs[0], length_m=2400),))
    with pytest.raises(ValueError, match="Stale"):
        construction_plan(BASIS, BASIS.takeoff, VOLUMES, changed, PLAN, tolerance_t=0)


def test_zero_cannot_cover_positive_demand() -> None:
    """The replay tolerance cannot approve an absent deposit."""
    zero = (Volume(KEY, 0),)
    with pytest.raises(ValueError, match="positive placement"):
        construction_plan(replace(BASIS, exclusive=zero), BASIS.takeoff, zero, GRAPH, PLAN, tolerance_t=12)
