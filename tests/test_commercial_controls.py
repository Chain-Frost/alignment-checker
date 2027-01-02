"""Portable controls for the seven comparison fixtures in docs/research/commercial.md."""

from dataclasses import replace
from datetime import date

import pytest
from corridor_control import FRAME, STAGE, model_for, ref, round_trip, section_at
from shapely import Polygon

from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulArcRate, allocate_haul
from alignment_checker.assets import (
    BeltLoad,
    ConveyorCase,
    ConveyorTransfer,
    FlightTerminal,
    MechanicalCheck,
    RailCant,
    TransferActivation,
    Traversal,
    resolve_rail_cant,
    screen_transfer,
)
from alignment_checker.contracts import EngineeringLocation, RuleStatus
from alignment_checker.corridor import assess_reach
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.interchange import EditableAlignment, ExchangeError, ExchangeStatus
from alignment_checker.interchange_twelved import TwelveDContext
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
from alignment_checker.profile_search import LevelLock, ProfileLimits
from alignment_checker.project import AlignmentDomain, ProjectSnapshot
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.vertical import GradeLine

PASS, FAIL, UNKNOWN = RuleStatus.PASS, RuleStatus.FAIL, RuleStatus.UNVERIFIED


def _box(x0: float, y0: float, x1: float, y1: float) -> Polygon:
    return Polygon(((x0, y0), (x0, y1), (x1, y1), (x1, y0)))


def _strip(record: EditableAlignment, start: float, end: float, left: float) -> tuple[float, FramedPolygon]:
    model = model_for()
    (narrow,) = model.treatments
    first, second = model.rules
    wide = replace(narrow, ref=ref(f"left-{left}"), width_m=left)
    model = replace(model, treatments=(narrow, wide), rules=(replace(first, treatment=wide.ref), second))
    sections = (section_at(record, start, Approach.FROM_HIGHER_S), section_at(record, end, Approach.FROM_LOWER_S))
    identity = f"{start}-{end}-{left}"
    reach = assess_reach(
        record.geometry,
        model,
        sections,
        zones=(),
        owner=ref("owner-" + identity),
        envelope=ref("strip-" + identity),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    ).quantities
    assert reach is not None
    assert reach.cut_m3 == 0
    return reach.fill_m3, reach.sampled_envelope


def test_left_zone_and_structure_substitution() -> None:
    """Use independent one-sided reaches at abrupt breaks and omit earthworks only under the deck."""
    record = round_trip()
    a, _ = _strip(record, 0, 4, 2)
    b, wide = _strip(record, 4, 6, 4)
    c, _ = _strip(record, 6, 10, 2)
    total, narrow = _strip(record, 0, 10, 2)
    assert (total, a + b + c, a + c) == pytest.approx((60, 64, 48), rel=0, abs=1e-9)
    survey = FramedPolygon(ref("survey"), FRAME, _box(-1, -10, 11, 10))
    feature = FramedPolygon(ref("reserve"), FRAME, _box(4.5, 5, 5.5, 5.5))
    index = ExclusionIndex(survey, (feature,))
    for policy in ExclusionContact:
        assert index.assess(narrow, policy).status is PASS
        result = index.assess(wide, policy)
        assert result.status is FAIL
        (hit,) = result.hits
        assert hit.area_m2 == pytest.approx(0.5, rel=0, abs=1e-12)


def test_locked_grade_feasibility() -> None:
    """The integral of a 1 percent grade over 100 m cannot reach a 2 m rise."""
    profile = replace(round_trip().geometry.profile, elements=(GradeLine("rise", 0, 100, 10, 0.02),))
    locks = (LevelLock(0, Approach.FROM_HIGHER_S, 10, 0), LevelLock(100, Approach.FROM_LOWER_S, 12, 0))
    limits = ProfileLimits(ref("grade"), 10, 12, 0.01, 0, locks)
    assert not limits.accepts(profile)
    assert replace(limits, max_abs_grade=0.02).accepts(profile)
    assert profile.elements[0].ordinates_at(50) == (11, 0.02)


def test_cut_borrow_and_barrier() -> None:
    """Account for a 100 t cut, capped 20 t borrow and fixed 120 t fill across a shared junction."""
    source = ref("measured")
    free = Capacity(None, source)
    nodes = (
        HaulNode("cut", NodeKind.EXCAVATION),
        HaulNode("borrow", NodeKind.BORROW, Capacity(20, source)),
        HaulNode("join", NodeKind.JUNCTION),
        HaulNode("fill", NodeKind.FILL),
    )
    arcs = tuple(
        HaulArc(STAGE, a, a, b, 1000, "direct", source, PASS, free)
        for a, b in (("cut", "join"), ("borrow", "join"), ("join", "fill"))
    )
    graph = HaulGraphRevision(
        ref("open"), FRAME.ref, nodes, arcs, tuple(NodeOperation(STAGE, n.node_id, PASS, free) for n in nodes)
    )
    material = MaterialRef(ref("earth"), "selected")
    accounts = tuple(
        MaterialAccount(
            STAGE,
            n,
            material,
            MaterialState.LOOSE,
            source,
            production_t=100 if n == "cut" else 0,
            consumption_t=120 if n == "fill" else 0,
        )
        for n in ("cut", "borrow", "fill")
    )
    plan = HaulPlan(ref("plan"), ref("case"), graph.revision, source, (HaulStage(STAGE),), accounts)
    basis = FinancialBasis("AUD", date(2027, 1, 1), "real", "fixture", RoundingPolicy(2, Rounding.HALF_EVEN))
    for factor in (1, 2):
        rates = HaulAllocationRates(
            ref(f"rate-{factor}"),
            basis,
            tuple(HaulArcRate(a, factor, source) for a in ("cut", "borrow", "join")),
            graph=graph.revision,
            stage=STAGE,
        )
        opened = allocate_haul(graph, plan, rates, tolerance_t=1e-9, tolerance_cost=1e-9)
        assert opened.status is AllocationStatus.AUDITED
        assert opened.cost == pytest.approx(240 * factor, rel=0, abs=1e-9)
        assert opened.plan is not None
        assert len(opened.plan.flows) == 2
        assert {flow.origin: flow.dry_mass_t for flow in opened.plan.flows} == {"cut": 100, "borrow": 20}
        closed = replace(graph, revision=ref("closed"), arcs=(replace(arcs[0], access=FAIL), *arcs[1:]))
        blocked = allocate_haul(
            closed,
            replace(plan, graph=closed.revision),
            replace(rates, graph=closed.revision),
            tolerance_t=1e-9,
            tolerance_cost=1e-9,
        )
        assert blocked.status in {AllocationStatus.SOLVER_INFEASIBLE, AllocationStatus.INFEASIBLE}
        assert blocked.plan is blocked.cost is None


def test_small_exclusion_and_common_reach() -> None:
    """A 0.5 m wide feature between sampled sections affects only the wide option."""
    record = round_trip()
    common, _ = _strip(record, 0, 10, 2)
    normal, narrow = _strip(record, 10, 20, 2)
    enlarged, wide = _strip(record, 10, 20, 4)
    index = ExclusionIndex(
        FramedPolygon(ref("extent"), FRAME, _box(0, -9, 21, 9)),
        (FramedPolygon(ref("protected"), FRAME, _box(14.75, 5, 15.25, 5.5)),),
    )
    assert not any(14.75 <= station <= 15.25 for station in (10, 20))
    assert index.assess(narrow, ExclusionContact.ANY_CONTACT).status is PASS
    hit = index.assess(wide, ExclusionContact.ANY_CONTACT)
    assert hit.status is FAIL
    assert hit.hits[0].area_m2 == pytest.approx(0.25, rel=0, abs=1e-12)
    assert (common + normal, common + enlarged) == pytest.approx((120, 140), rel=0, abs=1e-9)


def test_station_identity_and_exchange_loss() -> None:
    """A repeated station survives the bound LandXML round trip and blocks an incompatible parts context."""
    record = round_trip()
    assert [(m.branch_id, m.location.s_m) for m in record.stations.inverse(45)] == [("back", 45), ("ahead", 55)]
    with pytest.raises(ExchangeError) as error:
        TwelveDContext(
            "synthetic",
            record.geometry.project,
            record.stations,
            record.geometry.profile.level_model,
            ReferenceKind.SUBGRADE,
            "axis",
        )
    assert error.value.status is ExchangeStatus.BLOCKED
    assert "station_equations" in str(error.value)


def test_rail_pivot_and_direction() -> None:
    """A 120 mm physical cant has different rail RLs for centre and right pivots at the same input RL."""
    record = round_trip()
    query = SampleQuery(
        record.stations.location(50),
        ref("rail"),
        ReferenceKind.RAILHEAD,
        "pivot",
        FRAME.vertical_datum,
        Approach.FROM_HIGHER_S,
    )
    sample = AlignmentSample(query, "plan", "profile", 50, 0, 100, 0, 0, 0)
    for u, expected in ((0, (100.06, 99.94)), (-0.75, (100.12, 100))):
        model = RailCant(ref(f"cant-{u}"), query, ref("left"), ref("right"), u, -0.75, 1.5, 0.12)
        for direction, sign in ((Traversal.FORWARD, 1), (Traversal.REVERSE, -1)):
            section = resolve_rail_cant(record.geometry.project, model, sample, traversal=direction).section
            assert section is not None
            assert tuple(h.elevation_m for h in section.rails) == pytest.approx(expected, rel=0, abs=1e-12)
            assert tuple(h.rail for h in section.rails) == (model.left_rail, model.right_rail)
            assert section.crossfall_dz_du == pytest.approx(sign * 0.08, rel=0, abs=1e-15)
        assert resolve_rail_cant(record.geometry.project, model, None, traversal=Traversal.FORWARD).status is UNKNOWN


def test_two_flights_require_loaded_stop() -> None:
    """Three subjects and three operating cases require nine independent evidence bindings."""
    axes = tuple(AlignmentDomain(ref(name), FRAME.ref, 100) for name in ("a", "b"))
    project = ProjectSnapshot(ref("project"), (FRAME,), axes)

    def terminal(i: int) -> FlightTerminal:
        location = EngineeringLocation(axes[i].ref, FRAME.ref, 100 if not i else 0)
        query = SampleQuery(
            location,
            ref(f"belt-{i}"),
            ReferenceKind.BELT_CARRY,
            "axis",
            FRAME.vertical_datum,
            Approach.FROM_HIGHER_S if i else Approach.FROM_LOWER_S,
        )
        return FlightTerminal(ref(f"flight-{i}"), ref(f"port-{i}"), query, Traversal.FORWARD)

    pair = ConveyorTransfer(ref("transfer"), terminal(0), terminal(1))
    active = TransferActivation(pair.ref, STAGE, ref("access"), True, True, True, True, True)
    cases = (
        ConveyorCase(ref("empty"), BeltLoad.EMPTY),
        ConveyorCase(ref("partial"), BeltLoad.LOADED),
        ConveyorCase(ref("loaded-stop"), BeltLoad.LOADED),
    )
    rows = tuple(
        MechanicalCheck(subject, pair.ref, STAGE, case, ref(f"synthetic-{case.ref.entity_id}"), PASS)
        for case in cases
        for subject in (pair.ingress.flight, pair.ref, pair.egress.flight)
    )
    assert len(rows) == 9
    assert all(screen_transfer(project, pair, active, c, rows).status is PASS for c in cases)
    for index, row in enumerate(rows):
        assert screen_transfer(project, pair, active, row.case, rows[:index] + rows[index + 1 :]).status is UNKNOWN
