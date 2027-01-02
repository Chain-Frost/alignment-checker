"""Check independently calculated formation layer ownership and volume conservation."""

from dataclasses import replace
from math import inf, nan, nextafter

import pytest
from corridor_control import ASSET, STAGE, ref, round_trip
from test_formation_transitions import _fixture  # pyright: ignore[reportPrivateUsage]
from test_terrain_formation import _plan, _surface  # pyright: ignore[reportPrivateUsage]

from alignment_checker.contracts import RevisionRef
from alignment_checker.earthworks import QuantityKey, Volume
from alignment_checker.formation import HeightCondition
from alignment_checker.formation_transitions import derive_formation_transitions
from alignment_checker.layer_balance import LayerBalance, LayerOverlap, LayerOverlapApproval, reconcile_layers
from alignment_checker.quantity_refinement import refine_quantities
from alignment_checker.review import Terrain

_TOL = 1e-9
_FILL = QuantityKey(ref("fill"), ref("compacted"), HeightCondition.FILL, False)
_LAYER = QuantityKey(ref("base"), ref("placed"), HeightCondition.FILL, True)
_CUT = QuantityKey(ref("cut"), ref("bank"), HeightCondition.CUT, False)
_TAKEOFF = ref("reviewed takeoff")
_SCENARIO = ref("scenario")
_GROSS = (Volume(_FILL, 699), Volume(_LAYER, 124.75), Volume(_CUT, 3))


def _approval(
    volumes: tuple[Volume, ...],
    overlaps: tuple[LayerOverlap, ...],
    takeoff: RevisionRef = _TAKEOFF,
    scenario: RevisionRef = _SCENARIO,
) -> LayerOverlapApproval:
    return LayerOverlapApproval(ref("independent review"), takeoff, STAGE, scenario, _FILL.state, volumes, overlaps)


def _reconcile(
    volumes: tuple[Volume, ...],
    overlaps: tuple[LayerOverlap, ...],
    *,
    approval: LayerOverlapApproval | None = None,
    tolerance_m3: float = _TOL,
) -> LayerBalance:
    approval = approval if approval is not None else _approval(volumes, overlaps)
    return reconcile_layers(
        volumes,
        takeoff=approval.takeoff,
        stage=approval.stage,
        scenario=approval.scenario,
        approval=approval,
        overlaps=overlaps,
        tolerance_m3=tolerance_m3,
    )


def test_widening_with_disjoint_base_layer() -> None:
    """The actual 100 m widening places its base layer above subgrade."""
    geometry = round_trip().geometry
    model, rule = _fixture()
    derived = derive_formation_transitions(geometry.plan.domain, model, ASSET, (rule,))
    plan = replace(_plan(), start_m=0, end_m=100, model=derived)
    terrain = Terrain(_surface("survey", 1, 10))
    refined = refine_quantities(geometry, terrain, plan, tolerance_m3=_TOL, max_stations=32, max_spacing_m=50)
    assert refined.result is not None, refined.issue
    volumes = refined.result.volumes
    assert volumes is not None
    # Widths 4 m, 4→6 m and 6 m over 48, 5 and 47 m give 499 m².
    platform_m2 = 48 * 4 + 5 * (4 + 6) / 2 + 47 * 6
    expected = {_FILL: platform_m2 + 2 * 100, _LAYER: 0.25 * platform_m2}
    overlaps = (LayerOverlap(_LAYER, None, 0),)
    approval = _approval(volumes, overlaps, ref("above-subgrade takeoff"), model.operating_case)
    result = _reconcile(volumes, overlaps, approval=approval)
    assert {row.key: row.volume_m3 for row in result.volumes} == pytest.approx(expected, rel=0, abs=_TOL)
    assert result.volumes == volumes
    assert result.displaced == ()


@pytest.mark.parametrize(
    ("width_integral_m2", "expected_fill"),
    [(100, 674), (499, 574.25)],
)
def test_alternate_contained_base_layer(width_integral_m2: float, expected_fill: float) -> None:
    """A separately issued envelope includes the layer for its reviewed footprint."""
    intersection = 0.25 * width_integral_m2
    overlaps = (LayerOverlap(_LAYER, _FILL, intersection),)
    result = _reconcile(_GROSS, overlaps)
    assert tuple(row.key for row in result.volumes) == (_FILL, _LAYER, _CUT)
    assert tuple(row.volume_m3 for row in result.volumes) == pytest.approx((expected_fill, 124.75, 3), rel=0, abs=_TOL)
    assert result.displaced == (Volume(_FILL, intersection),)
    assert result.approval.gross == _GROSS
    assert result.approval.overlaps == overlaps
    assert result.volumes[0].volume_m3 + result.displaced[0].volume_m3 == pytest.approx(699, rel=0, abs=_TOL)
    assert sum(row.volume_m3 for row in result.volumes[:2]) == pytest.approx(
        699 + (124.75 - intersection), rel=0, abs=_TOL
    )


def test_distinct_pairs_conserve_each_owner_and_allow_exact_full_displacement() -> None:
    """Two disjoint layers can share a fill owner and one can debit another."""
    other_fill = replace(_FILL, item=ref("other fill"))
    other_layer = replace(_LAYER, item=ref("other layer"))
    gross = (Volume(_FILL, 8), Volume(other_fill, 10), Volume(_LAYER, 5), Volume(other_layer, 10))
    overlaps = (
        LayerOverlap(_LAYER, _FILL, 3),
        LayerOverlap(_LAYER, other_fill, 2),
        LayerOverlap(other_layer, _FILL, 5),
        LayerOverlap(other_layer, other_fill, 2),
    )
    result = _reconcile(gross, overlaps, tolerance_m3=0)
    assert result.volumes == (Volume(_FILL, 0), Volume(other_fill, 6), Volume(_LAYER, 5), Volume(other_layer, 10))
    assert result.displaced == (Volume(_FILL, 8), Volume(other_fill, 4))


@pytest.mark.parametrize(
    ("overlaps", "message"),
    [
        ((), "Every layer"),
        ((LayerOverlap(_LAYER, None, 1),), "zero overlap"),
        ((LayerOverlap(_LAYER, None, 0), LayerOverlap(_LAYER, None, 0)), "one zero overlap"),
        ((LayerOverlap(_LAYER, None, 0), LayerOverlap(_LAYER, _FILL, 1)), "consistent overlap"),
        ((LayerOverlap(_LAYER, _FILL, 1), LayerOverlap(_LAYER, _FILL, 1)), "Repeated overlap ownership"),
        ((LayerOverlap(_LAYER, _FILL, nextafter(124.75, inf)),), "exceeds installed layer"),
        ((LayerOverlap(_LAYER, _CUT, 1),), "registered gross fill"),
        ((LayerOverlap(_LAYER, _LAYER, 1),), "registered gross fill"),
        ((LayerOverlap(_LAYER, replace(_FILL, state=ref("loose")), 1),), "registered gross fill"),
        ((LayerOverlap(replace(_LAYER, item=ref("unknown")), _FILL, 1),), "absent"),
        ((LayerOverlap(_LAYER, _FILL, -1),), "positive volume"),
        ((LayerOverlap(_LAYER, _FILL, nan),), "finite"),
        ((LayerOverlap(_LAYER, _FILL, inf),), "finite"),
    ],
)
def test_reject_invalid_overlap_inventory(overlaps: tuple[LayerOverlap, ...], message: str) -> None:
    """Withhold the net ledger when supported ownership or bounds are missing."""
    with pytest.raises(ValueError, match=message):
        _reconcile(_GROSS, overlaps)


def test_reject_overlap_sum_beyond_fill_or_layer() -> None:
    """Individually admissible intersections can exceed an owner in aggregate."""
    other_layer = replace(_LAYER, item=ref("other layer"))
    other_fill = replace(_FILL, item=ref("other fill"))
    gross = (Volume(_FILL, 2), Volume(other_fill, 2), Volume(_LAYER, 2), Volume(other_layer, 2))
    order = (LayerOverlap(_LAYER, _FILL, 2), LayerOverlap(other_layer, _FILL, 1))
    with pytest.raises(ValueError, match="exceeds gross fill"):
        _reconcile(gross, order)
    order = (
        LayerOverlap(_LAYER, _FILL, 2),
        LayerOverlap(_LAYER, other_fill, 1),
        LayerOverlap(other_layer, None, 0),
    )
    with pytest.raises(ValueError, match="exceeds installed layer"):
        _reconcile(gross, order)


@pytest.mark.parametrize(
    ("volumes", "message"),
    [
        ((*_GROSS, _GROSS[0]), "Repeated quantity"),
        ((*_GROSS, Volume(replace(_FILL, state=ref("loose")), 4)), "mixed item states"),
        ((Volume(replace(_FILL, state=ref("loose")), 4),), "approved compacted state"),
        ((Volume(replace(_FILL, item=RevisionRef("other", "fill", "1")), 4),), "takeoff project"),
        ((Volume(_FILL, -1),), "nonnegative"),
        ((Volume(_FILL, inf),), "finite"),
    ],
)
def test_reject_invalid_gross_inventory(volumes: tuple[Volume, ...], message: str) -> None:
    """Validate current source rows before using approval equality."""
    with pytest.raises(ValueError, match=message):
        _reconcile(volumes, ())


@pytest.mark.parametrize("change", ["takeoff", "stage", "scenario", "gross", "overlap", "order", "net"])
def test_reject_stale_approval(change: str) -> None:
    """Review binds the full input snapshot even if changed amounts would be valid."""
    overlaps = (LayerOverlap(_LAYER, _FILL, 10),)
    approval = _approval(_GROSS, overlaps)
    volumes = _GROSS
    if change == "gross":
        volumes = (Volume(_FILL, 698), *_GROSS[1:])
    if change == "net":
        volumes = _reconcile(volumes, overlaps, approval=approval).volumes
    if change == "order":
        volumes = tuple(reversed(volumes))
    if change == "overlap":
        overlaps = (replace(overlaps[0], volume_m3=5),)
    changed = ref("changed")
    with pytest.raises(ValueError, match=r"approval does not match|differ from the approved records"):
        reconcile_layers(
            volumes,
            takeoff=changed if change == "takeoff" else approval.takeoff,
            stage=changed if change == "stage" else approval.stage,
            scenario=changed if change == "scenario" else approval.scenario,
            approval=approval,
            overlaps=overlaps,
            tolerance_m3=_TOL,
        )


def test_per_item_rounding_residual_respects_declared_tolerance() -> None:
    """Round independently published values without using tolerance as occupancy slack."""
    gross = (Volume(_FILL, 1), Volume(_LAYER, 0.1))
    overlaps = (LayerOverlap(_LAYER, _FILL, 0.1),)
    with pytest.raises(ValueError, match="conservation tolerance"):
        _reconcile(gross, overlaps, tolerance_m3=0)
    result = _reconcile(gross, overlaps, tolerance_m3=_TOL)
    assert result.volumes[0].volume_m3 == pytest.approx(0.9, rel=0, abs=_TOL)
