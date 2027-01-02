"""Analytical controls for editable synthetic refinement profiles."""

from dataclasses import replace

import numpy as np
import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.vertical import ParabolicCurve
from examples.benchmark_earthworks import measure
from examples.benchmark_geometry import Route, build_route, ground
from examples.refine_8km_profile import materialise, proposals


@pytest.fixture(scope="module")
def direct() -> Route:
    """Solve the LP on the straight plan with analytic crossing ground."""
    return build_route(0, 20, exact_floors=True)


@pytest.mark.parametrize("offset", [-325, 0, 325])
def test_distinct_feasible_editable_proposals(offset: int) -> None:
    """Check proposed levels against analytic parabolas and unsampled floors."""
    base = build_route(offset, 20, exact_floors=True)
    options = proposals(base)
    assert tuple(options) == ("original", "gross", "less-cut", "less-fill", "balance")
    assert options["original"] == tuple(base.vip)
    assert proposals(base) == options
    identities: set[RevisionRef] = set()
    tie_ground = ground(np.asarray([0.0, 8000.0]), np.zeros(2))
    for levels in options.values():
        route = materialise(base, levels)
        profile = route.geometry.profile
        plan = route.geometry.plan
        identities.add(profile.level_model)
        vip_s = np.linspace(0.0, plan.domain.length_m, 15)
        grades = np.diff(levels) / np.diff(vip_s)
        np.testing.assert_allclose([levels[0], levels[-1]], tie_ground, rtol=0.0, atol=1e-8)
        assert float(np.max(np.abs(grades))) <= 0.035 + 1e-10
        curves = [element for element in profile.elements if isinstance(element, ParabolicCurve)]
        assert len(curves) == 13
        for curve, station, level, entering, leaving in zip(
            curves, vip_s[1:-1], levels[1:-1], grades[:-1], grades[1:], strict=True
        ):
            assert curve.length_m == pytest.approx(240.0, abs=1e-8, rel=0.0)
            centre = profile.evaluate(float(station), Approach.FROM_HIGHER_S)
            assert centre.elevation_m == pytest.approx(level + 30.0 * (leaving - entering), abs=1e-8, rel=0.0)
            assert centre.grade_dz_ds == pytest.approx((entering + leaving) / 2.0, abs=1e-10, rel=0.0)
            assert abs(leaving - entering) <= 240.0 / 4000.0 + 1e-10

        margins: list[float] = []
        for station, east in zip(route.crossing_s, base.crossing_x, strict=True):
            location = EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, float(station))
            point = plan.evaluate(location)
            assert point.east_m == pytest.approx(float(east), abs=1e-8, rel=0.0)
            assert point.north_m == pytest.approx(offset, abs=1e-8, rel=0.0)
            ground_level = float(ground(np.asarray([east]), np.asarray([offset], dtype=np.float64))[0])
            margins.append(profile.evaluate(float(station), Approach.FROM_HIGHER_S).elevation_m - ground_level - 2.5)
        assert min(margins) >= -1e-7
        assert route.min_actual_margin_m == pytest.approx(min(margins), abs=1e-8, rel=0.0)
    assert len(identities) == len(options)


def test_profile_identity_and_levels_across_meshes() -> None:
    """Preserve authored levels while rebuilding samples and diagnostics on a finer plan mesh."""
    base = build_route(350, 20, exact_floors=True)
    fine = build_route(350, 5, exact_floors=True)
    levels = proposals(base)["balance"]
    coarse_edit = materialise(base, levels)
    # Materialise from the authored control levels, which supersede stale source
    # samples and metrics.
    fine_edit = materialise(replace(fine, min_actual_margin_m=float("nan"), z=np.full_like(fine.z, np.nan)), levels)
    assert coarse_edit.geometry.profile == fine_edit.geometry.profile
    np.testing.assert_array_equal(coarse_edit.vip, fine_edit.vip)
    np.testing.assert_array_equal(coarse_edit.crossing_s, fine_edit.crossing_s)
    assert coarse_edit.min_actual_margin_m == fine_edit.min_actual_margin_m
    assert fine_edit.geometry.plan is fine.geometry.plan
    assert np.all(np.isfinite(fine_edit.z))
    assert not np.array_equal(fine_edit.z, fine.z)
    original = materialise(base, proposals(base)["original"])
    np.testing.assert_array_equal(original.z, base.z)
    assert original.objective_m == pytest.approx(base.objective_m, abs=1e-6, rel=0.0)


def test_invalid_vips_and_mandatory_locks(direct: Route) -> None:
    """Reject nonfinite, incomplete, displaced tie and low crossing candidates."""
    levels = tuple(map(float, direct.vip))
    with pytest.raises(ValueError, match="15 finite VIP levels"):
        materialise(direct, levels[:-1])
    with pytest.raises(ValueError, match="15 finite VIP levels"):
        materialise(direct, (float("nan"), *levels[1:]))
    with pytest.raises(ValueError, match="fixed endpoint tie"):
        materialise(direct, (levels[0] + 0.001, *levels[1:]))
    with pytest.raises(ValueError, match="crossing floor at easting 5050 m"):
        materialise(direct, (*levels[:9], levels[9] - 4.0, *levels[10:]))
    with pytest.raises(ValueError, match="cannot rebuild its 240 m parabolas"):
        materialise(direct, (levels[0], levels[0], levels[0], *levels[3:]))
    with pytest.raises(ValueError, match="fresh benchmark LP route with exact crossing floors"):
        proposals(build_route(350))


def test_grade_and_k_boundary(direct: Route) -> None:
    """Set the first tangent grade change analytically to 6 percentage points."""
    vip = direct.vip.copy()
    a, c = float(vip[0]), float(vip[2])
    span = 8000.0 / 14.0
    vip[1] = (a + c + 0.060 * span) / 2.0
    assert materialise(direct, tuple(map(float, vip))).min_k_m_per_pct == pytest.approx(40.0, abs=1e-8, rel=0.0)
    vip[1] = (a + c + 0.061 * span) / 2.0
    assert float(np.max(np.abs(np.diff(vip) / span))) < 0.035
    with pytest.raises(ValueError, match=r"profile K .* below 40"):
        materialise(direct, tuple(map(float, vip)))
    vip[1] = (a + c + 0.070 * span) / 2.0
    with pytest.raises(ValueError, match=r"profile grade .* exceeds 3\.50%"):
        materialise(direct, tuple(map(float, vip)))


@pytest.mark.parametrize("offset", [-325, 325])
def test_balance_reduces_production_cut_fill_difference(offset: int) -> None:
    """Compare measured volumes on both plan sides using a coarse control mesh."""
    base = build_route(offset, 40, exact_floors=True)
    options = proposals(base)
    original = measure(materialise(base, options["original"]), 1.0)
    gross = measure(materialise(base, options["gross"]), 1.0)
    balanced = measure(materialise(base, options["balance"]), 1.0)
    assert gross.curvature_cut_m3 + gross.curvature_fill_m3 < original.curvature_cut_m3 + original.curvature_fill_m3
    original_gap = abs(original.curvature_cut_m3 - original.curvature_fill_m3)
    balanced_gap = abs(balanced.curvature_cut_m3 - balanced.curvature_fill_m3)
    assert balanced_gap < 0.1 * original_gap


def test_complete_crossing_inventory_is_mandatory() -> None:
    """Check an omitted floor cannot make a lowered second crossing feasible."""
    base = build_route(350, exact_floors=True)
    lowered = base.vip.copy()
    lowered[8] -= 0.1
    levels = tuple(map(float, lowered))
    with pytest.raises(ValueError, match="crossing floor at easting 5218 m"):
        materialise(base, levels)
    truncated = replace(
        base,
        crossing_x=base.crossing_x[:1],
        crossing_s=base.crossing_s[:1],
        crossing_areas_km2=base.crossing_areas_km2[:1],
    )
    with pytest.raises(ValueError, match="complete synthetic crossing inventory"):
        materialise(truncated, levels)
    with pytest.raises(ValueError, match="complete synthetic crossing inventory"):
        proposals(replace(base, crossing_x=np.asarray([4882.0, float("nan")])))
    with pytest.raises(ValueError, match="complete synthetic crossing inventory"):
        proposals(replace(base, crossing_areas_km2=(12.0, 8.0)))
    with pytest.raises(ValueError, match="crossing chainages"):
        materialise(replace(base, crossing_s=base.crossing_s + 1.0), levels)
    with pytest.raises(ValueError, match="plan identity"):
        materialise(replace(base, offset=351), levels)
    with pytest.raises(ValueError, match="complete, ordered plan mesh"):
        materialise(replace(base, s=base.s[1:]), levels)
