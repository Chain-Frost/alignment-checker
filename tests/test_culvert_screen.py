"""Two-event culvert selection with synthetic freeboard criteria."""

from dataclasses import replace
from fractions import Fraction
from math import inf, nextafter

import pytest
from corridor_control import ref
from ryan_crossings.classes.culvert import CircularBarrelDefinition, CrossingDefinition, CulvertGroupDefinition

from alignment_checker.contracts import RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity, Source
from alignment_checker.culvert_screen import CrossingLevels, CulvertOption, DesignFlow, screen_culverts
from alignment_checker.formation import AssetKind
from alignment_checker.waterways import CrossingKey

KEY = CrossingKey(ref("graph"), ref("road"), ref("stream"), 0)
SITE = CrossingLevels(
    KEY,
    ref("profile"),
    ref("formation"),
    AssetKind.ROAD,
    "local Z",
    (("overflow_crest", 12), ("edge", 11.75), ("subgrade", 11.5)),
)
SOURCE = Source("Synthetic client", "Fixture", "1", "A", "Control only", "test")
EDGE = Criterion(ref("edge"), SOURCE, "road", "edge.headwater_freeboard", "m", Bound.MINIMUM, 0.5, Severity.HARD)
SUB = replace(
    EDGE,
    ref=ref("sub"),
    source=replace(SOURCE, authority="Synthetic authority"),
    metric="subgrade.headwater_freeboard",
    limit=0.25,
)
FLOW = DesignFlow(KEY, ref("base"), ref("small"), ref("model"), 1, ref("boundary"), 9.9, "local Z", (EDGE, SUB))
HIGH = replace(FLOW, event=ref("large"), discharge_m3_s=2)
OPTIONS = tuple(
    CulvertOption(
        ref(str(d)),
        "local Z",
        KEY,
        CrossingDefinition(str(d), (CulvertGroupDefinition("pipe", CircularBarrelDefinition(d, 40, 10, 9.5, 0.013)),)),
    )
    for d in (900, 1200, 1500)
)


def test_catalogue() -> None:
    """Compare direct solver reference RLs rounded to the nearest millimetre."""
    results = screen_culverts(SITE, (FLOW, HIGH), OPTIONS)
    assert [row.status for row in results] == [RuleStatus.FAIL, RuleStatus.PASS, RuleStatus.PASS]
    costs = (1000, 2000, 3000)
    assert min(cost for cost, row in zip(costs, results, strict=True) if row.status is RuleStatus.PASS) == 2000
    for row, expected in zip(results, ((10.925, 11.887), (10.767, 11.210), (10.693, 11.042)), strict=True):
        for event, rl in zip(row.events, expected, strict=True):
            assert event.result is not None
            hydraulic = event.result.hydraulic_result
            assert round(hydraulic.headwater_elevation, 3) == rl
            assert hydraulic.tailwater_elevation == 9.9
            assert hydraulic.total_discharge == event.flow.discharge_m3_s
            assert event.checks[0].actual_m == Fraction(11.75) - Fraction(hydraulic.headwater_elevation)
            assert event.checks[1].actual_m == Fraction(11.5) - Fraction(hydraulic.headwater_elevation)
    harder = replace(SUB, ref=ref("tighter"), limit=0.4)
    high = replace(HIGH, requirements=(EDGE, harder))
    results = screen_culverts(SITE, (FLOW, high), OPTIONS)
    assert [r.status for r in results] == [RuleStatus.FAIL, RuleStatus.FAIL, RuleStatus.PASS]
    assert min(cost for cost, row in zip(costs, results, strict=True) if row.status is RuleStatus.PASS) == 3000


def test_equality_and_tailwater() -> None:
    """Accept exact equality only and respect downstream control."""
    result = screen_culverts(SITE, (HIGH,), OPTIONS)[1].events[0].result
    assert result
    diff = 11.75 - result.hydraulic_result.headwater_elevation
    for limit, expected in ((diff, RuleStatus.PASS), (nextafter(diff, inf), RuleStatus.FAIL)):
        case = replace(HIGH, requirements=(replace(EDGE, limit=limit),))
        assert screen_culverts(SITE, (case,), OPTIONS)[1].status is expected
    raised = replace(HIGH, tailwater_rl_m=11.4)
    check = screen_culverts(SITE, (raised,), OPTIONS)[1]
    assert check.status is not RuleStatus.PASS
    solved = check.events[0].result
    assert solved
    assert solved.hydraulic_result.headwater_elevation > result.hydraulic_result.headwater_elevation


def test_missing_evidence() -> None:
    """Keep a supported rejection if a different check is unresolved."""
    partial = replace(SITE, levels_m=SITE.levels_m[:2])
    rows = screen_culverts(partial, (HIGH,), OPTIONS)
    assert [r.status for r in rows] == [RuleStatus.FAIL, RuleStatus.UNVERIFIED, RuleStatus.UNVERIFIED]
    for rules in ((), (replace(EDGE, source=replace(SOURCE, approval=None)),)):
        assert screen_culverts(SITE, (replace(FLOW, requirements=rules),), OPTIONS)[1].status is RuleStatus.UNVERIFIED
    for levels in ((), (("overflow_crest", 10.5), ("edge", 14), ("subgrade", 13))):
        result = screen_culverts(replace(SITE, levels_m=levels), (FLOW,), OPTIONS)[0]
        assert result.status is RuleStatus.UNVERIFIED
        assert "OVERFLOW_NOT_EXCLUDED" in result.events[0].diagnostics


def test_incompatible_inputs() -> None:
    """No implicit unit, datum, revision, event or method substitutions."""
    for flow in (
        replace(FLOW, datum="other"),
        replace(FLOW, discharge_m3_s=-1),
        replace(FLOW, tailwater_rl_m=inf),
        replace(FLOW, requirements=(replace(EDGE, unit="mm"),)),
    ):
        with pytest.raises(ValueError, match=r"flow|datum|tailwater|rule"):
            screen_culverts(SITE, (flow,), OPTIONS)
    with pytest.raises(ValueError, match="Repeated"):
        screen_culverts(SITE, (HIGH, HIGH), OPTIONS)
    with pytest.raises(ValueError, match="conflicting"):
        screen_culverts(SITE, (FLOW, replace(HIGH, requirements=(replace(EDGE, limit=0.6),))), OPTIONS)


def test_cases_and_solver_limits() -> None:
    """Check a separately bound backwater case and unresolved solver evidence."""
    other = replace(KEY, ordinal=1)
    with pytest.raises(ValueError, match="crossing"):
        screen_culverts(SITE, (replace(FLOW, crossing=other),), OPTIONS)
    with pytest.raises(ValueError, match="crossing"):
        screen_culverts(SITE, (FLOW,), (replace(OPTIONS[0], crossing=other),))
    backwater = replace(HIGH, case=ref("backwater"), tailwater_source=ref("raised"), tailwater_rl_m=12)
    site = replace(SITE, levels_m=(("overflow_crest", 14), ("edge", 13), ("subgrade", 12.5)))
    row = screen_culverts(site, (HIGH, backwater), OPTIONS)[1]
    result = row.events[1].result
    assert result
    assert round(result.hydraulic_result.headwater_elevation, 3) == 12.344
    assert row.status is RuleStatus.FAIL
    for q in (10, 20):
        severe = screen_culverts(site, (replace(HIGH, discharge_m3_s=q),), OPTIONS[:1])[0]
        assert severe.events[0].diagnostics
        assert severe.status is RuleStatus.UNVERIFIED
