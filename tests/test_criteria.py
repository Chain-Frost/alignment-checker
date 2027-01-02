"""Synthetic design-basis controls with exact integer-valued margins."""

from dataclasses import replace
from datetime import date

import pytest

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Departure, DesignBasis, Observation, Scope, Severity, Source


def ref(name: str) -> RevisionRef:
    """Return an immutable synthetic project reference."""
    return RevisionRef("P", name, "1")


DAY = date(2027, 1, 1)
SCOPE = Scope(ref("line"), ref("scenario"), "build", "loaded", "road")
SOURCE = Source("owner", "synthetic", "1", "A", "fixture", "approved")
MIN = Criterion(ref("lower"), SOURCE, "road", "radius", "m", Bound.MINIMUM, 100, Severity.HARD)
MAX = replace(MIN, ref=ref("upper"), direction=Bound.MAXIMUM, limit=80)
CHANGE = Departure(ref("exception"), MIN.ref, SCOPE, "owner", "decision", "fixture", DAY, DAY, 85)
OBS = Observation(ref("survey"), SCOPE, "radius", "m", 90, 90)
BASIS = DesignBasis(ref("basis"), (MIN,), (CHANGE,))


def test_departure() -> None:
    """Retain the failed original and recompute the effective limit."""
    report = BASIS.assess(SCOPE, DAY, (OBS,))
    (item,) = report.results
    assert report.eligible
    assert item.original.status is RuleStatus.FAIL
    assert item.original.margins == (-10, -10)
    assert item.effective.status is RuleStatus.PASS
    assert item.effective.margins == (5, 5)
    assert item.departure == CHANGE
    for day in (date(2026, 12, 31), date(2027, 1, 2)):
        assert not BASIS.assess(SCOPE, day, (OBS,)).eligible
    assert not replace(BASIS, departures=(replace(CHANGE, revoked=True),)).assess(SCOPE, DAY, (OBS,)).eligible


@pytest.mark.parametrize(
    "scope",
    [
        replace(SCOPE, subject=replace(SCOPE.subject, revision_id="2")),
        replace(SCOPE, scenario=ref("other")),
        replace(SCOPE, stage="old"),
        replace(SCOPE, case="empty"),
    ],
)
def test_scoped(scope: Scope) -> None:
    """Prevent both evidence and approval leakage."""
    assert BASIS.assess(scope, DAY, (OBS,)).results[0].effective.status is RuleStatus.UNVERIFIED
    assert BASIS.assess(scope, DAY, (replace(OBS, scope=scope),)).results[0].effective.status is RuleStatus.FAIL


def test_conflict() -> None:
    """Detect inconsistent bounds even when measurements are missing."""
    for pair in ((MIN, MAX), (MAX, MIN)):
        basis = replace(BASIS, rules=pair)
        for obs in ((), (OBS,)):
            report = basis.assess(SCOPE, DAY, obs)
            assert report.conflicts == ((MIN.ref, MAX.ref),)
            assert not report.eligible
    soft = replace(MAX, severity=Severity.SOFT)
    result = replace(BASIS, rules=(MIN, soft)).assess(SCOPE, DAY, (OBS,))
    assert result.eligible
    assert not result.conflicts
    assert result.results[1].effective.status is RuleStatus.FAIL
    assert result.results[1].effective.margins == (-10, -10)
    other = replace(MAX, asset="rail")
    result = replace(BASIS, rules=(MIN, other)).assess(SCOPE, DAY, (OBS,))
    assert result.eligible
    assert result.results[1].effective.status is RuleStatus.NOT_APPLICABLE


def test_uncertainty() -> None:
    """Require the full interval to satisfy the criterion."""
    basis = replace(BASIS, departures=())
    for low, high, status in [
        (99.8, 100.2, RuleStatus.UNVERIFIED),
        (100, 100, RuleStatus.PASS),
        (99, 99.9, RuleStatus.FAIL),
    ]:
        item = basis.assess(SCOPE, DAY, (replace(OBS, low=low, high=high),)).results[0]
        assert item.effective.status is status
    assert not BASIS.assess(replace(SCOPE, asset=None), DAY, ()).eligible
    unapproved = replace(MIN, source=replace(SOURCE, approval=None))
    assert not replace(BASIS, rules=(unapproved,)).assess(SCOPE, DAY, (OBS,)).eligible
    assert not BASIS.assess(SCOPE, DAY, ()).eligible


def test_invalid() -> None:
    """Reject ambiguous or unauthorised configurations before accepting any rule."""
    with pytest.raises(ValueError, match="authority"):
        replace(BASIS, departures=(replace(CHANGE, authority="other"),))
    with pytest.raises(ValueError, match="target"):
        replace(BASIS, departures=(replace(CHANGE, target=ref("stale")),))
    with pytest.raises(ValueError, match="Conflicting"):
        replace(BASIS, departures=(CHANGE, replace(CHANGE, ref=ref("second")))).assess(SCOPE, DAY, (OBS,))
    with pytest.raises(ValueError, match="duplicate"):
        replace(BASIS, rules=(MIN, MIN))
    with pytest.raises(ValueError, match="units"):
        replace(BASIS, rules=(MIN, replace(MAX, unit="ft")))
    with pytest.raises(ValueError, match="unit"):
        BASIS.assess(SCOPE, DAY, (replace(OBS, unit="ft"),))
    with pytest.raises(ValueError, match="Ambiguous"):
        BASIS.assess(SCOPE, DAY, (OBS, OBS))
    with pytest.raises(ValueError, match="Reversed"):
        replace(OBS, low=91)
    with pytest.raises(ValueError, match="finite"):
        replace(MIN, limit=float("nan"))


def test_diagnostic_precision() -> None:
    """Retain decisions even where a signed margin exceeds the binary64 range."""
    basis = replace(BASIS, rules=(replace(MIN, limit=-1),), departures=())
    for value in (2**53, float(2**53)):
        item = basis.assess(SCOPE, DAY, (replace(OBS, low=value, high=value),)).results[0]
        assert item.effective.status is RuleStatus.PASS
        assert item.effective.margins == (float(2**53), float(2**53))
    basis = replace(basis, rules=(replace(MIN, limit=1e308), replace(MAX, limit=1e308)))
    report = basis.assess(SCOPE, DAY, (replace(OBS, low=-1e308, high=-1e308),))
    assert not report.eligible
    assert [r.effective.status for r in report.results] == [RuleStatus.FAIL, RuleStatus.PASS]
    for result in report.results:
        assert result.effective.margins is None
        assert result.effective.reason == "margin_overflow"
