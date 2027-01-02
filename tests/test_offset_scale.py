"""Compare incremental updates to complete Pareto replay for every grid prefix."""

from dataclasses import replace

import pytest

from alignment_checker.assessment import Evidence, Interval, Objective, frontier
from alignment_checker.contracts import RuleStatus
from alignment_checker.offset_search import search_offsets
from examples.offset_scale import SCOPE, benchmark, menu


def test_exhaustive_and_adaptive() -> None:
    """The independent constrained minimum is found on both schedules."""
    assert benchmark(128, adaptive=False)[:2] == (2056, 0)
    count, gaps, _ = benchmark(128, adaptive=True)
    assert gaps > 0
    assert count + 8 * gaps == 2056


def test_reused_discarded_candidate() -> None:
    """Keep identity checks for candidates already excluded from the frontier."""
    with pytest.raises(ValueError, match="distinct revisions"):
        search_offsets(SCOPE, (-1, 0, 1), lambda i: menu(i) if i < 1 else (menu(-1)[0],), budget=3)


def test_every_prefix() -> None:
    """Check interval ties, opposing directions, failed and missing evidence."""
    a, b = Objective("cost", "AUD"), Objective("benefit", "m", maximise=True)
    scope = replace(SCOPE, objectives=(a, b))

    def assess(i: int) -> tuple[Evidence, ...]:
        return tuple(
            replace(
                row,
                checks=((SCOPE.required[0], RuleStatus.UNVERIFIED if j == 3 else row.checks[0][1]),),
                values=(Interval(a, j, j + 1), Interval(b, i, i + 2)),
            )
            for j, row in enumerate(menu(i))
        )

    anchors = tuple(range(16))
    for budget in range(1, 17):
        result = search_offsets(scope, anchors, assess, budget=budget)
        assert result.frontier == frontier(scope, tuple(row for i in anchors[:budget] for row in assess(i)))
