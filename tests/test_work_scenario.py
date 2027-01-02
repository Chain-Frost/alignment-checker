"""Rebuild two work bands from a saved project with spatial treatment selection."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256

import pytest
from corridor_control import FRAME, model_for, ref
from shapely import Polygon
from test_recost import BOOK, ROAD, SCOPES, band
from test_scenario import ENGINE

from alignment_checker.formation import (
    Side,
    StationSpan,
    Transition,
    TransitionKind,
    ZoneCondition,
    ZonePredicate,
    ZoneScope,
)
from alignment_checker.pricing import Ledger, ValueRange
from alignment_checker.scenario import WorkScenario, encode_scenario, replay_scenario, replay_work
from alignment_checker.sections import SideTransition, ZoneBinding
from alignment_checker.spatial import FramedPolygon


def work(north: int = 0) -> WorkScenario:
    """Supply a versioned zone which either covers or misses the whole centreline."""
    zone = FramedPolygon(
        ref(f"zone-{north}"), FRAME, Polygon([(-1, north - 1), (101, north - 1), (101, north + 1), (-1, north + 1)])
    )
    survey = FramedPolygon(ref("coverage"), FRAME, Polygon([(-2, -10), (102, -10), (102, 10), (-2, 10)]))
    condition = ZoneCondition(zone.ref, FRAME.ref, ZoneScope.CENTRELINE, ZonePredicate.COVERED_BY)
    model = model_for()
    left, right = model.rules
    wide = replace(model.treatments[0], ref=ref("wide"), width_m=4)
    model = replace(
        model,
        treatments=(*model.treatments, wide),
        rules=(left, right, replace(left, ref=ref("widen"), priority=2, zone=condition, treatment=wide.ref)),
    )
    return WorkScenario(
        ref(f"case-{north}"),
        ENGINE,
        ROAD,
        model,
        (band(0, 40), band(40, 100)),
        (ZoneBinding(ref("zones"), zone, survey),),
        ref("owner"),
        ref(f"work-{north}"),
        ref("mapping"),
        SCOPES,
        BOOK,
        4,
        1e-12,
    )


@pytest.mark.parametrize(("north", "amount"), [(0, 3000), (4, 1600)])
def test_work_replay(north: int, amount: int) -> None:
    """Measure and price fresh gross and layer quantities on the selected width."""
    original = work(north)
    data = encode_scenario(original)
    restored, result = replay_work(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)
    assert restored == original
    assert encode_scenario(restored) == data
    assert len(result.reaches) == 2
    assert result.pricing is not None
    assert next(x.total for x in result.pricing.ledgers if x.ledger is Ledger.CAPEX) == ValueRange.exact(
        Decimal(amount)
    )


def test_invalid_work() -> None:
    """Reject changed schemas, missing zone bindings and altered rates."""
    project = work()
    data = encode_scenario(project)
    digest = sha256(data).hexdigest()
    with pytest.raises(ValueError, match="schema"):
        replay_scenario(data, expected_sha256=digest, engine=ENGINE)
    with pytest.raises(ValueError, match="inventory"):
        replace(project, zones=())
    with pytest.raises(ValueError, match="digest"):
        replay_work(data.replace(b'"central":"3"', b'"central":"2"'), expected_sha256=digest, engine=ENGINE)
    missing = encode_scenario(replace(project, book=replace(BOOK, rates=BOOK.rates[:-1])))
    _, result = replay_work(missing, expected_sha256=sha256(missing).hexdigest(), engine=ENGINE)
    assert result.pricing is not None
    assert all(x.total is None for x in result.pricing.ledgers)


def test_zone_boundary() -> None:
    """A polygon contact alone cannot identify the inward limiting treatment."""
    case = work()
    binding = case.zones[0]
    zone = replace(binding.zone, geometry=Polygon([(-1, -1), (40, -1), (40, 1), (-1, 1)]))
    case = replace(case, zones=(replace(binding, zone=zone),))
    data = encode_scenario(case)
    with pytest.raises(ValueError, match="Split at every treatment boundary"):
        replay_work(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)
    left, right, widen = case.model.rules
    scoped = replace(widen, stations=StationSpan(0, 40, False))
    model = replace(case.model, rules=(replace(left, stations=StationSpan(40, 100, True)), right, scoped))
    pinned = encode_scenario(replace(case, model=model, scenario=ref("station policy")))
    _, result = replay_work(pinned, expected_sha256=sha256(pinned).hexdigest(), engine=ENGINE)
    assert result.pricing is None
    policy = ref("one-sided limits")
    step = SideTransition(
        Side.LEFT, Transition(ref("step"), widen.treatment, left.treatment, 40, 40, TransitionKind.ABRUPT, policy, None)
    )
    explicit = replace(model, transitions=(step,), endpoint_policy=policy)
    data = encode_scenario(replace(case, model=explicit, scenario=ref("explicit step")))
    _, result = replay_work(data, expected_sha256=sha256(data).hexdigest(), engine=ENGINE)
    assert result.pricing is not None
    assert next(x.total for x in result.pricing.ledgers if x.ledger is Ledger.CAPEX) == ValueRange.exact(Decimal(2160))
