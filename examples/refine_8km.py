"""Adaptive plan and profile screening on the synthetic 8 km corridor."""

import argparse
import hashlib
import json
import platform
import sys
from dataclasses import asdict, dataclass
from importlib.metadata import version
from math import isclose
from pathlib import Path
from time import perf_counter

import numpy as np

import alignment_checker
from alignment_checker.assessment import Evidence, Interval, Objective, Scope, frontier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.offset_search import search_offsets
from examples.benchmark_decisions import BUFFER_M
from examples.benchmark_earthworks import measure
from examples.benchmark_geometry import FLOOR_TOL_M, Route, build_route
from examples.benchmark_spatial import screen
from examples.refine_8km_cost import Cost, price
from examples.refine_8km_profile import materialise, proposals
from examples.refine_8km_sections import evaluate

RATES = (1000, 4000)
ANCHORS = (300, 311, 325, 350)
_PLAN_BUDGET = 16
_PROJECT = "synthetic 8 km benchmark"
_RULES = tuple(RevisionRef(_PROJECT, label, "1") for label in ("plan and profile", "sampled footprint", "crossings"))
_SCOPE = Scope(
    RevisionRef(_PROJECT, "actual daylight and measured haul", "1"),
    _RULES,
    tuple(Objective(f"wet {rate}", "AUD cents") for rate in RATES),
)


@dataclass(frozen=True, slots=True)
class Observation:
    """One independently measured mesh, including the uniform-width comparator."""

    reserve_m: float
    uniform_reserve_m: float
    footprint_m2: float
    left_max_m: float
    right_max_m: float
    eligible: bool
    cost: Cost


@dataclass(frozen=True, slots=True)
class Trial:
    """One immutable profile, with both mesh observations on the same alignment."""

    offset_m: int
    label: str
    levels_m: tuple[float, ...]
    revision: RevisionRef
    peak_pct: float
    min_k: float
    crossing_margin_m: float
    coarse: Observation
    fine: Observation

    @property
    def name(self) -> str:
        """Identify the offered design within the catalogue."""
        return f"{'N' if self.offset_m > 0 else 'S'}{abs(self.offset_m)}-{self.label}"

    def evidence(self) -> Evidence:
        """Report discrete gates and the observed range of cost on the two meshes."""
        footprint = RuleStatus.PASS if self.fine.eligible else RuleStatus.FAIL
        if self.coarse.eligible != self.fine.eligible:
            footprint = RuleStatus.UNVERIFIED
        checks = ((_RULES[0], RuleStatus.PASS), (_RULES[1], footprint), (_RULES[2], RuleStatus.PASS))
        intervals: list[Interval] = []
        for rate, objective in zip(RATES, _SCOPE.objectives, strict=True):
            costs = (self.coarse.cost.total_cents(rate), self.fine.cost.total_cents(rate))
            intervals.append(Interval(objective, min(costs), max(costs)))
        return Evidence(self.revision, _SCOPE.basis, checks, tuple(intervals))


def observe(route: Route) -> Observation:
    """Measure first-daylight geometry, drainage inventory and the staged material ledger."""
    if not route.min_actual_margin_m >= -FLOOR_TOL_M:
        raise ValueError("Unverified crossing floor")
    sweep = evaluate(route, route.step_m / 20)
    left, right = float(sweep.left_m.max()), float(sweep.right_m.max())
    spatial = screen(route, max(left, right), route.step_m)
    if (
        spatial.areas_km2 != route.crossing_areas_km2
        or abs(spatial.wet_m - 2 * len(route.crossing_s) * route.wet_half_width_m) > 1e-8
        or not np.allclose(spatial.crossing_stations_m, route.crossing_s, atol=1e-8, rtol=0)
    ):
        raise ValueError("Drainage inventory differs from the analytic route")
    if sweep.eligible != (sweep.reserve_m >= BUFFER_M and sweep.heritage_status is RuleStatus.PASS):
        raise ArithmeticError("Physical reserve and exclusion decision disagree")
    cost = price(route, sweep, spatial)
    return Observation(
        sweep.reserve_m, spatial.geometric_reserve_m, float(sweep.footprint.area), left, right, sweep.eligible, cost
    )


def assess_plan(offset: int) -> tuple[Trial, ...]:
    """Solve the profile menu once, then rebuild the same levels at two resolutions."""
    coarse = build_route(offset, 10.0, exact_floors=True)
    fine = build_route(offset, 5.0, exact_floors=True)
    rows: list[Trial] = []
    for label, levels in proposals(coarse).items():
        a, b = materialise(coarse, levels), materialise(fine, levels)
        key = b.geometry.profile.level_model
        if a.geometry.profile.level_model != key or not np.array_equal(a.vip, b.vip):
            raise ValueError("Mismatched profile identity on the two meshes")
        rows.append(
            Trial(
                offset, label, levels, key, b.peak_pct, b.min_k_m_per_pct, b.min_actual_margin_m, observe(a), observe(b)
            )
        )
    return tuple(rows)


def _amount(row: Trial, rate: int, upper: bool) -> int:
    fine = row.fine.cost.total_cents(rate)
    return max(fine, row.coarse.cost.total_cents(rate)) if upper else fine


def winners(rows: tuple[Trial, ...], rate: int, *, upper: bool = False) -> tuple[Trial, ...]:
    """Return all eligible lowest-cost ties on the fine mesh or worse of the two observations."""
    eligible = tuple(r for r in rows if r.fine.eligible and r.coarse.eligible)
    if not eligible:
        return ()
    best = min(_amount(r, rate, upper) for r in eligible)
    return tuple(sorted((r for r in eligible if _amount(r, rate, upper) == best), key=lambda r: r.name))


def _summary(rows: tuple[Trial, ...], *, upper: bool = False) -> dict[str, object]:
    return {str(rate): {r.name: _amount(r, rate, upper) for r in winners(rows, rate, upper=upper)} for rate in RATES}


def confirm(row: Trial) -> dict[str, float]:
    """Freshly measure a finalist with the production template and section kernels."""
    route = materialise(build_route(row.offset_m, 5.0, exact_floors=True), row.levels_m)
    if route.geometry.profile.level_model != row.revision or not row.coarse.eligible or not row.fine.eligible:
        raise ValueError("Expected a verified finalist with matching identity")
    current = observe(route)
    if current != row.fine:
        raise ArithmeticError(f"Non-repeatable evaluation for {row.name}")
    measured = measure(route, 0.25)
    errors = {
        "cut_m3": abs(measured.curvature_cut_m3 - current.cost.cut_m3),
        "fill_m3": abs(measured.curvature_fill_m3 - current.cost.fill_m3),
        "footprint_m2": abs(measured.footprint_area_m2 - current.footprint_m2),
        "left_m": abs(measured.left_daylight_m - current.left_max_m),
        "right_m": abs(measured.right_daylight_m - current.right_max_m),
    }
    for name, value in errors.items():
        if not isclose(value, 0, rel_tol=0, abs_tol=1e-9 if name.endswith("_m") else 1e-7):
            raise ArithmeticError(f"Production section discrepancy in {name} for {row.name}")
    return errors


def _capture() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    package = root / "src" / "alignment_checker"
    if Path(alignment_checker.__file__).resolve().parent != package.resolve():
        raise ValueError("Expected the engine from this source checkout")
    paths = sorted(
        [
            *package.rglob("*.py"),
            *Path(__file__).parent.glob("refine_8km*.py"),
            *Path(__file__).parent.glob("benchmark_*.py"),
        ],
        key=lambda p: p.as_posix(),
    )
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.resolve().relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_text(encoding="utf-8").encode()).digest())
    return {
        "python": platform.python_version(),
        "platform": sys.platform,
        "sources_sha256_lf": digest.hexdigest(),
        **{key: version(key) for key in ("numpy", "scipy", "shapely")},
    }


def run() -> dict[str, object]:
    """Run bounded search and independently enumerate every omitted integer plan."""
    start = perf_counter()
    env = _capture()
    by_offset: dict[int, tuple[Trial, ...]] = {}

    def evaluate_plan(offset: int) -> tuple[Evidence, ...]:
        if offset in by_offset:
            raise ValueError("Plan evaluated twice")
        rows = assess_plan(offset)
        by_offset[offset] = rows
        print(
            f"{offset:+d} m: {sum(r.coarse.eligible and r.fine.eligible for r in rows)} / {len(rows)} eligible",
            file=sys.stderr,
            flush=True,
        )
        return tuple(r.evidence() for r in rows)

    visits: dict[str, object] = {}
    for side, label in ((-1, "south"), (1, "north")):
        result = search_offsets(_SCOPE, tuple(sorted(side * i for i in ANCHORS)), evaluate_plan, budget=_PLAN_BUDGET)
        visits[label] = {"order": [i for i, _ in result.visits], "stop": result.stop.value, "gaps": result.gaps}
    adaptive = tuple(r for rows in by_offset.values() for r in rows)
    adaptive_end = perf_counter()
    print("Checking remaining integer grid", file=sys.stderr, flush=True)
    for distance in range(ANCHORS[0], ANCHORS[-1] + 1):
        for offset in (-distance, distance):
            if offset not in by_offset:
                evaluate_plan(offset)
    all_rows = tuple(r for i in sorted(by_offset) for r in by_offset[i])
    refs = frontier(_SCOPE, tuple(r.evidence() for r in all_rows))
    plan_only = tuple(r for r in all_rows if r.label == "original")
    original = tuple(r for r in plan_only if abs(r.offset_m) == 350)
    audit_end = perf_counter()
    finalists = {
        r.name: r
        for rate in RATES
        for group in (adaptive, all_rows)
        for upper in (False, True)
        for r in winners(group, rate, upper=upper)
    }
    if not finalists or len(plan_only) != 102:
        raise ArithmeticError("Incomplete corridor inventory")
    confirmations = {name: confirm(row) for name, row in finalists.items()}
    if env != _capture():
        raise RuntimeError("Study sources changed during execution")
    # Full levels and quantities for the adaptive short list and any missed winners.
    # Keep the rest of the grid auditable without duplicating 15 levels per trial.
    keep = {r.name for r in adaptive} | set(finalists) | {r.name for r in all_rows if r.revision in refs}
    return {
        "schema": "joint-8km-v1",
        "environment": env,
        "schedule": visits,
        "plan_budget_per_side": _PLAN_BUDGET,
        "adaptive_pairs": len(adaptive),
        "adaptive": _summary(adaptive),
        "reference_350": _summary(original),
        "horizontal_only": _summary(plan_only),
        "joint": _summary(all_rows),
        "upper_joint": _summary(all_rows, upper=True),
        "upper_adaptive": _summary(adaptive, upper=True),
        "frontier": [r.name for r in all_rows if r.revision in refs],
        "confirmed": confirmations,
        "rows": {r.name: asdict(r) for r in all_rows if r.name in keep},
        "grid": {
            r.name: {
                "reserve_m": [r.coarse.reserve_m, r.fine.reserve_m],
                "coarse_cents": [r.coarse.cost.total_cents(rate) for rate in RATES],
                "cost_cents": [r.fine.cost.total_cents(rate) for rate in RATES],
                "status": r.evidence().status(_SCOPE).value,
            }
            for r in all_rows
        },
        "elapsed_s": {
            "adaptive": adaptive_end - start,
            "remaining_grid": audit_end - adaptive_end,
            "confirm": perf_counter() - audit_end,
        },
    }


def main() -> None:
    """Write a new evidence file only when the full study succeeds."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    path = Path(parser.parse_args().output)
    if path.exists():
        raise FileExistsError(path)
    data = run()
    encoded = json.dumps(data, allow_nan=False, indent=2)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(encoded + "\n")
    print(json.dumps({k: v for k, v in data.items() if k not in {"rows", "grid"}}, allow_nan=False))


if __name__ == "__main__":
    main()
