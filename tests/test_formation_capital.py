"""Independent 100 m integration of transition geometry, refinement and pricing."""

from dataclasses import replace
from decimal import Decimal

import pytest
from corridor_control import ASSET, STAGE, ref, round_trip
from test_formation_transitions import _fixture  # pyright: ignore[reportPrivateUsage]
from test_pricing import _book, _rate  # pyright: ignore[reportPrivateUsage]
from test_terrain_formation import _plan, _surface  # pyright: ignore[reportPrivateUsage]

from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor_capex import CapitalPackage, price_corridor
from alignment_checker.formation_transitions import derive_formation_transitions
from alignment_checker.pricing import Charge, ChargeKey, FixedPlan, HardCheck, Ledger, MeasureUnit, Rate, ValueRange
from alignment_checker.quantity_refinement import refine_quantities
from alignment_checker.review import Terrain


def test_widening_capital() -> None:
    """Independent fill and placed layer ledgers on a widening over flat ground."""
    geometry = round_trip().geometry
    model, approval = _fixture()
    derived = derive_formation_transitions(geometry.plan.domain, model, ASSET, (approval,))
    plan = replace(_plan(), start_m=0, end_m=100, model=derived)
    terrain = Terrain(_surface("survey", 1, 10))
    run = refine_quantities(geometry, terrain, plan, tolerance_m3=1e-9, max_stations=32, max_spacing_m=50)
    assert run.result is not None, run.issue
    assert run.result.volumes is not None
    volumes = {v.key.item: v for v in run.result.volumes}
    assert set(volumes) == {ref("fill"), ref("base")}
    assert volumes[ref("fill")].volume_m3 == pytest.approx(699, rel=0, abs=1e-9)
    assert volumes[ref("base")].volume_m3 == pytest.approx(124.75, rel=0, abs=1e-9)

    packages: list[CapitalPackage] = []
    components: list[FixedPlan] = []
    rates: list[Rate] = []
    evidence = ref("reviewed takeoff")
    gate = ref("quantity coverage")
    for name, state, rate in (("fill", "compacted", "6"), ("base", "placed", "10")):
        item = ref(name)
        revision = ref(f"{name}-package")
        key = ChargeKey(item, STAGE, ref(f"{name}-event"), name, Ledger.CAPEX, MeasureUnit.M3, item, state)
        packages.append(CapitalPackage(revision, evidence, (key,), (gate,)))
        volume = volumes[item]
        assert volume.key.state == ref(state)
        charge = Charge(key, ValueRange.exact(Decimal(str(volume.volume_m3))), evidence, RuleStatus.PASS)
        check = HardCheck(revision, gate, RuleStatus.PASS, evidence)
        components.append(
            FixedPlan(revision, model.operating_case, evidence, (Ledger.CAPEX,), (charge,), (gate,), (check,))
        )
        rates.append(_rate(charge, rate, name))
    priced = price_corridor(
        ref("corridor"), model.operating_case, ref("register"), tuple(packages), tuple(components), _book(*rates)
    )
    assert priced.combined.eligible
    assert priced.combined.ledgers[0].total == ValueRange.exact(Decimal("5441.50"))
