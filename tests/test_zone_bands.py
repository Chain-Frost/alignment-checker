"""Exact polygon partition controls with point and inward applicability."""

from dataclasses import replace
from fractions import Fraction

import pytest
from corridor_control import ref
from shapely import Polygon
from test_recost import band
from test_work_scenario import work

from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor import assess_reach
from alignment_checker.formation import ZonePredicate
from alignment_checker.zone_bands import ZonePartition, partition_zones


def split(shape: Polygon, *, strict: bool = False) -> ZonePartition:
    """Classify a local polygon, retaining the original model."""
    case = work()
    binding = case.zones[0]
    zone = replace(binding.zone, geometry=shape)
    left, right, widen = case.model.rules
    if strict:
        assert widen.zone is not None
        widen = replace(widen, zone=replace(widen.zone, predicate=ZonePredicate.STRICTLY_WITHIN))
    return partition_zones(
        case.record.geometry,
        replace(case.model, rules=(left, right, widen)),
        catalogue=binding.catalogue,
        zones=(replace(binding, zone=zone),),
    )


def test_hole() -> None:
    """Integrate both inward limits at four automatic width changes."""
    part = split(
        Polygon([(20, -1), (80, -1), (80, 1), (20, 1)], holes=[[(40, -0.5), (60, -0.5), (60, 0.5), (40, 0.5)]])
    )
    assert part.limits() == ((0, 20), (20, 40), (40, 60), (60, 80), (80, 100))
    volumes: list[float] = []
    for i, (a, b) in enumerate(part.limits()):
        model = part.band_model(i, rule_set=ref(f"band-{i}"), policy=ref("inward"))
        items = tuple(
            replace(s, request=replace(s.request, rule_set=model.rule_set, assessment_policy=model.assessment_policy))
            for s in band(int(a), int(b)).inputs
        )
        q = assess_reach(
            part.geometry,
            model,
            items,
            zones=(),
            owner=ref("owner"),
            envelope=ref(f"strip-{i}"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        ).quantities
        assert q is not None
        volumes.append(q.fill_m3)
    assert volumes == [120, 160, 120, 160, 120]


def test_point() -> None:
    """A vertex touch belongs to the inclusive point only."""
    triangle = Polygon([(50, 0), (49, 1), (51, 1)])
    result = split(triangle)
    assert [(c.start_m, c.end_m) for c in result.cells if ref("widen") in c.active] == [(50, 50)]
    assert all(ref("widen") not in c.active for c in split(triangle, strict=True).cells)


def test_gap() -> None:
    """Missing spatial evidence cannot become an ordinary treatment."""
    case = work()
    result = partition_zones(case.record.geometry, case.model, catalogue=ref("zones"), zones=())
    assert result.status is RuleStatus.UNVERIFIED
    with pytest.raises(ValueError, match="Unresolved"):
        result.limits()


def test_rational() -> None:
    """Keep the exact one-third station instead of shifting an endpoint."""
    result = split(Polygon([(0, -1), (1, 2), (3, -1)]))
    assert result.status is RuleStatus.UNVERIFIED
    assert any(c.start_m == Fraction(1, 3) for c in result.cells)
    with pytest.raises(ValueError, match="Unresolved"):
        result.band_model(0, rule_set=ref("r"), policy=ref("p"))
