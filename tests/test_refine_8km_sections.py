"""Validate clipped daylight strips, footprint clearance and trace binding."""

from dataclasses import replace
from math import pi

import numpy as np
import pytest
from shapely import Polygon

from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, VerticalProfile
from examples import refine_8km_sections as refinement
from examples.benchmark_earthworks import Array, measure
from examples.benchmark_geometry import Route, build_route

_FRAME = SpatialContext(
    RevisionRef("synthetic 8 km benchmark", "local EN", "1"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND
)

# Arithmetic comparisons for analytic solids and coordinates near the datum.
_LENGTH_ATOL = 1e-9
_VOLUME_ATOL = 1e-7


def _control(elements: tuple[HorizontalElement, ...], *, frame: SpatialContext = _FRAME, level: float = 100.0) -> Route:
    domain = AlignmentDomain(
        RevisionRef(frame.ref.project_id, "control alignment", "1"), frame.ref, elements[-1].end_s_m
    )
    plan = HorizontalAlignment(domain, elements, 0.0, 0.0)
    project = ProjectSnapshot(RevisionRef(frame.ref.project_id, "control snapshot", "1"), (frame,), (domain,))
    profile = VerticalProfile(
        domain.ref,
        frame.ref,
        domain.length_m,
        frame.vertical_datum,
        RevisionRef(frame.ref.project_id, "control level", "1"),
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("grade", 0.0, domain.length_m, level, 0.0),),
    )
    s = np.arange(0.0, domain.length_m + 10, 10)
    xy = plan.evaluate_many(tuple(EngineeringLocation(domain.ref, frame.ref, float(si)) for si in s))
    x, y, headings = np.asarray([(p.east_m, p.north_m, p.heading_rad) for p in xy], dtype=np.float64).T
    return Route(
        offset=0,
        geometry=AlignmentGeometry(project, plan, profile),
        s=s,
        x=x,
        y=y,
        heading=headings,
        z=np.full_like(s, level),
        vip=np.asarray([level, level]),
        peak_pct=0.0,
        step_m=10.0,
        crossing_x=np.empty(0),
        crossing_s=np.empty(0),
        crossing_areas_km2=(),
        wet_half_width_m=0.0,
        min_floor_margin_m=0.0,
        min_actual_margin_m=0.0,
        min_k_m_per_pct=0.0,
        objective_m=0.0,
    )


def _flat(x: Array, _y: Array) -> Array:
    return np.full_like(x, 100.0)


def test_asymmetric_rotated_formation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sweep independent daylight widths and separate cut and fill on a northbound section."""
    route = _control((HorizontalElement("T", HorizontalKind.TANGENT, 0, 20, 100, 0, pi / 2),))

    def terrain(x: Array, _y: Array) -> Array:
        u = 100.0 - x  # Northbound, so positive left is west.
        return 100.0 + np.where(u >= 0, 0.2, 0.1) * u

    monkeypatch.setattr(refinement, "ground", terrain)
    sweep = refinement.evaluate(route, 0.5)
    np.testing.assert_allclose(sweep.left_m, 12.0, rtol=0, atol=_LENGTH_ATOL)
    np.testing.assert_allclose(sweep.right_m, 8.0, rtol=0, atol=_LENGTH_ATOL)
    np.testing.assert_allclose(sweep.panel_cut_m3, [72.0, 72.0], rtol=0, atol=_VOLUME_ATOL)
    np.testing.assert_allclose(sweep.panel_fill_m3, [24.0, 24.0], rtol=0, atol=_VOLUME_ATOL)
    assert sweep.cut_m3 == pytest.approx(144.0, rel=0, abs=_VOLUME_ATOL)
    assert sweep.fill_m3 == pytest.approx(48.0, rel=0, abs=_VOLUME_ATOL)
    assert sweep.footprint.hausdorff_distance(Polygon(((88, 0), (108, 0), (108, 20), (88, 20)))) <= _LENGTH_ATOL
    assert sweep.footprint.area == pytest.approx(400.0, rel=0, abs=_VOLUME_ATOL)


@pytest.mark.parametrize("sign", [-1, 1])
def test_one_sided_curvature_at_join(sign: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Apply zero curvature before the join and the signed Jacobian from the join onward."""
    route = _control(
        (
            HorizontalElement("T", HorizontalKind.TANGENT, 0, 20, 0, 0, 0),
            HorizontalElement("A", HorizontalKind.ARC, 20, 30, 20, 0, 0, sign / 100, sign / 100),
        )
    )

    def terrain(x: Array, y: Array) -> Array:
        u = np.where(x <= 20, y, sign * (100.0 - np.hypot(x - 20, y - sign * 100.0)))
        return 100.0 + 0.1 * u

    monkeypatch.setattr(refinement, "ground", terrain)
    sweep = refinement.evaluate(route, 0.5)
    # Each side has triangles of area 1.8 and 0.6 m² whose centroids lie at
    # 4 and 6 + 2/3 m outward. Cut is on the left and fill on the right.
    moment = 1.8 * 4 + 0.6 * (6 + 2 / 3)
    curve_cut = 10 * (2.4 - sign * moment / 100)
    curve_fill = 10 * (2.4 + sign * moment / 100)
    np.testing.assert_allclose(sweep.panel_cut_m3, [24.0] * 2 + [curve_cut] * 3, rtol=0, atol=_VOLUME_ATOL)
    np.testing.assert_allclose(sweep.panel_fill_m3, [24.0] * 2 + [curve_fill] * 3, rtol=0, atol=_VOLUME_ATOL)
    np.testing.assert_allclose(sweep.s_m, route.s, rtol=0, atol=0)


@pytest.mark.parametrize(
    ("north", "status", "eligible"),
    [
        (301.0, RuleStatus.PASS, True),
        (float(np.nextafter(301.0, 0.0)), RuleStatus.PASS, False),
        (246.0, RuleStatus.FAIL, False),
    ],
)
def test_reserve_and_exclusion_contact(
    north: float, status: RuleStatus, eligible: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use inclusive Euclidean reserve and fail any actual heritage contact."""
    route = _control((HorizontalElement("T", HorizontalKind.TANGENT, 0, 20, 3800, north, 0),))
    monkeypatch.setattr(refinement, "ground", _flat)
    sweep = refinement.evaluate(route, 0.5)
    assert sweep.centreline_reserve_m == north - 245.0
    assert sweep.reserve_m == north - 251.0
    assert sweep.heritage_status is status
    assert sweep.eligible is eligible


def test_corner_clearance_is_euclidean(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measure from the nearest actual corner outside the diagonal offset of the box."""
    route = _control((HorizontalElement("T", HorizontalKind.TANGENT, 0, 20, 3540, 286, 0),))
    monkeypatch.setattr(refinement, "ground", _flat)
    sweep = refinement.evaluate(route, 0.5)
    assert sweep.reserve_m == pytest.approx(40 * np.sqrt(2) - 5, rel=0, abs=_LENGTH_ATOL)
    assert sweep.eligible


def test_clips_at_first_daylight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop when the batter first meets a ridge even though the terrain crosses it again."""
    route = _control((HorizontalElement("T", HorizontalKind.TANGENT, 0, 10, 0, 0, 0),))

    def terrain(_x: Array, y: Array) -> Array:
        return 100 + np.interp(np.abs(y), [0, 6, 7, 9, 12, 65], [-1, -1, 0, -3, 0, 0])

    monkeypatch.setattr(refinement, "ground", terrain)
    sweep = refinement.evaluate(route, 0.5)
    # Fill starts 1 m deep and decreases at 1.4 m/m after the platform edge.
    width = 6 + 1 / 1.4
    np.testing.assert_allclose(sweep.left_m, width, rtol=0, atol=_LENGTH_ATOL)
    np.testing.assert_allclose(sweep.right_m, width, rtol=0, atol=_LENGTH_ATOL)
    assert sweep.fill_m3 == pytest.approx(10 * (12 + 1 / 1.4), rel=0, abs=_VOLUME_ATOL)
    assert sweep.cut_m3 == 0


def test_real_direct_and_curved_route_comparison() -> None:
    """Compare the vectorised sweep with the production sections on actual terrain."""
    direct = refinement.evaluate(build_route(0, 20.0, exact_floors=True), 0.5)
    assert direct.heritage_status is RuleStatus.FAIL
    assert not direct.eligible
    assert direct.reserve_m == -5.0
    assert direct.footprint.is_valid
    assert direct.cut_m3 > 0
    assert direct.fill_m3 > 0

    route = build_route(-300, 40.0, exact_floors=True)
    sweep = refinement.evaluate(route, 0.5)
    production = measure(route, 0.5)
    assert sweep.plan_ref == route.geometry.plan.domain.ref
    assert sweep.level_model == route.geometry.profile.level_model
    assert sweep.cut_m3 == pytest.approx(production.curvature_cut_m3, rel=0, abs=_VOLUME_ATOL)
    assert sweep.fill_m3 == pytest.approx(production.curvature_fill_m3, rel=0, abs=_VOLUME_ATOL)
    assert sweep.footprint.area == pytest.approx(production.footprint_area_m2, rel=0, abs=_VOLUME_ATOL)
    assert max(sweep.left_m) == pytest.approx(production.left_daylight_m, rel=0, abs=_LENGTH_ATOL)
    assert max(sweep.right_m) == pytest.approx(production.right_daylight_m, rel=0, abs=_LENGTH_ATOL)
    assert sweep.centreline_reserve_m > 50 > sweep.reserve_m
    assert sweep.heritage_status is RuleStatus.PASS
    assert not sweep.eligible


@pytest.mark.parametrize("spacing", [0.0, -0.5, float("inf"), float("nan"), 0.3, 7.0, 1e-320])
def test_invalid_spacing(spacing: float) -> None:
    """Decline unsupported spacing before any terrain is sampled."""
    route = _control((HorizontalElement("T", HorizontalKind.TANGENT, 0, 10, 0, 0, 0),))
    with pytest.raises(ValueError, match="Transverse spacing"):
        refinement.evaluate(route, spacing)


def test_invalid_trace_and_terrain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail closed on missing and mismatched trace and terrain observations."""
    route = _control(
        (
            HorizontalElement("T1", HorizontalKind.TANGENT, 0, 10, 0, 0, 0),
            HorizontalElement("T2", HorizontalKind.TANGENT, 10, 10, 10, 0, 0),
        )
    )
    missing_join = replace(
        route, s=route.s[::2], x=route.x[::2], y=route.y[::2], heading=route.heading[::2], z=route.z[::2], step_m=20.0
    )
    for invalid, error in (
        (replace(route, s=np.asarray([0.0, 0.0, 20.0])), "increase strictly"),
        (replace(route, step_m=9.0), "maximum station step"),
        (replace(route, x=route.x[:-1]), "finite set"),
        (replace(route, z=np.full_like(route.z, np.nan)), "finite set"),
        (replace(route, x=route.x + 1.0), "resolved geometry"),
        (replace(route, y=route.y + 1.0), "resolved geometry"),
        (replace(route, heading=route.heading + 0.1), "resolved geometry"),
        (replace(route, z=route.z + 1.0), "resolved geometry"),
        (missing_join, "horizontal element join"),
    ):
        with pytest.raises(ValueError, match=error):
            refinement.evaluate(invalid, 0.5)

    def missing(x: Array, _y: Array) -> Array:
        return np.full_like(x, np.nan)

    def low(x: Array, _y: Array) -> Array:
        return np.zeros_like(x)

    monkeypatch.setattr(refinement, "ground", missing)
    with pytest.raises(ValueError, match="Terrain requires finite"):
        refinement.evaluate(route, 0.5)
    monkeypatch.setattr(refinement, "ground", low)
    with pytest.raises(ValueError, match="No first daylight"):
        refinement.evaluate(route, 0.5)


def test_stale_frame_and_spatial_coverage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject coherent but stale frame metadata and insufficient polygon coverage."""
    element = HorizontalElement("T", HorizontalKind.TANGENT, 0, 10, 0, 998, 0)
    stale = replace(_FRAME, ref=replace(_FRAME.ref, revision_id="stale"))
    with pytest.raises(ValueError, match="pinned synthetic"):
        refinement.evaluate(_control((element,), frame=stale), 0.5)
    monkeypatch.setattr(refinement, "ground", _flat)
    with pytest.raises(ValueError, match="Incomplete spatial catalogue coverage"):
        refinement.evaluate(_control((element,)), 0.5)
