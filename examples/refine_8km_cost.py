"""Price measured construction and haul quantities for the synthetic 8 km study.

The archived 8 km rates cover alignment, excavation and placement, crossing
allowances and wet centreline exposure. The costed-search control
(tests/test_costed_search.py) supplies AUD 2 per dry tonne-kilometre,
2 dry t/m³ and the 2 km allowance used for each off-corridor spur.

The synthetic haul network has one homogeneous suitable material with the
same dry density in bank and compacted states, no processing losses, and
unrestricted movement in one construction stage. Panel volumes are assigned
whole to fixed 500 m station bins by panel midpoint. Cut and fill terminals
in each bin share its centre and have zero local travel distance. The chain
runs along canonical station, with borrow 2 km before station zero and spoil
2 km beyond the route end. Only the net deficit or surplus uses those
terminals. Borrow and spoil attract haul charges. The study supplies no
purchase, tipping, intrabin travel, haul capacity or scheduling inputs.

Drainage is an installed-cost allowance for each observed crossing and its
contributing area. Wet centreline exposure is priced separately. The
allowances carry no hydraulic sizing or design limits.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise
from math import ceil, fsum, isclose, isfinite

import numpy as np
from numpy.typing import NDArray

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate, allocate_haul
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.materials import (
    Capacity,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialRef,
    MaterialState,
    NodeKind,
    NodeOperation,
)
from alignment_checker.pricing import FinancialBasis, Rounding, RoundingPolicy
from alignment_checker.waterways import ContactType
from examples.benchmark_geometry import Route
from examples.benchmark_spatial import Spatial
from examples.refine_8km_sections import Sweep

type _Array = NDArray[np.float64]

ALIGNMENT_AUD_PER_M = 2200
EARTH_AUD_PER_M3 = 18
CROSSING_AUD_EACH = 250_000
CROSSING_AUD_PER_KM2 = 25_000
HAUL_AUD_PER_DRY_T_KM = 2
DENSITY_DRY_T_PER_M3 = 2
BIN_M = 500
SPUR_M = 2000

# The binary grid makes the reduced mass ledger exactly representable. Each
# rounded cumulative mass differs from the measured mass by at most half a
# quantum (less than half a gram). Keep original volumes for earth pricing.
HAUL_MASS_QUANTUM_T = 2.0**-20
_MASS_AUDIT_T = 1e-9
_HAUL_AUDIT_AUD = 1e-7
_VOLUME_RECONCILIATION_M3 = 1e-7  # Allow binary64 accumulation over the panel mesh.
_SPATIAL_RECONCILIATION_M = 1e-8  # Same closure bound as the baseline crossing replay.
_FINANCIAL = FinancialBasis("AUD", date(2027, 1, 1), "synthetic", "undiscounted", RoundingPolicy(2, Rounding.HALF_EVEN))


@dataclass(frozen=True, slots=True)
class Cost:
    """Synthetic diagnostics, with AUD cents rounded half-even by component.

    Cut and fill retain full measured volumes in bank and compacted m³.
    Reuse, borrow and spoil are dry masses converted back at the study
    density and retain the allocation grid's precision.
    """

    alignment_cents: int
    earth_cents: int
    haul_cents: int
    drainage_cents: int
    cut_m3: float
    fill_m3: float
    reuse_m3: float
    borrow_m3: float
    spoil_m3: float
    haul_dry_t_km: float
    haul_bins: int
    wet_m: float
    crossing_count: int
    crossing_area_km2: float

    def wet_cents(self, wet_rate: int) -> int:
        """Price the measured wet centreline with a nonnegative integer AUD/m rate."""
        if type(wet_rate) is not int or wet_rate < 0:
            raise ValueError("Expected a nonnegative integer wet rate in AUD/m")
        return round(Decimal(str(self.wet_m)) * wet_rate * 100)

    def total_cents(self, wet_rate: int) -> int:
        """Sum the independently rounded component amounts in AUD cents."""
        return (
            self.alignment_cents + self.earth_cents + self.haul_cents + self.drainage_cents + self.wet_cents(wet_rate)
        )


def _bin_mass(panels: _Array, volume: float, bins: NDArray[np.int64], count: int) -> tuple[float, ...]:
    if panels.shape != bins.shape or np.any(~np.isfinite(panels)) or np.any(panels < 0):
        raise ValueError("Expected finite nonnegative cut and fill on every station panel")
    binned = np.bincount(bins, weights=panels, minlength=count)
    if not isclose(fsum(binned), volume, rel_tol=0, abs_tol=_VOLUME_RECONCILIATION_M3) or volume < 0:
        raise ValueError("Station panel volumes do not reconcile with the measured corridor total")
    quantum_count = np.cumsum(binned) * (DENSITY_DRY_T_PER_M3 / HAUL_MASS_QUANTUM_T)
    if not 0 <= quantum_count[-1] <= 2**53:
        raise ValueError("Synthetic haul mass exceeds exact ledger precision")
    rounded = (0, *(round(value) for value in map(float, quantum_count)))
    return tuple((right - left) * HAUL_MASS_QUANTUM_T for left, right in pairwise(rounded))


def _allocate(
    route: Route, centres: tuple[float, ...], cut_t: tuple[float, ...], fill_t: tuple[float, ...]
) -> tuple[float, float, float, float]:
    model = route.geometry.profile.level_model

    def ref(entity: str) -> RevisionRef:
        return RevisionRef(model.project_id, f"{model.entity_id} haul {entity}", model.revision_id)

    stage, evidence = ref("stage"), ref("synthetic input")
    material = MaterialRef(ref("material"), "suitable")
    unlimited = Capacity(None, evidence)
    imbalance_t = fsum((*fill_t, *(-mass for mass in cut_t)))
    borrow_t, spoil_t = max(0.0, imbalance_t), max(0.0, -imbalance_t)
    nodes = [
        HaulNode("borrow", NodeKind.BORROW, Capacity(borrow_t, evidence)),
        HaulNode("spoil", NodeKind.DISPOSAL, Capacity(spoil_t, evidence)),
    ]
    accounts = [
        MaterialAccount(stage, "borrow", material, MaterialState.LOOSE, evidence),
        MaterialAccount(stage, "spoil", material, MaterialState.LOOSE, evidence, consumption_t=spoil_t),
    ]
    links = [
        ("borrow", "axis-0", SPUR_M + centres[0]),
        (f"axis-{len(centres) - 1}", "spoil", route.geometry.plan.domain.length_m - centres[-1] + SPUR_M),
    ]
    for index, (cut, fill) in enumerate(zip(cut_t, fill_t, strict=True)):
        axis, source, sink = f"axis-{index}", f"cut-{index}", f"fill-{index}"
        nodes.extend(
            (HaulNode(axis, NodeKind.JUNCTION), HaulNode(source, NodeKind.EXCAVATION), HaulNode(sink, NodeKind.FILL))
        )
        accounts.extend(
            (
                MaterialAccount(stage, source, material, MaterialState.LOOSE, evidence, production_t=cut),
                MaterialAccount(stage, sink, material, MaterialState.LOOSE, evidence, consumption_t=fill),
            )
        )
        links.extend(((source, axis, 0.0), (axis, sink, 0.0)))
    for index, (left, right) in enumerate(pairwise(centres)):
        a, b = f"axis-{index}", f"axis-{index + 1}"
        links.extend(((a, b, right - left), (b, a, right - left)))

    arcs = tuple(
        HaulArc(stage, f"{a}/{b}", a, b, distance, "synthetic canonical station", evidence, RuleStatus.PASS, unlimited)
        for a, b, distance in links
    )
    operations = tuple(NodeOperation(stage, node.node_id, RuleStatus.PASS, unlimited) for node in nodes)
    graph = HaulGraphRevision(
        ref("network"), route.geometry.plan.domain.spatial_context, tuple(nodes), arcs, operations
    )
    plan = HaulPlan(ref("plan"), ref("scenario"), graph.revision, evidence, (HaulStage(stage),), tuple(accounts))
    rates = HaulAllocationRates(
        ref("rates"),
        _FINANCIAL,
        tuple(HaulArcRate(arc.arc_id, HAUL_AUD_PER_DRY_T_KM, evidence) for arc in arcs),
        graph=graph.revision,
        stage=stage,
    )
    allocated = allocate_haul(graph, plan, rates, tolerance_t=_MASS_AUDIT_T, tolerance_cost=_HAUL_AUDIT_AUD)
    if allocated.status is not AllocationStatus.AUDITED or allocated.plan is None or allocated.audit is None:
        raise ArithmeticError(f"Synthetic haul allocation {allocated.status}: {allocated.message}")

    movements = allocated.plan.flows
    borrowed = fsum(leg.dry_mass_t for leg in movements if leg.origin == "borrow")
    disposed = fsum(leg.dry_mass_t for leg in movements if leg.destination == "spoil")
    reused = fsum(leg.dry_mass_t for leg in movements if leg.origin != "borrow" and leg.destination != "spoil")
    if (borrowed, disposed, reused + disposed, reused + borrowed) != (borrow_t, spoil_t, fsum(cut_t), fsum(fill_t)):
        raise ArithmeticError("Audited movements do not conserve the reduced cut and fill ledger")
    distances = [leg.dry_t_km for leg in allocated.audit.legs]
    if any(distance is None for distance in distances):
        raise ArithmeticError("Audited haul is missing a measured dry tonne-kilometre quantity")
    dry_t_km = fsum(distance for distance in distances if distance is not None)
    # A cut of this chain forces a net movement equal to the cumulative mass
    # balance upstream. With positive inter-bin rates, simultaneous opposing
    # movements only add cost. Sum that independent minimum plus both spurs.
    balance = borrow_t
    minimum_legs = [borrow_t * links[0][2] / 1000, spoil_t * links[1][2] / 1000]
    for (left, right), cut, fill in zip(pairwise(centres), cut_t[:-1], fill_t[:-1], strict=True):
        balance += cut - fill
        minimum_legs.append(abs(balance) * (right - left) / 1000)
    if not isclose(dry_t_km, fsum(minimum_legs), rel_tol=0, abs_tol=_HAUL_AUDIT_AUD / HAUL_AUD_PER_DRY_T_KM):
        raise ArithmeticError("Audited haul differs from the independent chain minimum")
    return reused, borrowed, disposed, dry_t_km


def price(route: Route, sweep: Sweep, spatial: Spatial) -> Cost:
    """Price the measured candidate even when its independent checks reject it.

    Parameters
    ----------
    route : Route
        Canonical station mesh covering the production plan in metres.
    sweep : Sweep
        Continuous cut and fill panel integrals in m³, tied to the route's
        plan, level model and station mesh.
    spatial : Spatial
        Crossing inventory with contributing areas in km² and centreline wet
        exposure in metres.

    Returns
    -------
    Cost
        Component prices and audited haul quantities for the synthetic scope.
    """
    domain = route.geometry.plan.domain
    if sweep.plan_ref != domain.ref or sweep.level_model != route.geometry.profile.level_model:
        raise ValueError("Earthwork revisions differ from the priced plan or profile")
    length = domain.length_m
    s = route.s
    if s.ndim != 1 or s.size < 2 or np.any(~np.isfinite(s)) or s[0] != 0 or s[-1] != length or np.any(np.diff(s) <= 0):
        raise ValueError("Expected strictly increasing stations covering the full canonical route")
    if not np.array_equal(s, sweep.s_m):
        raise ValueError("Earthwork stations differ from the priced route")
    count = ceil(length / BIN_M)
    edges = tuple(min(index * BIN_M, length) for index in range(count + 1))
    centres = tuple((left + right) / 2 for left, right in pairwise(edges))
    bins = np.minimum(((s[:-1] + s[1:]) / (2 * BIN_M)).astype(np.int64), count - 1)
    cut_t = _bin_mass(sweep.panel_cut_m3, sweep.cut_m3, bins, count)
    fill_t = _bin_mass(sweep.panel_fill_m3, sweep.fill_m3, bins, count)

    crossings = spatial.areas_km2
    crossing_count = len(crossings)
    crossing_xy = np.column_stack((route.crossing_x, np.full_like(route.crossing_x, route.offset)))
    contact = ContactType.TRANSVERSE if route.offset else ContactType.AMBIGUOUS
    expected_wet_m = 2 * crossing_count * route.wet_half_width_m
    if (
        not crossings
        or crossings != route.crossing_areas_km2
        or crossing_count != len(spatial.crossing_stations_m)
        or crossing_count != len(spatial.crossing_xy_m)
        or crossing_count != len(route.crossing_s)
        or crossing_count != len(crossing_xy)
        or spatial.crossing_contacts != (contact,) * crossing_count
        or any(not isfinite(area) or area <= 0 for area in crossings)
        or not np.allclose(spatial.crossing_stations_m, route.crossing_s, rtol=0, atol=_SPATIAL_RECONCILIATION_M)
        or not np.allclose(spatial.crossing_xy_m, crossing_xy, rtol=0, atol=_SPATIAL_RECONCILIATION_M)
        or not 0 <= spatial.wet_m <= length
        or not isclose(spatial.wet_m, expected_wet_m, rel_tol=0, abs_tol=_SPATIAL_RECONCILIATION_M)
    ):
        raise ValueError("Expected complete crossing and exposure evidence for the priced route")

    reused, borrowed, disposed, dry_t_km = _allocate(route, centres, cut_t, fill_t)
    gross = Decimal(str(sweep.cut_m3)) + Decimal(str(sweep.fill_m3))
    area = sum(Decimal(str(value)) for value in crossings)
    return Cost(
        alignment_cents=round(Decimal(str(length)) * ALIGNMENT_AUD_PER_M * 100),
        earth_cents=round(gross * EARTH_AUD_PER_M3 * 100),
        haul_cents=round(Decimal(str(dry_t_km)) * HAUL_AUD_PER_DRY_T_KM * 100),
        drainage_cents=round((crossing_count * CROSSING_AUD_EACH + area * CROSSING_AUD_PER_KM2) * 100),
        cut_m3=sweep.cut_m3,
        fill_m3=sweep.fill_m3,
        reuse_m3=reused / DENSITY_DRY_T_PER_M3,
        borrow_m3=borrowed / DENSITY_DRY_T_PER_M3,
        spoil_m3=disposed / DENSITY_DRY_T_PER_M3,
        haul_dry_t_km=dry_t_km,
        haul_bins=count,
        wet_m=spatial.wet_m,
        crossing_count=crossing_count,
        crossing_area_km2=float(area),
    )
