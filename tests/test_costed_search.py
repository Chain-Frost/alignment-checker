"""Connect a synthetic subgrade edit to earthworks, supply, rates and selection."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from corridor_control import FRAME, STAGE, model_for, ref, round_trip, section_at
from shapely import Polygon

from alignment_checker.assessment import Evidence, Interval, Objective, Scope
from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor import assess_reach
from alignment_checker.earthworks import EarthworksReach
from alignment_checker.formation import ZoneCondition, ZonePredicate, ZoneScope
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.materials import (
    Capacity,
    ConversionRule,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialFlow,
    MaterialMeasure,
    MaterialPortion,
    MaterialRef,
    MaterialState,
    MaterialTransformation,
    NodeKind,
    NodeOperation,
    audit_haul_plan,
    measure_dry_mass,
)
from alignment_checker.pricing import (
    CarbonBasis,
    Charge,
    ChargeKey,
    ChargeSupport,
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
from alignment_checker.profile_search import ProfileLimits, search_profiles
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.routes import Route, Waypoint, screen_routes
from alignment_checker.sections import ZoneBinding
from alignment_checker.spatial import ExclusionContact, ExclusionIndex, FramedPolygon
from alignment_checker.sweep import SweepSection, assess_sweep_exclusions, bound_sweep
from alignment_checker.vertical import GradeLine

LIMIT, SUPPLY, CROSS = map(ref, ("profile limits", "supply", "clearance"))
CAPEX = Objective("haul and placement", "AUD")
MAT = MaterialRef(ref("fill"), "suitable")
LOOSE, PLACED = MaterialState.LOOSE, MaterialState.COMPACTED
SOURCE = ref("synthetic evidence")
OK = RuleStatus.PASS
FREE = Capacity(None, SOURCE)


def _price(g: AlignmentGeometry, reach: EarthworksReach, rate: int | None, coverage: bool) -> Evidence:
    revision = g.profile.level_model
    gross, layer = sorted(reach.volumes, key=lambda v: v.key.layer)
    assert (gross.key.item, gross.key.state) == (MAT.revision, ref("compacted"))
    assert (layer.key.item, layer.key.state) == (ref("base"), ref("placed"))
    assert layer.volume_m3 == 10
    volume = gross.volume_m3
    mass = measure_dry_mass(
        MaterialMeasure(MAT, PLACED, SOURCE, volume_m3=volume), ConversionRule(ref("density"), MAT, PLACED, 2, SOURCE)
    )
    assert mass is not None
    graph = HaulGraphRevision(
        ref("graph"),
        FRAME.ref,
        (HaulNode("pit", NodeKind.BORROW, Capacity(150, SOURCE)), HaulNode("fill", NodeKind.FILL)),
        (HaulArc(STAGE, "road", "pit", "fill", 2000, "direct", SOURCE, OK, FREE),),
        tuple(NodeOperation(STAGE, node, OK, FREE) for node in ("pit", "fill")),
    )
    event = ref(f"move-{revision.entity_id}")
    plan = HaulPlan(
        ref(f"haul-{revision.entity_id}-{coverage}"),
        ref("scenario"),
        graph.revision,
        SOURCE if coverage else None,
        (HaulStage(STAGE),),
        (
            MaterialAccount(STAGE, "pit", MAT, LOOSE, SOURCE, production_t=mass),
            MaterialAccount(STAGE, "fill", MAT, LOOSE, SOURCE),
            MaterialAccount(STAGE, "fill", MAT, PLACED, SOURCE, consumption_t=mass),
        ),
        (MaterialFlow(STAGE, event, "pit", "fill", MAT, LOOSE, mass, ("road",)),),
        (
            MaterialTransformation(
                STAGE,
                ref(f"compact-{revision.entity_id}"),
                "fill",
                MaterialPortion(MAT, LOOSE, mass),
                (MaterialPortion(MAT, PLACED, mass),),
                SOURCE,
            ),
        ),
    )
    audit = audit_haul_plan(graph, plan, tolerance_t=0)
    (leg,) = audit.legs
    assert leg.dry_t_km is not None
    key = ChargeKey(ref("owner"), STAGE, event, "haul", Ledger.CAPEX, MeasureUnit.DRY_T_KM, MAT.revision, LOOSE.value)
    charge = Charge(key, ValueRange.exact(Decimal(leg.dry_t_km)), audit.plan, leg.status)
    support = ChargeSupport(reach.sections[0].result.request.location, reach.sections[-1].result.request.location)
    charges = [charge]
    placement_rates: list[Rate] = []
    for line, scope, unit_rate in ((gross, "compaction", 6), (layer, "layer placement", 10)):
        item = line.key.item
        state = line.key.state.entity_id
        placement = ChargeKey(
            reach.owner,
            STAGE,
            ref(f"{scope}-{revision.entity_id}"),
            scope,
            Ledger.CAPEX,
            MeasureUnit.M3,
            item,
            state,
            support,
        )
        charges.append(Charge(placement, ValueRange.exact(Decimal(line.volume_m3)), reach.sampled_envelope.ref, OK))
        placement_rates.append(
            Rate(
                Ledger.CAPEX,
                STAGE,
                scope,
                MeasureUnit.M3,
                item,
                state,
                ValueRange.exact(Decimal(unit_rate)),
                (scope,),
                SOURCE,
            )
        )
    fixed = FixedPlan(
        plan.revision,
        plan.scenario,
        SOURCE,
        (Ledger.CAPEX,),
        tuple(charges),
        (SUPPLY,),
        (HardCheck(plan.revision, SUPPLY, audit.status, plan.revision),),
    )
    cents = RoundingPolicy(2, Rounding.HALF_EVEN)
    quote = Rate(
        Ledger.CAPEX,
        STAGE,
        "haul",
        MeasureUnit.DRY_T_KM,
        MAT.revision,
        LOOSE.value,
        ValueRange.exact(Decimal(rate if rate is not None else 2)),
        ("haul",),
        SOURCE,
    )
    book = RateBook(
        ref(f"rate-{rate}"),
        FinancialBasis("AUD", date(2027, 1, 1), "synthetic", "base", cents),
        CarbonBasis(SOURCE, "synthetic", "construction", cents),
        tuple(placement_rates) if rate is None else (quote, *placement_rates),
    )
    result = price_plan(fixed, book)
    total = next(r.total for r in result.ledgers if r.ledger is Ledger.CAPEX)
    values: tuple[Interval, ...] = ()
    if total is not None:
        cost = float(total.central)
        assert Decimal(cost) == total.central
        values = (Interval(CAPEX, cost, cost),)
    z = g.profile.evaluate(50, Approach.FROM_HIGHER_S).elevation_m
    return Evidence(
        revision,
        ref(f"basis-{rate}-{coverage}"),
        ((SUPPLY, result.feasibility), (CROSS, OK if z >= 11 else RuleStatus.FAIL)),
        values,
    )


def test_haul_selection() -> None:
    """A low crossing fails clearance. An excessive embankment exceeds supply."""
    road = round_trip()
    profiles = tuple(
        replace(road.geometry.profile, level_model=ref(str(z)), elements=(GradeLine("grade", 0, 100, z, 0),))
        for z in (10.5, 11, 11.5)
    )

    def run(rate: int | None, coverage: bool) -> None:
        scope = Scope(ref(f"basis-{rate}-{coverage}"), (LIMIT, SUPPLY, CROSS), (CAPEX,))

        def check(g: AlignmentGeometry) -> Evidence:
            level = g.profile.level_model
            record = replace(road, geometry=g)
            sections = tuple(
                replace(section_at(record, s, side), trace_ref=ref(f"{level.entity_id}-{s}"))
                for s, side in ((45, Approach.FROM_HIGHER_S), (55, Approach.FROM_LOWER_S))
            )
            q = assess_reach(
                g,
                model_for(level),
                sections,
                zones=(),
                owner=ref("owner"),
                envelope=ref(f"footprint-{level.entity_id}"),
                max_candidates=4,
                area_tolerance_m2=1e-12,
            ).quantities
            assert q is not None
            return _price(g, q, rate, coverage)

        result = search_profiles(
            road.geometry, profiles, ProfileLimits(LIMIT, 10, 12, 0, 0, ()), scope, check, budget=3
        )
        if rate is None:
            assert all(not r.values for r in result.evaluated)
        else:
            assert [r.values[0].low for r in result.evaluated] == [100 * rate + 250, 240 * rate + 460, 420 * rate + 730]
        eligible = coverage and rate is not None
        assert result.frontier == ((ref("11"),) if eligible else ())
        assert result.evaluated[0].status(scope) is RuleStatus.FAIL
        assert result.evaluated[1].status(scope) is (OK if eligible else RuleStatus.UNVERIFIED)
        assert result.evaluated[2].status(scope) is RuleStatus.FAIL
        assert not result.all_failed

    run(2, True)
    run(3, True)
    run(2, False)
    run(None, True)


def test_zoned_route_reassessment() -> None:
    """An extra 2 m on the left puts the preferred alignment inside an exclusion."""
    road = round_trip()
    base = road.geometry
    original = base.plan
    alternate = replace(
        original,
        domain=replace(original.domain, ref=ref("south")),
        elements=(replace(original.elements[0], north_m=-2),),
    )
    survey = FramedPolygon(ref("survey"), FRAME, Polygon([(0, -10), (100, -10), (100, 10), (0, 10)]))
    zone = FramedPolygon(ref("wide"), FRAME, Polygon([(40, -1), (60, -1), (60, 1), (40, 1)]))
    thin = FramedPolygon(ref("thin"), FRAME, Polygon([(50.1, 5), (50.2, 5), (50.2, 5.5), (50.1, 5.5)]))
    index = ExclusionIndex(survey, (thin,))
    model = model_for()
    left, right = model.rules
    wide = replace(model.treatments[0], ref=ref("wide left"), width_m=4)
    condition = ZoneCondition(zone.ref, FRAME.ref, ZoneScope.CENTRELINE, ZonePredicate.COVERED_BY)
    model = replace(
        model,
        treatments=(*model.treatments, wide),
        rules=(left, right, replace(left, ref=ref("widen"), priority=2, zone=condition, treatment=wide.ref)),
    )
    metric = Objective("fill", "m3")
    footprint = ref("exclusion")
    scope = Scope(ref("zoned"), (LIMIT, footprint), (metric,))

    def verify(plan: HorizontalAlignment) -> Evidence:
        key = plan.domain.ref
        project = replace(base.project, ref=ref(f"project-{key.entity_id}"), alignments=(plan.domain,))
        geometry = replace(base, project=project, plan=plan, profile=replace(base.profile, alignment=key))
        record = replace(road, geometry=geometry, stations=replace(road.stations, alignment=key))
        inputs = tuple(
            replace(section_at(record, s, side), trace_ref=ref(f"{key.entity_id}-{s}"))
            for s, side in ((45, Approach.FROM_HIGHER_S), (55, Approach.FROM_LOWER_S))
        )
        result = assess_reach(
            geometry,
            model,
            inputs,
            zones=(ZoneBinding(ref("zones"), zone, survey),),
            owner=ref("owner"),
            envelope=ref(f"strip-{key.entity_id}"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )
        q = result.quantities
        assert q is not None
        # Constant ground, profile, zone membership and widths throughout this tangent.
        edges: list[SweepSection] = []
        for section in result.evaluations:
            assert section.trace is not None
            edges.append(SweepSection(section.sample.query.location.s_m, section.trace.min_u_m, section.trace.max_u_m))
        bounds = bound_sweep(
            project, plan, q.sampled_envelope.ref, edges[0], edges[1], area_gap_limit_m2=0, max_panels=1
        )
        status = assess_sweep_exclusions(bounds, index, ExclusionContact.ANY_CONTACT).status
        return Evidence(key, scope.basis, ((footprint, status),), (Interval(metric, q.fill_m3, q.fill_m3),))

    scan = screen_routes(
        (Route("original", original, (0, 1)), Route("south", alternate, (2, 3))),
        scope,
        verify,
        geometry_rule=LIMIT,
        footprint_rule=footprint,
        frame=FRAME.ref,
        waypoints=(Waypoint(0, Approach.FROM_HIGHER_S, 0, 0, 0, 2, 0),),
        max_abs_curvature_per_m=0,
        budget=2,
    )
    assert [row.values[0].low for row in scan.evaluated] == [80, 60]
    assert [row.status(scope) for row in scan.evaluated] == [RuleStatus.FAIL, OK]
    assert scan.frontier == (alternate.domain.ref,)
