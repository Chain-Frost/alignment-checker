"""Analytic controls for the finite assessment boundary."""

from dataclasses import replace
from itertools import product

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop, reassess
from alignment_checker.contracts import RevisionRef, RuleStatus


def _ref(name: str) -> RevisionRef:
    return RevisionRef("p", name, "1")


SCORE = Objective("score", "1")
LOCK, HEIGHT, LAND = map(_ref, ("lock", "height", "land"))
SCOPE = Scope(_ref("case"), (LOCK, HEIGHT, LAND), (SCORE,))
PATHS = {_ref(f"{y}-{z}"): (y, z) for y, z in product((0, 2), range(3))}
P, F, U = RuleStatus.PASS, RuleStatus.FAIL, RuleStatus.UNVERIFIED


def _evaluate(ref: RevisionRef) -> Evidence:
    y, z = PATHS[ref]
    area = (5.1 - 4.9) * max(0.0, min(0.6, y + 0.5) - max(0.4, y - 0.5))
    score = (z - 1) ** 2 + 2 * y
    return Evidence(
        ref,
        SCOPE.basis,
        ((LOCK, P), (HEIGHT, P if z >= 1 else F), (LAND, F if area > 0 else P)),
        (Interval(SCORE, score, score),),
    )


def test_six_paths() -> None:
    """A thin exclusion defeats the cheaper route."""
    result = reassess(SCOPE, tuple(PATHS), _evaluate, budget=6)
    assert result.frontier == (_ref("2-1"),)
    assert result.evaluated[4].values[0].low == 4
    assert result.stop is Stop.COMPLETE
    assert not result.all_failed
    assert [row.status(SCOPE) for row in result.evaluated] == [F, F, F, F, P, P]
    assert result.elapsed_s >= 0


def test_scoped_proof_and_cancellation() -> None:
    """A capped, cancelled or unresolved set cannot prove all alternatives failed."""

    def blocked(ref: RevisionRef) -> Evidence:
        _, z = PATHS[ref]
        return Evidence(ref, SCOPE.basis, ((HEIGHT, F if z < 1 or z > 0.5 else P),), ())

    assert reassess(SCOPE, tuple(PATHS), blocked, budget=6).all_failed
    partial = reassess(SCOPE, tuple(PATHS), _evaluate, budget=3)
    assert partial.stop is Stop.CAPPED
    assert not partial.all_failed
    assert not partial.frontier
    flags = iter((False, True))
    stopped = reassess(SCOPE, tuple(reversed(PATHS)), _evaluate, budget=6, cancelled=lambda: next(flags))
    assert stopped.stop is Stop.CANCELLED
    assert stopped.frontier == (_ref("2-2"),)
    row = _evaluate(_ref("2-1"))
    for checks in ((), ((LOCK, U),), ((LOCK, RuleStatus.NOT_APPLICABLE),)):
        assert replace(row, checks=checks).status(SCOPE) is U
    assert replace(row, checks=((LOCK, F),), values=()).status(SCOPE) is F
    assert replace(row, values=()).status(SCOPE) is U


def test_robust_frontier_and_replay() -> None:
    """Keep overlapping intervals and exact ties, including a maximised metric."""
    cost, benefit = Objective("capex", "AUD"), Objective("benefit", "t", True)
    scope = Scope(SCOPE.basis, (LOCK,), (cost, benefit))
    ranges = {
        _ref(k): v
        for k, v in zip("abcde", [(2, 4, 4, 6), (3, 5, 5, 8), (4, 6, 2, 3), (2, 4, 4, 6), (1, 1, 1, 1)], strict=True)
    }

    def verify(ref: RevisionRef) -> Evidence:
        a, b, c, d = ranges[ref]
        return Evidence(ref, scope.basis, ((LOCK, P),), (Interval(cost, a, b), Interval(benefit, c, d)))

    for seed in range(10):
        scan = reassess(scope, tuple(ranges), verify, budget=5, seed=seed)
        assert scan.frontier == tuple(map(_ref, "abde"))
        assert scan.order == reassess(scope, tuple(reversed(ranges)), verify, budget=5, seed=seed).order


def test_mismatches() -> None:
    """Reject stale identities, duplicated checks and incompatible units."""
    row = _evaluate(_ref("2-1"))
    for bad in (
        replace(row, basis=_ref("other")),
        replace(row, checks=row.checks * 2),
        replace(row, values=(Interval(Objective("score", "m"), 1, 1),)),
    ):
        with pytest.raises(ValueError, match=r"basis|duplicate|units"):
            bad.status(SCOPE)
    with pytest.raises(ValueError, match="different candidate"):
        reassess(SCOPE, tuple(PATHS), lambda _: row, budget=6)
    with pytest.raises(ValueError, match="distinct"):
        reassess(SCOPE, tuple(PATHS) * 2, _evaluate, budget=6)
    with pytest.raises(ValueError, match="budget"):
        reassess(SCOPE, tuple(PATHS), _evaluate, budget=0)
    with pytest.raises(ValueError, match="finite"):
        Interval(SCORE, 0, float("inf"))
