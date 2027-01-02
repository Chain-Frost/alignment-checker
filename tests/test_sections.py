"""Synthetic independent section witnesses for ADR-0008."""

from dataclasses import dataclass, replace
from math import fsum, pi

import pytest
from shapely import Polygon

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.formation import (
    AssetKind,
    ComponentOperator,
    ComponentPlacement,
    ComponentSpec,
    HeightBand,
    HeightCondition,
    SectionPoint,
    SectionRequest,
    Side,
    StationSpan,
    TemplateRevision,
    Transition,
    TransitionKind,
    TreatmentRule,
    ZoneCondition,
    ZonePredicate,
    ZoneScope,
)
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.sections import (
    EvaluatedSection,
    HeightProbe,
    LayerBinding,
    QuantityScope,
    SectionIssue,
    SectionModel,
    SideLeg,
    SideTransition,
    SideTreatment,
    TerrainProfile,
    ZoneBinding,
    evaluate_section,
    gross_area,
)
from alignment_checker.spatial import FramedPolygon

# Predeclared in the #8 scope claim. These are absolute fixture limits only.
METRES = 1e-9
SQUARE_METRES = 1e-9


def _ref(name: str) -> RevisionRef:
    return RevisionRef("synthetic", name, "1")


_FRAME = SpatialContext(_ref("frame"), "ground EN", "local Z", "m", "m", DistanceBasis.GROUND)
_ROAD = _ref("road")
_ZERO_PIVOT = SectionPoint(0, 0)
_PROJECT = ProjectSnapshot(_ref("snapshot"), (_FRAME,), (AlignmentDomain(_ROAD, _FRAME.ref, 10),))
_SCOPE_CUT = QuantityScope(_ref("earthworks"), _ref("bank soil"))
_SCOPE_FILL = QuantityScope(_ref("earthworks"), _ref("placed earth"))
_CUT = SideTreatment(_ref("cut"), "platform", 2, (SideLeg("batter", 6, 6, True),))
_FILL = SideTreatment(_ref("fill"), "platform", 2, (SideLeg("batter", 6, -6, True),))
_WIDE = replace(_CUT, ref=_ref("wide"), width_m=4)
_LEVEL = replace(_CUT, ref=_ref("level"), legs=(SideLeg("batter", 6, 0, True),))


def _placement(slot: str, operator: ComponentOperator) -> ComponentPlacement:
    return ComponentPlacement(slot, ComponentSpec(_ref(slot), _ref("resolved-schema"), operator, (), (), ()), ())


_TEMPLATE = TemplateRevision(
    _ref("template"),
    _ref("criteria"),
    (AssetKind.ROAD,),
    (
        _placement("platform", ComponentOperator.PLATFORM),
        _placement("drain", ComponentOperator.DRAIN),
        _placement("batter", ComponentOperator.BATTER),
        _placement("bench", ComponentOperator.BENCH),
        _placement("wall", ComponentOperator.WALL),
        _placement("base", ComponentOperator.LAYER),
        _placement("surface", ComponentOperator.LAYER),
    ),
)


def _rule(
    name: str,
    side: Side,
    condition: HeightCondition,
    treatment: SideTreatment,
    priority: int = 0,
    band: HeightBand | None = None,
    zone: ZoneCondition | None = None,
) -> TreatmentRule:
    return TreatmentRule(
        _ref(name),
        _TEMPLATE.criteria,
        "batter",
        side,
        AssetKind.ROAD,
        _ref("stage"),
        StationSpan(0, 10, True),
        _ref(f"{side}-fixed-edge"),
        _ref("subgrade"),
        condition,
        (band or HeightBand(0, None)) if condition is not HeightCondition.LEVEL else None,
        zone,
        priority,
        treatment.ref,
    )


_LEFT = _rule("left-cut", Side.LEFT, HeightCondition.CUT, _CUT)
_RIGHT = _rule("right-fill", Side.RIGHT, HeightCondition.FILL, _FILL)


def _model(
    *rules: TreatmentRule,
    treatments: tuple[SideTreatment, ...] = (_CUT, _FILL, _WIDE),
    transitions: tuple[SideTransition, ...] = (),
    layers: tuple[LayerBinding, ...] = (),
) -> SectionModel:
    return SectionModel(
        _TEMPLATE,
        _ref("rules"),
        _ref("stage"),
        _ref("case"),
        _ref("policy"),
        _ref("evaluator"),
        _ref("fixture tolerance"),
        treatments,
        (
            HeightProbe(_ref("left-fixed-edge"), _ref("subgrade"), 2, 0),
            HeightProbe(_ref("right-fixed-edge"), _ref("subgrade"), -2, 0),
        ),
        rules,
        layers,
        _SCOPE_CUT,
        _SCOPE_FILL,
        transitions,
        _ref("linear interpolation"),
        _ref("one-sided endpoints"),
    )


_ASYMMETRIC = (((-8, -1), (-2, -1), (2, 2), (8, 2)),)


@dataclass(frozen=True, slots=True)
class _Case:
    request: SectionRequest
    terrain: TerrainProfile

    def evaluate(self, model: SectionModel, *zones: ZoneBinding, budget: int = 8) -> EvaluatedSection:
        return evaluate_section(
            _PROJECT, self.request, self.terrain, model, trace_ref=_ref("trace"), zones=zones, max_candidates=budget
        )


def _case(
    runs: tuple[tuple[tuple[float, float], ...], ...] = _ASYMMETRIC,
    *,
    station: float = 1,
    heading: float = 0,
    pivot: SectionPoint = _ZERO_PIVOT,
    crossfall: float = 0,
    approach: Approach = Approach.FROM_HIGHER_S,
) -> _Case:
    location = EngineeringLocation(_ROAD, _FRAME.ref, station)
    request = SectionRequest(
        location,
        AssetKind.ROAD,
        _ref("subgrade"),
        pivot,
        crossfall,
        _ref("terrain"),
        _ref("zones"),
        _TEMPLATE.ref,
        _ref("rules"),
        _ref("stage"),
        _ref("case"),
        _ref("policy"),
    )
    query = SampleQuery(location, request.reference_level, ReferenceKind.SUBGRADE, "earthworks", "local Z", approach)
    sample = AlignmentSample(
        query, "plan-tangent", "level-line", station, 0, pivot.z_m - pivot.u_m * crossfall, heading, 0, 0
    )
    terrain = TerrainProfile(
        request.terrain, sample, _FRAME, tuple(tuple(SectionPoint(u, z) for u, z in run) for run in runs)
    )
    return _Case(request, terrain)


def _issues(evaluated: EvaluatedSection) -> set[SectionIssue]:
    return {diagnostic.issue for diagnostic in evaluated.diagnostics}


def _zone(
    name: str,
    min_left: float,
    *,
    scope: ZoneScope = ZoneScope.COMPONENT_ENVELOPE,
    predicate: ZonePredicate = ZonePredicate.INTERSECTS_INCLUDING_BOUNDARY,
) -> tuple[ZoneCondition, ZoneBinding]:
    polygon = FramedPolygon(_ref(name), _FRAME, Polygon(((-20, min_left), (20, min_left), (20, 10), (-20, 10))))
    coverage = FramedPolygon(_ref(f"{name} coverage"), _FRAME, Polygon(((-40, -20), (40, -20), (40, 20), (-40, 20))))
    return ZoneCondition(polygon.ref, _FRAME.ref, scope, predicate), ZoneBinding(_ref("zones"), polygon, coverage)


def test_asymmetric_mixed_prism_areas_and_closed_polygons() -> None:
    """Recover both wedges and the two parts of the platform independently."""
    evaluated = _case(heading=pi / 2).evaluate(_model(_LEFT, _RIGHT))
    result = evaluated.result
    assert result.status is RuleStatus.PASS
    assert evaluated.trace is not None
    assert evaluated.trace.right_xy == pytest.approx((4, 0), abs=METRES, rel=0)
    assert evaluated.trace.left_xy == pytest.approx((-3, 0), abs=METRES, rel=0)
    assert evaluated.sample.query.location == result.request.location
    assert gross_area(result, HeightCondition.CUT) == pytest.approx(14 / 3, abs=SQUARE_METRES, rel=0)
    assert gross_area(result, HeightCondition.FILL) == pytest.approx(7 / 6, abs=SQUARE_METRES, rel=0)
    for condition, expected in ((HeightCondition.CUT, 2), (HeightCondition.FILL, 0.5)):
        wedge = sum(
            polygon.area_m2
            for polygon in result.materials
            if polygon.condition is condition and any(abs(point.u_m) > 2 for point in polygon.ring)
        )
        assert wedge == pytest.approx(expected, abs=SQUARE_METRES, rel=0)
    shapes = [Polygon([(vertex.u_m, vertex.z_m) for vertex in polygon.ring]) for polygon in result.materials]
    assert all(shape.is_valid for shape in shapes)
    for shape, polygon in zip(shapes, result.materials, strict=True):
        assert shape.area == pytest.approx(polygon.area_m2, abs=SQUARE_METRES, rel=0)
    assert not any(a.relate_pattern(b, "T********") for i, a in enumerate(shapes) for b in shapes[i + 1 :])


def test_crossfall_noncentral_pivot_and_separate_stacked_layers() -> None:
    """Apply declared crossfall and measure only the layers' owned support."""
    case = _case((((-8, 0), (8, 0)),), pivot=SectionPoint(0.5, 0.125), crossfall=0.25)
    left = _rule("left-fill", Side.LEFT, HeightCondition.FILL, _FILL)
    right = _rule("right-cut", Side.RIGHT, HeightCondition.CUT, _CUT)
    base = LayerBinding("base", QuantityScope(_ref("base item"), _ref("base placed")), 0.25)
    surface = LayerBinding("surface", QuantityScope(_ref("surface item"), _ref("surface placed")), 0.125)
    evaluated = case.evaluate(_model(left, right, layers=(base, surface)))
    assert evaluated.result.status is RuleStatus.PASS
    assert gross_area(evaluated.result, HeightCondition.CUT) == pytest.approx(0.625, abs=SQUARE_METRES, rel=0)
    assert gross_area(evaluated.result, HeightCondition.FILL) == pytest.approx(0.625, abs=SQUARE_METRES, rel=0)
    assert [polygon.area_m2 for polygon in evaluated.layers] == pytest.approx((1, 0.5), abs=SQUARE_METRES, rel=0)
    assert evaluated.layers[0].ring[2:4] == tuple(reversed(evaluated.layers[1].ring[:2]))


@pytest.mark.parametrize(("height", "expected"), [(1.999, "low"), (2.0, "high"), (2.001, "high")])
def test_height_band_endpoint(height: float, expected: str) -> None:
    """The exact threshold belongs to the lower-inclusive second band."""
    low = _rule("low", Side.LEFT, HeightCondition.CUT, _CUT, band=HeightBand(0, 2))
    high = _rule("high", Side.LEFT, HeightCondition.CUT, _WIDE, band=HeightBand(2, 4))
    case = _case((((-8, -1), (-2, -1), (2, height), (8, height)),))
    evaluated = case.evaluate(_model(low, high, _RIGHT))
    assert evaluated.result.status is RuleStatus.PASS
    assert evaluated.result.sides[0].rules == (_ref(expected),)


def test_level_is_explicit() -> None:
    """Zero height has its own rule and selects a point contact at the edge."""
    case = _case((((-8, 0), (8, 0)),))
    model = _model(
        _rule("left-level", Side.LEFT, HeightCondition.LEVEL, _LEVEL),
        _rule("right-level", Side.RIGHT, HeightCondition.LEVEL, _LEVEL),
        treatments=(_LEVEL,),
    )
    evaluated = case.evaluate(model)
    assert evaluated.result.status is RuleStatus.PASS
    assert not evaluated.result.materials
    assert evaluated.trace is not None
    assert evaluated.trace.max_u_m == 2
    assert evaluated.trace.min_u_m == -2
    assert case.evaluate(_model(_LEFT, _RIGHT)).result.status is RuleStatus.UNVERIFIED


def test_drain_and_bench() -> None:
    """Integrate drain, rising batter, bench and first daylight separately."""
    slope = replace(
        _CUT,
        legs=(
            SideLeg("drain", 1, -1, False),
            SideLeg("drain", 1, 1, False),
            SideLeg("batter", 1, 1, True),
            SideLeg("bench", 1, 0, True),
            SideLeg("batter", 4, 4, True),
        ),
    )
    case = _case((((-8, -1), (-2, -1), (0, 2), (10, 2)),))
    evaluated = case.evaluate(_model(_LEFT, _RIGHT, treatments=(slope, _FILL)))
    assert evaluated.result.status is RuleStatus.PASS
    assert evaluated.trace is not None
    assert evaluated.trace.max_u_m == pytest.approx(7, abs=METRES, rel=0)
    assert [line.component_slot for line in evaluated.result.sides[0].breaklines] == [
        "platform",
        "drain",
        "drain",
        "batter",
        "bench",
        "batter",
    ]
    left_cut = sum(
        poly.area_m2
        for poly in evaluated.result.materials
        if poly.condition is HeightCondition.CUT and min(p.u_m for p in poly.ring) >= 0
    )
    assert left_cut == pytest.approx(12, abs=SQUARE_METRES, rel=0)


def test_first_daylight_and_multiple_hits() -> None:
    """Retain later intersections while using the nearest admissible hit."""
    case = _case((((-8, -1), (-2, -1), (2, 2), (3, 1), (4, 3), (5, 3), (6, 2), (8, 2)),))
    evaluated = case.evaluate(_model(_LEFT, _RIGHT))
    assert evaluated.result.status is RuleStatus.PASS
    side = evaluated.result.sides[0]
    assert tuple(hit.point for hit in side.daylight_candidates) == (SectionPoint(3, 1), SectionPoint(5, 3))
    assert side.daylight_selected == side.daylight_candidates[0].ref
    assert evaluated.trace is not None
    assert evaluated.trace.max_u_m == 3


def test_missing_support_and_definite_no_daylight() -> None:
    """A censored search is unverified and a covered, exhausted one fails."""
    gap = _case((((-2.5, -1), (-2, -1), (2, 2), (8, 2)),))
    observed = gap.evaluate(_model(_LEFT, _RIGHT))
    assert observed.result.status is RuleStatus.UNVERIFIED
    assert SectionIssue.TERRAIN_GAP in _issues(observed)
    assert observed.trace is None
    tail_gap = _case((((-4, -1), (-2, -1), (2, 2), (8, 2)),))
    observed = tail_gap.evaluate(_model(_LEFT, _RIGHT))
    assert observed.result.status is RuleStatus.PASS
    assert SectionIssue.INCOMPLETE_DAYLIGHT_INVENTORY in _issues(observed)
    falling = _case((((-8, -13), (-2, -1), (2, 2), (8, 2)),))
    observed = falling.evaluate(_model(_LEFT, _RIGHT))
    assert observed.result.status is RuleStatus.FAIL
    assert SectionIssue.NO_DAYLIGHT in _issues(observed)
    assert observed.trace is None
    with pytest.raises(ValueError, match="passing section"):
        gross_area(observed.result, HeightCondition.FILL)


def test_priorities_exact_contact_and_conflict() -> None:
    """Test geographic scope and independently diagnose incompatible ties."""
    condition, boundary = _zone("daylight edge", 4)
    second, overlap = _zone("overlap", 2.5)
    rule = _rule("higher", Side.LEFT, HeightCondition.CUT, _WIDE, 3, zone=condition)
    lower = _rule("lower", Side.LEFT, HeightCondition.CUT, _CUT, 2, zone=second)
    case = _case()
    selected = case.evaluate(_model(_LEFT, _RIGHT, rule, lower), boundary, overlap)
    assert selected.result.status is RuleStatus.PASS
    assert selected.result.sides[0].rules == (_ref("higher"),)
    assert selected.trace is not None
    assert selected.trace.max_u_m == 6

    selected = case.evaluate(_model(_LEFT, _RIGHT, rule, replace(lower, priority=3)), boundary, overlap)
    assert selected.result.status is RuleStatus.UNVERIFIED
    assert SectionIssue.RULE_CONFLICT in _issues(selected)

    centreline = replace(rule, zone=replace(condition, scope=ZoneScope.CENTRELINE))
    selected = case.evaluate(_model(_LEFT, _RIGHT, centreline), boundary)
    assert selected.result.sides[0].rules == (_LEFT.ref,)
    interior = replace(rule, zone=replace(condition, predicate=ZonePredicate.INTERIOR_INTERSECTS))
    # Both narrow and wide are self-consistent under this boundary policy.
    # Explicit priority selects the wide treatment.
    selected = case.evaluate(_model(_LEFT, _RIGHT, interior), boundary)
    assert selected.result.sides[0].rules == (interior.ref,)


def test_cycle_unknown_candidates_and_budget() -> None:
    """Bound circular selectors and retain unresolved alternatives by priority."""
    condition, binding = _zone("outside narrow footprint", 5)
    wide = _rule("wide base", Side.LEFT, HeightCondition.CUT, _WIDE, 5)
    narrow = _rule("narrow in zone", Side.LEFT, HeightCondition.CUT, _CUT, 10, zone=condition)
    case = _case()
    cyclical = case.evaluate(_model(wide, narrow, _RIGHT), binding)
    assert cyclical.result.status is RuleStatus.UNVERIFIED
    assert SectionIssue.NO_SELF_CONSISTENT_TREATMENT in _issues(cyclical)
    exhausted = case.evaluate(_model(wide, narrow, _RIGHT), binding, budget=1)
    assert SectionIssue.CANDIDATE_BUDGET_EXHAUSTED in _issues(exhausted)

    short = _case((((-8, -1), (-2, -1), (2, 2), (4.5, 2)),))
    high_wide = replace(wide, priority=10, zone=condition)
    unresolved = short.evaluate(_model(replace(_LEFT, priority=5), high_wide, _RIGHT), binding)
    assert unresolved.result.status is RuleStatus.UNVERIFIED
    assert SectionIssue.UNKNOWN_ELIGIBILITY in _issues(unresolved)
    selected = short.evaluate(_model(replace(_LEFT, priority=15), high_wide, _RIGHT), binding)
    assert selected.result.status is RuleStatus.PASS
    assert SectionIssue.UNKNOWN_ELIGIBILITY in _issues(selected)
    assert selected.trace is not None
    assert selected.trace.max_u_m == 4


def test_gap_before_hit_keeps_observed_later_hit_unselected() -> None:
    """A terrain gap cannot be jumped to use a farther daylight candidate."""
    case = _case((((-8, -1), (-2, -1), (2, 2), (3, 2)), ((3.5, 2), (8, 2))))
    evaluated = case.evaluate(_model(_LEFT, _RIGHT))
    assert evaluated.result.status is RuleStatus.UNVERIFIED
    left = evaluated.result.sides[0]
    assert left.daylight_candidates[0].point == SectionPoint(4, 2)
    assert left.daylight_selected is None


def test_linear_and_one_sided_transitions() -> None:
    """Evaluate a compatible blend and both sides of an approved sharp change."""
    source = replace(_LEFT, stations=StationSpan(0, 8, False))
    target = replace(_LEFT, ref=_ref("target"), treatment=_WIDE.ref, stations=StationSpan(8, 10, True))
    blend = Transition(
        _ref("width transition"),
        _CUT.ref,
        _WIDE.ref,
        6,
        8,
        TransitionKind.CONTINUOUS,
        _ref("one-sided endpoints"),
        _ref("linear interpolation"),
    )
    model = _model(source, target, _RIGHT, transitions=(SideTransition(Side.LEFT, blend),))
    assert model.station_boundaries() == (0, 6, 8, 10)
    for station, expected in ((6, 4), (7, 5), (8, 6)):
        evaluated = _case(station=station).evaluate(model)
        assert evaluated.result.status is RuleStatus.PASS
        assert len(evaluated.result.sides) == 2
        width = fsum(abs(side.breaklines[0].points[-1].u_m) for side in evaluated.result.sides)
        assert width == pytest.approx(expected, abs=METRES, rel=0)

    abrupt = replace(blend, start_m=8, kind=TransitionKind.ABRUPT, method=None)
    model = replace(model, transitions=(SideTransition(Side.LEFT, abrupt),))
    for approach, expected in ((Approach.FROM_LOWER_S, 4), (Approach.FROM_HIGHER_S, 6)):
        evaluated = _case(station=8, approach=approach).evaluate(model)
        assert evaluated.result.status is RuleStatus.PASS
        assert evaluated.trace is not None
        assert evaluated.trace.max_u_m == expected

    wall = replace(_WIDE, legs=(SideLeg("wall", 6, 6, True),))
    bad = replace(model, transitions=(SideTransition(Side.LEFT, blend),), treatments=(_CUT, _FILL, wall))
    unsupported = _case(station=7).evaluate(bad)
    assert unsupported.result.status is RuleStatus.UNVERIFIED
    assert SectionIssue.UNSUPPORTED_TRANSITION in _issues(unsupported)


def test_terrain_interpolation_avoids_overflow_of_finite_differences() -> None:
    """Keep the interpolant finite even if both endpoint differences overflow."""
    profile = _case((((-1e308, -1e308), (1e308, 1e308)),)).terrain
    assert profile.elevation(0) == 0
    assert profile.elevation(-1e308) == -1e308
    assert profile.elevation(1e308) == 1e308


def test_zone_and_geometry_evidence_are_revision_bound() -> None:
    """Keep stale metadata and unresolved swept scopes separate from valid rules."""
    case = _case()
    condition, binding = _zone("swept zone", 0, scope=ZoneScope.SWEPT_FOOTPRINT)
    rule = _rule("sweep trigger", Side.LEFT, HeightCondition.CUT, _WIDE, 10, zone=condition)
    assert case.evaluate(_model(_LEFT, _RIGHT, rule), binding).result.status is RuleStatus.UNVERIFIED
    with pytest.raises(ValueError, match="requested catalogue"):
        case.evaluate(_model(_LEFT, _RIGHT, rule), replace(binding, catalogue=_ref("stale")))
    with pytest.raises(ValueError, match="exact resolved request"):
        replace(case, terrain=replace(case.terrain, ref=_ref("stale terrain"))).evaluate(_model(_LEFT, _RIGHT))
