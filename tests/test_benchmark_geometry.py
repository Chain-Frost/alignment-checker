"""Analytic and archive-backed controls for the production geometry witness."""

import json
from math import atan2, cos, hypot, sin, sqrt, tan

import numpy as np
import pytest
from numpy.typing import NDArray

from alignment_checker.contracts import EngineeringLocation
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.vertical import ParabolicCurve
from examples import benchmark_geometry
from examples.benchmark_geometry import OFFSETS, Route, build_route, check_geometry
from examples.replay_historical_8km import ARCHIVE


@pytest.fixture(scope="module")
def records() -> dict[int, dict[str, object]]:
    """Read the immutable rounded comparison data."""
    rows: list[dict[str, object]] = json.loads((ARCHIVE / "original-options.json").read_text(encoding="utf-8"))
    return {int(str(row["offset"])): row for row in rows}


@pytest.fixture(scope="module")
def north() -> Route:
    """Solve a single curved route for the geometric controls."""
    return build_route(350)


def test_direct_plan_and_station_mesh() -> None:
    """Verify the straight route at every station against its exact coordinates."""
    route = build_route(0)
    stations = np.arange(0.0, 8001.0, 10.0)
    np.testing.assert_array_equal(route.s, stations)
    np.testing.assert_array_equal(route.x, stations)
    np.testing.assert_array_equal(route.y, 0.0)
    np.testing.assert_array_equal(route.heading, 0.0)
    assert route.crossing_s.tolist() == [5050.0]


def test_arc_geometry_has_analytic_length_and_midpoint(north: Route) -> None:
    """Calculate arc position and full route length from the intersection geometry."""
    # First curve turns from due east to the rising diagonal. Its centre is
    # 1000 m north of its start, which lies one tangent trim before x=1200.
    entry, first_arc, _ = north.geometry.plan.elements[:3]
    assert entry.kind is HorizontalKind.TANGENT
    assert first_arc.kind is HorizontalKind.ARC
    angle = atan2(350.0, 1800.0)
    start_x = 1200.0 - 1000.0 * tan(angle / 2.0)
    midpoint_s = start_x + 500.0 * angle
    plan = north.geometry.plan
    check = plan.evaluate(EngineeringLocation(plan.domain.ref, plan.domain.spatial_context, midpoint_s))
    assert first_arc.length_m == pytest.approx(1000.0 * angle, abs=1e-9, rel=0.0)
    assert check.east_m == pytest.approx(start_x + 1000.0 * sin(angle / 2.0), abs=1e-9, rel=0.0)
    assert check.north_m == pytest.approx(1000.0 * (1.0 - cos(angle / 2.0)), abs=1e-9, rel=0.0)
    assert check.curvature_per_m == 1e-3
    expected_length = 5300.0 + sqrt(1800.0**2 + 350.0**2) + sqrt(900.0**2 + 350.0**2)
    for turn in (angle, atan2(350.0, 900.0)):
        expected_length += 2000.0 * (turn - 2.0 * tan(turn / 2.0))
    assert north.s[-1] == pytest.approx(expected_length, abs=1e-8, rel=0.0)


def test_vertical_midpoint_and_approach_limits(north: Route) -> None:
    """Check the closed-form parabola midpoint and the first grade transition."""
    profile = north.geometry.profile
    first_curve = next(element for element in profile.elements if isinstance(element, ParabolicCurve))
    station = profile.plan_length_m / 14.0
    g1 = float(north.vip[1] - north.vip[0]) / station
    g2 = float(north.vip[2] - north.vip[1]) / station
    midpoint = profile.evaluate(station, Approach.FROM_HIGHER_S)
    assert midpoint.elevation_m == pytest.approx(float(north.vip[1]) + (g2 - g1) * 30.0, abs=1e-9, rel=0.0)
    assert midpoint.grade_dz_ds == pytest.approx((g1 + g2) / 2.0, abs=1e-12, rel=0.0)
    lower = profile.evaluate(first_curve.s_start_m, Approach.FROM_LOWER_S)
    higher = profile.evaluate(first_curve.s_start_m, Approach.FROM_HIGHER_S)
    assert lower.elevation_m == pytest.approx(higher.elevation_m, abs=1e-9, rel=0.0)
    assert lower.grade_dz_ds == pytest.approx(higher.grade_dz_ds, abs=1e-12, rel=0.0)


@pytest.mark.parametrize("offset", OFFSETS)
def test_archived_geometry_reconciles(offset: int, records: dict[int, dict[str, object]]) -> None:
    """Check all historical meshes, samples, full-precision VIPs and feasibility."""
    route = build_route(offset)
    assert set(check_geometry(route, records[offset])) == {"s", "x", "y", "terrain", "design", "vip", "length", "peak"}
    assert route.peak_pct <= 3.5
    assert route.min_k_m_per_pct >= 40.0
    assert route.min_floor_margin_m >= -1e-7


def test_off_grid_routes_can_require_exact_floors() -> None:
    """Recheck directly evaluated terrain clearance on a refined offset and mesh."""
    historical = build_route(325, 5.0)
    exact = build_route(325, 5.0, exact_floors=True)
    np.testing.assert_array_equal(exact.s, historical.s)
    np.testing.assert_array_equal(exact.crossing_s, historical.crossing_s)
    assert exact.min_actual_margin_m >= -1e-7
    assert exact.min_actual_margin_m == exact.min_floor_margin_m
    assert exact.objective_m != historical.objective_m
    assert float(np.max(np.diff(exact.s))) <= 5.0 + 1e-8
    assert hypot(float(exact.x[-1]) - 8000.0, float(exact.y[-1])) <= 1e-8


def test_geometry_reconciliation_detects_altered_samples(north: Route, records: dict[int, dict[str, object]]) -> None:
    """Reject corrupted samples, mismatched coverage and different route identities."""
    record = records[350]
    with pytest.raises(ValueError, match="x error"):
        check_geometry(north, {**record, "x": np.round(north.x[::4] + 0.02, 2).tolist()})
    with pytest.raises(ValueError, match="design"):
        check_geometry(north, {**record, "design": [100.0]})
    with pytest.raises(ValueError, match="vip"):
        check_geometry(north, {**record, "vip": [float("nan")] * 15})
    with pytest.raises(ValueError, match="corresponding 10 m archive row"):
        check_geometry(north, records[0])


@pytest.mark.parametrize("offset", [-901, -249, 1, 901])
def test_outside_study_domain(offset: int) -> None:
    """Reject offsets outside the specified enumeration and refinement domain."""
    with pytest.raises(ValueError, match="Offset"):
        build_route(offset)


@pytest.mark.parametrize("step", [0.0, -1.0, float("inf"), float("nan")])
def test_invalid_sampling_step(step: float) -> None:
    """Reject steps that cannot produce a forward mesh."""
    with pytest.raises(ValueError, match="Station step"):
        build_route(350, step)


def test_infeasible_crossing_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject a floor above the maximum rise available from either end tie."""

    def hill(x: NDArray[np.float64], y: NDArray[np.float64]) -> NDArray[np.float64]:
        return 100.0 + 1000.0 * np.exp(-np.square((x - 5050.0) / 30.0))

    monkeypatch.setattr(benchmark_geometry, "ground", hill)
    with pytest.raises(ValueError, match="Vertical benchmark LP failed"):
        build_route(0)
