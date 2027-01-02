"""Reproducible finite-grid scale control, with independent integer oracle."""

from time import perf_counter

from alignment_checker.assessment import Evidence, Interval, Objective, Scope
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.offset_search import search_offsets

RULE = RevisionRef("scale", "clearance", "1")
PRICE = Objective("capital", "AUD")
SCOPE = Scope(RevisionRef("scale", "grid", "1"), (RULE,), (PRICE,))


def menu(tick: int) -> tuple[Evidence, ...]:
    """Offer eight synthetic lifts per integer offset with a changing hard boundary."""
    rows: list[Evidence] = []
    for lift in range(8):
        status = RuleStatus.PASS if tick + 4 * lift >= 3 else RuleStatus.FAIL
        cost = 10_000 + (tick + 10) ** 2 + 7 * lift**2
        rows.append(
            Evidence(
                RevisionRef("scale", str(tick), str(lift)),
                SCOPE.basis,
                ((RULE, status),),
                (Interval(PRICE, cost, cost),),
            )
        )
    return tuple(rows)


def benchmark(radius: int, *, adaptive: bool) -> tuple[int, int, float]:
    """Check the best set against one constrained quadratic minimum per lift.

    Parameters
    ----------
    radius
        Positive grid half-width in whole metres, at least 32.
    adaptive
        Use three anchors or schedule every offset.

    Returns
    -------
    tuple
        Number of profile evaluations, unvisited offsets and elapsed seconds.
    """
    if type(radius) is not int or radius < 32:
        raise ValueError("Expected integer radius of at least 32")
    anchors = (-radius, 0, radius) if adaptive else tuple(range(-radius, radius + 1))
    start = perf_counter()
    result = search_offsets(SCOPE, anchors, menu, budget=2 * radius + 1)
    seconds = perf_counter() - start
    # Project each unconstrained optimum onto its feasible half line.
    feasible = [(max(-10, 3 - 4 * k), k) for k in range(8)]
    costs = {(x, k): x * x + 20 * x + 10100 + 7 * k * k for x, k in feasible}
    expected = {(x, k) for (x, k), cost in costs.items() if cost == min(costs.values())}
    actual = {(int(r.entity_id), int(r.revision_id)) for r in result.frontier}
    missing = sum(b - a + 1 for a, b in result.gaps)
    if actual != expected or len(result.visits) + missing != 2 * radius + 1 or (not adaptive and missing):
        raise ArithmeticError("Frontier or coverage differs from analytic control")
    return sum(len(rows) for _, rows in result.visits), missing, seconds


if __name__ == "__main__":
    for size in (128, 1024, 8192):
        for sparse in (False, True):
            print(size, "adaptive" if sparse else "full", *benchmark(size, adaptive=sparse))
