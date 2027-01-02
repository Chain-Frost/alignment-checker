"""Exact 100 m controls for automatic candidate-specific project criteria."""

from dataclasses import replace
from datetime import date
from pathlib import Path

from corridor_control import FRAME, model_for, ref, round_trip
from shapely import Polygon
from test_terrain_formation import _plan, _surface  # pyright: ignore[reportPrivateUsage]

from alignment_checker.assessment import Evidence, Interval, Objective, Scope
from alignment_checker.conditional_register import CriteriaConfig
from alignment_checker.conditions import Condition
from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor_criteria import CorridorCriteria
from alignment_checker.criteria import Bound, Criterion, DesignBasis, Severity, Source
from alignment_checker.criteria_io import loads_criteria
from alignment_checker.criteria_zones import CriteriaMap, ZoneClass
from alignment_checker.geometry import Approach
from alignment_checker.joint import CorridorControls, search_corridors
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Patch, Terrain
from alignment_checker.routes import Route, Waypoint
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain_formation import FormationPlan
from alignment_checker.vertical import GradeLine

BASE = round_trip().geometry
SOURCE = Source("example", "synthetic", "1", "fixture", "exact", "test-only")
GRADE = Criterion(ref("grade"), SOURCE, "road", "profile.grade.maximum", "m/m", Bound.MAXIMUM, 0.025, Severity.HARD)
FILL = replace(GRADE, ref=ref("fill-rule"), metric="batter.fill.minimum", unit="H:V", direction=Bound.MINIMUM, limit=2)
STRICT = replace(FILL, ref=ref("strict"), limit=3)
GROUND = Terrain(_surface("flat", 2, 10))


def plan_for(geometry: AlignmentGeometry) -> FormationPlan:
    """Rebind probes to the current level model."""
    return replace(_plan(), model=model_for(geometry.profile.level_model), start_m=0, end_m=100)


def policy(condition: Condition) -> CorridorCriteria:
    """Require a flatter batter only inside the specified domain."""
    config = CriteriaConfig(DesignBasis(ref("criteria"), (GRADE, FILL, STRICT)), ((STRICT.ref, condition),))
    return CorridorCriteria(
        ref("gate"), ref("scenario"), config, date(2027, 1, 1), GROUND, plan_for, (GRADE.metric,), (), (FILL.metric,)
    )


def test_orientation_inventory() -> None:
    """All-fill sections owe no cut observation, even for unconditional hard extrema."""
    cut = replace(STRICT, ref=ref("cut-rule"), metric="batter.cut.minimum")
    gate = policy(Condition(min_height_m=1.25))
    both = replace(gate.config.basis, rules=(*gate.config.basis.rules, cut))
    gate = replace(gate, cut=(cut.metric,), config=replace(gate.config, basis=both))
    result = gate.evaluate(BASE)
    assert result.status is RuleStatus.PASS
    assert replace(gate, fill=()).evaluate(BASE).status is RuleStatus.UNVERIFIED
    assert replace(gate, terrain=Terrain(_surface("lower", 2, 9.75))).evaluate(BASE).status is RuleStatus.FAIL
    context = replace(result.checks[0].context, earthwork="cut")
    scope = result.checks[0].result.report.scope
    selected = gate.config.resolve(scope, gate.as_of, context, required_metrics=(cut.metric,))
    assert {r.metric for r in selected.basis.rules} == {cut.metric, GRADE.metric}


def test_height_and_survey_changes() -> None:
    """A new level or survey can activate a stricter requirement at fixed XY."""
    gate = policy(Condition(min_height_m=1.25))
    original = gate.evaluate(BASE)
    assert original.status is RuleStatus.PASS, original.issues
    higher = replace(
        BASE, profile=replace(BASE.profile, level_model=ref("higher"), elements=(GradeLine("line", 0, 100, 11.25, 0),))
    )
    assert gate.evaluate(higher).status is RuleStatus.FAIL
    updated = Terrain(GROUND.regional, (Patch(30, 60, _surface("survey", 1, 9.75)),))
    changed = replace(gate, terrain=updated).evaluate(BASE)
    assert changed.status is RuleStatus.FAIL, changed.issues
    assert {row.station_m for row in changed.checks if not row.result.eligible} == {30, 60}
    assert all(row.context.height_m == 1.25 for row in changed.checks if row.terrain == ref("survey"))

    def stale(_: AlignmentGeometry) -> FormationPlan:
        return plan_for(BASE)

    assert replace(gate, plan_for=stale).evaluate(higher).status is RuleStatus.UNVERIFIED


def test_spatial_and_chainage_splits() -> None:
    """Detect an interior rule missed by the original two endpoint samples."""
    coverage = FramedPolygon(ref("coverage"), FRAME, Polygon([(-1, -5), (101, -5), (101, 5), (-1, 5)]))
    rock = FramedPolygon(ref("rock"), FRAME, Polygon([(40, -1), (50, -1), (50, 1), (40, 1)]))
    geology = CriteriaMap(
        coverage,
        (
            ZoneClass("rock", rock),
            ZoneClass("soil", FramedPolygon(ref("soil"), FRAME, Polygon([(-1, -5), (101, -5), (101, 5), (-1, 5)]))),
        ),
    )
    gate = policy(Condition(min_chainage_m=42, max_chainage_m=48, geology="rock"))
    result = replace(gate, geology=geology).evaluate(BASE)
    assert result.status is RuleStatus.FAIL, result.issues
    assert {row.station_m for row in result.checks} == {0, 40, 42, 48, 50, 100}
    assert gate.evaluate(BASE).status is RuleStatus.UNVERIFIED


def test_search_excludes_cheaper_high_fill() -> None:
    """A failed seed cannot consume the single final assessment slot."""
    gate = policy(Condition(min_height_m=1.25))
    plan, profile, land, haul = map(ref, ("plan", "profile", "land", "haul"))
    cost = Objective("cost", "AUD")
    scope = Scope(ref("comparison"), (plan, profile, land, haul, gate.rule), (cost,))
    controls = CorridorControls(
        BASE,
        (Waypoint(0, Approach.FROM_HIGHER_S, 0, 0, 0, 0, 0),),
        ProfileLimits(profile, 10, 12, 0, 0, ()),
        (0, 0.25),
        seeds=((0.25, 0),),
    )

    def price(geometry: AlignmentGeometry) -> Evidence:
        assert geometry.profile == BASE.profile
        return Evidence(
            geometry.profile.level_model,
            scope.basis,
            ((land, RuleStatus.PASS), (haul, RuleStatus.PASS)),
            (Interval(cost, 10, 10),),
        )

    def proposal(geometry: AlignmentGeometry) -> float:
        assert geometry.profile == BASE.profile
        return -geometry.profile.elements[0].z_start_m

    result = search_corridors(
        (Route("one", BASE.plan, (0, 0)),),
        scope,
        lambda _: controls,
        proposal,
        price,
        frame=FRAME.ref,
        plan_rule=plan,
        profile_rule=profile,
        footprint_rule=land,
        haul_rule=haul,
        max_abs_curvature_per_m=0,
        route_budget=1,
        evaluations_per_route=2,
        assessments_per_route=1,
        criteria=gate,
    )
    assert result.frontier == (BASE.profile.level_model,)
    run = result.attempts[0].vertical
    assert run is not None
    assert [c.criteria_status for c in run.candidates] == [RuleStatus.PASS, RuleStatus.FAIL]

    assert run.candidates[1].score is None
    assert run.rechecks[0].status is RuleStatus.PASS
    assert run.rechecks[0] is not run.candidates[0].criteria_check


def test_exact_chainage_uses_new_terrain() -> None:
    """A survey owns its closed end, unless a new survey begins there."""
    gate = policy(Condition(min_height_m=1.25, min_chainage_m=60))
    terrain = Terrain(GROUND.regional, (Patch(30, 60, _surface("lower", 1, 9.75)),))
    result = replace(gate, terrain=terrain).evaluate(BASE)
    assert result.status is RuleStatus.FAIL, result.issues
    assert {row.terrain for row in result.checks if not row.result.eligible} == {ref("lower")}
    assert {row.station_m for row in result.checks if not row.result.eligible} == {60}
    next_patch = Patch(60, 100, _surface("new", 1, 10))
    for regional, patches in (
        (GROUND.regional, (*terrain.patches, next_patch)),
        (_surface("regional-low", 2, 9.75), (next_patch,)),
    ):
        current = replace(gate, terrain=Terrain(regional, patches)).evaluate(BASE)
        assert current.status is RuleStatus.PASS, current.issues


def test_height_band_between_original_stations() -> None:
    """Both endpoints pass but a bounded intermediate fill band fails."""
    profile = replace(BASE.profile, level_model=ref("ramp"), elements=(GradeLine("ramp", 0, 100, 10.5, 0.01),))
    result = policy(Condition(min_height_m=0.75, max_height_m=1.25)).evaluate(replace(BASE, profile=profile))
    assert result.status is RuleStatus.FAIL, result.issues
    assert {row.station_m for row in result.checks if not row.result.eligible} == {25, 50}


def test_gap_does_not_mask_later_failure() -> None:
    """Incomplete map coverage must not conceal a proven violation farther along."""
    area = FramedPolygon(ref("later"), FRAME, Polygon([(50, -1), (101, -1), (101, 1), (50, 1)]))
    zones = CriteriaMap(area, (ZoneClass("later", replace(area, ref=ref("zone"))),))
    result = replace(policy(Condition(zone="later")), zones=zones).evaluate(BASE)
    assert result.issues
    assert result.status is RuleStatus.FAIL


def test_project_file_activates_local_grade_after_edit() -> None:
    """An interior approach limit applies only to the edited candidate at speed."""
    text = (Path(__file__).parents[1] / "examples" / "criteria.toml").read_text(encoding="utf-8")
    config = loads_criteria(
        text.replace('"example-road"', '"synthetic"')
        .replace("min_chainage_m = 100", "min_chainage_m = 40")
        .replace("max_chainage_m = 200", "max_chainage_m = 50")
        .replace("limit = 0.05", "limit = 0.005")
    )
    gate = replace(policy(Condition()), config=config, design_speed_kmh=80, authority="client")
    assert gate.evaluate(BASE).status is RuleStatus.PASS
    ramp = replace(
        BASE, profile=replace(BASE.profile, level_model=ref("ramp"), elements=(GradeLine("ramp", 0, 100, 10.5, 0.01),))
    )
    result = gate.evaluate(ramp)
    assert result.status is RuleStatus.FAIL, result.issues
    assert {row.station_m for row in result.checks if not row.result.eligible} == {40, 50}
    assert replace(gate, design_speed_kmh=79).evaluate(ramp).status is RuleStatus.PASS
