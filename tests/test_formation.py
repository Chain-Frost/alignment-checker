"""Synthetic formation contract tests for ADR 0008."""

from dataclasses import FrozenInstanceError, replace
from math import inf, nan
from typing import cast

import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.formation import (
    AssetKind,
    Attachment,
    ComponentOperator,
    ComponentParameter,
    ComponentPlacement,
    ComponentSpec,
    Coverage,
    DaylightHit,
    Footprint,
    FormationEvidence,
    HeightBand,
    HeightCondition,
    MaterialPolygon,
    ParameterUnit,
    SectionBreakline,
    SectionPoint,
    SectionRequest,
    SectionResult,
    Side,
    SideSection,
    StationSpan,
    TemplateRevision,
    Transition,
    TransitionKind,
    TreatmentRule,
    ZoneCondition,
    ZonePredicate,
    ZoneScope,
)


def _ref(entity: str) -> RevisionRef:
    return RevisionRef("project", entity, "1")


FRAME = _ref("frame")
SCHEMA = _ref("component-schema")
TEMPLATE = _ref("template")
CRITERIA = _ref("criteria")
TOLERANCES = _ref("tol")
TERRAIN = _ref("terrain")
METHOD = _ref("method")
COMPLETE = FormationEvidence(METHOD, (TERRAIN,), TOLERANCES, Coverage.COMPLETE)
INCOMPLETE = FormationEvidence(METHOD, (), TOLERANCES, Coverage.PARTIAL, "terrain coverage gap")


def _request() -> SectionRequest:
    return SectionRequest(
        EngineeringLocation(_ref("line"), FRAME, 50),
        AssetKind.ROAD,
        _ref("subgrade"),
        SectionPoint(0, 0),
        0,
        TERRAIN,
        _ref("zones"),
        TEMPLATE,
        _ref("rules"),
        _ref("stage"),
        _ref("operating-case"),
        CRITERIA,
    )


def _rule() -> TreatmentRule:
    return TreatmentRule(
        _ref("left-cut"),
        CRITERIA,
        "batter",
        Side.LEFT,
        AssetKind.ROAD,
        _ref("stage"),
        StationSpan(0, 100, True),
        _ref("left-edge"),
        _ref("subgrade"),
        HeightCondition.CUT,
        HeightBand(2, 4),
        ZoneCondition(_ref("zone"), FRAME, ZoneScope.SWEPT_FOOTPRINT, ZonePredicate.INTERSECTS_INCLUDING_BOUNDARY),
        10,
        _ref("left-treatment"),
    )


def _result() -> SectionResult:
    left_edge, left_top, left_daylight = SectionPoint(2, 0), SectionPoint(2, 2), SectionPoint(4, 2)
    right_edge, right_bottom, right_daylight = SectionPoint(-2, 0), SectionPoint(-2, -1), SectionPoint(-3, -1)
    left_hit, right_hit = DaylightHit(_ref("left-hit"), left_daylight), DaylightHit(_ref("right-hit"), right_daylight)
    left = SideSection(
        Side.LEFT,
        (_ref("left-cut"),),
        (SectionBreakline("left-batter", (left_edge, left_daylight)),),
        (left_hit,),
        left_hit.ref,
        COMPLETE,
    )
    right = SideSection(
        Side.RIGHT,
        (_ref("right-fill"),),
        (SectionBreakline("right-batter", (right_edge, right_daylight)),),
        (right_hit,),
        right_hit.ref,
        COMPLETE,
    )
    cut = MaterialPolygon(
        _ref("cut-item"), _ref("bank"), HeightCondition.CUT, (left_edge, left_top, left_daylight, left_edge), 2
    )
    fill = MaterialPolygon(
        _ref("fill-item"),
        _ref("compacted"),
        HeightCondition.FILL,
        (right_edge, right_bottom, right_daylight, right_edge),
        0.5,
    )
    request = _request()
    trace = Footprint(_ref("section-trace"), request, left.rules, right.rules, None, COMPLETE)
    return SectionResult(request, (left, right), (cut, fill), trace, COMPLETE, RuleStatus.PASS)


def test_reusable_components_with_explicit_ports() -> None:
    """Reuse the batter component with independent ports bound on each side."""
    platform = ComponentSpec(_ref("platform"), SCHEMA, ComponentOperator.PLATFORM, (), (), ("left", "right"))
    ratio = ComponentParameter("rise", 1, ParameterUnit.RATIO)
    batter = ComponentSpec(_ref("batter"), SCHEMA, ComponentOperator.BATTER, (ratio,), ("edge",), ("daylight",))
    platform_slot = ComponentPlacement("platform", platform, ())
    left = ComponentPlacement("left", batter, (Attachment("edge", "platform", "left"),))
    right = ComponentPlacement("right", batter, (Attachment("edge", "platform", "right"),))
    template = TemplateRevision(TEMPLATE, CRITERIA, (AssetKind.ROAD,), (platform_slot, left, right))
    assert template.components[1].component is template.components[2].component
    assert left.attachments != right.attachments
    with pytest.raises(ValueError, match="earlier slot"):
        replace(template, components=(left, platform_slot, right))
    with pytest.raises(ValueError, match="earlier slot"):
        replace(
            template, components=(platform_slot, replace(left, attachments=(Attachment("edge", "left", "daylight"),)))
        )
    with pytest.raises(ValueError, match="exactly one"):
        replace(left, attachments=())
    with pytest.raises(ValueError, match="unique"):
        replace(template, components=(platform_slot, left, left))
    with pytest.raises(ValueError, match="unique"):
        replace(batter, parameters=(ratio, ratio))
    with pytest.raises(TypeError, match="immutable tuples"):
        replace(template, components=cast("tuple[ComponentPlacement, ...]", [platform_slot]))
    with pytest.raises(FrozenInstanceError):
        template.criteria = SCHEMA  # pyright: ignore[reportAttributeAccessIssue]


def test_independent_cut_fill_bands_and_zone_policy() -> None:
    """Retain explicit conditions, touching bands and priorities without resolving them."""
    left = _rule()
    low_cut = replace(left, height_band=HeightBand(0, 2), priority=1)
    right = replace(
        left,
        side=Side.RIGHT,
        condition=HeightCondition.FILL,
        height_band=HeightBand(0, 1, True),
        zone=None,
        height_probe=_ref("right-edge"),
        treatment=_ref("right-treatment"),
    )
    assert low_cut.height_band is not None
    assert left.height_band is not None
    assert low_cut.height_band.upper_m == left.height_band.lower_m == 2
    assert not low_cut.height_band.includes_upper
    assert left.zone is not None
    assert left.zone.scope is ZoneScope.SWEPT_FOOTPRINT
    assert left.zone.predicate is ZonePredicate.INTERSECTS_INCLUDING_BOUNDARY
    assert right.height_band is not None
    assert right.height_band.includes_upper
    assert right.zone is None
    assert right.treatment != left.treatment
    assert replace(left, condition=HeightCondition.LEVEL, height_band=None).height_band is None
    with pytest.raises(ValueError, match="level condition"):
        replace(left, height_band=None)
    with pytest.raises(ValueError, match="level condition"):
        replace(left, condition=HeightCondition.LEVEL)
    with pytest.raises(TypeError, match="int"):
        replace(left, priority=True)


@pytest.mark.parametrize(
    ("lower", "upper", "includes_upper"),
    [(-1, 2, False), (2, 2, False), (2, 1, True), (nan, 2, False), (0, inf, False), (0, None, True)],
)
def test_invalid_height_bands(lower: float, upper: float | None, includes_upper: bool) -> None:
    """Reject invalid bounds and an included infinite endpoint."""
    with pytest.raises(ValueError, match=r"lower_m|upper_m|unbounded band"):
        HeightBand(lower, upper, includes_upper)


def test_transition_modes_are_explicit() -> None:
    """A positive-span morph and one-sided break have different requirements."""
    transition = Transition(
        _ref("transition"), _ref("start"), _ref("end"), 6, 8, TransitionKind.CONTINUOUS, CRITERIA, _ref("method")
    )
    abrupt = replace(transition, end_m=6, kind=TransitionKind.ABRUPT, method=None)
    assert transition.start_m == 6
    assert transition.end_m == 8
    assert abrupt.end_m == abrupt.start_m
    with pytest.raises(ValueError, match="pinned method"):
        replace(transition, method=None)
    with pytest.raises(ValueError, match="without interpolation"):
        replace(abrupt, end_m=8)
    with pytest.raises(ValueError, match="different treatments"):
        replace(transition, target=transition.source)


def test_numeric_and_project_boundaries() -> None:
    """Reject lossy numerics, truth values, wrong contexts and foreign refs."""
    with pytest.raises(ValueError, match="finite"):
        SectionPoint(0, 10**400)
    with pytest.raises(ValueError, match="without loss"):
        SectionPoint(2**53 + 1, 0)
    with pytest.raises(TypeError, match="float or int"):
        SectionPoint(False, 0)
    with pytest.raises(ValueError, match="start_m"):
        StationSpan(5, 5, False)
    with pytest.raises(ValueError, match="same project"):
        replace(_request(), terrain=replace(TERRAIN, project_id="other"))
    with pytest.raises(ValueError, match="same project"):
        ZoneCondition(_ref("zone"), replace(FRAME, project_id="other"), ZoneScope.CENTRELINE, ZonePredicate.COVERED_BY)


def test_mixed_section_preserves_material_state_and_actual_trace() -> None:
    """Keep the distinct analytic wedges and their selected candidate evidence."""
    result = _result()
    cut, fill = result.materials
    left, right = result.sides
    assert (cut.condition, cut.area_m2) == (HeightCondition.CUT, 2)
    assert (fill.condition, fill.area_m2) == (HeightCondition.FILL, 0.5)
    assert cut.material_state != fill.material_state
    assert left.daylight_candidates[0].point == SectionPoint(4, 2)
    assert right.daylight_candidates[0].point == SectionPoint(-3, -1)
    assert result.footprint is not None
    assert result.footprint.span is None
    with pytest.raises(ValueError, match="closed ring"):
        replace(cut, ring=cut.ring[:-1])
    with pytest.raises(ValueError, match="candidate intersection"):
        replace(left, daylight_selected=right.daylight_selected)
    with pytest.raises(ValueError, match="only once"):
        replace(result, sides=(left, left))


def test_pass_requires_complete_nonempty_side_and_footprint_evidence() -> None:
    """Do not permit empty approvals or hide missing coverage on one side."""
    result = _result()
    assert result.footprint is not None
    left, right = result.sides
    empty_right = replace(right, breaklines=())
    partial_right = replace(right, evidence=INCOMPLETE)
    partial_footprint = replace(result.footprint, evidence=INCOMPLETE)
    with pytest.raises(ValueError, match="both sides"):
        replace(result, sides=(left,))
    with pytest.raises(ValueError, match="on each side"):
        replace(result, sides=(left, empty_right))
    with pytest.raises(ValueError, match="on each side"):
        replace(result, sides=(left, partial_right))
    with pytest.raises(ValueError, match="footprint trace or sweep"):
        replace(result, footprint=None)
    with pytest.raises(ValueError, match="footprint trace or sweep"):
        replace(result, footprint=partial_footprint)
    with pytest.raises(ValueError, match="explicit reason"):
        replace(INCOMPLETE, reason=None)
    unknown = replace(
        result,
        sides=(left, partial_right),
        footprint=partial_footprint,
        evidence=INCOMPLETE,
        status=RuleStatus.UNVERIFIED,
    )
    assert unknown.sides[0] == left
    assert unknown.sides[1].evidence.reason == "terrain coverage gap"
    assert replace(unknown, status=RuleStatus.FAIL).status is RuleStatus.FAIL


def test_sweep_bounds_and_context_are_checked() -> None:
    """An exact upper station belongs to the sweep only when explicitly included."""
    result = _result()
    assert result.footprint is not None
    sweep = replace(result.footprint, span=StationSpan(0, 50, True))
    assert replace(result, footprint=sweep).footprint == sweep
    with pytest.raises(ValueError, match="cover the section station"):
        replace(sweep, span=StationSpan(0, 50, False))


def test_footprint_keeps_exact_request_and_selected_rules() -> None:
    """Reject stale geometry after the section inputs or rule selections change."""
    result = _result()
    assert result.footprint is not None
    request = result.request
    location = request.location
    for different_request in (
        replace(request, location=replace(location, s_m=25)),
        replace(request, location=replace(location, spatial_context=replace(FRAME, revision_id="2"))),
        replace(request, location=replace(location, alignment=_ref("other-line"))),
        replace(request, stage=_ref("other-stage")),
        replace(request, template=_ref("other-template")),
        replace(request, rule_set=_ref("other-rule-set")),
        replace(request, crossfall=0.01),
    ):
        with pytest.raises(ValueError, match="exact section request"):
            replace(result, request=different_request)
    left, right = result.sides
    other_rule = replace(left.rules[0], revision_id="2")
    with pytest.raises(ValueError, match="selected rules"):
        replace(result, sides=(replace(left, rules=(other_rule,)), right))
