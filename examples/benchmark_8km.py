"""Audit the synthetic 8 km study with production kernels and independent controls."""

import argparse
import hashlib
import json
import platform
import sys
from dataclasses import asdict, dataclass, replace
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from typing import TypedDict, cast

import numpy as np

import alignment_checker
from alignment_checker.contracts import RuleStatus
from examples.benchmark_decisions import BUFFER_M, Bill, Candidate, compare_grid, rankings, search, verify_prices
from examples.benchmark_earthworks import Quantities, measure
from examples.benchmark_geometry import FLOOR_TOL_M, OFFSETS, Route, build_route, check_geometry
from examples.benchmark_spatial import Spatial, screen
from examples.replay_historical_8km import ARCHIVE, verify_archive

_CHECKS = "def1a1c0c2ee4712effae227811f7e909ea515715936fee3c0ad79287cb602d2"


class _Record(TypedDict):
    name: str
    offset: int
    cut: int
    fill: int
    wet: float
    reserve: float
    crossings: list[dict[str, float]]


@dataclass(frozen=True, slots=True)
class Audit:
    """One fresh solve, section sweep and spatial inventory on a declared mesh."""

    route: Route
    earth: Quantities
    space: Spatial
    bill: Bill

    def candidate(self) -> Candidate:
        """Require the independently checked profile and complete exclusion evidence."""
        valid = self.route.min_actual_margin_m >= -FLOOR_TOL_M and self.space.heritage_status is RuleStatus.PASS
        return Candidate(self.route.geometry.plan, self.bill, valid)

    def report(self) -> dict[str, object]:
        """Persist diagnostics without duplicating sampled coordinate vectors."""
        r = self.route
        return {
            "name": self.bill.name,
            "eligible_50m": _feasible(self),
            "price_cents": {str(wet): self.bill.price_cents(wet) for wet in (1000, 4000)},
            "offset_m": r.offset,
            "length_m": self.bill.length_m,
            "samples": len(r.s),
            "peak_pct": r.peak_pct,
            "min_k_m_per_pct": r.min_k_m_per_pct,
            "objective_m": r.objective_m,
            "floor_margin_m": r.min_floor_margin_m,
            "analytic_margin_m": r.min_actual_margin_m,
            "earthworks": asdict(self.earth),
            "spatial": asdict(self.space),
        }


def audit(offset: int, step: int, *, exact: bool = False) -> Audit:
    """Evaluate the complete candidate, keeping precision through to pricing."""
    if step not in (5, 10):
        raise ValueError("Expected a 5 m or 10 m study mesh")
    route = build_route(offset, step, exact_floors=exact)
    earth = measure(route, step / 20)
    space = screen(route, earth.sampled_width_m, step)
    if (
        space.areas_km2 != route.crossing_areas_km2
        or not np.allclose(space.crossing_stations_m, route.crossing_s, atol=1e-8, rtol=0)
        or abs(space.wet_m - 2 * len(space.areas_km2) * route.wet_half_width_m) > 1e-8
    ):
        raise ArithmeticError(f"Spatial discrepancy for offset {offset}")
    name = "Direct" if not offset else ("N" if offset > 0 else "S") + str(abs(offset))
    basis = f"{step}m-" + ("analytic" if exact else "sampled")
    bill = Bill(
        name,
        basis,
        route.geometry.plan.domain.length_m,
        earth.cut_m3,
        earth.fill_m3,
        space.areas_km2,
        space.wet_m,
        space.reserve_m,
    )
    return Audit(route, earth, space, bill)


def _check(row: Audit, original: _Record) -> dict[str, float]:
    errors = check_geometry(row.route, original)
    b = row.bill.published()
    if (b.name, b.cut_m3, b.fill_m3, b.reserve_m, b.wet_m) != (
        original["name"],
        original["cut"],
        original["fill"],
        original["reserve"],
        original["wet"],
    ):
        raise ArithmeticError(f"Published quantities differ for {b.name}: {b}")
    for (x, _), s, area, expected in zip(
        row.space.crossing_xy_m, row.space.crossing_stations_m, b.areas_km2, original["crossings"], strict=True
    ):
        if abs(x - expected["x"]) > 1e-8 or abs(s - expected["ch"]) > 0.05 + 1e-8 or area != expected["area"]:
            raise ArithmeticError(f"Archived crossing differs for {b.name}")
    return errors


def _records() -> tuple[list[_Record], dict[str, tuple[int, int]]]:
    verify_archive()
    checks = (ARCHIVE.parents[1] / "historical-8km-checks.txt").read_bytes()
    if hashlib.sha256(checks).hexdigest() != _CHECKS:
        raise ValueError("Refined comparison evidence changed")
    raw = cast(list[_Record], json.loads((ARCHIVE / "original-options.json").read_bytes()))
    refined: dict[str, tuple[int, int]] = {}
    for line in checks.decode().splitlines()[: len(OFFSETS)]:
        name, cut, fill, *_ = line.split()
        refined[name] = (int(cut), int(fill))
    if tuple(r["offset"] for r in raw) != OFFSETS or len(refined) != len(OFFSETS):
        raise ValueError("Incomplete historical comparison")
    return raw, refined


def _study(step: int) -> tuple[tuple[Audit, ...], dict[str, float]]:
    raw, expected = _records()
    rows: list[Audit] = []
    maxima: dict[str, float] = {}
    for record in raw:
        row = audit(record["offset"], step)
        if step == 10:
            for key, value in _check(row, record).items():
                maxima[key] = max(maxima.get(key, 0), value)
        elif (round(row.bill.cut_m3), round(row.bill.fill_m3)) != expected[row.bill.name]:
            raise ArithmeticError(f"Refined volumes differ for {row.bill.name}")
        rows.append(row)
        print(
            step,
            row.bill.name,
            round(row.bill.reserve_m, 3),
            round(row.route.min_actual_margin_m, 7),
            file=sys.stderr,
            flush=True,
        )
    return tuple(rows), maxima


def _feasible(row: Audit) -> bool:
    return row.bill.reserve_m >= BUFFER_M and row.candidate().design_ok


def _discover(rows: tuple[Audit, ...], step: int) -> tuple[Audit, ...]:
    # Finite probes, no claim of monotone feasibility or a continuous optimum.
    original = {row.route.offset: row for row in rows}
    probes: list[Audit] = []
    for side in (-1, 1):
        low, high = 300, 350
        if _feasible(original[side * low]) or not _feasible(original[side * high]):
            raise ArithmeticError("Lost the original 50 m reserve bracket")
        while high - low > 1:
            middle = (high + low) // 2
            row = audit(middle * side, step)
            probes.append(row)
            print(step, row.bill.name, row.bill.reserve_m, file=sys.stderr, flush=True)
            if _feasible(row):
                high = middle
            else:
                low = middle
    return tuple(probes)


def _evaluate(rows: tuple[Audit, ...]) -> dict[str, object]:
    n = len(rows)
    choices = tuple(r.candidate() for r in rows)
    return {str(rate): search(choices, rate, (1, 5, 6, 7, n)) for rate in (1000, 4000)}


def _correct(row: Audit) -> Bill:
    return replace(
        row.bill,
        basis=row.bill.basis + "-curvature",
        cut_m3=row.earth.curvature_cut_m3,
        fill_m3=row.earth.curvature_fill_m3,
    )


def _mesh(step: int) -> tuple[tuple[Audit, ...], dict[str, object]]:
    start = perf_counter()
    rows, maxima = _study(step)
    t1 = perf_counter()
    print("Original routes evaluated", step, file=sys.stderr, flush=True)
    probes = _discover(rows, step)
    t2 = perf_counter()
    exact = tuple(audit(offset, step, exact=True) for offset in (-350, 350))
    t3 = perf_counter()
    base = _evaluate(rows)
    expanded = _evaluate(rows + probes)
    t4 = perf_counter()
    return rows, {
        "longitudinal_m": step,
        "lateral_m": step / 20,
        "rows": [r.report() for r in rows],
        "max_archive_errors": maxima,
        "probes": [r.report() for r in probes],
        "analytic_floors": [r.report() for r in exact],
        "search": base,
        "expanded_search": expanded,
        "elapsed_s": {"original": t1 - start, "bracket": t2 - t1, "analytic_floors": t3 - t2, "screens": t4 - t3},
    }


def _fingerprint() -> dict[str, str]:
    here = Path(__file__).resolve().parent
    root = here.parent
    paths = [*sorted(here.glob("benchmark_*.py")), here / "research_sensitivity.py", here / "replay_historical_8km.py"]
    normalized = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest()
        for p in paths
    }
    package = root / "src" / "alignment_checker"
    if Path(alignment_checker.__file__).resolve().parent != package.resolve():
        raise RuntimeError("Use an editable install from this checkout to fingerprint the measured engine")
    digest = hashlib.sha256()
    for path in sorted(package.rglob("*.py"), key=lambda p: p.as_posix()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_text(encoding="utf-8").encode()).digest())
    normalized["src/alignment_checker"] = digest.hexdigest()
    return normalized


def run() -> dict[str, object]:
    """Run all integrations and controls, retaining separate price and search bases."""
    start = perf_counter()
    source = _fingerprint()
    coarse, data10 = _mesh(10)
    fine, data5 = _mesh(5)
    raw = tuple(r.bill for r in coarse)
    refined = tuple(r.bill for r in fine)
    published = tuple(b.published() for b in raw)
    fine_display = tuple(b.published() for b in refined)
    verify_prices(published)
    pricing = {
        "published": published,
        "raw": raw,
        "refined_published": fine_display,
        "refined": refined,
        "curvature": tuple(_correct(r) for r in coarse),
        "refined_curvature": tuple(_correct(r) for r in fine),
    }
    changes = {name: compare_grid(published, rows) for name, rows in pricing.items() if name != "published"}
    ranks = {name: rankings(rows) for name, rows in pricing.items()}
    maxima = {
        field: max(
            abs(getattr(a, field) / getattr(b, field) - 1) * 100 for a, b in zip(published, fine_display, strict=True)
        )
        for field in ("cut_m3", "fill_m3")
    }
    if abs(maxima["cut_m3"] - 0.22695531) > 5.01e-9 or abs(maxima["fill_m3"] - 0.26548011) > 5.01e-9:
        raise ArithmeticError("Archive mesh sensitivity changed")
    if source != _fingerprint():
        raise RuntimeError("Benchmark sources changed during evaluation")
    return {
        "schema": "synthetic-8km-v1",
        "limits": {
            "pricing": "Archive reserve rule only, 50 m in ranked lists",
            "search": "Precomputed geometry, quantities and spatial evidence. Budgets count finite assessments",
            "scope": "Synthetic subgrade screening, sampled sections and uniform spatial envelope",
        },
        "environment": {
            "platform": sys.platform,
            "python": platform.python_version(),
            **{k: version(k) for k in ("numpy", "scipy", "shapely")},
        },
        "sources_sha256_lf": source,
        "archive_sha256": verify_archive(),
        "checks_sha256": _CHECKS,
        "coarse": data10,
        "refined": data5,
        "pricing": ranks,
        "grid_vs_published": changes,
        "maximum_change_pct": maxima,
        "elapsed_s": perf_counter() - start,
    }


def main() -> None:
    """Write a complete JSON receipt only after all numerical controls pass."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = run()
    payload = json.dumps(result, allow_nan=False, indent=2) + "\n"
    with Path(args.output).open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(payload)
    print(json.dumps({k: result[k] for k in ("environment", "maximum_change_pct", "grid_vs_published", "elapsed_s")}))


if __name__ == "__main__":
    main()
