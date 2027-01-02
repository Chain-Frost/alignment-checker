"""Independent inventory, monetary and numerical checks on the synthetic joint search."""

import argparse
import json
from fractions import Fraction
from math import atan2, fsum, hypot, isfinite, tan
from pathlib import Path
from typing import Never, TypedDict, cast


class _Point(TypedDict):
    reserve_m: list[float]
    cost_cents: list[int]
    coarse_cents: list[int]
    status: str


class _Cost(TypedDict):
    alignment_cents: int
    drainage_cents: int
    haul_cents: int
    earth_cents: int
    wet_m: float
    cut_m3: float
    fill_m3: float
    reuse_m3: float
    borrow_m3: float
    spoil_m3: float
    haul_dry_t_km: float
    crossing_count: int
    crossing_area_km2: float


class _Mesh(TypedDict):
    reserve_m: float
    eligible: bool
    cost: _Cost


class _Profile(TypedDict):
    levels_m: list[float]
    label: str
    offset_m: int
    peak_pct: float
    min_k: float
    crossing_margin_m: float
    coarse: _Mesh
    fine: _Mesh


class _Schedule(TypedDict):
    order: list[int]
    stop: str
    gaps: list[list[int]]


class _Study(TypedDict):
    schema: str
    grid: dict[str, _Point]
    environment: dict[str, str]
    schedule: dict[str, _Schedule]
    rows: dict[str, _Profile]
    plan_budget_per_side: int
    adaptive_pairs: int
    confirmed: dict[str, dict[str, float]]
    adaptive: dict[str, dict[str, int]]
    joint: dict[str, dict[str, int]]
    upper_joint: dict[str, dict[str, int]]
    upper_adaptive: dict[str, dict[str, int]]
    horizontal_only: dict[str, dict[str, int]]
    reference_350: dict[str, dict[str, int]]
    frontier: list[str]


_RATES = (1000, 4000)
_LABELS = ("original", "gross", "less-cut", "less-fill", "balance")


def _name(offset: int, label: str) -> str:
    return f"{'N' if offset > 0 else 'S'}{abs(offset)}-{label}"


def _invalid_constant(token: str) -> Never:
    raise ValueError(f"Non-finite JSON value {token}")


def _alignment_cents(offset: int) -> int:
    # Replace both pairs of tangent trims by their circular arc lengths.
    d = abs(offset)
    a, b = atan2(d, 1800), atan2(d, 900)
    length = fsum((5300, hypot(1800, d), hypot(900, d), 2000 * a, 2000 * b, -4000 * tan(a / 2), -4000 * tan(b / 2)))
    return round(Fraction(str(length)) * 220000)


def _ledger(cost: _Cost, offset: int) -> list[int]:
    def decimal(value: float) -> Fraction:
        return Fraction(str(value))

    measures = (
        cost["wet_m"],
        cost["cut_m3"],
        cost["fill_m3"],
        cost["reuse_m3"],
        cost["borrow_m3"],
        cost["spoil_m3"],
        cost["haul_dry_t_km"],
        cost["crossing_area_km2"],
    )
    if any(type(v) not in (float, int) or not isfinite(v) or v < 0 for v in measures):
        raise ValueError("Invalid physical measurement")
    if cost["alignment_cents"] != _alignment_cents(offset):
        raise ValueError("Inconsistent analytic alignment price")
    count = 1 if offset < 0 else 2
    wet = 220 + max(-offset, 0) * 0.84
    if (
        cost["crossing_count"] != count
        or cost["crossing_area_km2"] != 20
        or abs(cost["wet_m"] - wet) > 1e-8
        or cost["drainage_cents"] != 100 * (250000 * count + 500000)
    ):
        raise ValueError("Crossing inventory or charge changed")
    if (
        abs(cost["cut_m3"] - cost["reuse_m3"] - cost["spoil_m3"]) > 2.4e-7
        or abs(cost["fill_m3"] - cost["reuse_m3"] - cost["borrow_m3"]) > 2.4e-7
        or min(cost["borrow_m3"], cost["spoil_m3"]) != 0
    ):
        raise ValueError("Material balance changed")
    gross = decimal(cost["cut_m3"]) + decimal(cost["fill_m3"])
    parts = (cost["alignment_cents"], cost["drainage_cents"], cost["earth_cents"], cost["haul_cents"])
    if (
        any(type(x) is not int or x < 0 for x in parts)
        or cost["earth_cents"] != round(1800 * gross)
        or cost["haul_cents"] != round(200 * decimal(cost["haul_dry_t_km"]))
    ):
        raise ValueError("Inconsistent gross earthworks or haul bill")
    return [sum(parts) + round(decimal(wet) * rate * 100) for rate in _RATES]


def _best(grid: dict[str, _Point], keys: set[str], *, upper: bool = False) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for i, rate in enumerate(_RATES):
        prices: dict[str, int] = {}
        for key in keys:
            if grid[key]["status"] == "pass":
                fine = grid[key]["cost_cents"][i]
                prices[key] = max(fine, grid[key]["coarse_cents"][i]) if upper else fine
        if not prices:
            raise ValueError("No eligible profile in study control")
        lowest = min(prices.values())
        result[str(rate)] = {key: value for key, value in prices.items() if value == lowest}
    return result


def _frontier(grid: dict[str, _Point]) -> set[str]:
    # Independent pairwise check of strict dominance on two observed mesh intervals.
    low: dict[str, tuple[int, ...]] = {}
    high: dict[str, tuple[int, ...]] = {}
    for key, item in grid.items():
        if item["status"] == "pass":
            pairs = list(zip(item["coarse_cents"], item["cost_cents"], strict=True))
            low[key] = tuple(map(min, pairs))
            high[key] = tuple(map(max, pairs))
    return {key for key, a in low.items() if not any(b[0] <= a[0] and b[1] <= a[1] and b != a for b in high.values())}


def read_study(path: Path) -> _Study:
    """Reconcile pinned 102-plan inventory, all eligibility and minimum-cost ties."""
    data = cast(_Study, json.loads(path.read_bytes(), parse_constant=_invalid_constant))
    env = data.get("environment", {})
    required = ("python", "platform", "sources_sha256_lf", "numpy", "scipy", "shapely")
    if not all(isinstance(env.get(k), str) and env[k].strip() for k in required):
        raise ValueError("Missing study environment")
    digest = env["sources_sha256_lf"]
    if not env["python"].startswith("3.14.") or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Unexpected Python or source fingerprint")
    if data["plan_budget_per_side"] != 16 or set(data["schedule"]) != {"south", "north"}:
        raise ValueError("Unexpected search budget or sides")
    grid = data["grid"]
    catalogue = {_name(i, label) for i in range(-350, 351) if 300 <= abs(i) <= 350 for label in _LABELS}
    if data["schema"] != "joint-8km-v1" or set(grid) != catalogue:
        raise ValueError("Unexpected joint inventory")
    visited: set[str] = set()
    for side, sign in (("south", -1), ("north", 1)):
        schedule = data["schedule"][side]
        order = schedule["order"]
        selected = set(order)
        missing = {i for a, b in schedule["gaps"] for i in range(a, b + 1)}
        if (
            schedule["stop"] != "complete"
            or len(order) != len(selected)
            or len(order) > data["plan_budget_per_side"]
            or order[:4] != sorted(sign * k for k in (300, 311, 325, 350))
            or selected & missing
            or selected | missing != {sign * k for k in range(300, 351)}
        ):
            raise ValueError("Inconsistent search coverage")
        visited.update(_name(i, label) for i in selected for label in _LABELS)
    for key, row in grid.items():
        a, b = row["reserve_m"]
        expected = "unverified" if (a >= 50) != (b >= 50) else ("pass" if b >= 50 else "fail")
        amounts = row["cost_cents"]
        if (
            not isfinite(a)
            or not isfinite(b)
            or row["status"] != expected
            or len(amounts) != 2
            or len(row["coarse_cents"]) != 2
            or any(type(v) is not int or v <= 0 for v in (*amounts, *row["coarse_cents"]))
        ):
            raise ValueError(f"Invalid cost or status for {key}")
    lp = {k for k in grid if k.endswith("-original")}
    if (
        len(visited) != data["adaptive_pairs"]
        or data["adaptive"] != _best(grid, visited)
        or data["joint"] != _best(grid, catalogue)
        or data["upper_joint"] != _best(grid, catalogue, upper=True)
        or data["upper_adaptive"] != _best(grid, visited, upper=True)
        or data["horizontal_only"] != _best(grid, lp)
        or data["reference_350"] != _best(grid, {"N350-original", "S350-original"})
    ):
        raise ValueError("Incorrect finite winner set or missing evaluations")
    if len(data["frontier"]) != len(set(data["frontier"])) or set(data["frontier"]) != _frontier(grid):
        raise ValueError("Incorrect two-mesh frontier")
    winners = {
        key
        for summary in (data["adaptive"], data["joint"], data["upper_adaptive"], data["upper_joint"])
        for group in summary.values()
        for key in group
    }
    if set(data["confirmed"]) != winners or set(data["rows"]) != visited | winners | set(data["frontier"]):
        raise ValueError("Missing production confirmations or vertical profiles")
    for errors in data["confirmed"].values():
        if set(errors) != {"cut_m3", "fill_m3", "footprint_m2", "left_m", "right_m"} or any(
            not 0 <= e <= (1e-9 if field.endswith("_m") else 1e-7) for field, e in errors.items()
        ):
            raise ValueError("Unreconciled production measurement")
    for key, profile in data["rows"].items():
        levels = profile["levels_m"]
        if (
            key != _name(profile["offset_m"], profile["label"])
            or len(levels) != 15
            or not all(map(isfinite, levels))
            or not all(map(isfinite, (profile["peak_pct"], profile["min_k"], profile["crossing_margin_m"])))
            or not 0 <= profile["peak_pct"] <= 3.5 + 1e-8
            or not profile["min_k"] >= 40 - 1e-6
            or not profile["crossing_margin_m"] >= -1e-7
        ):
            raise ValueError(f"Invalid profile geometry for {key}")
        for i, mesh in enumerate((profile["coarse"], profile["fine"])):
            amounts = _ledger(mesh["cost"], profile["offset_m"])
            if (
                mesh["reserve_m"] != grid[key]["reserve_m"][i]
                or mesh["eligible"] != (mesh["reserve_m"] >= 50)
                or amounts != (grid[key]["cost_cents"] if i else grid[key]["coarse_cents"])
            ):
                raise ValueError(f"Inconsistent recorded measurements for {key}")
    return data


def compare(reference: Path, replay: Path, *, same_source: bool = False, cross_platform: bool = False) -> None:
    """Require comparable independently solved profiles and identical decisions."""
    if reference.samefile(replay):
        raise ValueError("Use two independent receipts")
    a, b = read_study(reference), read_study(replay)
    if cross_platform and (a["environment"]["platform"], b["environment"]["platform"]) != ("linux", "win32"):
        raise ValueError("Expected Linux reference and Windows replay")
    if (same_source or cross_platform) and a["environment"]["sources_sha256_lf"] != b["environment"][
        "sources_sha256_lf"
    ]:
        raise ValueError("Different source fingerprints")
    if (
        a["schedule"] != b["schedule"]
        or a["frontier"] != b["frontier"]
        or a["rows"].keys() != b["rows"].keys()
        or a["confirmed"].keys() != b["confirmed"].keys()
    ):
        raise ValueError("Different refinement schedule or finalists")
    for left, right in (
        (a["adaptive"], b["adaptive"]),
        (a["joint"], b["joint"]),
        (a["upper_joint"], b["upper_joint"]),
        (a["upper_adaptive"], b["upper_adaptive"]),
        (a["horizontal_only"], b["horizontal_only"]),
        (a["reference_350"], b["reference_350"]),
    ):
        if any(set(left[str(rate)]) != set(right[str(rate)]) for rate in _RATES):
            raise ValueError("Different winners")
    for k, x in a["grid"].items():
        y = b["grid"][k]
        if (
            x["status"] != y["status"]
            or any(abs(u - v) > 2e-5 for u, v in zip(x["reserve_m"], y["reserve_m"], strict=True))
            or any(abs(u - v) > 100 for u, v in zip(x["cost_cents"], y["cost_cents"], strict=True))
            or any(abs(u - v) > 100 for u, v in zip(x["coarse_cents"], y["coarse_cents"], strict=True))
        ):
            raise ValueError(f"Re-solve discrepancy for {k}")
    for key, p in a["rows"].items():
        if any(abs(u - v) > 5e-6 for u, v in zip(p["levels_m"], b["rows"][key]["levels_m"], strict=True)):
            raise ValueError(f"Profile levels differ for {key}")


def main() -> None:
    """Check one complete receipt or compare independent runs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--same-source", action="store_true")
    parser.add_argument(
        "--cross-platform", action="store_true", help="Require Linux and Windows with identical sources"
    )
    args = parser.parse_args()
    if (args.same_source or args.cross_platform) and args.reference is None:
        parser.error("Comparison flags require --reference")
    if args.reference is not None:
        compare(args.reference, args.receipt, same_source=args.same_source, cross_platform=args.cross_platform)
    else:
        read_study(args.receipt)
    print("Validated 102 plans, 510 profile pairs and both price scenarios.")


if __name__ == "__main__":
    main()
