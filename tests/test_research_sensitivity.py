"""Protect the original option inputs and the extended grid calculation."""

import json
from pathlib import Path
from typing import TypedDict, cast

import numpy as np

from examples.replay_historical_8km import ARCHIVE
from examples.research_sensitivity import BUFFERS, EARTH, WET, analyse, load_options


def test_exhaustive_archive_grid() -> None:
    """All slider settings must reproduce the committed decision groups, ties and worst excess costs."""
    saved = Path(__file__).parents[1] / "docs" / "research" / "sensitivity.json"
    receipt = analyse()
    assert receipt["settings"] == 696681
    assert receipt == json.loads(saved.read_text(encoding="utf-8"))
    assert (BUFFERS[0], BUFFERS[-1], BUFFERS.step) == (0, 400, 5)
    assert (EARTH[0], EARTH[-1], EARTH.step) == (5, 65, 1)
    assert (WET[0], WET[-1], WET.step) == (0, 7000, 50)


def test_switch_costs_and_ties() -> None:
    """Use independently derived cents and an exact equality to guard against early rounding."""
    options = {o.name: o for o in load_options()}
    s, n = options["S350"], options["N350"]
    assert n.cents(18, 0) - s.cents(18, 0) == 58501600
    assert n.cents(18, 1950) - s.cents(18, 1950) == 1171600
    assert n.cents(18, 2000) - s.cents(18, 2000) == -298400
    assert options["S300"].cents(50, 4350) == options["N300"].cents(50, 4350) == 2187098000
    assert {o.name for o in options.values() if 35000 <= o.clearance_mm < 40000} == {"S300", "N300"}


class _Route(TypedDict):
    name: str
    length: float
    reserve: float
    wet: float
    cut: int
    fill: int
    crossings: list[dict[str, float]]


class _Group(TypedDict):
    buffer_min_max_m: list[int]
    wins_per_buffer_including_ties: dict[str, int]
    ties_per_buffer: int
    max_regret_cents: dict[str, int]


def test_ungrouped_price_matrix() -> None:
    """Independently evaluate every buffer with NumPy without the rational loader or grouping algorithm."""
    routes = cast("list[_Route]", json.loads((ARCHIVE / "original-options.json").read_text(encoding="utf-8")))
    saved = ARCHIVE.parents[1] / "sensitivity.json"
    groups = cast("list[_Group]", json.loads(saved.read_text(encoding="utf-8"))["groups"])
    earth = np.arange(5, 66)[:, None]
    wet = np.arange(0, 7001, 50)[None, :]
    amounts = np.stack(
        [
            2200 * r["length"]
            + (r["cut"] + r["fill"]) * earth
            + r["wet"] * wet
            + sum(250000 + c["area"] * 25000 for c in r["crossings"])
            for r in routes
        ]
    )
    prices = np.rint(100 * amounts).astype(np.int64)
    assert np.max(np.abs(prices - 100 * amounts)) < 1e-5
    count = 0
    for b in range(0, 401, 5):
        (group,) = (g for g in groups if g["buffer_min_max_m"][0] <= b <= g["buffer_min_max_m"][1])
        eligible = [i for i, r in enumerate(routes) if r["reserve"] >= b]
        subset = prices[eligible]
        best = np.min(subset, axis=0)
        wins = subset == best
        assert int(np.count_nonzero(wins.sum(axis=0) > 1)) == group["ties_per_buffer"]
        counts = wins.sum(axis=(1, 2))
        worst = np.max(subset - best, axis=(1, 2))
        assert {routes[i]["name"]: int(n) for i, n in zip(eligible, counts, strict=True) if n} == group[
            "wins_per_buffer_including_ties"
        ]
        assert {routes[i]["name"]: int(n) for i, n in zip(eligible, worst, strict=True)} == group["max_regret_cents"]
        count += best.size
    assert count == 696681
