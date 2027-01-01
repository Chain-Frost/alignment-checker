"""Synthetic four-kilometre fixed-plan profile and construction-stage control."""

from datetime import date
from itertools import pairwise
from math import fsum

import pytest

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate
from alignment_checker.assessment import Evidence, Interval, Objective, Scope
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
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
from alignment_checker.profile_search import ProfileLimits, search_profiles
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.pvi import VerticalIntersection, rebuild_profile
from alignment_checker.staged_haul import allocate_staged_haul
from alignment_checker.vertical import GradeLine, VerticalProfile


def _r(s: str) -> RevisionRef:
    return RevisionRef("corridor", s, "1")


FRAME = SpatialContext(_r("frame"), "local EN", "local datum", "m", "m", DistanceBasis.GROUND)
DOMAIN = AlignmentDomain(_r("road"), FRAME.ref, 4000)
BASE = AlignmentGeometry(
    ProjectSnapshot(_r("snapshot"), (FRAME,), (DOMAIN,)),
    HorizontalAlignment(DOMAIN, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 4000, 0, 0, 0),), 0, 0),
    VerticalProfile(
        DOMAIN.ref,
        FRAME.ref,
        4000,
        "local datum",
        _r("source"),
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("grade", 0, 4000, 100, 0),),
    ),
)
COST = Objective("haul", "AUD")
GRADE, LEVEL, HAUL = map(_r, ("grade", "level", "haul"))
BASIS = FinancialBasis("AUD", date(2027, 1, 1), "real", "synthetic", RoundingPolicy(2, Rounding.HALF_EVEN))
PASS = RuleStatus.PASS


def _load(profile: VerticalProfile, start: int, step: int) -> float:
    def depth(s: int) -> float:
        approach = Approach.FROM_LOWER_S if s == 4000 else Approach.FROM_HIGHER_S
        level = profile.evaluate(s, approach).elevation_m
        assert level <= 100 if start == 0 else level >= 100
        return abs(level - 100)

    stations = range(start, start + 2000 + 1, step)
    return 12 * 2 * fsum((depth(a) + depth(b)) * step / 2 for a, b in pairwise(stations))


def _price(key: str, cut: float, fill: float, *, closed: bool = False) -> float | None:
    src = _r(key + "-inputs")
    free = Capacity(None, src)
    material = MaterialRef(_r("soil"), "suitable")
    graph_id = _r(key + "-graph")
    nodes = (
        HaulNode("cut", NodeKind.EXCAVATION),
        HaulNode("near", NodeKind.STOCKPILE),
        HaulNode("far", NodeKind.STOCKPILE),
        HaulNode("fill", NodeKind.FILL),
    )
    stages = (_r("excavate"), _r("place"))
    arcs: list[HaulArc] = []
    ops: list[NodeOperation] = []
    accounts: list[MaterialAccount] = []
    books: list[HaulAllocationRates] = []
    for i, stage in enumerate(stages):
        for name in ("near", "far", "fill" if i else "cut"):
            ops.append(NodeOperation(stage, name, PASS, Capacity(60000, src) if name == "near" else free))
            accounts.append(
                MaterialAccount(
                    stage,
                    name,
                    material,
                    MaterialState.LOOSE,
                    src,
                    production_t=cut if name == "cut" else 0,
                    consumption_t=fill if name == "fill" else 0,
                )
            )
        for pile in ("near", "far"):
            origin, dest = (pile, "fill") if i else ("cut", pile)
            access = RuleStatus.FAIL if i and closed and pile == "far" else PASS
            arcs.append(
                HaulArc(stage, pile, origin, dest, 1000 if pile == "near" else 2000, "ground", src, access, free)
            )
        books.append(
            HaulAllocationRates(
                _r(f"rates-{i}"),
                BASIS,
                tuple(HaulArcRate(pile, 1, src) for pile in ("near", "far")),
                graph=graph_id,
                stage=stage,
            )
        )
    graph = HaulGraphRevision(graph_id, FRAME.ref, nodes, tuple(arcs), tuple(ops))
    plan = HaulPlan(
        _r(key + "-plan"),
        _r("scenario"),
        graph_id,
        src,
        tuple(HaulStage(s, order_evidence=src) for s in stages),
        tuple(accounts),
    )
    result = allocate_staged_haul(graph, plan, tuple(books), tolerance_t=1e-8, tolerance_cost=1e-6)
    if closed:
        assert result.status is AllocationStatus.SOLVER_INFEASIBLE
        assert result.plan is None
        return None
    assert result.status is AllocationStatus.AUDITED
    assert result.audit is not None
    assert result.audit.status is PASS
    assert result.cost is not None
    return result.cost


def test_staged_screen() -> None:
    """Keep a cheaper low crest out and prove the mesh error and bottleneck effect."""
    profiles = tuple(
        rebuild_profile(
            BASE.profile,
            _r(f"height-{h}"),
            (VerticalIntersection(1000, 100 - h, 400), VerticalIntersection(3000, 100 + h, 400)),
            level_residual_m=1e-10,
            station_residual_m=0,
        )
        for h in (2, 4, 6)
    )
    limits = ProfileLimits(GRADE, 90, 110, 0.005, 0.0001, ())
    for step in (200, 100, 50, 25):
        scope = Scope(_r(f"mesh-{step}"), (GRADE, LEVEL, HAUL), (COST,))

        def assess(g: AlignmentGeometry, step: int = step, scope: Scope = scope) -> Evidence:
            p = g.profile
            cut, fill = _load(p, 0, step), _load(p, 2000, step)
            assert cut == pytest.approx(fill, abs=1e-8, rel=0)
            key = f"{p.level_model.entity_id}-{step}"
            # Exact mirror symmetry defines one common load for this fixture only.
            common = (cut + fill) / 2
            price = _price(key, common, common)
            assert price is not None
            crest = p.evaluate(3000, Approach.FROM_HIGHER_S).elevation_m
            status = PASS if crest >= 103 else RuleStatus.FAIL
            return Evidence(
                p.level_model, scope.basis, ((LEVEL, status), (HAUL, PASS)), (Interval(COST, price, price),)
            )

        result = search_profiles(BASE, profiles, limits, scope, assess, budget=3)
        assert result.frontier == (profiles[1].level_model,)
        low, chosen, high = result.evaluated
        assert low.values[0].low < chosen.values[0].low
        assert low.status(scope) is high.status(scope) is RuleStatus.FAIL
        # Tangent profile outside the curves. The exact cut load
        # is 94,720 t. Trapezoid deficit equals 24 * 0.008 * step² / 12.
        expected = 94720 - 0.016 * step**2
        assert _load(profiles[1], 0, step) == pytest.approx(expected, abs=1e-8, rel=0)
        assert _load(profiles[1], 2000, step) == pytest.approx(expected, abs=1e-8, rel=0)
        assert chosen.values[0].low == pytest.approx(120000 + 4 * (expected - 60000), abs=1e-6, rel=0)
    assert _price("closure", 94720, 94720, closed=True) is None
