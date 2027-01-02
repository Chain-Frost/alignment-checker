"""Run the full #12 and #13 experiments explicitly with pytest -qs tests/research_replay.py."""

import json
from collections import Counter
from math import cos, pi, sin, sqrt
from random import Random

import pytest
from test_joint import Scan, replay_offset_budget
from test_staged_haul import check_chain_closure, compare_integer_cost

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.tieins import TieIn, TieInProblem, scan_tie_ins

OFFSETS = (
    0,
    -8,
    -4,
    -2,
    -1,
    -1.5,
    -1.25,
    -1.125,
    -1.0625,
    -1.1875,
    -1.15625,
    -1.09375,
    -1.109375,
    -1.1171875,
    -1.1015625,
    -1.10546875,
)
BOUNDARY = (-1.09375, -1.1015625, -1.10546875, -1.109375)


def _record(name: str, **data: object) -> None:
    print("RESEARCH " + json.dumps({"experiment": name, **data}, sort_keys=True, allow_nan=False))


def _counts(rows: Scan) -> tuple[int, int, int]:
    counts = Counter(status for status, _ in rows.values())
    return counts[RuleStatus.PASS], counts[RuleStatus.FAIL], counts[RuleStatus.UNVERIFIED]


def test_route_budgets_and_refinement() -> None:
    """Reproduce the original finite search, then independently resolve all eight unknown assessments."""
    summaries: list[dict[str, object]] = []
    rows: Scan = {}
    for budget, expected in [(1, (0, 2, 0)), (4, (0, 6, 2)), (8, (2, 6, 8)), (12, (10, 6, 8)), (16, (18, 6, 8))]:
        fresh = replay_offset_budget(OFFSETS, budget)
        assert rows.items() <= fresh.items()
        rows = fresh
        assert _counts(rows) == expected
        eligible = [(cost, k) for k, (s, cost) in rows.items() if s is RuleStatus.PASS]
        if eligible:
            assert min(eligible)[1] == (-1.1171875, 11.0)
        summaries.append(
            {
                "budget": budget,
                "pass_fail_unknown": _counts(rows),
                "best_aud_and_key": min(eligible) if eligible else None,
            }
        )
    refined = replay_offset_budget(BOUNDARY, 4, refine=True)
    assert set(refined) == {k for k, (s, _) in rows.items() if s is RuleStatus.UNVERIFIED}
    gaps: list[float] = []
    levels = sorted({k[1] for k in rows})
    assert len(levels) == 2
    for offset in BOUNDARY:
        d = abs(offset)
        radius = (2500 + d * d) / (4 * d)
        gap = d - 1.1 - 1 / (radius - 1 + sqrt((radius - 1) ** 2 - 1))
        gaps.append(gap)
        for level in levels:
            status, cost = refined[offset, level]
            assert status is (RuleStatus.PASS if gap > 0 else RuleStatus.FAIL)
            assert cost == pytest.approx(rows[offset, level][1], rel=0, abs=1e-9)
    combined = rows | refined
    assert _counts(refined) == (6, 2, 0)
    assert _counts(combined) == (24, 8, 0)
    best, key = min((cost, k) for k, (s, cost) in combined.items() if s is RuleStatus.PASS)
    assert key == (-1.1015625, 11.0)
    assert best == pytest.approx(500.2588420631431, rel=0, abs=1e-9)
    _record(
        "joint",
        coarse=summaries,
        observed_levels_m=levels,
        refined_offsets_m=BOUNDARY,
        clearances_m=gaps,
        final_counts=_counts(combined),
        best_aud=best,
        best_offset_level_m=key,
    )


def test_staged_price_sweep() -> None:
    """Compare 160 seeded three-stage dispatches against exhaustive integer enumeration."""
    rng = Random(13)  # noqa: S311 - reproducible engineering fixture
    errors: list[float] = []
    for _ in range(160):
        rates = tuple(tuple(rng.randrange(17) for _ in range(6)) for _ in range(3))
        errors.append(compare_integer_cost(rates))
    _record("staged_prices", cases=len(errors), seed=13, max_error_aud=max(errors))


def test_four_stage_chain() -> None:
    """Recheck the stage-qualified 100,000-arc case, independently of the one-stage experiment."""
    _record("staged_chain", **check_chain_closure())


def test_projected_magnitude_tie_ins() -> None:
    """Rebuild 512 signed curves from their centres independently of the tangent solver."""
    rng = Random(12)  # noqa: S311 - reproducible engineering fixture
    errors: list[float] = []
    for i in range(512):
        x, y = rng.uniform(300000, 600000), rng.uniform(6000000, 7000000)
        a = rng.uniform(-pi, pi)
        delta = rng.uniform(0.1, 2.7) * (-1 if i % 2 else 1)
        b = a + delta
        radius = rng.uniform(20, 500)
        p, q = rng.uniform(1, 400), rng.uniform(1, 400)
        signed = radius if delta > 0 else -radius
        end_x = x + p * cos(a) + signed * (sin(b) - sin(a)) + q * cos(b)
        end_y = y + p * sin(a) + signed * (cos(a) - cos(b)) + q * sin(b)
        problem = TieInProblem(
            RevisionRef("P", "run", str(i)),
            RevisionRef("P", "frame", "1"),
            TieIn(x, y, a),
            TieIn(end_x, end_y, b),
            1e-7,
            1e-12,
            0.06,
        )
        scan = scan_tie_ins(problem, (radius,), budget=1)
        assert len(scan.plans) == 1
        errors.append(abs(scan.plans[0].domain.length_m - (p + radius * abs(delta) + q)))
        assert errors[-1] < 1e-7
    _record("tie_ins", cases=len(errors), seed=12, max_error_m=max(errors))
