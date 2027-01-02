"""Independent annular area, signed-depth volume and unsupported-input controls."""

from dataclasses import replace
from fractions import Fraction as F

import pytest
from corridor_control import ref
from test_survey_daylight import MESH, SCOPE, TREAT, survey_quad, survey_strip

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.curved_quantities import curved_quantities
from alignment_checker.events import WitnessScope
from alignment_checker.formation import Side, Transition, TransitionKind
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.sections import SideLeg, SideTransition
from alignment_checker.survey_daylight import SurveyMesh
from alignment_checker.survey_volumes import GrossMeasures, SurveyQuantities, survey_quantities

CURVATURE = F(1, 64)


def _scope(curvature: F = CURVATURE) -> WitnessScope:
    g = SCOPE.geometry
    element = replace(
        g.plan.elements[0],
        kind=HorizontalKind.ARC if curvature else HorizontalKind.TANGENT,
        start_curvature_per_m=float(curvature),
        end_curvature_per_m=float(curvature),
    )
    return replace(SCOPE, geometry=replace(g, plan=replace(g.plan, elements=(element,))))


def _run(
    scope: WitnessScope, mesh: SurveyMesh = MESH, left: RevisionRef = TREAT, right: RevisionRef = TREAT
) -> SurveyQuantities:
    return curved_quantities(scope, mesh, source=ref("sweep"), left=left, right=right, crossfall=0)


def _abrupt(side: Side = Side.LEFT, curvature: F = CURVATURE) -> tuple[WitnessScope, RevisionRef]:
    scope = _scope(curvature)
    wide = replace(scope.model.treatments[0], ref=ref("wide"), width_m=4)
    policy = ref("inward")
    seam = SideTransition(side, Transition(ref("seam"), TREAT, wide.ref, 50, 50, TransitionKind.ABRUPT, policy, None))
    return replace(
        scope,
        model=replace(
            scope.model,
            treatments=(*scope.model.treatments, wide),
            transitions=(seam,),
            endpoint_policy=policy,
        ),
    ), wide.ref


def test_annular_sectors_with_one_sided_seam() -> None:
    """Use sector radii 60/68 m then 58/68 m on a 64 m left-hand curve."""
    scope, wide = _abrupt()
    left_turn = _run(scope)
    # Two annular sectors of angle 50/64. In the second band the change
    # adds a 2 m plateau and translates the left batter by 2 m inward.
    first = F(50, 64) * (68**2 - 60**2) / 2
    second = F(50, 64) * (68**2 - 58**2) / 2
    added_fill = F(50, 64) * ((62**2 - 60**2) / F(2) - 2)
    assert left_turn.gross == GrossMeasures(first + second, F(0), F(600) + added_fill)
    seam_contacts = {
        (c.treatment, c.offset_at(F(50)))
        for c in left_turn.partition.cells
        if c.start_m == c.end_m == 50 and c.side is Side.LEFT
    }
    assert seam_contacts == {(TREAT, F(4)), (wide, F(6))}
    reflected, _ = _abrupt(Side.RIGHT, -CURVATURE)
    assert _run(reflected).gross == left_turn.gross
    opposite_bend, _ = _abrupt(curvature=-CURVATURE)
    assert _run(opposite_bend).gross == GrossMeasures(F(900) + 500 * CURVATURE, F(0), F(700) + 400 * CURVATURE)


def test_affine_ramp_with_asymmetric_slopes() -> None:
    """Use exact longitudinal means of h, h² and h³ for unequal batter slopes."""
    scope = _scope()
    steep = replace(scope.model.treatments[0], ref=ref("steep"), width_m=4, legs=(SideLeg("batter", 2, -2, True),))
    scope = replace(scope, model=replace(scope.model, treatments=(*scope.model.treatments, steep)))
    mesh = replace(MESH, faces=survey_quad((0, -8, 9.5), (100, -8, 10.5), (100, 8, 10.5), (0, 8, 9.5)))
    result = _run(scope, mesh, left=steep.ref)
    assert result.gross == GrossMeasures(
        100 * (9 - CURVATURE * F(35, 8)), F(0), 100 * (F(61, 8) - CURVATURE * F(43, 8))
    )
    # Diagonal intersections may retain only exact rational station identity.
    assert result.partition.status is RuleStatus.UNVERIFIED
    assert result.partition.unrepresentable_stations_m
    swapped = replace(mesh, faces=tuple(reversed(mesh.faces)))
    assert _run(scope, swapped, left=steep.ref) == result


def test_mixed_cut_and_fill_at_different_transverse_roots() -> None:
    """Integrate centred crest triangles and distinct fill polygons independently."""
    crest = (0, 0, 11.5), (100, 0, 11.5)
    faces = survey_quad(crest[0], crest[1], (100, 2, 10), (0, 2, 10))
    faces += survey_quad((0, 2, 10), (100, 2, 10), (100, 8, 10), (0, 8, 10))
    faces += survey_quad(crest[0], crest[1], (100, -1, 10), (0, -1, 10))
    faces += survey_quad((0, -1, 10), (100, -1, 10), (100, -8, 10), (0, -8, 10))
    assert _run(_scope(), replace(MESH, faces=faces)).gross == GrossMeasures(
        F(800), 100 * (F(1, 4) - CURVATURE / 36), 100 * (4 + 13 * CURVATURE / 18)
    )


def test_tangent_regression() -> None:
    """Preserve exact tangent results and split evidence for fixed treatments."""
    mesh = replace(MESH, faces=survey_quad((0, -6, 9.5), (100, -6, 10.5), (100, 6, 10.5), (0, 6, 9.5)))
    original = survey_quantities(SCOPE, mesh, source=ref("sweep"), left=TREAT, right=TREAT, crossfall=0)
    assert _run(SCOPE, mesh) == original


def test_invalid_survey_and_curvature() -> None:
    """Withhold gaps and reject contradictions, duplicate coverage and noninjective maps."""
    scope, _ = _abrupt()
    with pytest.raises(ValueError, match="RL conflict"):
        _run(scope, replace(MESH, faces=survey_strip(0, 50, 10) + survey_strip(50, 100, 10.5)))
    with pytest.raises(ValueError, match="Overlapping"):
        _run(scope, replace(MESH, faces=MESH.faces * 2))
    with pytest.raises(ValueError, match="datum"):
        _run(scope, replace(MESH, datum="other"))
    for faces in (survey_strip(0, 50, 10), survey_strip(0, 100, 8), ()):
        result = _run(scope, replace(MESH, faces=faces))
        assert result.gross is None
        assert result.partition.status is RuleStatus.UNVERIFIED
    with pytest.raises(ValueError, match="complete turn"):
        _run(_scope(F(1, 8)))
    # On a 32 m radius with a 32 m inside search, the offset map collapses.
    inner = replace(scope.model.treatments[0], legs=(SideLeg("batter", 30, -2, True),))
    folded = replace(_scope(F(1, 32)), model=replace(SCOPE.model, treatments=(inner,)))
    with pytest.raises(ValueError, match="centre of curvature"):
        _run(folded)


def test_reject_unbound_seams() -> None:
    """Require the agreed inward policy, source treatment and in-domain abrupt event."""
    scope, wide = _abrupt()
    binding = scope.model.transitions[0]
    with pytest.raises(ValueError, match="endpoint policy"):
        _run(replace(scope, model=replace(scope.model, endpoint_policy=ref("stale"))))
    with pytest.raises(ValueError, match="source treatment"):
        _run(scope, left=wide)
    for station in (0, 100, 101):
        invalid = replace(binding, transition=replace(binding.transition, start_m=station, end_m=station))
        with pytest.raises(ValueError, match="interior abrupt"):
            _run(replace(scope, model=replace(scope.model, transitions=(invalid,))))
    continuous = replace(
        binding,
        transition=replace(binding.transition, kind=TransitionKind.CONTINUOUS, end_m=60, method=ref("blend")),
    )
    with pytest.raises(ValueError, match="interior abrupt"):
        _run(replace(scope, model=replace(scope.model, transitions=(continuous,))))
