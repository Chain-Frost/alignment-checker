"""Check conditional transition observations against analytic mixed sections."""

from dataclasses import replace

import pytest
from corridor_control import FRAME, model_for, ref, round_trip, section_at
from shapely import Polygon

from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor import SectionInput
from alignment_checker.formation import (
    ComponentOperator,
    ComponentPlacement,
    ComponentSpec,
    HeightCondition,
    SectionPoint,
    Side,
    StationSpan,
    Transition,
    TransitionKind,
    ZoneCondition,
    ZonePredicate,
    ZoneScope,
)
from alignment_checker.geometry import Approach
from alignment_checker.interchange import EditableAlignment
from alignment_checker.sections import (
    HeightProbe,
    SectionIssue,
    SectionModel,
    SideLeg,
    SideTransition,
    ZoneBinding,
    gross_area,
)
from alignment_checker.spatial import FramedPolygon
from alignment_checker.transitions import TransitionIssue, assess_transition


def _setup(*, abrupt: bool = False) -> tuple[SectionModel, SideTransition, ZoneBinding]:
    model = model_for()
    fill = model.treatments[0]
    narrow = replace(fill, ref=ref("cut narrow"), legs=(SideLeg("batter", 6, 6, True),))
    wide = replace(narrow, ref=ref("cut wide"), width_m=4)
    left, right = model.rules
    left_probe = HeightProbe(ref("left probe"), left.height_reference, 2, 0)
    right_probe = HeightProbe(ref("right probe"), right.height_reference, -2, 0)
    right = replace(right, height_probe=right_probe.ref)
    zone = FramedPolygon(ref("wide left zone"), FRAME, Polygon(((7, 5), (11, 5), (11, 12), (7, 12))))
    coverage = FramedPolygon(ref("survey"), FRAME, Polygon(((0, -20), (100, -20), (100, 20), (0, 20))))
    source = replace(left, condition=HeightCondition.CUT, treatment=narrow.ref, height_probe=left_probe.ref)
    target = replace(source, ref=ref("left wide rule"), treatment=wide.ref, priority=2)
    if abrupt:
        source = replace(source, stations=StationSpan(0, 7, False))
        target = replace(target, stations=StationSpan(7, 100, True))
    else:
        target = replace(
            target,
            zone=ZoneCondition(
                zone.ref, FRAME.ref, ZoneScope.COMPONENT_ENVELOPE, ZonePredicate.INTERSECTS_INCLUDING_BOUNDARY
            ),
        )
    policy = ref("one-sided endpoints")
    method = ref("linear sides")
    binding = SideTransition(
        Side.LEFT,
        Transition(
            ref("width change"),
            narrow.ref,
            wide.ref,
            7 if abrupt else 6,
            7 if abrupt else 8,
            TransitionKind.ABRUPT if abrupt else TransitionKind.CONTINUOUS,
            policy,
            None if abrupt else method,
        ),
    )
    return (
        replace(
            model,
            rules=(source, target, right),
            probes=(left_probe, right_probe),
            treatments=(narrow, wide, fill),
            transitions=(binding,),
            endpoint_policy=policy,
            linear_method=method,
        ),
        binding,
        ZoneBinding(ref("zones"), zone, coverage),
    )


def _mixed(record: EditableAlignment, station: float, approach: Approach) -> SectionInput:
    base = section_at(record, station, approach)
    ground = tuple(SectionPoint(u, z) for u, z in ((-8, 10), (-2, 10), (2, 13), (12, 13)))
    return replace(
        base,
        terrain=replace(base.terrain, runs=(ground,)),
        trace_ref=ref(f"trace {station} {approach}"),
    )


def test_zoned_continuous_asymmetric_cut_fill() -> None:
    """A left-only 2→4 m width blend meets the covered zone at exact contact."""
    record = round_trip()
    model, binding, zone = _setup()
    inputs = (
        _mixed(record, 6, Approach.FROM_HIGHER_S),
        _mixed(record, 7, Approach.FROM_HIGHER_S),
        _mixed(record, 8, Approach.FROM_LOWER_S),
    )
    result = assess_transition(record.geometry, model, binding, inputs, zones=(zone,), max_sections=3, max_candidates=2)
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (6, 8)
    assert result.snapshot == record.geometry.project.ref
    assert result.issues == ()
    for ix, observation in enumerate(result.sections):
        left, right = observation.result.sides
        left_platform, right_platform = left.breaklines[0], right.breaklines[0]
        assert left_platform.points[-1].u_m == pytest.approx(2 + ix, abs=1e-9, rel=0)
        assert right_platform.points[-1].u_m == pytest.approx(-2, abs=1e-9, rel=0)
        assert gross_area(observation.result, HeightCondition.CUT) == pytest.approx(14 / 3 + 2 * ix, abs=1e-9, rel=0)
        assert gross_area(observation.result, HeightCondition.FILL) == pytest.approx(5 / 3, abs=1e-9, rel=0)
        assert left.rules == (model.rules[0 if ix == 0 else 1].ref,)
        assert binding.transition.ref in left.evidence.sources
        assert observation.trace is not None
        assert observation.trace.left_xy == pytest.approx((6 + ix, 4 + ix), abs=1e-9, rel=0)
        assert observation.trace.right_xy == pytest.approx((6 + ix, -4), abs=1e-9, rel=0)

    absent = assess_transition(record.geometry, model, binding, inputs, zones=(), max_sections=3, max_candidates=2)
    assert absent.status is RuleStatus.UNVERIFIED
    assert absent.issues == (TransitionIssue.SECTION_UNVERIFIED,)
    assert any(d.issue is SectionIssue.UNKNOWN_ELIGIBILITY for d in absent.sections[1].diagnostics)
    capped = assess_transition(record.geometry, model, binding, inputs, zones=(zone,), max_sections=2, max_candidates=2)
    assert capped.issues == (TransitionIssue.SAMPLE_BUDGET_EXHAUSTED,)
    assert capped.sections == ()
    missing = assess_transition(
        record.geometry, model, binding, inputs[:2], zones=(zone,), max_sections=3, max_candidates=2
    )
    assert missing.issues == (TransitionIssue.MISSING_BOUNDARY,)


def test_abrupt_transition_preserves_two_limits_without_interpolation() -> None:
    """Evaluate two rule selections at the same station only with both approaches."""
    record = round_trip()
    model, binding, _ = _setup(abrupt=True)
    sections = (_mixed(record, 7, Approach.FROM_LOWER_S), _mixed(record, 7, Approach.FROM_HIGHER_S))
    result = assess_transition(record.geometry, model, binding, sections, zones=(), max_sections=2, max_candidates=2)
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (7,)
    assert [section.result.sides[0].rules for section in result.sections] == [(rule.ref,) for rule in model.rules[:2]]
    assert [section.result.sides[0].breaklines[0].points[-1].u_m for section in result.sections] == [2, 4]
    with pytest.raises(ValueError, match="one-sided approaches"):
        assess_transition(record.geometry, model, binding, sections[::-1], zones=(), max_sections=2, max_candidates=2)
    incorrect_sample = replace(sections[1].terrain.sample, east_m=9)
    incorrect = replace(sections[1], terrain=replace(sections[1].terrain, sample=incorrect_sample))
    with pytest.raises(ValueError, match="pinned plan"):
        assess_transition(
            record.geometry, model, binding, (sections[0], incorrect), zones=(), max_sections=2, max_candidates=2
        )


def test_refuses_wall_substitution_and_observed_daylight_branch_change() -> None:
    """An authored blend cannot infer a wall or interpolate across a changed daylight path."""
    record = round_trip()
    model, binding, zone = _setup()
    inputs = (_mixed(record, 6, Approach.FROM_HIGHER_S), _mixed(record, 8, Approach.FROM_LOWER_S))
    narrow, wide, fill = model.treatments
    wall_part = ComponentPlacement(
        "wall", ComponentSpec(ref("wall"), ref("wall schema"), ComponentOperator.WALL, (), (), ()), ()
    )
    wall = replace(wide, legs=(SideLeg("wall", 6, 6, True),))
    wall_model = replace(
        model,
        template=replace(model.template, components=(*model.template.components, wall_part)),
        treatments=(narrow, wall, fill),
    )
    unsupported = assess_transition(
        record.geometry, wall_model, binding, inputs, zones=(zone,), max_sections=2, max_candidates=2
    )
    assert unsupported.status is RuleStatus.UNVERIFIED
    assert any(d.issue is SectionIssue.UNSUPPORTED_TRANSITION for d in unsupported.sections[0].diagnostics)

    lower_batter = SideLeg("batter", 1, 1, True)
    upper_batter = SideLeg("batter", 5, 5, True)
    changed = (
        replace(narrow, legs=(lower_batter, upper_batter)),
        replace(wide, legs=(replace(lower_batter, run_m=3, rise_m=3), upper_batter)),
        fill,
    )
    branched = assess_transition(
        record.geometry,
        replace(model, treatments=changed),
        binding,
        inputs,
        zones=(zone,),
        max_sections=2,
        max_candidates=2,
    )
    assert all(section.result.status is RuleStatus.PASS for section in branched.sections)
    assert branched.status is RuleStatus.UNVERIFIED
    assert branched.issues == (TransitionIssue.OBSERVED_TOPOLOGY_CHANGE,)
