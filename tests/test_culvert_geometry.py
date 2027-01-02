"""Analytic controls and refusals for surveyed culvert geometry."""

from dataclasses import replace
from math import hypot, inf, pi

import pytest
from corridor_control import FRAME, ROAD, STAGE, ref
from shapely import Polygon
from test_survey_daylight import MESH, SCOPE, survey_quad, survey_strip

from alignment_checker.culvert_geometry import CulvertGeometry, SiteLevel, ToeInvertPolicy, derive_culvert_geometry
from alignment_checker.events import WitnessScope
from alignment_checker.formation import Side
from alignment_checker.geometry import ReferenceKind
from alignment_checker.spatial import FramedPolygon
from alignment_checker.survey_daylight import SurveyMesh
from alignment_checker.vertical import GradeLine, ReferenceOffset
from alignment_checker.waterways import (
    AlignmentTrace,
    ContactType,
    CrossingInventory,
    CrossingKey,
    CrossingOccurrence,
    DrainageBasis,
    DrainageNetwork,
    DrainageNode,
    DrainageReach,
)

ROAD_LEVEL = ReferenceOffset(ref("finished"), ReferenceKind.FINISHED_SURFACE, "axis", 0.25)
GEOMETRY = ref("barrel-geometry")
KEY = CrossingKey(ref("graph"), ROAD, ref("stream"), 0)
POLICY = ToeInvertPolicy(ref("invert-policy"), Side.LEFT, 0.125, 0.25)
LEVEL = SiteLevel("overflow_crest", 11.0, FRAME.vertical_datum, GEOMETRY, ref("overflow-review"))
BASIS = DrainageBasis(
    KEY.graph,
    STAGE,
    ref("scenario"),
    ref("network terrain"),
    ref("conditioning"),
    ref("routing"),
    ref("area basis"),
    FramedPolygon(ref("stream coverage"), FRAME, Polygon(((0, -6), (100, -6), (100, 6), (0, 6)))),
)


def _inventory(*, basis: DrainageBasis = BASIS, station: float = 50, skew: int = 3) -> CrossingInventory:
    upstream, axis, downstream = (station + skew, 4), (station, 0), (station - skew, -4)
    nodes = tuple(
        DrainageNode(node, xy, (), ())
        for node, xy in (("upstream", upstream), ("axis", axis), ("downstream", downstream))
    )
    reach = DrainageReach(KEY.reach, (upstream, axis, downstream), ((0, "upstream"), (1, "axis"), (2, "downstream")))
    trace = AlignmentTrace(ROAD, basis.stream_coverage.frame, ((0, 0), (100, 0)), (0, 100))
    return DrainageNetwork(basis, nodes, (reach,)).screen(trace)


INVENTORY = _inventory()
(CROSSING,) = INVENTORY.occurrences


def _scope(*, grade: float = 0, elevation: float = 11) -> WitnessScope:
    profile = replace(
        SCOPE.geometry.profile,
        elements=(GradeLine("grade", 0, 100, elevation, grade),),
        reference_offsets=(ROAD_LEVEL,),
    )
    return replace(SCOPE, geometry=replace(SCOPE.geometry, profile=profile))


def _geometry(
    mesh: SurveyMesh,
    *,
    crossing: CrossingOccurrence = CROSSING,
    inventory: CrossingInventory = INVENTORY,
    scope: WitnessScope | None = None,
    skew: float = 0.75,
    fall: float = 0,
    policy: ToeInvertPolicy = POLICY,
    road_reference: ReferenceOffset = ROAD_LEVEL,
    levels: tuple[SiteLevel, ...] = (LEVEL,),
) -> CulvertGeometry:
    return derive_culvert_geometry(
        crossing,
        _scope() if scope is None else scope,
        mesh,
        inventory=inventory,
        ref=GEOMETRY,
        formation=ref("resolved-formation"),
        skew_ds_du=skew,
        crossfall=fall,
        road_reference=road_reference,
        invert_policy=policy,
        position_tolerance_m=1e-9,
        angle_tolerance_rad=1e-12,
        supplementary_levels=levels,
    )


def test_asymmetric_skew_and_recesses() -> None:
    """Solve design 12 - |u|/2 against the surveyed plane 10 + u/8."""
    mesh = replace(
        MESH,
        faces=survey_quad((0, -8, 9), (100, -8, 9), (100, 8, 11), (0, 8, 11)),
    )
    result = _geometry(mesh)
    assert result.inlet.offset_m == pytest.approx(16 / 5, abs=1e-9, rel=0)
    assert result.outlet.offset_m == pytest.approx(-16 / 3, abs=1e-9, rel=0)
    assert result.inlet.station_m == pytest.approx(52.4, abs=1e-9, rel=0)
    assert result.outlet.station_m == pytest.approx(46, abs=1e-9, rel=0)
    assert result.length_m == pytest.approx((16 / 5 + 16 / 3) * 1.25, abs=1e-9, rel=0)
    assert result.inlet.ground_rl_m == pytest.approx(10.4, abs=1e-9, rel=0)
    assert result.outlet.ground_rl_m == pytest.approx(28 / 3, abs=1e-9, rel=0)
    assert result.inlet_invert_m == pytest.approx(10.4 - 0.125, abs=1e-9, rel=0)
    assert result.outlet_invert_m == pytest.approx(28 / 3 - 0.25, abs=1e-9, rel=0)
    assert result.profile == SCOPE.geometry.profile.level_model
    assert result.levels_m == (("road", 11.25), ("subgrade", 11), ("overflow_crest", 11))
    assert result.supplementary_levels == (LEVEL,)
    assert _geometry(replace(mesh, faces=tuple(reversed(mesh.faces)))) == result


def test_skew_with_affine_moving_toes() -> None:
    """For terrain RL 10 the toes are at outward u = 3 + s/64."""
    mesh = MESH
    result = _geometry(mesh, scope=_scope(grade=1 / 128, elevation=10.5), skew=-0.75)
    left = (3 + 50 / 64) / (1 + 0.75 / 64)
    right = (3 + 50 / 64) / (1 - 0.75 / 64)
    assert result.inlet.offset_m == pytest.approx(left, abs=1e-9, rel=0)
    assert result.outlet.offset_m == pytest.approx(-right, abs=1e-9, rel=0)
    assert result.inlet.station_m == pytest.approx(50 - left * 0.75, abs=1e-9, rel=0)
    assert result.outlet.station_m == pytest.approx(50 + right * 0.75, abs=1e-9, rel=0)
    assert result.length_m == pytest.approx(hypot(left + right, 0.75 * (left + right)), abs=1e-9, rel=0)


def test_normal_crossing_at_triangle_seam() -> None:
    """Check both one-sided terrain supports and the explicit direction policy."""
    inventory = _inventory(skew=0)
    (normal,) = inventory.occurrences
    mesh = replace(MESH, faces=survey_strip(0, 50, 10) + survey_strip(50, 100, 10))
    result = _geometry(
        mesh, crossing=normal, inventory=inventory, skew=0, policy=replace(POLICY, inlet_side=Side.RIGHT), levels=()
    )
    assert result.length_m == 8
    assert result.inlet.offset_m == -4
    assert result.outlet.offset_m == 4
    assert result.inlet.station_m == result.outlet.station_m == 50
    assert result.levels_m == (("road", 11.25), ("subgrade", 11))


def test_adapter_mapping() -> None:
    """Conversion preserves the occurrence and named levels when the optional extra is installed."""
    pytest.importorskip("culvert_solver")
    pytest.importorskip("ryan_crossings")
    result = _geometry(MESH)
    levels = result.to_crossing_levels()
    assert (levels.key, levels.profile, levels.formation, levels.datum, levels.levels_m) == (
        KEY,
        result.profile,
        result.formation,
        FRAME.vertical_datum,
        result.levels_m,
    )


def test_refuses_terrain_gaps_and_no_fill() -> None:
    """Intersect the toe search with explicit survey holes and incompatible ground."""
    for faces in (
        survey_strip(0, 49, 10) + survey_strip(50, 100, 10),
        survey_quad((0, -3, 10), (100, -3, 10), (100, 3, 10), (0, 3, 10)),
        survey_strip(0, 100, 11),
        survey_strip(0, 100, 12),
    ):
        with pytest.raises(ValueError, match=r"daylight|fill"):
            _geometry(replace(MESH, faces=faces))
    with pytest.raises(ValueError, match="datum"):
        _geometry(replace(MESH, datum="other"))


def test_refuses_incompatible_binding_and_policy() -> None:
    """Conflicting occurrences, levels and policies cannot supply hydraulic inputs."""
    for crossing in (
        replace(CROSSING, contact=ContactType.TOUCH),
        replace(CROSSING, start_xy_m=(51, 0), end_xy_m=(51, 0)),
        replace(CROSSING, angle_rad=pi / 2, skew_rad=0),
        replace(CROSSING, key=replace(KEY, alignment=ref("different-alignment"))),
    ):
        with pytest.raises(ValueError, match=r"crossing|Crossing|revisions"):
            _geometry(MESH, crossing=crossing)
    for policy in (
        replace(POLICY, inlet_recess_m=-0.01),
        replace(POLICY, inlet_recess_m=0.25),
        replace(POLICY, inlet_recess_m=0.375),
        replace(POLICY, inlet_recess_m=inf),
    ):
        with pytest.raises(ValueError, match=r"invert|recess"):
            _geometry(MESH, policy=policy)
    for level in (replace(LEVEL, name="road"), replace(LEVEL, datum="other"), replace(LEVEL, geometry=ref("stale"))):
        with pytest.raises(ValueError, match="supplementary"):
            _geometry(MESH, levels=(level,))
    with pytest.raises(ValueError, match="finished-road"):
        _geometry(MESH, road_reference=replace(ROAD_LEVEL, offset_m=0.5))
    scope = _scope()
    rules = tuple(
        replace(r, height_band=replace(r.height_band, lower_m=0.25)) for r in scope.model.rules if r.height_band
    )
    with pytest.raises(ValueError, match="fill rule"):
        _geometry(MESH, scope=replace(scope, model=replace(scope.model, rules=rules)))


def test_refuses_extrapolation_across_domain_and_daylight_change() -> None:
    """Reject a skewed projection outside the domain or across a kinked toe."""
    inventory = _inventory(station=1)
    (crossing,) = inventory.occurrences
    with pytest.raises(ValueError, match="outside"):
        _geometry(MESH, crossing=crossing, inventory=inventory)
    faces = survey_strip(0, 51, 10) + survey_quad((51, -8, 10), (100, -8, 11), (100, 8, 11), (51, 8, 10))
    with pytest.raises(ValueError, match="changes"):
        _geometry(replace(MESH, faces=faces))


def test_inventory_binding_and_stage_provenance() -> None:
    """Bind the exact routed occurrence, including its registered stage and frame."""
    result = _geometry(MESH)
    assert (result.stage, result.scenario, result.frame, result.terrain) == (
        BASIS.stage,
        BASIS.scenario,
        FRAME.ref,
        MESH.terrain,
    )
    foreign_stage = _inventory(basis=replace(BASIS, ref=ref("foreign graph"), stage=ref("foreign stage")))
    (coincident,) = foreign_stage.occurrences
    assert coincident.start_xy_m == CROSSING.start_xy_m
    with pytest.raises(ValueError, match=r"inventory.*stage"):
        _geometry(MESH, crossing=coincident, inventory=foreign_stage)
    assert CROSSING.contributing_area is not None
    changed = replace(CROSSING, contributing_area=replace(CROSSING.contributing_area, upstream_control="upstream"))
    with pytest.raises(ValueError, match=r"inventory.*occurrence"):
        _geometry(MESH, crossing=changed)
    changed_frame = replace(FRAME, horizontal_crs="foreign EN")
    frame_inventory = _inventory(
        basis=replace(BASIS, stream_coverage=replace(BASIS.stream_coverage, frame=changed_frame))
    )
    with pytest.raises(ValueError, match=r"inventory.*frame"):
        _geometry(MESH, crossing=frame_inventory.occurrences[0], inventory=frame_inventory)
