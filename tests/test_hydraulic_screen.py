"""Independent clearance and evidence controls at a transverse stream."""

from dataclasses import replace
from math import inf, nextafter

import pytest
from corridor_control import ASSET, DEM, FRAME, LEVEL, ROAD, STAGE, ref, round_trip
from shapely import Polygon

from alignment_checker.contracts import RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity, Source
from alignment_checker.hydraulic_screen import HydraulicScreen, PeakLevel, screen_peak_levels
from alignment_checker.spatial import FramedPolygon
from alignment_checker.vertical import GradeLine
from alignment_checker.waterways import CrossingKey, DrainageBasis, DrainageNetwork, DrainageNode, DrainageReach

RULE = Criterion(
    ref("rule"),
    Source("synthetic", "example", "1", "A", "fixture", "approved"),
    "road",
    "subgrade.axis.peak_clearance",
    "m",
    Bound.MINIMUM,
    1,
    Severity.HARD,
)
MASK = FramedPolygon(ref("mask"), FRAME, Polygon([(-1, -10), (101, -10), (101, 10), (-1, 10)]))
BASIS = DrainageBasis(ref("graph"), STAGE, ref("scenario"), DEM, ref("conditioning"), ref("routing"), ref("area"), MASK)
NET = DrainageNetwork(
    BASIS,
    (DrainageNode("a", (35, 5), (), ()), DrainageNode("b", (35, -5), (), ())),
    (DrainageReach(ref("river"), ((35, 5), (35, -5)), ((0, "a"), (1, "b"))),),
)
EVENTS = (ref("first"), ref("second"))
PEAK = PeakLevel(
    CrossingKey(BASIS.ref, ROAD, ref("river"), 0),
    EVENTS[0],
    LEVEL,
    ref("template"),
    ref("model"),
    ref("review"),
    FRAME.vertical_datum,
    9,
    10,
)
SECOND = replace(PEAK, event=EVENTS[1])


def _run(*rows: PeakLevel, net: DrainageNetwork = NET, rule: Criterion = RULE) -> HydraulicScreen:
    return screen_peak_levels(
        round_trip().geometry, net, asset=ASSET, formation=ref("template"), criterion=rule, events=EVENTS, evidence=rows
    )


def test_thresholds() -> None:
    """At 11 m, a 10 m upper peak meets a 1 m minimum exactly."""
    result = _run(PEAK, SECOND)
    assert result.status is RuleStatus.PASS
    assert result.inventory.occurrences[0].start.s_m == pytest.approx(35, abs=1e-9, rel=0)
    assert result.checks[0].levels_m == (11, 11)
    high = nextafter(10.0, inf)
    assert _run(replace(PEAK, high_m=high), SECOND).status is RuleStatus.UNVERIFIED
    assert _run(replace(PEAK, high_m=high, low_m=high)).status is RuleStatus.FAIL
    assert _run(PEAK).status is RuleStatus.UNVERIFIED
    assert _run(PEAK, replace(SECOND, review=None)).status is RuleStatus.UNVERIFIED
    assert (
        _run(PEAK, SECOND, rule=replace(RULE, source=replace(RULE.source, approval=None))).status
        is RuleStatus.UNVERIFIED
    )


def test_coverage() -> None:
    """A mapped failure survives incomplete catalogue support."""
    net = replace(
        NET,
        basis=replace(
            BASIS, stream_coverage=replace(MASK, geometry=Polygon([(10, -10), (90, -10), (90, 10), (10, 10)]))
        ),
    )
    assert _run(PEAK, SECOND, net=net).status is RuleStatus.UNVERIFIED
    assert _run(replace(PEAK, low_m=11, high_m=12), net=net).status is RuleStatus.FAIL
    with pytest.raises(ValueError, match="Duplicate"):
        _run(PEAK, PEAK)
    for stale in (
        replace(PEAK, profile=ref("other")),
        replace(PEAK, formation=ref("wide")),
        replace(PEAK, datum="unknown"),
    ):
        with pytest.raises(ValueError, match="does not match"):
            _run(stale)
    with pytest.raises(ValueError, match="criterion"):
        _run(PEAK, rule=replace(RULE, unit="mm"))


@pytest.mark.parametrize(("east", "length"), [(6_000_000.0, 10.0 + 2**-32), (float(2**54), 10.0)])
def test_rounded_chord(east: float, length: float) -> None:
    """Translation must not stretch a four-metre crossing into a false pass."""
    source = round_trip().geometry
    domain = replace(source.plan.domain, length_m=length)
    plan = replace(
        source.plan, domain=domain, elements=(replace(source.plan.elements[0], east_m=east, length_m=length),)
    )
    geometry = replace(
        source,
        project=replace(source.project, alignments=(domain,)),
        plan=plan,
        profile=replace(source.profile, plan_length_m=length, elements=(GradeLine("line", 0, length, 10, 0.25),)),
    )
    mask = replace(MASK, geometry=Polygon([(east - 16, -10), (east + 32, -10), (east + 32, 10), (east - 16, 10)]))
    vertices = ((east + 4, 5.0), (east + 4, -5.0))
    net = DrainageNetwork(
        replace(BASIS, stream_coverage=mask),
        (DrainageNode("a", vertices[0], (), ()), DrainageNode("b", vertices[1], (), ())),
        (DrainageReach(ref("river"), vertices, ((0, "a"), (1, "b"))),),
    )
    level = 10.0 + 2**-36
    outcome = screen_peak_levels(
        geometry,
        net,
        asset=ASSET,
        formation=PEAK.formation,
        criterion=RULE,
        events=EVENTS,
        evidence=tuple(replace(p, low_m=level, high_m=level) for p in (PEAK, SECOND)),
    )
    assert not outcome.trace_exact
    assert outcome.status is RuleStatus.UNVERIFIED


@pytest.mark.parametrize(
    ("vertices", "grade", "peak", "expected"),
    [
        (((0.0, -1.0), (1.0, 2.0)), -1.0, 0.6666666666666667, RuleStatus.UNVERIFIED),
        (((0.25, -1.0), (0.25, 2.0)), -(2.0**-52), 1.0, RuleStatus.FAIL),
    ],
)
def test_sub_ulp(
    vertices: tuple[tuple[float, float], tuple[float, float]], grade: float, peak: float, expected: RuleStatus
) -> None:
    """Neither an off-stream rounded point nor a rounded profile proves clearance."""
    source = round_trip().geometry
    geometry = replace(source, profile=replace(source.profile, elements=(GradeLine("line", 0, 100, 2, grade),)))
    net = DrainageNetwork(
        BASIS,
        (DrainageNode("a", vertices[0], (), ()), DrainageNode("b", vertices[1], (), ())),
        (DrainageReach(ref("river"), vertices, ((0, "a"), (1, "b"))),),
    )
    result = screen_peak_levels(
        geometry,
        net,
        asset=ASSET,
        formation=PEAK.formation,
        criterion=RULE,
        events=EVENTS,
        evidence=tuple(replace(p, low_m=peak, high_m=peak) for p in (PEAK, SECOND)),
    )
    assert result.status is expected
