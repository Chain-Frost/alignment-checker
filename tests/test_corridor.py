"""Portable screening through an editable tangent and a defined earthworks strip."""

from dataclasses import replace

import pytest
from corridor_control import DEM, FRAME, ROAD, STAGE, model_for, ref, round_trip, section_at
from shapely import Polygon

from alignment_checker.contracts import RuleStatus
from alignment_checker.corridor import assess_reach
from alignment_checker.formation import (
    Coverage,
    Side,
    StationSpan,
    Transition,
    TransitionKind,
)
from alignment_checker.geometry import Approach
from alignment_checker.sections import (
    SideTransition,
)
from alignment_checker.spatial import FramedPolygon
from alignment_checker.vertical import GradeLine
from alignment_checker.waterways import (
    AlignmentTrace,
    AreaSupport,
    DrainageBasis,
    DrainageNetwork,
    DrainageNode,
    DrainageReach,
    FloodplainIndex,
)


def test_screen_corridor() -> None:
    """Retain two crossings and include exposure beyond the platform edges."""
    record = round_trip()
    a, b = record.stations.inverse(45)
    assert (a.location.s_m, b.location.s_m) == (45, 55)
    sections = (
        section_at(record, a.location.s_m, Approach.FROM_HIGHER_S),
        section_at(record, b.location.s_m, Approach.FROM_LOWER_S),
    )
    assessment = assess_reach(
        record.geometry,
        model_for(),
        sections,
        zones=(),
        owner=ref("owner"),
        envelope=ref("footprint"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )
    for evaluation in assessment.evaluations:
        assert evaluation.result.status is RuleStatus.PASS
        assert evaluation.trace is not None
        assert (evaluation.trace.min_u_m, evaluation.trace.max_u_m) == (-4, 4)
    reach = assessment.quantities
    assert reach is not None
    assert reach.fill_m3 == pytest.approx(60, abs=1e-9, rel=0)
    assert reach.cut_m3 == 0
    assert sum(v.volume_m3 for v in reach.volumes if v.key.layer) == pytest.approx(10, abs=1e-9, rel=0)
    coverage = FramedPolygon(ref("survey"), FRAME, Polygon([(-1, -10), (101, -10), (101, 10), (-1, 10)]))
    flood = FramedPolygon(ref("flood"), FRAME, Polygon([(49, 3), (51, 3), (51, 5), (49, 5)]))
    exposure = FloodplainIndex(ref("events"), coverage, (flood,)).screen(reach.sampled_envelope)
    assert exposure.coverage is Coverage.COMPLETE
    (hit,) = exposure.hits
    assert hit.area_m2 == pytest.approx(2, abs=1e-9, rel=0)
    basis = DrainageBasis(
        ref("network"), STAGE, ref("scenario"), DEM, ref("conditioned"), ref("routing"), ref("area"), coverage
    )
    vertices = ((45.0, -8.0), (45.0, 0.0), (45.0, 8.0), (55.0, 8.0), (55.0, 0.0), (55.0, -8.0))
    nodes = tuple(DrainageNode(str(i), vertices[i], (AreaSupport(f"support-{i}", 100),), ()) for i in (0, 1, 4, 5))
    stream = DrainageReach(ref("stream"), vertices, ((0, "0"), (1, "1"), (4, "4"), (5, "5")))
    network = DrainageNetwork(basis, nodes, (stream,))
    trace = AlignmentTrace(ROAD, FRAME, ((0.0, 0.0), (100.0, 0.0)), (0.0, 100.0))
    first, second = network.screen(trace).occurrences
    assert (first.start, second.start) == (a.location, b.location)
    assert first.contributing_area is not None
    assert second.contributing_area is not None
    assert first.contributing_area.total_area_m2 == 200
    assert second.contributing_area.total_area_m2 == 300


def test_incomplete_or_stale_sections() -> None:
    """Do not integrate missing terrain or borrow an otherwise plausible sample."""
    record = round_trip()
    start = section_at(record, 45, Approach.FROM_HIGHER_S)
    end = section_at(record, 55, Approach.FROM_LOWER_S)
    sample = end.terrain.sample
    incomplete = replace(end, terrain=replace(end.terrain, runs=()))
    status = assess_reach(
        record.geometry,
        model_for(),
        (start, incomplete),
        zones=(),
        owner=ref("owner"),
        envelope=ref("footprint"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )
    assert status.quantities is None
    assert status.evaluations[-1].result.status is RuleStatus.UNVERIFIED
    stale = replace(end, terrain=replace(end.terrain, sample=replace(sample, east_m=54)))
    for bad, reason in (
        (stale, "pinned"),
        (section_at(record, 55, Approach.FROM_HIGHER_S), "approach"),
        (replace(end, trace_ref=start.trace_ref), "distinct"),
    ):
        with pytest.raises(ValueError, match=reason):
            assess_reach(
                record.geometry,
                model_for(),
                (start, bad),
                zones=(),
                owner=ref("owner"),
                envelope=ref("footprint"),
                max_candidates=4,
                area_tolerance_m2=1e-12,
            )


def test_widening_across_shared_station_label() -> None:
    """A linear left widening adds ten cubic metres and leaves the right edge fixed."""
    record = round_trip()
    model = model_for()
    (narrow,) = model.treatments
    wide = replace(narrow, ref=ref("wider"), width_m=4)
    blend = Transition(
        ref("blend"), narrow.ref, wide.ref, 45, 55, TransitionKind.CONTINUOUS, ref("ends"), ref("linear")
    )
    left, right = model.rules
    model = replace(
        model,
        transitions=(SideTransition(Side.LEFT, blend),),
        linear_method=blend.method,
        endpoint_policy=blend.endpoint_policy,
        treatments=(narrow, wide),
        rules=(
            replace(left, stations=StationSpan(0, 55, False)),
            right,
            replace(left, ref=ref("new"), stations=StationSpan(55, 100, True), treatment=wide.ref),
        ),
    )
    sections = tuple(
        section_at(record, s, Approach.FROM_LOWER_S if s == 55 else Approach.FROM_HIGHER_S) for s in (45, 50, 55)
    )
    assessment = assess_reach(
        record.geometry,
        model,
        sections,
        zones=(),
        owner=ref("owner"),
        envelope=ref("footprint"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )
    reach = assessment.quantities
    assert reach is not None
    assert reach.fill_m3 == pytest.approx(70, abs=1e-9, rel=0)
    tail = assess_reach(
        record.geometry,
        model,
        sections[1:],
        zones=(),
        owner=ref("owner"),
        envelope=ref("footprint"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    ).quantities
    assert tail is not None
    assert tail.fill_m3 == pytest.approx(37.5, abs=1e-9, rel=0)
    assert reach.sampled_envelope.geometry.area == pytest.approx(90, abs=1e-9, rel=0)
    assert [e.trace.min_u_m for e in assessment.evaluations if e.trace] == [-4, -4, -4]
    with pytest.raises(ValueError, match="boundaries"):
        assess_reach(
            record.geometry,
            model,
            (section_at(record, 44, Approach.FROM_HIGHER_S), *sections),
            zones=(),
            owner=ref("owner"),
            envelope=ref("footprint"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )


def test_missing_terrain_cannot_mask_profile_break() -> None:
    """Reject an unsplit profile before accepting any coverage outcome."""
    source = round_trip()
    profile = replace(
        source.geometry.profile, elements=(GradeLine("first", 0, 50, 11, 0), GradeLine("last", 50, 100, 11, 0))
    )
    record = replace(source, geometry=replace(source.geometry, profile=profile))
    start = section_at(record, 45, Approach.FROM_HIGHER_S)
    end = section_at(record, 55, Approach.FROM_LOWER_S)
    incomplete = replace(end, terrain=replace(end.terrain, runs=()))
    with pytest.raises(ValueError, match="element boundary"):
        assess_reach(
            record.geometry,
            model_for(),
            (start, incomplete),
            zones=(),
            owner=ref("owner"),
            envelope=ref("fp"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )


def test_rule_seam_requires_unchanged_treatment_or_transition() -> None:
    """Use inside rule provenance and withhold volumes for undeclared jumps."""
    record = round_trip()
    model = model_for()
    left, right = model.rules
    before = replace(left, stations=StationSpan(0, 50, False))
    after = replace(left, ref=ref("after"), stations=StationSpan(50, 100, True))
    model = replace(model, rules=(before, after, right))
    for a, b, rule in ((45, 50, before), (50, 55, after)):
        result = assess_reach(
            record.geometry,
            model,
            (section_at(record, a, Approach.FROM_HIGHER_S), section_at(record, b, Approach.FROM_LOWER_S)),
            zones=(),
            owner=ref("owner"),
            envelope=ref("fp"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )
        assert result.quantities is not None
        assert result.quantities.fill_m3 == pytest.approx(30, abs=1e-9, rel=0)
        assert all(e.result.sides[0].rules == (rule.ref,) for e in result.evaluations)
    wide = replace(model.treatments[0], ref=ref("wider"), width_m=4)
    jump = replace(
        model, treatments=(*model.treatments, wide), rules=(before, replace(after, treatment=wide.ref), right)
    )
    result = assess_reach(
        record.geometry,
        jump,
        (section_at(record, 45, Approach.FROM_HIGHER_S), section_at(record, 50, Approach.FROM_LOWER_S)),
        zones=(),
        owner=ref("owner"),
        envelope=ref("fp"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )
    assert result.quantities is None
    assert result.evaluations[-1].result.status is RuleStatus.UNVERIFIED
