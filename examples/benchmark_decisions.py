"""Price the synthetic 8 km alternatives and test bounded search against a finite oracle."""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from math import isfinite

import numpy as np

from alignment_checker.assessment import Evidence, Interval, Objective, Scope, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.pricing import (
    CarbonBasis,
    Charge,
    ChargeKey,
    FinancialBasis,
    FixedPlan,
    HardCheck,
    Ledger,
    MeasureUnit,
    Rate,
    RateBook,
    Rounding,
    RoundingPolicy,
    ValueRange,
    price_plan,
)
from alignment_checker.routes import Route, Waypoint, screen_routes
from examples.research_sensitivity import BUFFERS, EARTH, WET, load_options

RATES = (0, 1000, 2000, 4000, 5000, 10000)
BUFFER_M = 50.0


@dataclass(frozen=True, slots=True)
class Bill:
    """Synthetic measured quantities on one explicit valuation basis, with signed reserve."""

    name: str
    basis: str
    length_m: float
    cut_m3: float
    fill_m3: float
    areas_km2: tuple[float, ...]
    wet_m: float
    reserve_m: float

    def __post_init__(self) -> None:
        """Withhold prices when required measurements are absent or invalid."""
        positive = (self.length_m, *self.areas_km2)
        if not self.areas_km2 or not isfinite(self.reserve_m) or any(not isfinite(x) or x <= 0 for x in positive):
            raise ValueError("Missing or invalid route or upstream evidence")
        if any(not isfinite(x) or x < 0 for x in (self.cut_m3, self.fill_m3, self.wet_m)):
            raise ValueError("Invalid measured quantity")

    def published(self) -> Bill:
        """Apply the original display resolution before historical repricing."""
        return replace(
            self,
            basis=self.basis + "-published",
            length_m=round(self.length_m, 2),
            cut_m3=round(self.cut_m3),
            fill_m3=round(self.fill_m3),
            wet_m=round(self.wet_m, 1),
            reserve_m=round(self.reserve_m, 2),
        )

    def price_cents(self, flood_rate: int, earth_rate: int = 18) -> int:
        """Price six separately owned CAPEX items with the production ledger.

        Rates are synthetic AUD per metre of exposure and per gross cubic metre.
        The ledger checks only the study's 50 m stand-off. Its total remains
        available for comparing rejected alternatives, never for promoting them.
        """

        def ref(key: str, rev: str = "1") -> RevisionRef:
            return RevisionRef("8km", key, rev)

        def exact(value: float) -> ValueRange:
            return ValueRange.exact(Decimal(str(value)))

        owner = ref(self.name, self.basis)
        stage, rule = ref("construction"), ref("reserve")
        status = RuleStatus.PASS if self.reserve_m >= BUFFER_M else RuleStatus.FAIL
        rates: list[Rate] = []
        charges: list[Charge] = []
        quote = ref("synthetic-rates", f"{earth_rate}-{flood_rate}")
        for scope, unit, quantity, rate, state in (
            ("alignment", MeasureUnit.M, self.length_m, 2200, None),
            ("cut", MeasureUnit.M3, self.cut_m3, earth_rate, "bank"),
            ("fill", MeasureUnit.M3, self.fill_m3, earth_rate, "formed"),
            ("channels", MeasureUnit.COUNT, len(self.areas_km2), 250000, None),
            ("contributing-area", MeasureUnit.M2, sum(self.areas_km2) * 1e6, 0.025, None),
            ("exposure", MeasureUnit.M, self.wet_m, flood_rate, None),
        ):
            material = ref("earth") if state else None
            key = ChargeKey(owner, stage, ref(scope, self.basis), scope, Ledger.CAPEX, unit, material, state)
            charges.append(Charge(key, exact(quantity), owner, RuleStatus.PASS))
            rates.append(Rate(Ledger.CAPEX, stage, scope, unit, material, state, exact(rate), (scope,), quote))
        plan = FixedPlan(
            owner,
            ref("scenario", self.basis),
            ref("inventory"),
            (Ledger.CAPEX,),
            tuple(charges),
            (rule,),
            (HardCheck(owner, rule, status, owner),),
        )
        cents = RoundingPolicy(2, Rounding.HALF_EVEN)
        book = RateBook(
            quote,
            FinancialBasis("AUD", date(2027, 1, 1), "synthetic", "undiscounted", cents),
            CarbonBasis(ref("unused"), "outside scope", "outside scope", cents),
            tuple(rates),
        )
        result = price_plan(plan, book)
        total = result.ledgers[0].total
        if total is None or result.eligible != (status is RuleStatus.PASS):
            raise ValueError("Incomplete pricing or inconsistent hard-rule outcome")
        return int(total.central * 100)


def _inventory(bills: tuple[Bill, ...]) -> None:
    if not bills or len({b.basis for b in bills}) != 1 or len({b.name for b in bills}) != len(bills):
        raise ValueError("Expected distinct alternatives on one basis")


def rankings(bills: tuple[Bill, ...]) -> dict[str, object]:
    """Return full eligible order, ties and the pairwise S350/N350 break-even rate."""
    _inventory(bills)
    eligible = {b.name: b for b in bills if b.reserve_m >= BUFFER_M}
    south, north = eligible["S350"], eligible["N350"]
    delta = north.price_cents(0) - south.price_cents(0)
    return {
        "excluded": [b.name for b in bills if b.name not in eligible],
        "break_even_aud_per_m": delta / (100 * (south.wet_m - north.wet_m)),
        "ranked_cents": {str(wet): sorted((b.price_cents(wet), b.name) for b in eligible.values()) for wet in RATES},
    }


def verify_prices(bills: tuple[Bill, ...]) -> None:
    """Compare every rounded route against the independent archived price surface.

    For integer rates the price is affine in the two sliders. Identical intercepts,
    slopes and reserve bounds imply identical prices, ranks and ties throughout.
    """
    _inventory(bills)
    reference = {o.name: o for o in load_options()}
    if set(reference) != {b.name for b in bills}:
        raise ValueError("Incomplete historical inventory")
    for b in bills:
        original = reference[b.name]
        if round(1000 * b.reserve_m) != original.clearance_mm or any(
            b.price_cents(wet, earth) != original.cents(earth, wet)
            for earth, wet in ((0, 0), (1, 0), (0, 1), *((18, rate) for rate in RATES))
        ):
            raise ValueError(f"Historical price or clearance discrepancy for {b.name}")


def compare_grid(before: tuple[Bill, ...], after: tuple[Bill, ...]) -> dict[str, int]:
    """Count changes in the feasible catalogue and in the full set of cheapest routes.

    Integer cents on the published grid are exact. Other comparisons use
    unrounded binary64 arithmetic, with no tolerance for near-ties.
    """
    _inventory(before)
    _inventory(after)
    if [b.name for b in before] != [b.name for b in after]:
        raise ValueError("Different option inventory or order")
    earth = np.array(EARTH)[:, None]
    wet = np.array(WET)[None, :]

    def prices(rows: tuple[Bill, ...]) -> np.ndarray:
        cost = np.stack(
            [
                2200 * b.length_m
                + (b.cut_m3 + b.fill_m3) * earth
                + b.wet_m * wet
                + 250000 * len(b.areas_km2)
                + 25000 * sum(b.areas_km2)
                for b in rows
            ]
        )
        return np.rint(cost * 100) if rows[0].basis.endswith("-published") else cost * 100

    old, new = prices(before), prices(after)
    changed = eligibility = 0
    for buffer in BUFFERS:
        allowed = np.array([[b.reserve_m >= buffer for b in rows] for rows in (before, after)])
        if not allowed.any(axis=1).all():
            raise ValueError("Empty grid catalogue")
        eligibility += int(not np.array_equal(allowed[0], allowed[1]))
        old_winners = allowed[0, :, None, None] & (old == old[allowed[0]].min(axis=0))
        new_winners = allowed[1, :, None, None] & (new == new[allowed[1]].min(axis=0))
        changed += int(np.count_nonzero(np.any(old_winners != new_winners, axis=0)))
    return {
        "changed_buffers": eligibility,
        "changed_winner_sets": changed,
        "settings": len(BUFFERS) * len(EARTH) * len(WET),
    }


@dataclass(frozen=True, slots=True)
class Candidate:
    """Inputs to a fresh finite audit, independent of length-based ordering."""

    plan: HorizontalAlignment
    bill: Bill
    design_ok: bool


def _oracle(bill: Bill, wet: int) -> int:
    # Independent exact rational arithmetic on the measured decimal strings.
    cost = 2200 * Fraction(str(bill.length_m)) + wet * Fraction(str(bill.wet_m))
    cost += 18 * (Fraction(str(bill.cut_m3)) + Fraction(str(bill.fill_m3)))
    cost += sum(250000 + 25000 * Fraction(str(a)) for a in bill.areas_km2)
    return round(cost * 100)


def search(rows: tuple[Candidate, ...], wet: int, budgets: tuple[int, ...]) -> list[dict[str, object]]:
    """Compare family-interleaved screening and a separate exact-cent finite minimum."""
    _inventory(tuple(r.bill for r in rows))
    plans = {r.plan.domain.ref: r for r in rows}
    if len(plans) != len(rows):
        raise ValueError("Repeated plan identity")
    frame = rows[0].plan.domain.spatial_context
    project = frame.project_id
    geometry, heritage, profile = (RevisionRef(project, key, "1") for key in ("plan", "reserve", "profile"))
    score = Objective("total", "AUD cents")
    scope = Scope(RevisionRef(project, "audit", f"{rows[0].bill.basis}-{wet}"), (geometry, heritage, profile), (score,))
    proposals = tuple(
        Route(r.bill.name[0], r.plan, (abs(r.plan.domain.length_m - 8000), r.plan.domain.length_m)) for r in rows
    )

    def evaluate(plan: HorizontalAlignment) -> Evidence:
        candidate = plans[plan.domain.ref]
        bill = candidate.bill
        price = float(bill.price_cents(wet))
        clear = bill.reserve_m >= BUFFER_M
        checks = (
            (heritage, RuleStatus.PASS if clear else RuleStatus.FAIL),
            (profile, RuleStatus.PASS if candidate.design_ok else RuleStatus.FAIL),
        )
        return Evidence(plan.domain.ref, scope.basis, checks, (Interval(score, price, price),))

    results: list[dict[str, object]] = []
    for budget in budgets:
        scan = screen_routes(
            proposals,
            scope,
            evaluate,
            geometry_rule=geometry,
            footprint_rule=heritage,
            frame=frame,
            waypoints=tuple(
                Waypoint(station, Approach.FROM_HIGHER_S, station, 0, 0, 1e-8, 1e-10) for station in (0, 600)
            ),
            max_abs_curvature_per_m=1 / 1000,
            budget=budget,
        )
        expected_stop = Stop.COMPLETE if budget >= len(plans) else Stop.CAPPED
        assessed = tuple(e.candidate for e in scan.evaluated)
        if (
            scan.stop is not expected_stop
            or len(scan.order) != len(plans)
            or set(scan.order) != set(plans)
            or assessed != scan.order[:budget]
        ):
            raise ArithmeticError("Inconsistent finite assessment inventory, budget or termination")
        costs = {
            plans[e.candidate].bill.name: int(e.values[0].low)
            for e in scan.evaluated
            if e.status(scope) is RuleStatus.PASS
        }
        expected = {
            r.bill.name: _oracle(r.bill, wet)
            for e in scan.evaluated
            if (r := plans[e.candidate]).design_ok and r.bill.reserve_m >= BUFFER_M
        }
        if costs != expected:
            raise ArithmeticError("Feasibility or price differs from independent finite assessment")
        front = [plans[key].bill.name for key in scan.frontier]
        if set(front) != {name for name, price in costs.items() if price == min(costs.values())}:
            raise ArithmeticError("Inconsistent assessed frontier")
        results.append(
            {
                "budget": budget,
                "stop": scan.stop.value,
                "examined": [plans[e.candidate].bill.name for e in scan.evaluated],
                "eligible": len(costs),
                "best": front,
                "cost_cents": min(costs.values(), default=None),
            }
        )
    return results
