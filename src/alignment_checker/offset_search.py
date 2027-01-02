"""Adapt a finite horizontal offset grid using independently assessed vertical alternatives."""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise

from alignment_checker.assessment import Evidence, Scope, Stop, frontier
from alignment_checker.contracts import RevisionRef, RuleStatus


@dataclass(frozen=True, slots=True)
class OffsetSearch:
    """Preserve each complete plan assessment and its profile evidence in traversal order.

    Grid indices are signed integer ticks in the caller's declared offset grid.
    Completion means no scheduled refinement remains. Only an empty list of
    gaps proves that every tick between the anchors was visited.
    """

    visits: tuple[tuple[int, tuple[Evidence, ...]], ...]
    frontier: tuple[RevisionRef, ...]
    stop: Stop
    gaps: tuple[tuple[int, int], ...]


def search_offsets(
    scope: Scope,
    anchors: tuple[int, ...],
    assess: Callable[[int], tuple[Evidence, ...]],
    *,
    budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> OffsetSearch:
    """Refine across changes of feasibility and around competitive alignment profiles.

    Parameters
    ----------
    scope
        Common evidence basis including grid origin, tick size and design inputs.
    anchors
        At least two distinct increasing grid indices. The full interval is in scope.
    assess
        Independently construct and assess every offered profile at the requested
        index. Keep the profile families in consistent order so eligibility
        changes within the menu trigger refinement. Return unique candidate
        revisions across all plans. Retain missing
        assessments as unverified evidence and hard failures as failed evidence.
    budget
        Positive cap on horizontal evaluations. A call evaluates one whole profile menu.
    cancelled
        Cooperative cancellation checked before each horizontal evaluation.

    Returns
    -------
    OffsetSearch
        Non-dominated eligible profiles among completed visits, with unvisited
        inclusive integer ranges. No inference about the interiors of skipped gaps.
    """
    if (
        type(anchors) is not tuple
        or len(anchors) < 2
        or any(type(tick) is not int for tick in anchors)
        or any(a >= b for a, b in pairwise(anchors))
    ):
        raise ValueError("Expected distinct increasing integer grid anchors")
    if type(budget) is not int or budget < 1:
        raise ValueError("Expected a positive integer plan budget")

    visited: dict[int, tuple[Evidence, ...]] = {}
    outcomes: dict[int, tuple[RuleStatus, ...]] = {}
    seen: set[RevisionRef] = set()
    survivors: tuple[Evidence, ...] = ()
    best: tuple[RevisionRef, ...] = ()

    def next_tick() -> int | None:
        if len(visited) < len(anchors):
            return anchors[len(visited)]
        active = set(best)
        competitive = {i for i, menu in visited.items() if any(e.candidate in active for e in menu)}
        choices: list[tuple[int, int, int]] = []
        for left, right in pairwise(sorted(visited)):
            if right - left < 2:
                continue
            if outcomes[left] != outcomes[right]:
                priority = 0
            elif left in competitive or right in competitive:
                priority = 1
            elif not best or RuleStatus.UNVERIFIED in outcomes[left]:
                priority = 2
            else:
                continue
            choices.append((priority, left - right, (left + right) // 2))
        return min(choices)[2] if choices else None

    stop = Stop.COMPLETE
    while (tick := next_tick()) is not None:
        if len(visited) == budget:
            stop = Stop.CAPPED
            break
        if cancelled is not None and cancelled():
            stop = Stop.CANCELLED
            break
        menu = assess(tick)
        if type(menu) is not tuple or not menu or any(type(row) is not Evidence for row in menu):
            raise ValueError("A plan requires a nonempty tuple of profile assessments")
        statuses = tuple(row.status(scope) for row in menu)
        if any(row.candidate in seen for row in menu):
            raise ValueError("Expected distinct revisions in the basis project")
        # Strict interval dominance is transitive on this fixed basis. A
        # discarded row cannot re-enter, even when its dominator is replaced.
        pool = survivors + menu
        best = frontier(scope, pool)
        retained = set(best)
        survivors = tuple(row for row in pool if row.candidate in retained)
        seen.update(row.candidate for row in menu)
        outcomes[tick] = statuses
        visited[tick] = menu
    limits = [anchors[0] - 1, *sorted(visited), anchors[-1] + 1]
    gaps = tuple((a + 1, b - 1) for a, b in pairwise(limits) if b - a > 1)
    return OffsetSearch(tuple(visited.items()), best, stop, gaps)
