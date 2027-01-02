"""Analytic checks for adaptive horizontal assessment with profile alternatives."""

from dataclasses import replace

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.offset_search import search_offsets

RULE = RevisionRef("example", "footprint", "1")
COST = Objective("cost", "AUD")
SCOPE = Scope(RevisionRef("example", "grid", "1"), (RULE,), (COST,))


def _row(i: int, kind: str, price: float, ok: bool = True) -> Evidence:
    key = RevisionRef("example", f"plan {i}", kind)
    checks = ((RULE, RuleStatus.PASS if ok else RuleStatus.FAIL),)
    return Evidence(key, SCOPE.basis, checks, (Interval(COST, price, price),))


def _menu(i: int) -> tuple[Evidence, ...]:
    return (_row(i, "narrow", 100 + (i - 5) ** 2, i >= 4), _row(i, "wide", i * 2, i >= 7))


def test_boundary_moves_with_profile() -> None:
    """Locate both changes of eligibility even when a previously feasible plan stays feasible."""
    result = search_offsets(SCOPE, (0, 8, 16), _menu, budget=17)
    assert result.stop is Stop.COMPLETE
    visited = {i for i, _ in result.visits}
    assert {3, 4, 6, 7} <= visited
    assert result.frontier == (_menu(7)[1].candidate,)
    assert result.gaps
    assert {i for a, b in result.gaps for i in range(a, b + 1)} == set(range(17)) - visited


def test_cost_refines_interior_and_preserves_ties() -> None:
    """Two neighbours have equal cost and a cheap invalid candidate cannot enter."""

    def price(i: int) -> tuple[Evidence, ...]:
        return (_row(i, "a", (i - 1.5) ** 2), _row(i, "b", 0, False))

    result = search_offsets(SCOPE, (-10, 0, 10), price, budget=21)
    assert set(result.frontier) == {price(i)[0].candidate for i in (1, 2)}
    assert len(result.visits) < 21


def test_cancellation_budget_and_unverified() -> None:
    """No evidence can establish feasibility by omission."""

    def missing(i: int) -> tuple[Evidence, ...]:
        return (replace(_row(i, "unknown", 1), checks=()),)

    capped = search_offsets(SCOPE, (-4, 0, 4), missing, budget=1)
    assert capped.stop is Stop.CAPPED
    assert capped.gaps == ((-3, 4),)
    assert not capped.frontier
    complete = search_offsets(SCOPE, (-4, 4), missing, budget=9)
    assert not complete.frontier
    assert complete.stop is Stop.COMPLETE
    assert not complete.gaps
    cancelled = search_offsets(SCOPE, (-4, 4), _menu, budget=2, cancelled=lambda: True)
    assert cancelled.stop is Stop.CANCELLED
    assert cancelled.gaps == ((-4, 4),)


@pytest.mark.parametrize("anchors", [(0,), (1, 1), (1, -1), (False, 2)])
def test_bad_grid(anchors: tuple[int, ...]) -> None:
    """Require ordered, signed, whole grid ticks."""
    with pytest.raises(ValueError, match="anchors"):
        search_offsets(SCOPE, anchors, _menu, budget=2)


def test_malformed_evidence() -> None:
    """Reject empty menus, reused revisions and inconsistent bases."""
    with pytest.raises(ValueError, match="profile assessments"):
        search_offsets(SCOPE, (1, 2), lambda _: (), budget=2)
    with pytest.raises(ValueError, match="distinct revisions"):
        search_offsets(SCOPE, (1, 2), lambda _: _menu(0), budget=2)
    with pytest.raises(ValueError, match="Incompatible"):
        search_offsets(SCOPE, (1, 2), lambda i: (replace(_menu(i)[0], basis=RULE),), budget=2)
    with pytest.raises(ValueError, match="budget"):
        search_offsets(SCOPE, (1, 2), _menu, budget=True)


def test_two_families_exchange_feasibility() -> None:
    """Track individual status changes even where the count of eligible profiles is constant."""

    def menu(tick: int) -> tuple[Evidence, ...]:
        return (_row(tick, "a", tick, tick < 7), _row(tick, "b", tick, tick >= 7))

    result = search_offsets(SCOPE, (0, 5, 10), menu, budget=11)
    assert {6, 7} <= {i for i, _ in result.visits}
