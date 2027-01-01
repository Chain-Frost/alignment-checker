"""Portable screening through an editable tangent and a defined earthworks strip."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from shapely import Polygon

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor import SectionInput, assess_reach
from alignment_checker.formation import (
    AssetKind,
    ComponentOperator,
    ComponentPlacement,
    ComponentSpec,
    Coverage,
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
)
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.interchange import EditableAlignment, ExchangeTolerance
from alignment_checker.interchange_landxml import read_landxml, write_landxml
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import (
    HeightProbe,
    LayerBinding,
    QuantityScope,
    SectionModel,
    SideLeg,
    SideTransition,
    SideTreatment,
    TerrainProfile,
)
from alignment_checker.spatial import FramedPolygon
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.vertical import GradeLine, VerticalProfile
from alignment_checker.waterways import (
    AlignmentTrace,
    AreaSupport,
    DrainageBasis,
    DrainageNetwork,
    DrainageNode,
    DrainageReach,
    FloodplainIndex,
)


def _ref(name: str) -> RevisionRef:
    return RevisionRef("synthetic", name, "1")


ROAD = _ref("road")
FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
LEVEL = _ref("subgrade")
DEM = _ref("ground")
STAGE = _ref("build")
ASSET = AssetKind.ROAD


def _round_trip() -> EditableAlignment:
    domain = AlignmentDomain(ROAD, FRAME.ref, 100)
    project = ProjectSnapshot(_ref("project"), (FRAME,), (domain,))
    plan = HorizontalAlignment(domain, (HorizontalElement("east", HorizontalKind.TANGENT, 0, 100, 0, 0, 0),), 0, 0)
    profile = VerticalProfile(
        ROAD,
        FRAME.ref,
        100,
        FRAME.vertical_datum,
        LEVEL,
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("level", 0, 100, 11, 0),),
    )
    stations = StationMap(ROAD, FRAME.ref, (StationBranch("back", 0, 50, 0), StationBranch("ahead", 50, 100, 40)))
    source = EditableAlignment(AlignmentGeometry(project, plan, profile), stations)
    artifact = write_landxml(
        source, timestamp=datetime(2027, 1, 1, tzinfo=UTC), tolerance=ExchangeTolerance(1e-9, 1e-12, 1e-12)
    )
    return read_landxml(artifact.data, artifact.binding)


def _model() -> SectionModel:
    placements = tuple(
        ComponentPlacement(op.value, ComponentSpec(_ref(op.value), _ref("schema"), op, (), (), ()), ())
        for op in (ComponentOperator.PLATFORM, ComponentOperator.BATTER, ComponentOperator.LAYER)
    )
    template = TemplateRevision(_ref("template"), _ref("criteria"), (ASSET,), placements)
    probe = HeightProbe(_ref("probe"), LEVEL, 0, 0)
    treatment = SideTreatment(_ref("embankment"), "platform", 2, (SideLeg("batter", 4, -2, True),))
    rules = tuple(
        TreatmentRule(
            _ref(side.value),
            template.criteria,
            "batter",
            side,
            ASSET,
            STAGE,
            StationSpan(0, 100, True),
            probe.ref,
            LEVEL,
            HeightCondition.FILL,
            HeightBand(0, None),
            None,
            1,
            treatment.ref,
        )
        for side in Side
    )
    layer = LayerBinding("layer", QuantityScope(_ref("base"), _ref("placed")), 0.25)
    return SectionModel(
        template,
        _ref("rules"),
        STAGE,
        _ref("case"),
        _ref("policy"),
        _ref("method"),
        _ref("tolerance"),
        (treatment,),
        (probe,),
        rules,
        (layer,),
        QuantityScope(_ref("cut"), _ref("bank")),
        QuantityScope(_ref("fill"), _ref("compacted")),
        (),
        None,
        None,
    )


def _section(record: EditableAlignment, s: float, side: Approach) -> SectionInput:
    model = _model()
    loc = record.stations.location(s)
    query = SampleQuery(loc, LEVEL, ReferenceKind.SUBGRADE, "axis", FRAME.vertical_datum, side)
    sample = record.geometry.sample(query)
    terrain = TerrainProfile(DEM, sample, FRAME, ((SectionPoint(-8, 10), SectionPoint(8, 10)),))
    req = SectionRequest(
        loc,
        ASSET,
        LEVEL,
        SectionPoint(0, sample.elevation_m),
        0,
        DEM,
        _ref("zones"),
        model.template.ref,
        model.rule_set,
        STAGE,
        model.operating_case,
        model.assessment_policy,
    )
    return SectionInput(req, terrain, _ref(f"trace-{s}"))


def test_screen_corridor() -> None:
    """Retain two crossings and include exposure beyond the platform edges."""
    record = _round_trip()
    a, b = record.stations.inverse(45)
    assert (a.location.s_m, b.location.s_m) == (45, 55)
    sections = (
        _section(record, a.location.s_m, Approach.FROM_HIGHER_S),
        _section(record, b.location.s_m, Approach.FROM_LOWER_S),
    )
    assessment = assess_reach(
        record.geometry,
        _model(),
        sections,
        zones=(),
        owner=_ref("owner"),
        envelope=_ref("footprint"),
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
    coverage = FramedPolygon(_ref("survey"), FRAME, Polygon([(-1, -10), (101, -10), (101, 10), (-1, 10)]))
    flood = FramedPolygon(_ref("flood"), FRAME, Polygon([(49, 3), (51, 3), (51, 5), (49, 5)]))
    exposure = FloodplainIndex(_ref("events"), coverage, (flood,)).screen(reach.sampled_envelope)
    assert exposure.coverage is Coverage.COMPLETE
    (hit,) = exposure.hits
    assert hit.area_m2 == pytest.approx(2, abs=1e-9, rel=0)
    basis = DrainageBasis(
        _ref("network"), STAGE, _ref("scenario"), DEM, _ref("conditioned"), _ref("routing"), _ref("area"), coverage
    )
    vertices = ((45.0, -8.0), (45.0, 0.0), (45.0, 8.0), (55.0, 8.0), (55.0, 0.0), (55.0, -8.0))
    nodes = tuple(DrainageNode(str(i), vertices[i], (AreaSupport(f"support-{i}", 100),), ()) for i in (0, 1, 4, 5))
    stream = DrainageReach(_ref("stream"), vertices, ((0, "0"), (1, "1"), (4, "4"), (5, "5")))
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
    record = _round_trip()
    start = _section(record, 45, Approach.FROM_HIGHER_S)
    end = _section(record, 55, Approach.FROM_LOWER_S)
    sample = end.terrain.sample
    incomplete = replace(end, terrain=replace(end.terrain, runs=()))
    status = assess_reach(
        record.geometry,
        _model(),
        (start, incomplete),
        zones=(),
        owner=_ref("owner"),
        envelope=_ref("footprint"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )
    assert status.quantities is None
    assert status.evaluations[-1].result.status is RuleStatus.UNVERIFIED
    stale = replace(end, terrain=replace(end.terrain, sample=replace(sample, east_m=54)))
    for bad, reason in (
        (stale, "pinned"),
        (_section(record, 55, Approach.FROM_HIGHER_S), "approach"),
        (replace(end, trace_ref=start.trace_ref), "distinct"),
    ):
        with pytest.raises(ValueError, match=reason):
            assess_reach(
                record.geometry,
                _model(),
                (start, bad),
                zones=(),
                owner=_ref("owner"),
                envelope=_ref("footprint"),
                max_candidates=4,
                area_tolerance_m2=1e-12,
            )


def test_widening_across_shared_station_label() -> None:
    """A linear left widening adds ten cubic metres and leaves the right edge fixed."""
    record = _round_trip()
    model = _model()
    (narrow,) = model.treatments
    wide = replace(narrow, ref=_ref("wider"), width_m=4)
    blend = Transition(
        _ref("blend"), narrow.ref, wide.ref, 45, 55, TransitionKind.CONTINUOUS, _ref("ends"), _ref("linear")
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
            replace(left, ref=_ref("new"), stations=StationSpan(55, 100, True), treatment=wide.ref),
        ),
    )
    sections = tuple(
        _section(record, s, Approach.FROM_LOWER_S if s == 55 else Approach.FROM_HIGHER_S) for s in (45, 50, 55)
    )
    assessment = assess_reach(
        record.geometry,
        model,
        sections,
        zones=(),
        owner=_ref("owner"),
        envelope=_ref("footprint"),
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
        owner=_ref("owner"),
        envelope=_ref("footprint"),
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
            (_section(record, 44, Approach.FROM_HIGHER_S), *sections),
            zones=(),
            owner=_ref("owner"),
            envelope=_ref("footprint"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )


def test_missing_terrain_cannot_mask_profile_break() -> None:
    """Reject an unsplit profile before accepting any coverage outcome."""
    source = _round_trip()
    profile = replace(
        source.geometry.profile, elements=(GradeLine("first", 0, 50, 11, 0), GradeLine("last", 50, 100, 11, 0))
    )
    record = replace(source, geometry=replace(source.geometry, profile=profile))
    start = _section(record, 45, Approach.FROM_HIGHER_S)
    end = _section(record, 55, Approach.FROM_LOWER_S)
    incomplete = replace(end, terrain=replace(end.terrain, runs=()))
    with pytest.raises(ValueError, match="element boundary"):
        assess_reach(
            record.geometry,
            _model(),
            (start, incomplete),
            zones=(),
            owner=_ref("owner"),
            envelope=_ref("fp"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )


def test_rule_seam_requires_unchanged_treatment_or_transition() -> None:
    """Use inside rule provenance and withhold volumes for undeclared jumps."""
    record = _round_trip()
    model = _model()
    left, right = model.rules
    before = replace(left, stations=StationSpan(0, 50, False))
    after = replace(left, ref=_ref("after"), stations=StationSpan(50, 100, True))
    model = replace(model, rules=(before, after, right))
    for a, b, rule in ((45, 50, before), (50, 55, after)):
        result = assess_reach(
            record.geometry,
            model,
            (_section(record, a, Approach.FROM_HIGHER_S), _section(record, b, Approach.FROM_LOWER_S)),
            zones=(),
            owner=_ref("owner"),
            envelope=_ref("fp"),
            max_candidates=4,
            area_tolerance_m2=1e-12,
        )
        assert result.quantities is not None
        assert result.quantities.fill_m3 == pytest.approx(30, abs=1e-9, rel=0)
        assert all(e.result.sides[0].rules == (rule.ref,) for e in result.evaluations)
    wide = replace(model.treatments[0], ref=_ref("wider"), width_m=4)
    jump = replace(
        model, treatments=(*model.treatments, wide), rules=(before, replace(after, treatment=wide.ref), right)
    )
    result = assess_reach(
        record.geometry,
        jump,
        (_section(record, 45, Approach.FROM_HIGHER_S), _section(record, 50, Approach.FROM_LOWER_S)),
        zones=(),
        owner=_ref("owner"),
        envelope=_ref("fp"),
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )
    assert result.quantities is None
    assert result.evaluations[-1].result.status is RuleStatus.UNVERIFIED
