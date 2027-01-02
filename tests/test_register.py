"""Exact synthetic register controls. No engineering defaults."""

from dataclasses import replace
from datetime import date

import pytest

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Departure, DesignBasis, Observation, Scope, Severity, Source
from alignment_checker.register import ProjectRegister


def ref(name: str) -> RevisionRef:
    """Pin a synthetic project revision."""
    return RevisionRef("P", name, "1")


DAY = date(2027, 1, 1)
SCOPE = Scope(ref("segment"), ref("scenario"), "design", "normal", "road")
SOURCE = Source("owner", "synthetic", "1", "A", "control", "approved")
LOW = Criterion(ref("min"), SOURCE, "road", "width", "m", Bound.MINIMUM, 4, Severity.HARD)
HIGH = replace(LOW, ref=ref("max"), direction=Bound.MAXIMUM, limit=8)
SOFT = replace(LOW, ref=ref("target"), severity=Severity.SOFT, limit=6)
BASIS = DesignBasis(ref("basis"), (LOW, HIGH, SOFT))
REG = ProjectRegister(BASIS, SCOPE, DAY, ((SOFT.ref, 2),))
OBS = Observation(ref("actual"), SCOPE, "width", "m", 4, 4)


def test_policy() -> None:
    """Keep incomparable scores and rejection separate from advisory departures."""
    assert REG.bounds("width", "m") == (4, 8)
    assert REG.assess((OBS,)).penalty == 4
    assert REG.assess((replace(OBS, high=7),)).penalty == 4
    assert REG.assess((replace(OBS, low=8, high=8),)).penalty == 0
    for observations in ((), (replace(OBS, low=3),), (replace(OBS, high=9),)):
        result = REG.assess(observations)
        assert not result.eligible
        assert result.penalty is None
    advisory = replace(REG, weights=()).assess((OBS,))
    assert advisory.eligible
    assert advisory.penalty == 0
    assert advisory.report.results[-1].effective.status is RuleStatus.FAIL
    other = replace(SOFT, metric="clearance")
    missing = replace(REG, basis=replace(BASIS, rules=(LOW, other))).assess((OBS,))
    assert missing.eligible
    assert missing.penalty is None


def test_departure() -> None:
    """Check tightening, fixed variables and expiry with independent approval evidence."""
    change = Departure(ref("change"), LOW.ref, SCOPE, "owner", "approval", "fixture", DAY, DAY, 8)
    reg = replace(REG, basis=replace(BASIS, departures=(change,)))
    assert reg.bounds("width", "m") == (8, 8)
    item = reg.assess((OBS,)).report.results[0]
    assert item.departure == change
    assert item.original.status is RuleStatus.PASS
    assert item.effective.margins == (-4, -4)
    assert replace(reg, as_of=date(2027, 1, 2)).bounds("width", "m") == (4, 8)


def test_invalid() -> None:
    """Reject unresolved inventories and malformed weights before search."""
    for rules in ((LOW, replace(HIGH, limit=3)), (SOFT,), (replace(LOW, source=replace(SOURCE, approval=None)), SOFT)):
        with pytest.raises(ValueError, match=r"Conflicting|Missing applicable|Unapproved"):
            replace(REG, basis=replace(BASIS, rules=rules))
    for weights in (REG.weights * 2, ((LOW.ref, 1),), ((SOFT.ref, float("nan")),), ((SOFT.ref, 0),)):
        with pytest.raises(ValueError, match=r"preference|finite"):
            replace(REG, weights=weights)
    with pytest.raises(ValueError, match=r"Expected m"):
        REG.bounds("width", "mm")
    with pytest.raises(ValueError, match=r"No applicable"):
        REG.bounds("unknown", "m")


def test_extrema() -> None:
    """Require compatible governing limits across separate extremum observations."""
    low = replace(LOW, metric="width.minimum")
    high = replace(HIGH, metric="width.maximum")
    for rules, expected in (((low,), (4, None)), ((high,), (None, 8)), ((low, high), (4, 8))):
        reg = ProjectRegister(DesignBasis(ref("basis"), rules), SCOPE, DAY)
        assert reg.extrema_bounds("width", "m") == expected
    for rule in (replace(high, limit=3), replace(high, direction=Bound.MINIMUM)):
        with pytest.raises(ValueError, match=r"Conflicting extrema|Wrong unit"):
            ProjectRegister(DesignBasis(ref("basis"), (low, rule)), SCOPE, DAY).extrema_bounds("width", "m")


def test_overflow() -> None:
    """A proven pass needs no numeric margin, but an overflowing penalty cannot rank."""
    for limit, expected in ((-1e308, 0), (1e308, None)):
        soft = replace(SOFT, metric="clearance", limit=limit)
        reg = replace(REG, basis=replace(BASIS, rules=(LOW, soft)))
        obs = replace(OBS, metric="clearance", low=-limit, high=-limit)
        result = reg.assess((OBS, obs))
        assert result.report.results[-1].effective.reason == "margin_overflow"
        assert result.penalty == expected
