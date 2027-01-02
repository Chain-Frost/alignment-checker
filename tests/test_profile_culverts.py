"""Recompute surveyed toe geometry and hydraulic cases after a profile change."""

from dataclasses import replace
from fractions import Fraction

import pytest
from corridor_control import FRAME, ROAD, ref
from test_crossing_search import RATES
from test_culvert_catalogue import BOX, PIPE
from test_culvert_geometry import LEVEL, POLICY, ROAD_LEVEL
from test_culvert_screen import HIGH, SUB
from test_hydraulic_screen import BASIS
from test_survey_daylight import MESH, SCOPE, survey_quad, survey_strip

from alignment_checker.contracts import RuleStatus
from alignment_checker.crossing_cases import ModelCase, ModelObservation, RequiredCase
from alignment_checker.culvert_screen import DesignFlow, FlowResult
from alignment_checker.events import WitnessScope
from alignment_checker.formation import Coverage
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.profile_culverts import (
    ProfileCulvertSite,
    profile_culvert_geometry_ref,
    reassess_profile_culverts,
)
from alignment_checker.vertical import GradeLine, ParabolicCurve
from alignment_checker.vertical_opt import _materialise  # pyright: ignore[reportPrivateUsage]
from alignment_checker.waterways import (
    AlignmentTrace,
    CrossingOccurrence,
    DrainageNetwork,
    DrainageNode,
    DrainageReach,
)

STATIONS = (50, 85)
NETWORK = DrainageNetwork(
    BASIS,
    tuple(DrainageNode(f"{s}-{i}", (s, u), (), ()) for s in STATIONS for i, u in enumerate((5, 0, -5))),
    tuple(
        DrainageReach(
            ref(f"stream-{s}"),
            ((s, 5), (s, 0), (s, -5)),
            tuple((i, f"{s}-{i}") for i in range(3)),
        )
        for s in STATIONS
    ),
)
INVENTORY = NETWORK.screen(AlignmentTrace(ROAD, FRAME, ((0, 0), (65, 0), (100, 0)), (0, 65, 100)))
BASE = replace(SCOPE.geometry.profile, reference_offsets=(ROAD_LEVEL,))


def _scope(label: str, elevation: float, end_grade: float = 1 / 64) -> WitnessScope:
    profile_ref = ref(f"{label}-profile")
    parabola = ParabolicCurve("sag", 25, 75, elevation, 0, end_grade)
    profile = replace(
        BASE,
        level_model=profile_ref,
        elements=(
            GradeLine("lead", 0, 25, elevation, 0),
            parabola,
            GradeLine("trail", 75, 100, parabola.z_end_m, end_grade),
        ),
        reference_offsets=(replace(ROAD_LEVEL, level_model=ref(f"{label}-finished")),),
    )
    plan = replace(
        SCOPE.geometry.plan,
        elements=(
            HorizontalElement("lead", HorizontalKind.TANGENT, 0, 65, 0, 0, 0),
            HorizontalElement("trail", HorizontalKind.TANGENT, 65, 35, 65, 0, 0),
        ),
    )
    model = replace(
        SCOPE.model,
        probes=tuple(replace(probe, reference=profile_ref) for probe in SCOPE.model.probes),
        rules=tuple(replace(rule, height_reference=profile_ref) for rule in SCOPE.model.rules),
    )
    return replace(SCOPE, geometry=replace(SCOPE.geometry, plan=plan, profile=profile), model=model)


def _site(scope: WitnessScope, crossing: CrossingOccurrence) -> ProfileCulvertSite:
    profile = scope.geometry.profile
    geometry_ref = ref(f"layout-{crossing.start.s_m}")
    flow = DesignFlow(
        crossing.key,
        HIGH.case,
        HIGH.event,
        ref(f"stipulated-flow-{crossing.start.s_m}"),
        1.25,
        ref(f"stipulated-tailwater-{crossing.start.s_m}"),
        9.9,
        FRAME.vertical_datum,
        (SUB,),
    )
    return ProfileCulvertSite(
        crossing=crossing,
        profile=profile.level_model,
        mesh=MESH,
        geometry_ref=geometry_ref,
        formation=ref("resolved-formation"),
        road_reference=profile.reference_offsets[0],
        invert_policy=POLICY,
        crossfall=0,
        position_tolerance_m=1e-9,
        angle_tolerance_rad=1e-12,
        cases=(RequiredCase(flow.event, flow.case, flow.requirements),),
        flows=(flow,),
        items=(PIPE, BOX),
        book=RATES,
        supplementary_levels=(
            replace(LEVEL, geometry=profile_culvert_geometry_ref(geometry_ref, profile.level_model), elevation_m=12.5),
        ),
    )


def test_optimiser_culvert_handoff() -> None:
    """A vertical proposal can drive fresh crossing evidence without moving its offset."""
    original = _scope("low", 10.75)
    source = original.geometry.profile
    profile = _materialise(source, b"fixture", 0.25, 0)
    assert profile.reference_offsets[0].level_model != source.reference_offsets[0].level_model
    model = replace(
        original.model,
        probes=tuple(replace(p, reference=profile.level_model) for p in original.model.probes),
        rules=tuple(replace(r, height_reference=profile.level_model) for r in original.model.rules),
    )
    scope = replace(original, geometry=replace(original.geometry, profile=profile), model=model)
    sites = tuple(_site(scope, crossing) for crossing in INVENTORY.occurrences)
    for row in reassess_profile_culverts(source, scope, INVENTORY, sites):
        assert row.geometry is not None, row.issue
        levels = dict(row.geometry.levels_m)
        assert levels["road"] == levels["subgrade"] + 0.25


def test_revised_grade_and_parabola() -> None:
    """Solve z = z0 + t² / 6400 on the sag and z = z0 + 25/64 + t/64 on the final grade."""
    low_scope, high_scope = _scope("low", 10.75), _scope("high", 11.125, 3 / 128)
    low_sites = tuple(_site(low_scope, crossing) for crossing in INVENTORY.occurrences)
    high_sites = tuple(_site(high_scope, crossing) for crossing in INVENTORY.occurrences)
    low = reassess_profile_culverts(BASE, low_scope, INVENTORY, low_sites[::-1])
    high = reassess_profile_culverts(low_scope.geometry.profile, high_scope, INVENTORY, high_sites)
    assert tuple(row.crossing.start.s_m for row in low) == STATIONS
    for old, new, delta in zip(low, high, (Fraction(25, 256), Fraction(35, 64)), strict=True):
        assert old.issue is None
        assert new.issue is None
        assert old.geometry is not None
        assert new.geometry is not None
        for row, elevation in ((old, Fraction(43, 4) + delta), (new, Fraction(89, 8) + Fraction(3, 2) * delta)):
            geometry = row.geometry
            assert geometry is not None
            assert dict(geometry.levels_m)["subgrade"] == float(elevation)
            assert dict(geometry.levels_m)["road"] == float(elevation + Fraction(1, 4))
            assert geometry.length_m == float(4 + 4 * (elevation - 10))
            assert geometry.inlet.offset_m == geometry.length_m / 2
            assert geometry.outlet.offset_m == -geometry.length_m / 2
            assert geometry.inlet.invert_rl_m == 9.875
            assert geometry.outlet.invert_rl_m == 9.75
            for option in row.options:
                result = option.assessment.rows[0].hydraulic
                assert isinstance(result, FlowResult)
                assert result.result is not None
                assert result.checks[0].actual_m == elevation - Fraction(
                    result.result.hydraulic_result.headwater_elevation
                )
                assert option.installation.option.generated_for == geometry.to_crossing_levels()
        assert old.geometry.ref != new.geometry.ref
        assert old.options[0].installation.option.ref != new.options[0].installation.option.ref
        assert old.options[0].installation.cost != new.options[0].installation.cost
    assert low[0].options[0].assessment.status is RuleStatus.FAIL
    assert high[0].options[0].assessment.status is RuleStatus.PASS


def test_missing_geometry_does_not_clear_site() -> None:
    """A local hole, seam conflict or unsupported skew withholds geometry at only that site."""
    scope = _scope("candidate", 11)
    first, second = (_site(scope, crossing) for crossing in INVENTORY.occurrences)
    for invalid, message in (
        (replace(first, mesh=replace(MESH, faces=survey_strip(51, 100, 10))), "coverage"),
        (
            replace(first, mesh=replace(MESH, faces=survey_strip(0, 50, 9) + survey_strip(50, 100, 10))),
            "seam",
        ),
        (replace(first, skew_ds_du=1), "skew"),
    ):
        unknown, supported = reassess_profile_culverts(BASE, scope, INVENTORY, (invalid, second))
        assert unknown.issue
        assert message in unknown.issue
        assert unknown.geometry is None
        assert not unknown.options
        assert supported.geometry is not None
        assert supported.options


def test_reject_stale_evidence() -> None:
    """Profile, geometry and model revision changes cannot silently inherit inputs."""
    old, new = _scope("prior", 11), _scope("updated", 11.5)
    old_sites = tuple(_site(old, crossing) for crossing in INVENTORY.occurrences)
    first, second = (_site(new, crossing) for crossing in INVENTORY.occurrences)
    with pytest.raises(ValueError, match="Stale crossing occurrence or site profile"):
        reassess_profile_culverts(old.geometry.profile, new, INVENTORY, old_sites)
    with pytest.raises(ValueError, match="Stale supplementary"):
        reassess_profile_culverts(
            old.geometry.profile,
            new,
            INVENTORY,
            (replace(first, supplementary_levels=old_sites[0].supplementary_levels), second),
        )
    with pytest.raises(ValueError, match="fresh candidate subgrade"):
        reassess_profile_culverts(new.geometry.profile, new, INVENTORY, (first, second))
    old_result = reassess_profile_culverts(BASE, old, INVENTORY, old_sites)[0]
    assert old_result.geometry is not None
    option = old_result.options[0].installation.option
    obs = ModelObservation(
        old_result.geometry.to_crossing_levels(),
        option,
        old_sites[0].flows[0],
        None,
        ref("model"),
        ref("result"),
        True,
        True,
        Coverage.COMPLETE,
        FRAME.vertical_datum,
        10.75,
        0,
    )
    with pytest.raises(ValueError, match="Stale hydraulic model"):
        reassess_profile_culverts(
            old.geometry.profile, new, INVENTORY, (replace(first, models=(ModelCase(obs, None),)), second)
        )
    forged = replace(obs, levels=replace(obs.levels, profile=first.profile))
    with pytest.raises(ValueError, match="Unused or stale hydraulic"):
        reassess_profile_culverts(
            old.geometry.profile, new, INVENTORY, (replace(first, models=(ModelCase(forged, None),)), second)
        )


def test_incomplete_inventory_and_case_evidence() -> None:
    """Occurrence completeness is independent of missing mandatory case inputs."""
    scope = _scope("case", 11)
    first, second = (_site(scope, crossing) for crossing in INVENTORY.occurrences)
    with pytest.raises(ValueError, match="complete current crossing"):
        reassess_profile_culverts(BASE, scope, INVENTORY, (first,))
    with pytest.raises(ValueError, match="complete current crossing"):
        reassess_profile_culverts(BASE, scope, replace(INVENTORY, coverage=Coverage.PARTIAL), (first, second))
    missing, _ = reassess_profile_culverts(BASE, scope, INVENTORY, (replace(first, flows=()), second))
    assert missing.geometry is not None
    assert all(o.assessment.status is RuleStatus.UNVERIFIED for o in missing.options)
    assert all(o.assessment.rows[0].issues == ("MISSING_FLOW",) for o in missing.options)


def test_arc_position_is_unsupported() -> None:
    """A tangent in the same plan cannot legitimise a curved crossing site."""
    scope = _scope("curved", 11)
    arc = HorizontalElement("arc", HorizontalKind.ARC, 0, 100, 0, 0, 0, 0.0001, 0.0001)
    plan = replace(scope.geometry.plan, elements=(arc,))
    scope = replace(scope, geometry=replace(scope.geometry, plan=plan))
    crossings: list[CrossingOccurrence] = []
    for occurrence in INVENTORY.occurrences:
        point = plan.evaluate(occurrence.start)
        xy = (point.east_m, point.north_m)
        crossings.append(replace(occurrence, start_xy_m=xy, end_xy_m=xy))
    inventory = replace(INVENTORY, occurrences=tuple(crossings))
    sites = tuple(_site(scope, crossing) for crossing in inventory.occurrences)
    for unknown in reassess_profile_culverts(BASE, scope, inventory, sites):
        assert unknown.geometry is None
        assert not unknown.options
        assert unknown.issue == "Expected a normal barrel strictly inside a plan tangent"


@pytest.mark.parametrize(("extent", "height"), [(8, 2**-53), (6, 2**-52)])
def test_exact_batter_tip_coverage(extent: int, height: float) -> None:
    """Resolve a toe on a survey knot and require the full exact batter extent."""
    scope = _scope("edge", 1)
    profile = replace(scope.geometry.profile, elements=(GradeLine("flat", 0, 100, 1, 0),))
    (treatment,) = scope.model.treatments
    (leg,) = treatment.legs
    treatment = replace(treatment, width_m=2 + 2**-51, legs=(replace(leg, rise_m=-1),))
    scope = replace(
        scope, geometry=replace(scope.geometry, profile=profile), model=replace(scope.model, treatments=(treatment,))
    )
    # The exact tip is 6 + 2**-51. At station 50 the triangle diagonal creates
    # the axis knot. An explicit survey seam at offset 6 tests that the toe
    # has positive signed-height support just past the knot.
    faces = survey_quad((0, -extent, height), (100, -extent, height), (100, 6, height), (0, 6, height))
    if extent > 6:
        faces += survey_quad((0, 6, height), (100, 6, height), (100, extent, height), (0, extent, height))
    mesh = replace(MESH, faces=faces)
    sites = tuple(replace(_site(scope, crossing), mesh=mesh) for crossing in INVENTORY.occurrences)
    for result in reassess_profile_culverts(BASE, scope, INVENTORY, sites):
        if extent > 6:
            assert result.geometry is not None
            assert result.geometry.inlet.offset_m == 6
            assert result.geometry.outlet.offset_m == -6
            assert result.options
        else:
            assert result.geometry is None
            assert not result.options
            assert result.issue == "Missing survey coverage within the section"
