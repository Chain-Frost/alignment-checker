"""Evaluate every discrete slider setting in the recovered 8 km study using exact monetary comparisons."""

import json
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from itertools import product
from typing import TypedDict, cast

from examples.replay_historical_8km import ARCHIVE, verify_archive

EARTH = range(5, 66)
WET = range(0, 7001, 50)
BUFFERS = range(0, 401, 5)


class _Record(TypedDict):
    name: str
    reserve: Fraction
    length: Fraction
    crossings: list[dict[str, Fraction]]
    cut: int
    fill: int
    wet: Fraction


def _exact(value: Fraction | int) -> int:
    if value.denominator != 1:
        raise ValueError("Archive input is off the declared precision grid")
    return int(value)


@dataclass(frozen=True)
class Option:
    """One immutable option with integral quantities on the archived precision grid."""

    name: str
    clearance_mm: int
    fixed_cents: int
    volume_m3: int
    exposure_m: int

    def cents(self, earth: int, wet: int) -> int:
        """Return total cents for integer AUD/m³ and AUD/m rates."""
        return self.fixed_cents + 100 * (self.volume_m3 * earth + self.exposure_m * wet)


def load_options() -> tuple[Option, ...]:
    """Read exact quantities only after checking the historical archive and embedded listings."""
    verify_archive()
    data = (ARCHIVE / "original-options.json").read_text(encoding="utf-8")
    rows = cast("list[_Record]", json.loads(data, parse_float=Fraction))
    return tuple(
        Option(
            r["name"],
            _exact(r["reserve"] * 1000),
            _exact(
                100
                * (2200 * r["length"] + 250000 * len(r["crossings"]) + 25000 * sum(c["area"] for c in r["crossings"]))
            ),
            r["cut"] + r["fill"],
            _exact(r["wet"]),
        )
        for r in rows
    )


def _analyse(options: tuple[Option, ...], buffers: list[int]) -> dict[str, object]:
    if not options:
        raise ValueError("No eligible route for buffer group")
    wins: Counter[str] = Counter()
    ties = 0
    worst = {route.name: 0 for route in options}
    for earth, wet in product(EARTH, WET):
        prices = [(r.name, r.cents(earth, wet)) for r in options]
        best = min(price for _, price in prices)
        winners = [name for name, price in prices if price == best]
        wins.update(winners)
        ties += int(len(winners) > 1)
        for name, price in prices:
            worst[name] = max(worst[name], price - best)
    # Each regret is the maximum of pairwise affine cost differences. Its
    # maximum on the closed rate rectangle is attained at a corner.
    for r in options:
        corners = product((EARTH[0], EARTH[-1]), (WET[0], WET[-1]))
        bound = max(r.cents(e, w) - other.cents(e, w) for e, w in corners for other in options)
        if worst[r.name] != bound:
            raise ArithmeticError("Independent corner check failed")
    return {
        "buffer_min_max_m": [buffers[0], buffers[-1]],
        "buffer_count": len(buffers),
        "eligible": [r.name for r in options],
        "wins_per_buffer_including_ties": dict(sorted(wins.items())),
        "ties_per_buffer": ties,
        "max_regret_cents": worst,
        "minimax_regret": [name for name, cost in worst.items() if cost == min(worst.values())],
        "winner_at_18_and_1000": min(options, key=lambda o: o.cents(18, 1000)).name,
    }


def analyse() -> dict[str, object]:
    """Group identical feasible sets and check every discrete combination of the three sliders."""
    options = load_options()
    groups: dict[tuple[Option, ...], list[int]] = {}
    for buffer in BUFFERS:
        eligible = tuple(r for r in options if r.clearance_mm >= 1000 * buffer)
        groups.setdefault(eligible, []).append(buffer)
    return {
        "classification": "new_sensitivity_on_archived_rounded_options",
        "settings": len(EARTH) * len(WET) * len(BUFFERS),
        "rate_pairs_per_buffer": len(EARTH) * len(WET),
        "groups": [_analyse(eligible, buffers) for eligible, buffers in groups.items()],
    }


if __name__ == "__main__":
    print(json.dumps(analyse(), indent=2, allow_nan=False))
