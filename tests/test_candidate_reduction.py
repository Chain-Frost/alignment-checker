"""Compare reduced and exhaustive multi-objective scans."""

from dataclasses import replace

import pytest
from corridor_control import ref

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, frontier
from alignment_checker.candidate_reduction import CandidateGroup, reduce_candidates
from alignment_checker.contracts import RevisionRef, RuleStatus

PRICE = Objective("price", "AUD")
BENEFIT = Objective("benefit", "m", True)
SCOPE = Scope(ref("basis"), (ref("guard"),), (PRICE, BENEFIT))


def group(start: int, n: int, low: int, high: int) -> CandidateGroup:
    """Enclose unit charges and a constant benefit."""
    return CandidateGroup(
        ref("rates"),
        SCOPE.basis,
        tuple(ref(str(i)) for i in range(start, start + n)),
        (Interval(PRICE, low, high), Interval(BENEFIT, 1, 1)),
    )


def assess(key: RevisionRef) -> Evidence:
    """Zero is infeasible and one is missing supporting evidence."""
    i = int(key.entity_id)
    status = {0: RuleStatus.FAIL, 1: RuleStatus.UNVERIFIED}.get(i, RuleStatus.PASS)
    return Evidence(key, SCOPE.basis, ((ref("guard"), status),), (Interval(PRICE, i, i + 1), Interval(BENEFIT, 1, 1)))


def verify(g: CandidateGroup) -> bool:
    """Independently bound the specified inventory from item IDs."""
    return (
        g.source == ref("rates")
        and all(g.bounds[0].low <= int(k.entity_id) <= g.bounds[0].high - 1 for k in g.members)
        and g.bounds[1] == Interval(BENEFIT, 1, 1)
    )


def test_reduction() -> None:
    """Retain touching intervals and discard 10,000 dominated alternatives."""
    groups = (group(0, 2, 0, 2), group(2, 1, 2, 3), group(3, 1, 3, 4), group(4, 10000, 4, 10004))
    result = reduce_candidates(SCOPE, groups, verify, assess)
    assert len(result.evaluated) == 4
    assert result.excluded == ((groups[-1], ref("2")),)
    assert (
        result.selected == frontier(SCOPE, tuple(assess(k) for g in groups for k in g.members)) == (ref("2"), ref("3"))
    )
    assert not reduce_candidates(SCOPE, (groups[1], group(4, 1, 10, 11)), verify, assess).excluded


def test_invalid() -> None:
    """Reject stale, conflicting and repeated identities."""
    g = group(0, 1, 1, 2)
    with pytest.raises(ValueError, match="contradicts"):
        reduce_candidates(SCOPE, (g,), lambda _: True, assess)
    with pytest.raises(ValueError, match="Duplicate"):
        reduce_candidates(SCOPE, (g, g), verify, assess)
    with pytest.raises(ValueError, match="basis"):
        reduce_candidates(SCOPE, (replace(g, basis=ref("stale")),), verify, assess)
    with pytest.raises(ValueError, match="Wrong"):
        reduce_candidates(SCOPE, (g,), verify, lambda _: assess(ref("2")))
