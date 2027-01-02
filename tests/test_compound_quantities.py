"""Analytic controls for variable-curvature volume and moving formation."""

from dataclasses import replace
from fractions import Fraction as F

import pytest
from corridor_control import ref
from test_survey_daylight import MESH, SCOPE, TREAT, survey_quad, survey_strip

from alignment_checker.compound_quantities import compound_quantities
from alignment_checker.contracts import EngineeringLocation, RuleStatus
from alignment_checker.curved_quantities import curved_quantities
from alignment_checker.events import WitnessScope
from alignment_checker.formation import Side, Transition, TransitionKind
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.sections import SideTransition
from alignment_checker.survey_daylight import SurveyMesh
from alignment_checker.survey_volumes import GrossMeasures, SurveyQuantities


def _plan(sign: int = 1, curvature: float = 1 / 64) -> WitnessScope:
    geometry = SCOPE.geometry
    base = geometry.plan
    domain = base.domain
    tangent = replace(base.elements[0], length_m=20)
    clothoid = HorizontalElement("clothoid", HorizontalKind.CLOTHOID, 20, 40, 20, 0, 0, 0, sign * curvature)
    partial = replace(base, domain=replace(domain, length_m=60), elements=(tangent, clothoid))
    join = partial.evaluate(EngineeringLocation(domain.ref, domain.spatial_context, 60))
    arc = HorizontalElement(
        "arc",
        HorizontalKind.ARC,
        60,
        40,
        join.east_m,
        join.north_m,
        join.heading_rad,
        sign * curvature,
        sign * curvature,
    )
    return replace(SCOPE, geometry=replace(geometry, plan=replace(base, elements=(tangent, clothoid, arc))))


def _transition(scope: WitnessScope, side: Side = Side.LEFT, *, cut: bool = False) -> WitnessScope:
    model = scope.model
    narrow = model.treatments[0]
    if cut:
        narrow = replace(narrow, legs=tuple(replace(leg, rise_m=-leg.rise_m) for leg in narrow.legs))
    wide = replace(narrow, ref=ref("wide"), width_m=4)
    method, endpoint = ref("linear"), ref("inward")
    transition = Transition(ref("blend"), narrow.ref, wide.ref, 10, 90, TransitionKind.CONTINUOUS, endpoint, method)
    return replace(
        scope,
        model=replace(
            model,
            treatments=(narrow, wide),
            transitions=(SideTransition(side, transition),),
            endpoint_policy=endpoint,
            linear_method=method,
        ),
    )


def _run(scope: WitnessScope, mesh: SurveyMesh = MESH) -> SurveyQuantities:
    return compound_quantities(scope, mesh, source=ref("compound-sweep"), left=TREAT, right=TREAT, crossfall=0)


@pytest.mark.parametrize(
    ("side", "sign", "cut"), [(Side.LEFT, 1, False), (Side.RIGHT, -1, False), (Side.LEFT, 1, True)]
)
def test_compound_transition_matches_polynomial_antiderivatives(side: Side, sign: int, cut: bool) -> None:
    """Check a width ramp crossing two joins with independently integrated depth and moment."""
    scope = _transition(_plan(sign), side, cut=cut)
    z0, z1 = (12.5, 11.5) if cut else (9.5, 10.5)
    mesh = replace(MESH, faces=survey_quad((0, -8, z0), (100, -8, z1), (100, 8, z1), (0, 8, z0)))
    result = _run(scope, mesh)
    # h = 3/2 - s/100, w = 2 + (s - 10)/40 clamped to [2, 4].
    # Two daylight distances w + 2h and 2 + 2h yield area integrand
    # w + 2 + 4h - k*((w + 2h)^2 - (2 + 2h)^2)/2.
    # The depth integral is h*(w + 2) + 2h^2, with curvature correction
    # -k*(h*(w^2 - 4)/2 + h^2*(w - 2)). Integrate on the five authored bands.
    volume = F(142003179, 204800)
    assert result.gross == GrossMeasures(F(915609, 1024), volume if cut else F(0), F(0) if cut else volume)
    assert {F(10), F(20), F(60), F(90)} <= set(result.partition.exact_stations_m)
    assert result.partition.status is RuleStatus.UNVERIFIED
    assert result.partition.unrepresentable_stations_m
    assert _run(scope, replace(mesh, faces=tuple(reversed(mesh.faces)))) == result
    for station in (F(10), F(20), F(60), F(90)):
        inward = [
            cell.offset_at(station)
            for cell in result.partition.cells
            if cell.start_m == cell.end_m == station and cell.side is side
        ]
        assert inward == [2 + (station - 10) / 40 + 3 - station / 50] * 2


def test_tangent_regression_and_missing_evidence() -> None:
    """Match the existing constant-tangent result and withhold incomplete quantities."""
    assert _run(SCOPE) == curved_quantities(
        SCOPE, MESH, source=ref("compound-sweep"), left=TREAT, right=TREAT, crossfall=0
    )
    scope = _transition(_plan())
    for faces in ((), survey_strip(0, 50, 10), survey_strip(0, 100, 7)):
        result = _run(scope, replace(MESH, faces=faces))
        assert result.gross is None
        assert result.partition.status is RuleStatus.UNVERIFIED
    with pytest.raises(ValueError, match="seam"):
        _run(scope, replace(MESH, faces=survey_strip(0, 60, 10) + survey_strip(60, 100, 9)))
    with pytest.raises(ValueError, match="Overlapping"):
        _run(scope, replace(MESH, faces=MESH.faces * 2))
    with pytest.raises(ValueError, match="datum"):
        _run(scope, replace(MESH, datum="other"))


def test_unsupported_geometry_and_treatment() -> None:
    """Reject folded offsets, excessive turn, a misjoined plan and nonplanar tapers."""
    with pytest.raises(ValueError, match="turn bound"):
        _run(_plan(curvature=1 / 32))
    with pytest.raises(ValueError, match="centre of curvature"):
        _run(_plan(curvature=1 / 4))
    scope = _transition(_plan())
    model = scope.model
    a, b = model.treatments
    changed = replace(b, legs=tuple(replace(leg, rise_m=leg.rise_m * 2) for leg in b.legs))
    with pytest.raises(ValueError, match="leg slopes"):
        _run(replace(scope, model=replace(model, treatments=(a, changed))))
    with pytest.raises(ValueError, match="linear method"):
        _run(replace(scope, model=replace(model, linear_method=ref("different"))))
    geometry = scope.geometry
    plan = geometry.plan
    shifted = replace(plan.elements[-1], east_m=plan.elements[-1].east_m + 0.001)
    broken = replace(plan, elements=(*plan.elements[:-1], shifted), position_tolerance_m=0.002)
    with pytest.raises(ValueError, match="coincident"):
        _run(replace(scope, geometry=replace(geometry, plan=broken)))


def test_shrinking_transition_and_abrupt_seam() -> None:
    """Retain inward contacts while the selected side narrows then widens abruptly."""
    scope = _transition(SCOPE)
    model = scope.model
    narrow, wide = model.treatments
    transition = model.transitions[0].transition
    first = replace(transition, source=wide.ref, target=narrow.ref, start_m=0, end_m=80)
    second = Transition(
        ref("seam"), narrow.ref, wide.ref, 90, 90, TransitionKind.ABRUPT, transition.endpoint_policy, None
    )
    scope = replace(
        scope, model=replace(model, transitions=(SideTransition(Side.LEFT, first), SideTransition(Side.LEFT, second)))
    )
    mesh = replace(MESH, faces=survey_strip(0, 90, 10) + survey_strip(90, 100, 10))
    result = compound_quantities(scope, mesh, source=ref("sweep"), left=wide.ref, right=TREAT, crossfall=0)
    assert result.gross == GrossMeasures(F(900), F(0), F(700))
    assert [
        cell.offset_at(F(90))
        for cell in result.partition.cells
        if cell.start_m == cell.end_m == 90 and cell.side is Side.LEFT
    ] == [F(4), F(6)]
